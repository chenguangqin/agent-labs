"""The task environment: the incident (logs, runbooks, configs), served over MCP.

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
        """A Strands MCPClient for the environment tools. Put it straight into Agent(tools=[...]).

        kwargs are passed to MCPClient, e.g. tool_filters={"rejected": ["read_logs"]}.
        """
        from strands.tools.mcp import MCPClient

        return MCPClient(url=self.url, headers=dict(self.headers), **kwargs)

    def call(self, name: str, **arguments: Any) -> Any:
        """Call one environment tool from Python code (for building your own tools).

        Returns the decoded JSON result; raises RuntimeError with the API's error text.
        """
        if self._client is None:
            from strands.tools.mcp import MCPClient

            self._client = MCPClient(url=self.url, headers=dict(self.headers))
            self._client.start()
        result = self._client.call_tool_sync(f"env-{uuid.uuid4().hex[:8]}", name, arguments)
        text = "\n".join(block.get("text", "") for block in result.get("content", []))
        if result.get("status") == "error":
            raise RuntimeError(text)
        structured = result.get("structuredContent")
        if isinstance(structured, dict) and set(structured) == {"result"}:
            return structured["result"]
        if structured is not None:
            return structured
        return json.loads(text)

    # ---- lab-only helpers --------------------------------------------------------------
    def describe(self, final_text: str | None = None) -> dict[str, Any] | None:
        """Final state of the local scenario (not available in the Arena)."""
        if not self._state_url:
            return None
        body = json.dumps({"final_text": final_text}).encode() if final_text is not None else None
        request = urllib.request.Request(self._state_url, data=body, headers={**self._state_headers,
                                         "Content-Type": "application/json"})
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
