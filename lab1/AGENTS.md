# 给 coding agent 的说明

这是一个教学实验：学员不用任何 Agent SDK，只用 Bedrock Converse API 实现一个 CLI Agent，分 5 个阶段。
要求在 `docs/lab.md`，每个阶段的规格在 `docs/spec-s*.md`，API 格式在 `docs/converse.md`。

## 可以修改
- `agent/`：学员的实现。已有的类、函数的签名和参数名已经定好，测试依赖它们，**不要改签名**；
  可以新增方法、辅助类和函数
- `main.py`：把各阶段的能力接到 CLI 上
- 新建 `agent/` 下的辅助模块、`tests/test_my_*.py`（学员自己的测试）

## 不要修改
- `kit/`：Bedrock 客户端、假模型、trace、CLI 外壳、演示 MCP 服务器
- `tests/test_s*.py`：验收测试

## 约定
- 只用 `boto3`（经 `kit.model`）、Python 标准库，阶段 2 可以用 `mcp` 包。不要引入 Strands、LangChain、
  Anthropic SDK、LiteLLM 等 Agent 框架或模型 SDK
- 一次只做一个阶段的一个级别（L1 → L2 → L3），做完运行 `uv run pytest tests/test_sN_*.py -k LN`
- 动手前先给学员 2–3 种实现方式和取舍（spec 里「实现方式」一节有提示），由学员选择，不要直接给出最终代码
- 设计记录 `docs/notes.md` 由学员自己写，不要替学员写
- 测试：`uv run pytest -q`；真实模型：`uv run python main.py`（对话）或 `-p "消息"`；trace 在 `reports/`
