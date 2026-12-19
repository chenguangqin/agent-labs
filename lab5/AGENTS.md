# 给 code agent 的说明

这是一个教学实验项目（Strands Agents SDK + Amazon Bedrock）。学员通过修改 `agent.py` 和 `workflow.py` 完成 `docs/lab.md` 中的目标：实现一个动态工作流。

## 可以修改
- `agent.py`、`workflow.py`，以及新建的模块
- `docs/record.md`（对照记录）

## 不要修改
- `labkit/`：实验基础设施（环境、chat CLI、trace、Arena 入口）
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
- 工作流定义必须是声明式数据（JSON / pydantic 模型），不要执行模型生成的代码。
- 自己创建的 Agent 用 `build_model(label="角色名")` 和 `hooks=[trace.Tracer("角色名")]`，token 才会按角色统计（`/stats` 中的 `by_agent`）。
- 节点 Agent 用 `env.mcp_client(tool_filters={"allowed": [...]})` 只拿到本步骤需要的工具。
- 用 `trace.event("名字", **字段)` 记录工作流事件（生成的工作流、步骤开始/结束、重新规划、完成检查）。
- 运行：`uv run python agent.py --mode workflow --task`；测试：`uv run pytest -q`。
- 分析一次运行：`uv run python -m labkit.report trace`（终端摘要 + HTML，含按 Agent 的 token 和上下文峰值），原始事件在 `reports/trace-*.jsonl`；所有运行的分数在 `reports/runs.jsonl`
- 探查环境数据：`uv run python -m labkit.explore tools|call|schema|dump ...`（每次都是一个新的临时商店）
- 计分规则在 `labkit/score.py`；改动后至少用 3 个 seed 验证（`--mode workflow --task --seeds 0,1,2 --label ...`），不要针对某个 seed 的具体数据写死规则
