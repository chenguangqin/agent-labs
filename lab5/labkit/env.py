"""The task environment: the online store's operations API, served over MCP.

* Locally (chat, ``-p``), ``Env.local()`` starts the scenario in a separate process
  (``labworld``) on 127.0.0.1. Your agent only sees its MCP address and token.
* In the Arena, ``Env.from_protocol()`` connects to the gateway announced in
  the environment variables.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.request
import uuid
from pathlib import Path
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

# ---- describe guard ------------------------------------------------------------------------
# The final state (what the score is computed from) is read over a separate /state route. Its address
# and token are kept here, not on the Env your code receives, and reads are refused while your code
# is running: in the Arena there is no /state at all, so code that relies on it would silently fail.
_STATE_ACCESS: dict[int, tuple[str, dict[str, str]]] = {}
_GUARD = {"depth": 0, "blocked": 0}
BLOCKED_MESSAGE = ("env.describe() 只能在运行结束后由 labkit 调用（计分、/state）。运行中不能读取计分状态："
                   "讲师评测时没有这个接口。请用 env.call(...) 查询环境，自己记录做过的操作。")


@contextmanager
def student_code() -> Iterator[None]:
    """labkit wraps every call into agent.py (build_agent, the agent run, on_session_end) in this."""
    _GUARD["depth"] += 1
    try:
        yield
    finally:
        _GUARD["depth"] -= 1


def guarded(fn: Any) -> Any:
    """``fn`` (a function from agent.py) run under ``student_code()``; None stays None."""
    if fn is None:
        return None

    def run(*args: Any, **kwargs: Any) -> Any:
        with student_code():
            return fn(*args, **kwargs)

    return run


def blocked_reads(reset: bool = False) -> int:
    """How many describe() calls were refused since the last reset."""
    count = _GUARD["blocked"]
    if reset:
        _GUARD["blocked"] = 0
    return count


def _state_access(env: "Env") -> tuple[str, dict[str, str]]:
    if _GUARD["depth"] > 0:
        _GUARD["blocked"] += 1
        from labkit import trace

        trace.event("describe_blocked", message=BLOCKED_MESSAGE)
        raise RuntimeError(BLOCKED_MESSAGE)
    return _STATE_ACCESS.get(id(env), ("", {}))




class Env:
    def __init__(self, url: str, headers: dict[str, str], instruction: str, process: Any = None,
                 state_url: str = "", state_headers: dict[str, str] | None = None) -> None:
        self.url = url
        self.headers = headers
        self.instruction = instruction
        self._process = process
        _STATE_ACCESS[id(self)] = (state_url, state_headers or headers)  # not an attribute: see the guard above
        self._client: Any = None

    # ---- construction ------------------------------------------------------------
    @classmethod
    def local(cls, seed: int = 0) -> "Env":
        """Start the scenario for one run in its own process. The same seed always produces the same world."""
        process = subprocess.Popen(
            [sys.executable, "-m", "labworld.serve", "--seed", str(seed)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, cwd=Path(__file__).resolve().parents[1],
        )
        line = process.stdout.readline() if process.stdout else ""
        if not line:
            process.kill()
            raise RuntimeError("the scenario environment failed to start")
        info = json.loads(line)
        return cls(info["url"], info["headers"], info["instruction"], process, info["state_url"],
                   info.get("state_headers"))

    @classmethod
    def from_protocol(cls, instruction: str) -> "Env":
        headers = json.loads(os.environ.get("AGENT_EVAL_MCP_HEADERS") or "{}")
        return cls(os.environ["AGENT_EVAL_MCP_URL"], headers, instruction)

    # ---- what agent.py uses ----------------------------------------------------------
    def mcp_client(self, **kwargs: Any) -> Any:
        """A Strands MCPClient for the environment. Put it straight into Agent(tools=[...]).

        kwargs are passed to MCPClient, e.g. tool_filters={"allowed": ["get_order", "replay_order"]}
        to give a workflow node only the tools it needs.
        """
        from strands.tools.mcp import MCPClient

        return MCPClient(url=self.url, headers=dict(self.headers), **kwargs)

    def tool_catalog(self) -> list[dict[str, str]]:
        """Name and description of every environment tool (e.g. to show an orchestrator)."""
        return [{"name": t.tool_name, "description": t.tool_spec.get("description", "")}
                for t in self._ensure_client().list_tools_sync()]

    def call(self, name: str, **arguments: Any) -> Any:
        """Call one environment tool from Python code (e.g. for deterministic checks).

        Returns the decoded JSON result; raises RuntimeError with the tool's error text.
        """
        from labkit import trace

        trace.record("env_call", name=name)  # code-made calls, so the planning check sees what ran before the plan
        result = self._ensure_client().call_tool_sync(f"env-{uuid.uuid4().hex[:8]}", name, arguments)
        text = "\n".join(block.get("text", "") for block in result.get("content", []))
        if result.get("status") == "error":
            raise RuntimeError(text)
        structured = result.get("structuredContent")
        if isinstance(structured, dict) and set(structured) == {"result"}:
            return structured["result"]
        if structured is not None:
            return structured
        return json.loads(text)

    def _ensure_client(self) -> Any:
        if self._client is None:
            from strands.tools.mcp import MCPClient

            self._client = MCPClient(url=self.url, headers=dict(self.headers))
            self._client.start()
        return self._client

    # ---- lab-only helpers --------------------------------------------------------------
    def describe(self) -> dict[str, Any] | None:
        """Final state of the local scenario, for labkit after a run (not available in the Arena).

        Raises RuntimeError while your code is running (inside build_agent, the agent, on_session_end).
        """
        state_url, state_headers = _state_access(self)
        if not state_url:
            return None
        request = urllib.request.Request(state_url, headers=dict(state_headers))
        with urllib.request.urlopen(request, timeout=10) as response:  # loopback only
            return json.loads(response.read())

    def close(self) -> None:
        _STATE_ACCESS.pop(id(self), None)
        if self._client is not None:
            self._client.stop(None, None, None)
            self._client = None
        if self._process is not None:
            if self._process.stdin:
                self._process.stdin.close()
            try:
                self._process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self._process.kill()
            self._process = None
