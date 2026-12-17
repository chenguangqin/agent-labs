# 给 coding agent 的说明

这是一个教学实验：学员不用 Agent 框架，基于 Bedrock Converse API 实现一个 CLI Agent，分 5 个阶段。
要求在 `docs/lab.md`，每个阶段的规格在 `docs/spec-s*.md`，API 格式在 `docs/converse.md`。

## 可以修改
- `agent/`：学员的实现。已有的类、函数的签名和参数名已经定好，测试依赖它们，**不要改签名**；
  可以新增方法、辅助类和函数
- `main.py`：把各阶段的能力接到 CLI 上
- 新建 `agent/` 下的辅助模块、`tests/test_my_*.py`（学员自己的测试）、`tests/` 下学员自己的 MCP server 等测试用代码
- `pyproject.toml` / `uv.lock`：只通过 `uv add` 添加依赖（见下文「约定」）

## 不要修改
- `kit/`：Bedrock 客户端、假模型、trace、CLI 外壳、演示 MCP 服务器
- `tests/test_s*.py`：验收测试

## 约定
- **每个阶段 spec 要求的机制由学员自己实现**：循环、流式组装、工具调度、hook、权限、会话、压缩、todo、工作流等。
  spec「实现方式」里列出的库可以用（例如阶段 2 的 MCP 客户端可以用 `mcp` 包的 `ClientSession`）
- **机制之外的配套部分可以用成熟的第三方库**，例如：用 FastMCP（`mcp` 包自带）写一个自己的 MCP server 来测试客户端，
  用 `jsonschema` 校验工具参数，用 `rank_bm25` 做检索，用 `rich` 美化终端输出。用 `uv add` 加依赖，并提醒学员在
  `docs/notes.md` 里记一句为什么用它
- **不要引入替代本实验核心的库**：Strands、LangChain、LangGraph 等 Agent 框架（它们替你写好了循环和机制）；
  Anthropic SDK、LiteLLM 等模型 SDK（模型调用必须经过 `kit.model`，trace、token 统计和假模型测试都依赖它）
- 拿不准某个库算不算替代核心时，先问学员
- 一次只做一个阶段的一个级别（L1 → L2 → L3），做完运行 `uv run pytest tests/test_sN_*.py -k LN`
- 动手前先给学员 2–3 种实现方式和取舍（spec 里「实现方式」一节有提示），由学员选择，不要直接给出最终代码
- 设计记录 `docs/notes.md` 由学员自己写，不要替学员写
- 测试：`uv run pytest -q`；真实模型：`uv run python main.py`（对话）或 `-p "消息"`；trace 在 `reports/`
