# AI Agent 开发实战：实验仓库

每个实验是一个独立的 uv 项目，进入目录后按其中的 README 操作：

```bash
cd lab2
uv sync
uv run pytest -q          # 确认环境可用
uv run python agent.py --task
```

需要 Python 3.12（uv 会自动下载）。商店环境以编译后的 wheel 提供（`vendor/`），支持 Linux x86_64 和 macOS arm64。
环境是黑盒：只通过 MCP 工具、`docs/` 和 trace 了解它，不要反编译。
