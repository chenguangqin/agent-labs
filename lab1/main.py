"""你的 CLI Agent 入口。

    uv run python main.py                     # 对话
    uv run python main.py -p "列出 workspace 里的文件"   # 一条消息，回答后退出
    uv run python main.py --no-stream         # 不用流式（阶段 1 L1 时用）

每完成一个阶段，在 build_agent() 里接上新能力（见各阶段 spec 的「接入 main.py」）。
"""

from __future__ import annotations

from kit import cli

from agent.loop import Agent
from agent.tools import ToolRegistry, builtin_tools

SYSTEM_PROMPT = """You are a command-line coding assistant. You work inside the directory {workspace}; all file paths \
are relative to it. Use the tools to inspect and change files instead of guessing. Be concise."""


def build_agent(ctx: cli.Context) -> Agent:
    tools = ToolRegistry(builtin_tools(ctx.workspace))
    system = SYSTEM_PROMPT.format(workspace=ctx.workspace)
    hooks: list = []
    # 阶段 2：连接 mcp.json 里的服务器，把它们的工具加进 tools；加上 task 工具（子 Agent）
    # 阶段 3：把 skills/ 的目录写进 system，加上 load_skill 工具；hooks 加上 Permission(...)，审批用 ctx.approve
    # 阶段 4：session（--resume / --continue）、Compactor；L3：MemoryStore 的索引进 system、它的工具进 tools，
    #        MemoryPipeline 进 hooks，Compactor(on_compact=...)，会话结束（agent.close）时 flush
    # 阶段 5：todo_write、TodoReminder；/goal 命令
    return Agent(ctx.model, tools, system, stream=ctx.stream, on_event=ctx.on_event, hooks=hooks)


if __name__ == "__main__":
    raise SystemExit(cli.run(build_agent))
