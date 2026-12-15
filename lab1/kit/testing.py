"""测试辅助：收集事件、检查对话是否符合 Converse 的要求。你自己写测试时也可以用。"""

from __future__ import annotations

from typing import Any


class Events(list):
    """当作 ``on_event`` 传给 Agent，收集所有事件。"""

    def __call__(self, event: dict[str, Any]) -> None:
        self.append(event)

    def of(self, kind: str) -> list[dict[str, Any]]:
        return [e for e in self if e.get("type") == kind]

    def text(self, agent: str = "main") -> str:
        return "".join(e.get("delta", "") for e in self.of("text") if e.get("agent", "main") == agent)


def tool_names(request: dict[str, Any]) -> list[str]:
    """一次请求里给模型的工具名。"""
    return [t["toolSpec"]["name"] for t in request.get("toolConfig", {}).get("tools", [])]


def last_results(request: dict[str, Any]) -> list[dict[str, Any]]:
    """一次请求最后一条消息里的 toolResult。"""
    return [b["toolResult"] for b in request["messages"][-1]["content"] if "toolResult" in b]


def result_text(result: dict[str, Any]) -> str:
    return "".join(c.get("text", "") for c in result.get("content", []))


def check_conversation(messages: list[dict[str, Any]]) -> None:
    """Converse 对消息列表的要求，不满足就 AssertionError：

    * 第一条是 user，之后 user / assistant 严格交替，每条至少一个内容块
    * 每个 toolResult 都对应上一条 assistant 消息里的某个 toolUse
    * 每条带 toolUse 的 assistant 消息，下一条 user 消息里有全部对应的 toolResult
    """
    assert messages, "conversation is empty"
    assert messages[0]["role"] == "user", f"first message is {messages[0]['role']}, must be user"
    for i, m in enumerate(messages):
        assert m.get("content"), f"message {i} has no content"
        if i:
            assert m["role"] != messages[i - 1]["role"], f"messages {i - 1} and {i} are both {m['role']}"
        results = {b["toolResult"]["toolUseId"] for b in m["content"] if "toolResult" in b}
        if results:
            assert m["role"] == "user", f"message {i}: toolResult must be in a user message"
            prev = messages[i - 1] if i else {"content": []}
            uses = {b["toolUse"]["toolUseId"] for b in prev["content"] if "toolUse" in b}
            assert results <= uses, f"message {i}: toolResult {sorted(results - uses)} has no toolUse before it"
        uses = {b["toolUse"]["toolUseId"] for b in m["content"] if "toolUse" in b}
        if uses and i + 1 < len(messages):
            nxt = {b["toolResult"]["toolUseId"] for b in messages[i + 1]["content"] if "toolResult" in b}
            assert uses <= nxt, f"message {i}: toolUse {sorted(uses - nxt)} has no toolResult after it"
