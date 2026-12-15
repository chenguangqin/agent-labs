# 阶段 5 · Todo、任务板、工作流、目标循环

**目标**：让 Agent 在长任务里不迷路。从「模型自己记计划」到「计划写在代码里」，是同一个问题的几种答案：

| 机制 | 计划在哪 | 谁推进 | 适合 |
|---|---|---|---|
| todo 列表 | 模型维护的列表（上下文里） | 模型 | 单次会话里的多步任务 |
| 任务板 | 磁盘上的任务和依赖 | 模型（可以多个 Agent） | 跨会话、有依赖的工作 |
| 工作流 | Python 代码 | 代码；每一步调用模型 | 步骤固定、要可重放的流程 |
| 目标循环 | 一个完成条件 | 另一个模型判断是否完成 | 「做到 X 为止」 |

文件：`agent/workflow.py`。测试：`uv run pytest tests/test_s5_workflow.py`

## Todo

`TodoList.tool()` 是 `todo_write(todos)`：每次**整体替换**列表，`todos` 是 `[{content, status}]`，
status 是 `pending` / `in_progress` / `completed`。

- 最多 20 项；content 不能为空；**同时最多一项 `in_progress`**
- 不合法时报错，并且**保留原来的列表**（不能半更新）
- 有的模型会把列表当成 JSON 字符串传进来，接受它（用 `json.loads`，不要用 `eval`）
- 返回渲染结果：`[x]` / `[>]` / `[ ]` 每项一行，最后一行 `(完成数/总数 completed)`

`TodoReminder(every=3)` 是一个 Hook：连续 3 轮工具调用都没有 `todo_write`，就在**最新的 toolResult 消息末尾**
追加一段文本提醒（不新增消息，否则破坏交替）。

## 任务板

`TaskBoard(root)`：每个任务一个文件 `task_<8位十六进制>.json`：`{id, subject, description, status, owner, blockedBy}`。

| 工具 | 规则 |
|---|---|
| `create_task(subject, description?, blockedBy?)` | 依赖的任务必须已经存在（所以不会出现环） |
| `list_tasks()` | 每项显示状态、是否可开始、被谁阻塞 |
| `claim_task(task_id)` | 只能领 `pending` 且所有依赖都 `completed` 的任务；否则报错并说明被谁阻塞 |
| `complete_task(task_id)` | 只能完成自己领的、`in_progress` 的任务；返回因此**变得可以开始**的任务 |

`task_id` 要校验格式（它会变成文件路径）。

## 工作流

`run_workflow(fn, model, journal)` 执行一个普通的 Python 函数 `fn(ctx)`，`ctx` 提供：

- `ctx.agent(prompt, schema=None, label=None)`：用一个**新的** Agent 完成这一步，返回文本；
  给了 `schema`（JSON Schema 子集）时，解析回复里的 JSON 并校验，不合法时让模型重试**一次**，再不合法就抛异常
- `ctx.parallel([thunk, ...])`：并发执行，按顺序返回

每一步的结果写进 `journal`（JSONL）。键是 `(label, prompt, schema)` 的哈希（用 `hashlib`，不要用 Python 的 `hash()`，
它每个进程都不一样）。再次运行同一个工作流时，键相同的步骤直接取结果、**不调用模型**；只有改动过的步骤重新执行。

## 目标循环

`GoalLoop(evaluator, goal, max_rounds)` 是一个 Hook（`on_stop`）：模型想结束时，把目标和最近的对话交给
evaluator（另一个模型调用，不带工具），要求回复 `{"ok": bool, "reason": str}`。
没达成就把原因作为新的 user 消息让 Agent 继续；达成则结束（`status = "achieved"`）；
`max_rounds` 次仍未达成就放弃（`status = "gave_up"`）。

## L1（必做）

- [ ] `todo_write`：校验、整体替换、失败保留原状态、接受字符串、渲染
- [ ] `TodoReminder`：第 3 轮没有更新时提醒，更新后重新计数

## L2（选做）

- [ ] 任务板：创建、依赖、领取、完成、报告新解锁的任务、持久化、id 校验

## L3（选做）

- [ ] 工作流运行时：`agent()`、`parallel()`、journal 续跑、schema 校验与重试一次
- [ ] 目标循环：evaluator 判断、继续、放弃
- [ ] `/goal <条件>` 命令；工作流的总调用次数上限，防止代码写错导致无限调用模型

## 实现方式

- **todo 放在哪**：只在工具结果里（模型自己看历史）→ 每次请求时把当前列表放进系统提示（更不容易忘，但每次都占 token）
- **提醒**：固定轮数 → 根据列表状态（有 `in_progress` 却很久没动）
- **工作流 vs 让模型自己规划**：同一个任务（例如「给 5 个模块各写一段说明，再汇总」），分别用 todo 和工作流实现，比较 token、耗时、结果稳定性
- **evaluator 用哪个模型**：和 worker 同一个，还是更强的？它会不会被 worker 的文字说服（「我已经完成了」）？

## 常见坑

- `todo_write` 校验到一半就修改了列表
- 提醒作为一条新的 user 消息追加在 toolResult 消息后面 → 连续两条 user
- journal 的键依赖完成顺序（并发步骤每次完成顺序不同）
- 目标循环没有上限：evaluator 永远说「还没好」

## 接入 main.py

```python
todos = TodoList()
tools.add(todos.tool())
agent = Agent(..., hooks=[*hooks, TodoReminder()])
agent.commands["todos"] = lambda _: todos.render()
```

## 手动验收

```bash
uv run python main.py -p "在 workspace 里建一个小项目：stack.py 实现一个栈，写测试，跑通，最后写 README。先列计划"
```

看 trace：`todo_write` 调用了几次？最后的列表全部 completed 了吗？

## 想一想（写进 notes.md）

1. 用 todo 列表和不用，同一个多步任务的完成情况和 token 有什么差别？
2. 什么时候你会把流程写成工作流代码，而不是让模型自己规划？lab5 的「动态工作流」是哪一种？
3. evaluator 判断「完成」的依据是什么？怎么让它不只听 worker 怎么说，而是去检查结果？
