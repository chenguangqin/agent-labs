# 给 code agent 的说明

这是一个教学实验项目（Strands Agents SDK + Amazon Bedrock）。学员通过修改 `agent.py` 完成 `docs/lab.md` 中的目标。

## 可以修改
- `agent.py`：`build_agent()`、`on_session_end()`、`COMMANDS`、`MODES`、`SYSTEM_PROMPT`
- `skills/` 下的 skill（`<名字>/SKILL.md`，可带 `references/`、`scripts/`、`assets/`）
- 新建的模块，例如 `memory.py`
- `docs/record.md`（对照记录）

## 不要修改
- `labkit/`：实验基础设施（客服环境、工单队列与会话循环、chat CLI、trace、Arena 入口）
- `agent_eval_entry.py`、`agent.toml`

## 环境是黑盒
- 商店环境（`labworld`）以编译后的 wheel 安装，运行在独立进程中。**不要导入、反编译、反汇编或在 site-packages 里探查它**，也不要读取它的进程内存或网络流量之外的任何内部状态
- 了解环境只能通过三条路：MCP 工具（`env.call()` / Agent 的工具调用）、`docs/`、运行后的 trace 和 `/state` 结果
- 需要不同的数据时，用 `--seed N` 换一个世界，不要去找生成逻辑
- `env.describe()` 和 `/state` 只用于运行结束后查看结果，**不要在 Agent 的工具或 hook 里调用**；讲师评测时它们不可用，用了会被标记
- 提交方式和隐藏题规则见 `docs/lab.md` 最后一节

## 约定
- 每张工单是一个新会话：labkit 为每张工单调用一次 `build_agent(env, mode, session)`，结束后调用 `on_session_end(env, mode, session)`。
- 跨会话保留的只有 `session.memory_dir`（默认 `./memory`）。记忆以 Markdown 保存。
- 会话结束后 `session.trajectory` 提供 `messages`、`tool_calls`（name、input、status、result）、`reply`、`submitted`、`feedback`。
- 调用客服系统：`env.mcp_client()` 放进 Agent 的 tools；在 Python 中直接调用用 `env.call(name, **args)`。
- 自定义事件用 `from labkit import trace; trace.event("名字", **字段)` 记录。
- 自定义 chat 命令：在 `COMMANDS` 中加入 `"/名字": 函数(arg: str, ctx: CommandContext)`。
- 运行：`uv run python agent.py --task --reset-memory`；测试：`uv run pytest -q`。
