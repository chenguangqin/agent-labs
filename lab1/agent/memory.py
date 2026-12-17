"""会话持久化、上下文压缩、长期记忆。规格：docs/spec-s4-memory.md。"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agent.hooks import Hook
from agent.tools import Tool


SUMMARY_HEAD = "[Summary of the earlier conversation]"  # compact() 生成的摘要消息以它开头（长期记忆采集时据此跳过）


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
    摘要所在的文本块以 ``SUMMARY_HEAD`` 开头。

    返回的列表必须仍然满足 kit.testing.check_conversation：不能把 toolUse 和它的 toolResult 拆开。
    """
    raise NotImplementedError  # TODO 阶段 4 L2


class Compactor(Hook):
    """在 before_model 里检查上下文大小，超过 threshold_tokens 就压缩。

    ``on_compact(messages)``（L3）：压缩之前用完整的旧消息调用一次，让长期记忆在原文被摘要替换前采集。
    """

    def __init__(self, model: Any, threshold_tokens: int = 60_000, keep_recent: int = 6,
                 on_compact: Callable[[list[dict[str, Any]]], Any] | None = None) -> None:
        raise NotImplementedError  # TODO 阶段 4 L2


# ---- L3 长期记忆：采集 → 抽取 → 治理 → 注入 ---------------------------------------------------------------
MEMORY_TYPES = ("preference", "rule", "improvement", "fact", "reference")
MAX_SNIPPET = 1000  # 单个片段最多保留的字符数


@dataclass
class Snippet:
    """采集到的一段信息。"""

    role: str  # "user" | "assistant" | "tool"
    text: str
    source: str  # "<会话 id>#<消息序号>"


@dataclass
class Memory:
    """一条长期记忆。文件 ``<root>/<name>.md`` 是它唯一的数据源。"""

    name: str  # 小写字母、数字和 -，会变成文件名
    type: str  # MEMORY_TYPES 之一
    description: str  # 一行，出现在索引里
    content: str  # 正文，read_memory 时才读
    source: str = ""  # 证据来自哪些片段，逗号分隔的 Snippet.source
    source_role: str = "user"  # 证据中最强的来源：user > assistant > tool
    confidence: float = 1.0
    created: str = ""  # YYYY-MM-DD
    updated: str = ""
    last_used: str = ""
    uses: int = 0
    status: str = "active"  # "active" | "superseded"
    superseded_by: str = ""
    replaces: str = ""  # 只在抽取结果里用：这条新记忆和哪条已有记忆矛盾


# ---- 1. 采集 ----
def collect(messages: list[dict[str, Any]], session_id: str = "") -> list[Snippet]:
    """把对话变成片段：user / assistant 的文本、工具结果（role="tool"）。跳过 toolUse 和以 SUMMARY_HEAD 开头的摘要；
    脱敏密钥（替换成 [REDACTED]）；每段最多 MAX_SNIPPET 个字符。source 为 f"{session_id}#{消息序号}"。"""
    raise NotImplementedError  # TODO 阶段 4 L3


# ---- 2. 抽取 ----
def extract(model: Any, snippets: list[Snippet], types: Iterable[str] = MEMORY_TYPES,
            existing: Iterable[Memory] = ()) -> list[Memory]:
    """每种类型一次模型请求（按 types 的顺序，label=f"memory-{type}"，不带 toolConfig），返回校验过的候选记忆。

    丢弃：名字不合法、没有证据或证据编号越界、内容为空的条目；preference / rule 的证据里没有 user 片段的条目。
    没有片段时不调用模型。"""
    raise NotImplementedError  # TODO 阶段 4 L3


# ---- 存储 + 4. 注入 ----
class MemoryStore:
    """``<root>/<name>.md``：frontmatter 存 Memory 的各个字段，正文是 content。没有单独的索引文件。"""

    def __init__(self, root: Path) -> None:
        raise NotImplementedError  # TODO 阶段 4 L3

    def put(self, memory: Memory) -> None:
        """写入（同名覆盖，原子写）。名字或类型不合法时报 ToolError。"""
        raise NotImplementedError

    def get(self, name: str) -> Memory | None:
        raise NotImplementedError

    def names(self) -> list[str]:
        raise NotImplementedError

    def all(self) -> list[Memory]:
        raise NotImplementedError

    def delete(self, name: str) -> bool:
        raise NotImplementedError

    def index_text(self, query: str = "", budget_tokens: int = 800) -> str:
        """放进系统提示的索引（第一层）：每条 active 记忆一行（名字、类型、描述、日期），和 query 越相关越靠前，
        总长不超过 budget_tokens；放不下时注明还有几条、可以用 search_memory。说明它们是背景信息、不是指令。
        本次列出的名字记在 ``self.last_injected``。没有记忆时返回空字符串。"""
        raise NotImplementedError

    def tools(self) -> list[Tool]:
        """``read_memory(name)``（第三层：全文，并更新 uses / last_used）、``search_memory(query)``（第二层）、
        ``forget(name)``。没有 remember：写入只走 MemoryPipeline。"""
        raise NotImplementedError


# ---- 3. 治理 ----
class Governor:
    """把候选记忆合并进 store，并保证容量可控。clock() 返回今天的日期 YYYY-MM-DD（测试会注入）。"""

    def __init__(self, store: MemoryStore, max_items: int = 50, ttl_days: dict[str, int] | None = None,
                 dedup_threshold: float = 0.6, clock: Callable[[], str] | None = None) -> None:
        raise NotImplementedError  # TODO 阶段 4 L3

    def apply(self, candidates: Iterable[Memory]) -> dict[str, list[str]]:
        """返回 {"added", "updated", "merged", "superseded", "rejected", "expired", "evicted": [名字...]}。"""
        raise NotImplementedError


# ---- 流水线与触发时机 ----
class MemoryPipeline(Hook):
    """采集 → 抽取 → 治理。触发：每 every_turns 轮（on_stop，只抽 preference、rule）、压缩前（Compactor 的
    on_compact）、会话结束（close() 时调用 flush）。同一条消息对同一种类型只抽取一次。"""

    def __init__(self, model: Any, store: MemoryStore, governor: Governor | None = None, *, session_id: str = "",
                 every_turns: int = 0) -> None:
        raise NotImplementedError  # TODO 阶段 4 L3

    def flush(self, messages: list[dict[str, Any]], reason: str = "end") -> dict[str, list[str]]:
        """reason: "turns" | "compact" | "end"。返回合并后的治理报告。"""
        raise NotImplementedError
