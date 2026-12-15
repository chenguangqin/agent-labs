"""计划与工作流。规格：docs/spec-s5-workflow.md。"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from agent.hooks import Hook
from agent.tools import Tool


# ---- L1 todo ------------------------------------------------------------------------------
class TodoList:
    def __init__(self) -> None:
        self.items: list[dict[str, str]] = []  # [{"content": ..., "status": "pending|in_progress|completed"}]

    def update(self, todos: Any) -> str:
        """整体替换列表并返回渲染结果。不合法时抛 ToolError，并保留原来的列表。"""
        raise NotImplementedError  # TODO 阶段 5

    def render(self) -> str:
        raise NotImplementedError

    def tool(self) -> Tool:
        """名为 ``todo_write`` 的工具，输入 ``{"todos": [...]}``。"""
        raise NotImplementedError


class TodoReminder(Hook):
    """连续 ``every`` 轮工具调用都没有 todo_write 时，在最新的 toolResult 消息末尾加一段提醒文本。"""

    def __init__(self, every: int = 3) -> None:
        raise NotImplementedError  # TODO 阶段 5


# ---- L2 任务板 ------------------------------------------------------------------------------
class TaskBoard:
    """持久化的任务，存在 ``<root>/task_<8位十六进制>.json``。"""

    def __init__(self, root: Path) -> None:
        raise NotImplementedError  # TODO 阶段 5 L2

    def all(self) -> list[dict[str, Any]]:
        """全部任务：``{id, subject, description, status, owner, blockedBy}``。"""
        raise NotImplementedError

    def tools(self) -> list[Tool]:
        """``create_task``、``list_tasks``、``claim_task``、``complete_task``。"""
        raise NotImplementedError


# ---- L3 工作流运行时 ------------------------------------------------------------------------------
def run_workflow(fn: Callable[..., Any], model: Any, journal: Path, args: dict[str, Any] | None = None,
                 **options: Any) -> tuple[Any, Any]:
    """执行 ``fn(ctx, **args)``，返回 ``(fn 的返回值, ctx)``。

    ``ctx.agent(prompt, schema=None, label=None)``：用一个新 Agent 完成一步；有 schema 时返回解析并校验过的 JSON，
    不合法时重试一次。结果记入 journal，再次运行时相同的步骤直接取结果，不调用模型。
    ``ctx.parallel([thunk, ...])``：并发执行，按顺序返回结果。
    """
    raise NotImplementedError  # TODO 阶段 5 L3


class GoalLoop(Hook):
    """目标循环：模型想结束时，让 evaluator（另一个模型，不带工具）判断 goal 是否达成；
    没达成就把原因作为新的用户消息，继续工作，最多 max_rounds 次。status：active / achieved / gave_up。"""

    def __init__(self, evaluator: Any, goal: str, max_rounds: int = 8) -> None:
        raise NotImplementedError  # TODO 阶段 5 L3
