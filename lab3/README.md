# Lab3 · Context engineering

Strands Agents SDK + Amazon Bedrock 的实验项目。实验目标见 [`docs/lab.md`](docs/lab.md)。

```bash
uv sync
uv run python agent.py --task       # 跑一次任务
uv run python agent.py              # 对话（/task 发送任务，/help 查看命令）
uv run pytest -q                    # 测试
uv run python -m labkit.explore tools          # 看环境开放的工具（不花 token）
uv run python -m labkit.report trace           # 读最近一次运行
uv run python -m labkit.report board           # 分数看板
```

| 路径 | 说明 |
|---|---|
| `agent.py` | 你要编辑的文件：`handle_command()`、`build_tools()`、`build_hooks()`、`build_agent()` |
| `docs/lab.md` / `docs/record.md` | 实验目标 / 对照记录 |
| `labkit/` | 实验基础设施（环境、对话、trace、计分、探查和报告命令、Arena 入口），不需要修改 |
| `vendor/` | 实验环境（编译后的 wheel），黑盒，不要反编译 |
| `agent_eval_entry.py`、`agent.toml` | 接入 Arena 评测 |

默认模型 `global.anthropic.claude-haiku-4-5-20251001-v1:0`（`us-west-2`），可用环境变量 `MODEL_ID`、`AWS_REGION` 修改。
