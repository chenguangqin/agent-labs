"""脚本化的假模型：按顺序返回写好的回复，接口和 ``kit.model.BedrockModel`` 相同。

测试和你自己调试时用它代替 Bedrock::

    from kit.fake import ScriptedModel, text, tool, turn

    model = ScriptedModel([
        [tool("read_file", "t1", path="README.md")],   # 第 1 次调用：请求一个工具（stopReason = tool_use）
        [text("读完了。")],                              # 第 2 次调用：纯文本（stopReason = end_turn）
    ])
    ...
    model.requests[1]["messages"][-1]   # 第 2 次调用时 Agent 发出的最后一条消息（应当是 toolResult）

每一项可以是：
* 内容块列表：``[text(...), tool(...)]``，有 toolUse 时 stopReason 为 ``tool_use``，否则 ``end_turn``
* ``turn(*blocks, stop="max_tokens")``：指定 stopReason
* 一个异常实例：这次调用直接抛出它（模拟限流、网络错误）
* 一个函数 ``f(request) -> 上面任意一种``：根据请求内容决定回复（例如区分主 Agent 和子 Agent）

``no_tools="..."``：不带 ``toolConfig`` 的请求（例如让模型写摘要）直接回复这段文本，不消耗脚本。

``converse_stream`` 把文本按 ``chunk`` 个字符切成多个 delta，toolUse 的 input 序列化成 JSON 后
切成多段字符串，和 Bedrock 一样需要你自己拼接、解析。
"""

from __future__ import annotations

import copy
import json
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any

_counter = {"n": 0}


def text(content: str) -> dict[str, Any]:
    return {"text": content}


def tool(name: str, tool_use_id: str | None = None, /, **input: Any) -> dict[str, Any]:
    if tool_use_id is None:
        _counter["n"] += 1
        tool_use_id = f"tooluse_{_counter['n']:04d}"
    return {"toolUse": {"toolUseId": tool_use_id, "name": name, "input": input}}


@dataclass
class Turn:
    blocks: list[dict[str, Any]]
    stop: str | None = None
    delay: float = 0.0  # seconds to wait before answering (to test concurrency)


def turn(*blocks: dict[str, Any], stop: str | None = None, delay: float = 0.0) -> Turn:
    return Turn(list(blocks), stop, delay)


@dataclass
class ScriptedModel:
    turns: list[Any]
    chunk: int = 4
    no_tools: str | Callable[[dict[str, Any]], str] | None = None
    requests: list[dict[str, Any]] = field(default_factory=list)
    labels: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.turns = list(self.turns)
        self._lock = threading.Lock()

    # ---- the same interface as kit.model.BedrockModel ---------------------------------
    def converse(self, *, label: str = "main", **request: Any) -> dict[str, Any]:
        reply = self._next(label, request)
        return {"output": {"message": {"role": "assistant", "content": copy.deepcopy(reply.blocks)}},
                "stopReason": reply.stop, "usage": self._usage(request, reply)}

    def converse_stream(self, *, label: str = "main", **request: Any) -> Iterator[dict[str, Any]]:
        reply = self._next(label, request)  # consumed now, not when the iterator is first read
        return self._events(reply, self._usage(request, reply))

    # ---- helpers for tests -------------------------------------------------------------
    @property
    def calls(self) -> int:
        return len(self.requests)

    @property
    def remaining(self) -> int:
        return len(self.turns)

    # ---- internals ---------------------------------------------------------------------
    def _next(self, label: str, request: dict[str, Any]) -> Turn:
        with self._lock:
            self.requests.append(copy.deepcopy(request))
            self.labels.append(label)
            if self.no_tools is not None and "toolConfig" not in request:
                answer = self.no_tools(request) if callable(self.no_tools) else self.no_tools
                return Turn([text(answer)], "end_turn")
            if not self.turns:
                raise AssertionError(f"ScriptedModel ran out of turns (call #{len(self.requests)})")
            entry = self.turns.pop(0)
        while callable(entry) and not isinstance(entry, BaseException):
            entry = entry(copy.deepcopy(request))
        if isinstance(entry, BaseException):
            raise entry
        reply = entry if isinstance(entry, Turn) else Turn(list(entry))
        if reply.stop is None:
            reply.stop = "tool_use" if any("toolUse" in b for b in reply.blocks) else "end_turn"
        if reply.delay:
            time.sleep(reply.delay)
        return reply

    @staticmethod
    def _usage(request: dict[str, Any], reply: Turn) -> dict[str, int]:
        size = len(json.dumps([request.get("system"), request.get("messages"), request.get("toolConfig")],
                              ensure_ascii=False, default=str))
        out = len(json.dumps(reply.blocks, ensure_ascii=False))
        return {"inputTokens": size // 4, "outputTokens": out // 4, "totalTokens": (size + out) // 4}

    def _events(self, reply: Turn, usage: dict[str, int]) -> Iterator[dict[str, Any]]:
        yield {"messageStart": {"role": "assistant"}}
        for index, block in enumerate(reply.blocks):
            if "toolUse" in block:
                use = block["toolUse"]
                yield {"contentBlockStart": {"contentBlockIndex": index,
                                             "start": {"toolUse": {"toolUseId": use["toolUseId"], "name": use["name"],
                                                                   "type": "tool_use"}}}}
                raw = json.dumps(use["input"], ensure_ascii=False)
                yield {"contentBlockDelta": {"contentBlockIndex": index, "delta": {"toolUse": {"input": ""}}}}
                for i in range(0, len(raw), 5):
                    yield {"contentBlockDelta": {"contentBlockIndex": index, "delta": {"toolUse": {"input": raw[i:i + 5]}}}}
            else:  # like Bedrock, a text block has no contentBlockStart
                body = block.get("text", "")
                for i in range(0, len(body), self.chunk):
                    yield {"contentBlockDelta": {"contentBlockIndex": index, "delta": {"text": body[i:i + self.chunk]}}}
            yield {"contentBlockStop": {"contentBlockIndex": index}}
        yield {"messageStop": {"stopReason": reply.stop}}
        yield {"metadata": {"usage": usage, "metrics": {"latencyMs": 1}}}
