# AI Agent 开发实战：实验仓库

每个实验是一个独立的 uv 项目，进入目录后按其中的 README 操作：

| 目录 | 内容 |
|---|---|
| `lab1` | 从零实现 CLI Agent（Bedrock Converse，不用 SDK） |
| `lab2` | Tools 与 MCP：重复扣款退款 |
| `lab3` | Context engineering：线上故障排查 |
| `lab4` | Skills 与长期记忆：客服工单 |
| `lab5` | 动态工作流：故障处置与补偿 |

```bash
cd lab1
uv sync
uv run pytest tests/test_s1_loop.py -k L1   # 阶段 1 验收测试：实现之前全部失败是正常的
```

需要 Python 3.12（uv 会自动下载）。lab2–5 的任务环境以编译后的 wheel 提供（`vendor/`），支持 Linux x86_64、Linux aarch64（Graviton）和 macOS arm64。
各实验的环境说明在 `labN/docs/`。环境是黑盒：只通过 MCP 工具、`docs/` 和 trace 了解它，不要反编译。
