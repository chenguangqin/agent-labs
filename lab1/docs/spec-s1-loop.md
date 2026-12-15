# 阶段 1 · ReAct 循环、工具、流式输出

**目标**：一个能读写文件、执行命令、边想边输出的 Agent。这是之后所有阶段的地基。

文件：`agent/tools.py`、`agent/loop.py`（`agent/sandbox.py` 里的 `Workspace` 先用现成的最简版）。
测试：`uv run pytest tests/test_s1_loop.py`

## 循环

```
run(prompt):
    把 prompt 作为 user 消息追加进 messages
    重复，最多 max_turns 次：
        response = 调用模型(messages, system, tools)
        把 assistant 消息追加进 messages
        如果里面有 toolUse：逐个执行，把全部 toolResult 放进一条 user 消息追加，继续
        否则：返回文本
    次数用完：返回一段说明（不要抛异常）
```

`messages` 是 Agent 的状态，跨多次 `run()` 保留（多轮对话）。

调用模型时传 `label=self.label`（`kit.model` 用它在 trace 里区分主 Agent 和子 Agent，不会发给 Bedrock）。
`Agent` 构造函数里的 `hooks`、`session` 分别到阶段 3、4 才用，现在可以先不管。

## 工具

`Tool(name, description, input_schema, handler, read_only=False, parallel_ok=False)`：
`spec()` 转成 Converse 的 `toolSpec`；`handler(**input)` 执行，可以返回字符串、可 JSON 序列化的值或 `ToolResult`。

`ToolRegistry.call(name, input) -> ToolResult` **永远不抛异常**。失败本身是给模型的信息：
模型看到 "unknown tool 'x'. Available: ..." 会换一个工具，看到 "old_text must appear exactly once" 会重读文件。

| 情况 | 结果 |
|---|---|
| 正常 | `ToolResult(text)`，非字符串返回值转成 JSON |
| 未知工具 | `ok=False`，说明有哪些工具 |
| 参数不对（`TypeError`） | `ok=False`，说明哪个参数 |
| handler 抛 `ToolError` 或其他异常 | `ok=False`，带上异常信息 |

`ToolResult.block(tool_use_id)` 生成 toolResult 内容块，`ok=False` 时 `status` 为 `"error"`。

其他约定：`remove()` 不存在的名字什么都不做；`subset()` 忽略不存在的名字；结果截断（L2）在 `call()` 里统一做。

### 内置工具 `builtin_tools(workspace)`

| 工具 | 参数 | 行为 |
|---|---|---|
| `read_file` | `path`, `offset?`, `limit?` | 从第 `offset` 行（从 0 开始，默认 0）读 `limit` 行（默认 2000）；截断时末尾注明还剩多少行 |
| `write_file` | `path`, `content` | 创建或覆盖，自动建父目录 |
| `edit_file` | `path`, `old_text`, `new_text` | `old_text` 必须**恰好出现一次**，否则报错且不修改 |
| `list_files` | `pattern?` | glob，默认列出全部文件，相对路径 |
| `bash` | `command`, `timeout?` | 在工作目录执行，返回 stdout+stderr 和退出码；非 0 退出码 `ok=False`；超时报错 |

路径用 `ws.resolve(path)` 解析，命令用 `ws.run(command, timeout)` 执行。阶段 3 只需加固 `Workspace`。

## 事件

`run()` 过程中调用 `on_event(dict)`，`kit.cli` 据此显示进度并写 trace。每个事件带 `"agent": self.label`。

| type | 字段 | 何时 |
|---|---|---|
| `text` | `delta` | 收到一段文本（非流式时：每个文本块一次） |
| `tool_start` | `id`, `name`, `input` | 开始执行一个工具 |
| `tool_end` | `id`, `name`, `input`, `ok`, `output`, `seconds` | 一个工具执行完 |
| `turn_end` | `stop_reason` | 一次模型调用结束（可选） |
| `notice` | `message` | 其他值得告诉用户的事（重试、达到 max_turns……） |

## L1（必做）

