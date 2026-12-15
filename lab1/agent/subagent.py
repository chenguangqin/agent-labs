"""子 Agent。规格：docs/spec-s2-mcp-subagent.md「子 Agent」。"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from agent.tools import Tool, ToolRegistry

SUB_SYSTEM = ("You are a sub-agent working on one focused task for a parent agent. Use the tools you need, then "
              "reply with a concise, self-contained summary of what you found or did. The parent sees only that reply.")


def task_tool(model: Any, tools: ToolRegistry, system: str = SUB_SYSTEM, *, max_turns: int = 10,
              on_event: Callable[[dict[str, Any]], None] | None = None, stream: bool = False,
              hooks: list[Any] | None = None) -> Tool:
    """返回名为 ``task`` 的工具。输入 ``{"prompt": str, "tools"?: [str]}``（tools 是阶段 2 L2）。

    调用时新建一个 Agent：消息列表从 [prompt] 开始，工具是 ``tools`` 去掉 ``task``，最多 max_turns 轮，
    只把它的最终回答作为工具结果返回。``hooks``（例如权限检查）原样交给子 Agent，子 Agent 不能绕过父 Agent 的权限。
    """
    raise NotImplementedError  # TODO 阶段 2
