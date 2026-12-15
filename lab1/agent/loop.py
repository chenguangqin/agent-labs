"""ReAct 循环。规格：docs/spec-s1-loop.md。

一轮：把 ``self.messages`` 发给模型 → 把模型的回复追加进去 → 回复里有 toolUse 就执行工具，
把全部 toolResult 放进一条 user 消息追加进去，再调一次模型 → 直到模型给出没有 toolUse 的回答。
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from agent.tools import ToolRegistry


class Agent:
    def __init__(self, model: Any, tools: ToolRegistry | None = None, system: str = "", *, stream: bool = True,
                 max_turns: int = 20, on_event: Callable[[dict[str, Any]], None] | None = None,
                 hooks: Iterable[Any] = (), label: str = "main", parallel_tools: bool = False,
                 session: Any = None, retries: int = 3, retry_delay: float = 0.5) -> None:
        self.model = model  # kit.model.BedrockModel 或 kit.fake.ScriptedModel
        self.tools = tools if tools is not None else ToolRegistry()
        self.system = system
        self.stream = stream  # True：用 converse_stream（阶段 1 L2）；False：用 converse
        self.max_turns = max_turns  # 一次 run() 最多调用模型几次
        self.on_event = on_event  # 事件回调，格式见 spec「事件」
        self.hooks = list(hooks)  # agent.hooks.Hook（阶段 3 起）
        self.label = label  # 在事件和 trace 里区分主 Agent / 子 Agent
        self.parallel_tools = parallel_tools  # 一次回复里的多个工具并发执行（阶段 1 L3）
        self.session = session  # agent.memory.Session（阶段 4）：每次消息变化后保存
        self.retries = retries  # 限流等可重试错误的重试次数（阶段 1 L3）
        self.retry_delay = retry_delay
        self.commands: dict[str, Callable[[str], str | None]] = {}  # 斜杠命令，kit.cli 会调用
        self.messages: list[dict[str, Any]] = list(session.load()) if session is not None else []

    def run(self, prompt: str) -> str:
        """处理一条用户消息，返回最终回答的文本。

        必须做到（spec 有详细说明）：
        * 循环直到模型回复里没有 toolUse；最多调用模型 ``max_turns`` 次，到了就停下并返回说明，不要抛异常
        * 一次回复里的多个 toolUse：执行全部，结果按相同顺序放进同一条 user 消息
        * 工具失败（未知工具、异常）作为 status=error 的结果交回模型，循环继续
        * 消息列表始终满足 Converse 的要求：user/assistant 交替（见 kit.testing.check_conversation）
        * 通过 on_event 报告 text / tool_start / tool_end 事件
        """
        raise NotImplementedError  # TODO 阶段 1