- [ ] 文本回复结束循环；有 toolUse 时执行并把结果用相同的 `toolUseId` 交回
- [ ] 一次回复里多个 toolUse：结果按顺序放在**同一条** user 消息里
- [ ] 未知工具、工具异常 → `status=error` 的结果，循环继续
- [ ] `max_turns` 到了就停，返回说明；之后再 `run()`，消息仍然 user/assistant 交替
- [ ] 请求里带 `system` 和 `toolConfig`（没有工具时不要带空的 `toolConfig`）
- [ ] 内置工具 5 个，行为如上表
- [ ] 发出 `text`、`tool_start`、`tool_end` 事件

## L2（必做）

- [ ] **流式**：`stream=True` 时用 `converse_stream`，按 `contentBlockIndex` 拼文本和 toolUse 的 input，
  组装出的 assistant 消息和非流式**完全相同**；文本一到就发 `text` 事件
- [ ] **截断续写**：`stopReason == "max_tokens"` 且没有 toolUse 时，追加一条 user 消息让模型接着写（措辞自定），
  最终返回拼起来的全文。续写的调用也算进 `max_turns`。如果截断发生在 toolUse 的参数中间（JSON 不完整），
  把 input 当成 `{}`，让工具报参数错误，模型会重试
- [ ] 流式组装时丢掉空的文本块（Converse 不接受空字符串）
- [ ] **大结果截断**：工具结果超过 `MAX_OUTPUT` 时保留开头和结尾、中间注明省略了多少（`truncate()`）

## L3（选做）

- [ ] **并发工具**：`parallel_tools=True` 时，同一批工具**全部**是 `read_only` 或 `parallel_ok` 才并发执行，
  结果顺序不变；有写操作时按顺序执行（想想 `note_put` 和 `note_get` 在同一批里会怎样）
- [ ] **重试**：`ThrottlingException` 等可重试错误按退避重试 `retries` 次；`ValidationException` 不重试
- [ ] 工具可以返回 `ToolResult(text, ok=False)` 表示失败（例如测试没通过），状态原样交给模型
- [ ] Ctrl-C 中断一次回答后，消息列表仍然合法，可以继续对话（没有测试，自己验证）

## 实现方式

- **判断要不要继续**：看 `stopReason == "tool_use"`，还是看 content 里有没有 toolUse？两者在 `max_tokens` 截断时会不一致
- **流式组装**：一个 `dict[index → 正在拼的块]`；或者先收集所有事件最后一次性组装。哪种更容易支持「边收边显示」？
- **并发**：`concurrent.futures.ThreadPoolExecutor` 最简单；`asyncio` 更省线程，但 boto3 是同步的
- **连续两条 user 消息**怎么来的？达到 `max_turns` 时最后一条是 toolResult，用户再发一条就连上了。
  把新内容合并进上一条 user 消息（`max_turns` 是硬上限，不能为此多调一次模型）

## 常见坑

- 只执行第一个 toolUse，或者每个 toolResult 单独一条消息 → `ValidationException`
- 把 `"status": "error"` 写成别的值，或者错误时直接抛异常让整个 `run()` 崩掉
- 流式时 toolUse 的 input 是**字符串片段**，要拼完再解析；没有参数时拼出来是空串
- `bash` 超时只杀了 bash，没杀它启动的子进程（阶段 3 L2 处理）

## 接入 main.py

`main.py` 已经接好：`Agent(ctx.model, tools, system, stream=ctx.stream, on_event=ctx.on_event)`。

## 手动验收

```bash
uv run python main.py --no-stream -p "在 workspace 里写一个 fib.py，打印前 10 个斐波那契数，运行它并告诉我结果"
uv run python main.py      # 流式：问一个需要读好几个文件的问题，看文字是不是逐步出现
```

看 `reports/trace-*.jsonl`：每次 `model_call` 的 `input_tokens` 是怎么增长的？

## 想一想（写进 notes.md）

1. 工具出错时把错误交给模型，和直接抛异常停止，各适合什么场景？
2. 第 N 次模型调用的输入 token 大致等于什么？一个 20 步的任务，总输入 token 和步数是什么关系？
3. 你的 `bash` 工具现在能做什么危险的事？（阶段 3 会处理）
