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
from typing import Any



class Env:
    def __init__(self, url: str, headers: dict[str, str], instruction: str, process: Any = None,
                 state_url: str = "", state_headers: dict[str, str] | None = None) -> None:
        self.url = url
        self.headers = headers
        self.instruction = instruction
        self._process = process
        self._state_url = state_url
        self._state_headers = state_headers or headers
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
        """Final state of the local scenario (not available in the Arena)."""
        if not self._state_url:
            return None
        request = urllib.request.Request(self._state_url, headers=dict(self._state_headers))
        with urllib.request.urlopen(request, timeout=10) as response:  # loopback only
            return json.loads(response.read())

    def close(self) -> None:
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
