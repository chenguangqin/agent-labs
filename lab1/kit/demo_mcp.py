"""演示用 MCP 服务器：一个小记事本（阶段 2 用它测试你的 MCP 客户端）。

    uv run python -m kit.demo_mcp                 # stdio 传输（默认）：从 stdin 读 JSON-RPC，往 stdout 写
    uv run python -m kit.demo_mcp --http          # Streamable HTTP：只监听 127.0.0.1 的随机端口

``--http`` 启动后在 stdout 打印一行 JSON ``{"url": ..., "headers": {"Authorization": "Bearer ..."}}``，
没有这个 token 的请求一律 401；关闭它的 stdin（或 Ctrl-C）即退出。

工具：``add``、``echo``、``note_put``、``note_get``、``note_list``、``slow``、``boom``（总是报错）。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import secrets
import socket
import sys
import threading
import time

from mcp.server.fastmcp import FastMCP

LOOPBACK = "127.0.0.1"


def build() -> FastMCP:
    mcp = FastMCP("notes", instructions="A tiny notebook for testing MCP clients.", log_level="ERROR",
                  host=LOOPBACK, json_response=True, stateless_http=False)
    notes: dict[str, str] = {}

    @mcp.tool(description="Add two integers.")
    def add(a: int, b: int) -> int:
        return a + b

    @mcp.tool(description="Return the text unchanged.")
    def echo(text: str) -> str:
        return text

    @mcp.tool(description="Save a note under a key (overwrites).")
    def note_put(key: str, value: str) -> str:
        notes[key] = value
        return f"saved {key}"

    @mcp.tool(description="Read the note saved under a key.")
    def note_get(key: str) -> str:
        if key not in notes:
            raise KeyError(f"no note named {key!r}; existing: {sorted(notes)}")
        return notes[key]

    @mcp.tool(description="List note keys.")
    def note_list() -> list[str]:
        return sorted(notes)

    @mcp.tool(description="Sleep for the given number of seconds, then return 'done'.")
    def slow(seconds: float = 1.0) -> str:
        time.sleep(min(seconds, 30))
        return "done"

    @mcp.tool(description="Always fails (for testing error handling).")
    def boom() -> str:
        raise RuntimeError("boom: this tool always fails")

    return mcp


class _Bearer:
    def __init__(self, app, token: str) -> None:
        self.app, self.expected = app, f"Bearer {token}".encode()

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "http":
            supplied = dict(scope.get("headers", [])).get(b"authorization", b"")
            if not secrets.compare_digest(supplied, self.expected):
                from starlette.responses import JSONResponse

                await JSONResponse({"error": "unauthorized"}, status_code=401)(scope, receive, send)
                return
        await self.app(scope, receive, send)


def serve_http() -> None:
    import uvicorn

    token = secrets.token_urlsafe(24)
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind((LOOPBACK, 0))  # loopback only, random port
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(_Bearer(build().streamable_http_app(), token), host=LOOPBACK, port=port,
                                           log_level="error", access_log=False))
    thread = threading.Thread(target=lambda: asyncio.run(server.serve(sockets=[sock])), daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.02)
    print(json.dumps({"url": f"http://{LOOPBACK}:{port}/mcp", "headers": {"Authorization": f"Bearer {token}"}}),
          flush=True)
    try:
        sys.stdin.read()
    except KeyboardInterrupt:
        pass
    server.should_exit = True
    thread.join(timeout=5)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--http", action="store_true")
    if parser.parse_args().http:
        serve_http()
    else:
        build().run("stdio")


if __name__ == "__main__":
    main()
