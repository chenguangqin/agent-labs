# Lab1 · 从零实现一个 CLI Agent

不用 Agent 框架，基于 Bedrock Converse API，自己写一个能在终端里干活的 Agent，分 5 个阶段逐步加能力。
后面的 lab2–lab5 会用 Strands Agents SDK 做更复杂的任务。做完 lab1，你会知道 SDK 在背后替你做了什么，
以及每个机制为什么要那样设计。

## 规则

- **每个阶段要求的机制自己实现**（循环、工具调度、hook、会话、压缩……），这是本实验要练的部分
- **机制之外的配套部分可以用第三方库**：例如用 FastMCP 写一个自己的 MCP server 来测试客户端，用 `jsonschema`
  校验参数，用 `rank_bm25` 做检索。用 `uv add` 添加，并在 `notes.md` 里说明为什么用它
- **不要用**替你写好循环和机制的 Agent 框架（Strands、LangChain、LangGraph 等），也不要绕过 `kit.model`
  直接用模型 SDK（Anthropic SDK、LiteLLM 等）：trace、token 统计和测试用的假模型都依赖 `kit.model`
- `kit/` 和 `tests/` 是提供的，不要修改。你的代码写在 `agent/` 和 `main.py`
- `agent/` 里每个类和函数的**签名已经定好**（测试依赖它们），实现方式自选。spec 里给了从简单到复杂的几种做法
- 可以让 coding agent 帮你写，但每个阶段结束时，`docs/notes.md` 里的设计记录必须是你自己的判断（见下文）

## 五个阶段

| 阶段 | 内容 | spec | 必做 | 选做 |
|---|---|---|---|---|
| 1 | ReAct 循环、工具、流式输出 | [spec-s1-loop.md](spec-s1-loop.md) | L1、L2 | L3 |
| 2 | MCP 客户端、子 Agent | [spec-s2-mcp-subagent.md](spec-s2-mcp-subagent.md) | L1 | L2、L3 |
| 3 | Skills、沙箱与权限 | [spec-s3-skills-sandbox.md](spec-s3-skills-sandbox.md) | L1 | L2、L3 |
| 4 | 会话、上下文压缩、长期记忆 | [spec-s4-memory.md](spec-s4-memory.md) | L1 | L2、L3 |
| 5 | Todo、任务板、工作流、目标循环 | [spec-s5-workflow.md](spec-s5-workflow.md) | L1 | L2、L3 |

后一个阶段建立在前一个之上，按顺序做。每个阶段分三级：

- **L1**：这个机制最小的、正确的版本
- **L2**：真实使用中马上会碰到的问题
- **L3**：生产级 Agent 里的做法

Converse API 的消息格式、工具格式和流式事件见 [converse.md](converse.md)，先读它。

## 怎么验收

每个阶段有一组测试，用**脚本化的假模型**（`kit.fake.ScriptedModel`）代替 Bedrock：不花钱、几秒跑完、结果确定。

```bash
uv run pytest tests/test_s1_loop.py -k L1        # 阶段 1 的 L1
uv run pytest tests/test_s1_loop.py              # 阶段 1 全部
uv run pytest -k "L1"                            # 所有阶段的 L1
```

测试全过只说明接口和行为对了。每个阶段还要在真实模型上试一次（spec 末尾的「手动验收」）：

```bash
uv run python main.py                            # 对话
uv run python main.py -p "..."                   # 一条消息
```

每次运行的 trace 写在 `reports/trace-*.jsonl`：每次模型调用的输入 token、每次工具调用的参数和结果。
上下文越来越长、某个工具反复失败，都能在这里看到。

## 工作方式

每个阶段按这个顺序：

1. **读 spec**，先自己想：这个机制要解决什么问题？最简单的实现是什么？
2. **让 coding agent 给方案，不要直接让它写代码**。让它列出 2–3 种实现方式和取舍，你来选
3. 实现，跑 `-k L1`，过了再做 L2
4. 在 `main.py` 里接上，用真实模型试一次「手动验收」，看 trace
5. **写设计记录**（`docs/notes.md`，每个阶段 5–10 行）：
   - 你选了哪种实现，为什么，放弃了哪种
   - 真实模型运行时看到了什么（引用 trace 里的一个数字或一次调用）
   - spec 末尾「想一想」里的问题，你的回答

coding agent 写的代码你要能讲清楚。讲师会随机挑一处问「为什么这样写」。

## 提交

和后面的 lab 一样，在你自己的私有仓库里：

```bash
git add -A && git commit -m "lab1 阶段 N"
git tag -f lab1-submit && git push -f origin HEAD lab1-submit
```
