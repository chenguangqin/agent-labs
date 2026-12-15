"""MCP 客户端。规格：docs/spec-s2-mcp-subagent.md「MCP」。

实现方式自选：直接说 JSON-RPC（stdio 每行一条 JSON），或者用 ``mcp`` 包里的 ClientSession。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from agent.tools import Tool, ToolResult


def tool_name(server: str, tool: str) -> str:
    """``mcp__<server>__<tool>``，不合法的字符换成 ``_``；超过 64 个字符报 ValueError。"""
    raise NotImplementedError  # TODO 阶段 2


class MCPServer:
    """一个已连接、已初始化的 MCP 服务器。"""

    name: str

    def tools(self) -> list[Tool]:
        """服务器的工具，转换成 Agent 的 Tool（名字用 tool_name()，inputSchema 原样使用）。"""
        raise NotImplementedError

    def call(self, tool: str, arguments: dict[str, Any]) -> ToolResult:
        """调用服务器上的工具（原始名字）。服务器报错、连接断开都返回 ok=False 的结果，不抛异常。"""
        raise NotImplementedError

    def close(self) -> None:
        raise NotImplementedError


def connect_stdio(name: str, command: list[str], env: dict[str, str] | None = None, cwd: str | None = None,
                  timeout: float = 30) -> MCPServer:
    """启动子进程并完成 initialize 握手。"""
    raise NotImplementedError  # TODO 阶段 2


def connect_http(name: str, url: str, headers: dict[str, str] | None = None, timeout: float = 30) -> MCPServer:
    """Streamable HTTP 传输（阶段 2 L2）。认证失败时抛异常。"""
    raise NotImplementedError  # TODO 阶段 2 L2


def load_config(path: Path) -> list[MCPServer]:
    """读取 mcp.json 并连接其中所有服务器（阶段 2 L2），格式见 spec。"""
    raise NotImplementedError  # TODO 阶段 2 L2
