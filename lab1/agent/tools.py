"""工具定义、注册表和内置工具。规格：docs/spec-s1-loop.md「工具」。"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

MAX_OUTPUT = 20_000  # 一个工具结果最多交给模型多少字符（阶段 1 L2）


class ToolError(Exception):
    """在工具里抛出它，表示一次可预期的失败；错误信息会作为 status=error 的结果返回给模型。"""


@dataclass
class Tool:
    name: str
    description: str
    input_schema: dict[str, Any]  # JSON Schema，type 必须是 object
    handler: Callable[..., Any]  # 用 handler(**input) 调用；返回 str、可 JSON 序列化的值，或 ToolResult
    read_only: bool = False  # 只读工具在权限检查时不需要审批（阶段 3）
    parallel_ok: bool = False  # 可以和同一批的其他工具并发执行（只读工具默认可以；阶段 1 L3）

    def spec(self) -> dict[str, Any]:
        """Converse 的 toolSpec 格式（见 docs/converse.md）。"""
        raise NotImplementedError  # TODO 阶段 1


@dataclass
class ToolResult:
    text: str
    ok: bool = True

    def block(self, tool_use_id: str) -> dict[str, Any]:
        """转成 Converse 的 toolResult 内容块，ok=False 时 status 为 error。"""
        raise NotImplementedError  # TODO 阶段 1


def truncate(text: str, limit: int = MAX_OUTPUT) -> str:
    """超过 limit 时保留开头和结尾，中间标出省略了多少字符（阶段 1 L2）。"""
    return text  # TODO 阶段 1 L2


class ToolRegistry:
    """按名字管理工具。``call()`` 永远不抛异常：任何失败都变成 ok=False 的 ToolResult。"""

    def __init__(self, tools: Iterable[Tool] = ()) -> None:
        raise NotImplementedError  # TODO 阶段 1

    def add(self, tool: Tool) -> None:
        """重名时报 ValueError。"""
        raise NotImplementedError

    def remove(self, name: str) -> None:
        raise NotImplementedError

    def get(self, name: str) -> Tool | None:
        raise NotImplementedError

    def names(self) -> list[str]:
        raise NotImplementedError

    def specs(self) -> list[dict[str, Any]]:
        """所有工具的 toolSpec，放进请求的 toolConfig.tools。"""
        raise NotImplementedError

    def subset(self, names: Iterable[str]) -> "ToolRegistry":
        """只含指定名字的新注册表（阶段 2 子 Agent 用）。"""
        raise NotImplementedError

    def without(self, *names: str) -> "ToolRegistry":
        """去掉指定名字的新注册表（阶段 2 子 Agent 用）。"""
        raise NotImplementedError

    def call(self, name: str, input: dict[str, Any] | None) -> ToolResult:
        """执行工具。未知工具、参数错误、handler 抛异常都返回 ok=False 的结果，说明原因。"""
        raise NotImplementedError


def builtin_tools(workspace: Any) -> list[Tool]:
    """read_file、write_file、edit_file、list_files、bash，路径都相对于 workspace。

    ``workspace`` 可以是路径，也可以是 ``agent.sandbox.Workspace``（路径就包成一个）。
    文件路径用 ``ws.resolve(path)`` 解析，命令用 ``ws.run(command, timeout)`` 执行，
    这样阶段 3 只需要加固 Workspace，工具本身不用改。参数和行为见 spec。

    注意：``agent.sandbox`` 导入了本模块，所以在函数内部 ``from agent.sandbox import Workspace``，避免循环导入。
    """
    raise NotImplementedError  # TODO 阶段 1
