"""Hook 接口：在循环的固定位置插入自己的逻辑（阶段 3 起使用）。"""

from __future__ import annotations

from typing import Any


class Hook:
    """所有方法都可以不实现（返回 None 表示不干预）。"""

    def before_model(self, agent: Any, messages: list[dict[str, Any]]) -> list[dict[str, Any]] | None:
        """每次调用模型之前。返回一个新的消息列表，则这次请求改用它（不要原地修改 agent.messages）。"""
        return None

    def before_tool(self, agent: Any, tool_use: dict[str, Any]) -> str | None:
        """执行工具之前。返回字符串 = 拒绝执行，这段话作为错误结果（status=error）返回给模型。"""
        return None

    def after_tool(self, agent: Any, tool_use: dict[str, Any], result: Any) -> Any | None:
        """工具执行之后。返回一个新的 ToolResult 则替换原结果。"""
        return None

    def on_stop(self, agent: Any, text: str) -> str | None:
        """模型给出最终回答（没有 toolUse）时。返回字符串 = 把它作为用户消息追加，循环继续。"""
        return None
