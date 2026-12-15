# Lab1 · 从零实现 CLI Agent

只用 Amazon Bedrock Converse API（boto3），不用 Agent SDK，分 5 个阶段实现一个命令行 Agent。
要求和验收方式见 [`docs/lab.md`](docs/lab.md)。

```bash
uv sync
uv run pytest tests/test_s1_loop.py -k L1     # 阶段 1 的验收测试（假模型，不花钱）
uv run python main.py                         # 对话（真实模型）
uv run python main.py -p "列出 workspace 里的文件"
```

| 路径 | 说明 |
|---|---|
| `agent/` | **你要实现的代码**，每个模块对应一个阶段，签名已经定好 |
| `main.py` | 把各阶段的能力接到 CLI 上 |
| `docs/lab.md` | 总体要求、验收、工作方式 |
| `docs/converse.md` | Converse API 的消息、工具、流式事件格式 |
| `docs/spec-s1-loop.md` … `spec-s5-workflow.md` | 每个阶段的规格 |
| `docs/notes.md` | 你的设计记录 |
| `kit/` | 提供的基础设施：Bedrock 客户端、假模型、trace、CLI 外壳、演示 MCP 服务器（不要修改） |
| `tests/` | 验收测试（不要修改；自己的测试写在 `tests/test_my_*.py`） |
| `skills/` | 阶段 3 的示例 skill |
| `workspace/` | Agent 读写文件的目录（`--workspace` 可改） |

默认模型 `global.anthropic.claude-haiku-4-5-20251001-v1:0`（`us-west-2`），可用环境变量 `MODEL_ID`、`AWS_REGION` 修改。
