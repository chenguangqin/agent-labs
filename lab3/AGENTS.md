# 给 code agent 的说明

这是一个教学实验项目（Strands Agents SDK + Amazon Bedrock）。学员通过修改 `agent.py` 完成 `docs/lab.md` 中的目标。

## 可以修改
- `agent.py`：`handle_command()`、`build_tools()`、`build_hooks()`、`build_agent()`、`MODES`、`SYSTEM_PROMPT`
- 新建的模块，例如 `commands.py`、`compaction.py`、`offload.py`、`retrieval.py`
- `docs/record.md`（对照记录）

## 不要修改
- `labkit/`：实验基础设施（环境、chat CLI、trace、计分、探查和报告命令、Arena 入口）
- `agent_eval_entry.py`、`agent.toml`

## 环境是黑盒
- 实验环境（`labworld`）以编译后的 wheel 安装，运行在独立进程中。**不要导入、反编译、反汇编或在 site-packages 里探查它**，也不要读取它的进程内存或网络流量之外的任何内部状态
- 了解环境只能通过三条路：MCP 工具（`env.call()` / Agent 的工具调用）、`docs/`、运行后的 trace 和 `/state` 结果
- 需要不同的数据时，用 `--seed N` 换一个世界，不要去找生成逻辑
- `env.describe()` 和 `/state` 只用于运行结束后查看结果。运行中（`build_agent`、Agent 的工具和 hook、工作流、`on_session_end`、自定义命令）调用 `env.describe()` 会直接报错，并在 `runs.jsonl` 中记为"运行中读取了计分状态"；讲师评测时根本没有这个接口。需要检查进度时用 `env.call(...)` 查询环境，或者自己记录做过的操作
- 提交方式和隐藏题规则见 `docs/lab.md` 最后一节

## 不要针对计分作弊
- `labkit/score.py` 用来看结果，不是写 prompt 的素材。不要把计分项、验收条件或本场景的答案写进 system prompt、skill、工具描述或记忆，包括：具体的工单号/订单号/客户号/配置项和数值、质检规则原文、"用大于 N 的值验证"这类阈值
- prompt 只写通用做法（怎么查证、什么时候升级、怎么验证修复），换一个场景也应当成立
- 分数提升要能归因：改 prompt 单独记一个 `--label`；baseline 和各模式用同一份 prompt
- 每次跑分前自查：prompt / skill / 工具描述里有没有出现 trace 或 `/state` 中的具体 ID 和数值，有就删掉；在 `docs/record.md` 写明每个版本改了 prompt 的哪些句子（贴原文）

## 约定
- 运行：`uv run python agent.py`（对话）、`uv run python agent.py --task`（跑一次任务并打印环境最终状态）
- chat 内置命令只有 `/task`、`/state`、`/help`、`/reset`、`/quit`；其他 `/...` 输入由 `agent.py` 的 `handle_command(agent, line)` 处理，处理了返回 True
- 环境工具通过 `env.mcp_client()` 提供给 Agent；在 Python 代码中调用环境工具用 `env.call(name, **args)`
- 上一次模型调用的实际 token：`labkit.trace.last_usage()`；自定义事件：`labkit.trace.event("名字", **字段)`
- 压缩时不能拆开 toolUse 与对应的 toolResult，消息角色要保持 user / assistant 交替
- 测试：`uv run pytest -q`
- 分析一次运行：`uv run python -m labkit.report trace`（终端摘要 + HTML，含每次模型调用的上下文大小），原始事件在 `reports/trace-*.jsonl`；所有 `--task` 运行的分数在 `reports/runs.jsonl`
- 探查环境数据：`uv run python -m labkit.explore tools|call|schema|dump ...`（不经过模型，不花 token）
- 计分规则在 `labkit/score.py`；改动后至少用 3 个 seed 验证（`--task --seeds 0,1,2 --label ...`），不要针对某个 seed 的具体数据写死规则
