# 给 code agent 的说明

这是一个教学实验项目（Strands Agents SDK + Amazon Bedrock）。学员通过修改 `agent.py` 和 `workflow.py` 完成 `docs/lab.md` 中的目标：实现一个动态工作流。

## 可以修改
- `agent.py`、`workflow.py`，以及新建的模块
- `docs/record.md`（对照记录）

## 不要修改
- `labkit/`：实验基础设施（环境、chat CLI、trace、Arena 入口）
- `agent_eval_entry.py`、`agent.toml`

## 环境是黑盒
- 商店环境（`labworld`）以编译后的 wheel 安装，运行在独立进程中。**不要导入、反编译、反汇编或在 site-packages 里探查它**，也不要读取它的进程内存或网络流量之外的任何内部状态
- 了解环境只能通过三条路：MCP 工具（`env.call()` / Agent 的工具调用）、`docs/`、运行后的 trace 和 `/state` 结果
- 需要不同的数据时，用 `--seed N` 换一个世界，不要去找生成逻辑
- `env.describe()` 和 `/state` 只用于运行结束后查看结果，**不要在 Agent 的工具或 hook 里调用**；讲师评测时它们不可用，用了会被标记
- 提交方式和隐藏题规则见 `docs/lab.md` 最后一节

## 约定
- 工作流定义必须是声明式数据（JSON / pydantic 模型），不要执行模型生成的代码。
- 自己创建的 Agent 用 `build_model(label="角色名")` 和 `hooks=[trace.Tracer("角色名")]`，token 才会按角色统计（`/stats` 中的 `by_agent`）。
- 节点 Agent 用 `env.mcp_client(tool_filters={"allowed": [...]})` 只拿到本步骤需要的工具。
- 用 `trace.event("名字", **字段)` 记录工作流事件（生成的工作流、步骤开始/结束、重新规划、完成检查）。
- 运行：`uv run python agent.py --mode workflow --task`；测试：`uv run pytest -q`。
