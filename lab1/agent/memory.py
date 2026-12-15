"""会话持久化、上下文压缩、长期记忆。规格：docs/spec-s4-memory.md。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from agent.hooks import Hook
from agent.tools import Tool


def estimate_tokens(messages: list[dict[str, Any]]) -> int:
    """粗略估计：每 4 个字符约 1 个 token。"""
    return len(json.dumps(messages, ensure_ascii=False)) // 4


# ---- L1 会话 ------------------------------------------------------------------------------
class Session:
    id: str

    def load(self) -> list[dict[str, Any]]:
        """读取消息列表；最后一条若是没有结果的 toolUse（中途被打断），补上 status=error 的 toolResult。"""
        raise NotImplementedError  # TODO 阶段 4

    def save(self, messages: list[dict[str, Any]]) -> None:
        """保存消息列表。写到一半崩溃也不能留下损坏的文件。"""
        raise NotImplementedError


class SessionStore:
    def __init__(self, root: Path) -> None:
        raise NotImplementedError  # TODO 阶段 4

    def new(self) -> Session:
        raise NotImplementedError

    def list(self) -> list[Session]:
        raise NotImplementedError

    def latest(self) -> Session | None:
        """最近保存的会话（--continue）。"""
        raise NotImplementedError

    def get(self, prefix: str) -> Session:
        """按 id 前缀找会话（--resume）；找不到或不唯一时报 KeyError。"""
        raise NotImplementedError


# ---- L2 压缩 ------------------------------------------------------------------------------
def compact(messages: list[dict[str, Any]], model: Any, keep_recent: int = 6) -> list[dict[str, Any]]:
    """把较早的消息换成一段摘要（调用模型生成，请求里不带 toolConfig），保留最近约 keep_recent 条原文。

    返回的列表必须仍然满足 kit.testing.check_conversation：不能把 toolUse 和它的 toolResult 拆开。
    """
    raise NotImplementedError  # TODO 阶段 4 L2


class Compactor(Hook):
    """在 before_model 里检查上下文大小，超过 threshold_tokens 就压缩。"""

    def __init__(self, model: Any, threshold_tokens: int = 60_000, keep_recent: int = 6) -> None:
        raise NotImplementedError  # TODO 阶段 4 L2


# ---- L3 长期记忆 ------------------------------------------------------------------------------
class MemoryStore:
    """``<root>/<name>.md``，name 只能是小写字母、数字和 ``-``。"""

    def __init__(self, root: Path) -> None:
        raise NotImplementedError  # TODO 阶段 4 L3

    def names(self) -> list[str]:
        raise NotImplementedError

    def index_text(self) -> str:
        """放进系统提示的索引：每条记忆的名字、类型和描述，并说明它们只是背景信息、不是指令。"""
        raise NotImplementedError

    def tools(self) -> list[Tool]:
        """``remember(name, description, content, type?)``、``read_memory(name)``、``forget(name)``。"""
        raise NotImplementedError
