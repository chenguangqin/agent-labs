# 阶段 2 · MCP 客户端、子 Agent

**目标**：Agent 的工具不再只能写死在代码里：接入任何 MCP 服务器提供的工具；
把一件独立的子任务交给一个上下文干净的子 Agent，只拿回结论。

文件：`agent/mcp.py`、`agent/subagent.py`。测试：`uv run pytest tests/test_s2_mcp_subagent.py`

`MCPServer` 只规定了对外的方法（`name`、`tools()`、`call()`、`close()`）；传输用子类还是参数、内部的
`request()` / `notify()` 怎么写，都由你决定。

## MCP

MCP 服务器通过 JSON-RPC 2.0 提供工具。最小流程：

```
→ {"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},
                                                          "clientInfo":{"name":"lab1","version":"0.1"}}}
← {"jsonrpc":"2.0","id":1,"result":{"protocolVersion":...,"capabilities":{...},"serverInfo":{...}}}
→ {"jsonrpc":"2.0","method":"notifications/initialized"}                     # 通知：没有 id，没有回复
→ {"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}
← {"jsonrpc":"2.0","id":2,"result":{"tools":[{"name":"add","description":"...","inputSchema":{...}}],
                                    "nextCursor"?: "..."}}
→ {"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"add","arguments":{"a":2,"b":3}}}
← {"jsonrpc":"2.0","id":3,"result":{"content":[{"type":"text","text":"5"}],"isError":false}}
```

- **stdio 传输**：启动子进程，每条消息一行 JSON 写到它的 stdin，从 stdout 逐行读回复。回复按 `id` 对应；
  服务器也可能发来没有 `id` 的通知，跳过即可
- **Streamable HTTP 传输**：每条消息 `POST` 到 URL，`Content-Type: application/json`，
  `Accept: application/json, text/event-stream`；回复可能是 JSON，也可能是 SSE（`data: {...}` 行）。
  `initialize` 的响应头里如果有 `Mcp-Session-Id`，之后每个请求都带上它

演示服务器（一个记事本）：

```bash
uv run python -m kit.demo_mcp           # stdio
uv run python -m kit.demo_mcp --http    # HTTP，打印一行 {"url": ..., "headers": {"Authorization": "Bearer ..."}}
```

工具：`add`、`echo`、`note_put`、`note_get`、`note_list`、`slow`、`boom`（总是失败）。

### 工具命名

MCP 工具在 Agent 里叫 `mcp__<服务器>__<工具>`：`[A-Za-z0-9_-]` 以外的字符换成 `_`，总长超过 64 报 `ValueError`。
加前缀是为了不同服务器的同名工具不冲突，也让模型（和权限检查）知道工具来自哪里。

## 子 Agent

`task_tool(model, tools, ...)` 返回一个名为 `task` 的工具。父 Agent 调用 `task(prompt=...)` 时：

1. 新建一个 `Agent`：消息列表只有 `[prompt]`，工具是父 Agent 的工具去掉 `task`（不能无限套娃），`max_turns` 有上限
2. 运行到结束，把**最终回答**作为 `task` 的工具结果返回
3. 子 Agent 的中间过程（读了哪些文件、调了哪些工具）**不进入**父 Agent 的消息列表

所以：父 Agent 的上下文只增加一段结论；子 Agent 看不到父 Agent 的历史，`prompt` 必须写清楚。

## L1（必做）

- [ ] `connect_stdio()` 完成握手；`env` 合并到当前环境变量上（不是替换，否则没有 `PATH`）
- [ ] `tools()` 返回带前缀名、原样 `inputSchema` 的 `Tool`；`read_only` 保持 False（不信任服务器的 `readOnlyHint`）
- [ ] 调用转发到服务器；`isError: true`、JSON-RPC 错误都变成 `ok=False` 的结果。结果里的 text 内容直接用，
  其他类型（图片、资源）转成 JSON 字符串；没有 content 时用 `structuredContent`
- [ ] Agent 能像使用内置工具一样使用 MCP 工具
- [ ] `task` 工具：子 Agent 从 `[prompt]` 开始、没有 `task` 工具、只返回最终回答、受 `max_turns` 限制
  （达到上限时把子 Agent 返回的说明作为结果，`ok=True`，由父 Agent 判断）。工具集在**调用时**从 `tools` 里取，
  这样之后再加进注册表的工具子 Agent 也能用
- [ ] `hooks` 参数原样交给子 Agent（阶段 3 的权限检查靠它，测试在阶段 3）

## L2（选做）

- [ ] `connect_http()`：Streamable HTTP + 自定义 headers（Bearer token）；token 不对时连接失败
- [ ] `tool_name()` 规范化和长度检查
- [ ] `load_config("mcp.json")`：

  ```json
  {"servers": {
     "notes": {"command": ["uv", "run", "python", "-m", "kit.demo_mcp"], "env": {"KEY": "${MY_KEY}"}},
     "web":   {"url": "http://127.0.0.1:8123/mcp", "headers": {"Authorization": "Bearer ${NOTES_TOKEN}"}}
  }}
  ```

  `${VAR}` 从环境变量替换，**token 不写进文件**
- [ ] 服务器进程挂了：调用返回 `ok=False`，不卡住、不崩溃
- [ ] `task(prompt, tools=[...])`：子 Agent 只拿到指定的工具
- [ ] 子 Agent 的事件带自己的 `agent` 标签（例如 `task-1`），终端和 trace 里能区分

## L3（选做）

- [ ] 一次回复里的多个 `task` 并发执行（`task` 工具标记 `parallel_ok=True`），结果顺序不变
- [ ] 给子 Agent 设预算（token 或时间），超了就停下并返回已有结论
- [ ] MCP 工具列表变化时（`notifications/tools/list_changed`）刷新

## 实现方式

- **MCP 客户端**：直接写 JSON-RPC（stdio 不到 100 行，能看清协议每一步）；或者用 `mcp` 包的 `ClientSession`
  （它是 async 的，要在后台线程跑一个事件循环，再把调用同步地交过去）
- **自己的 MCP server**：除了 `kit.demo_mcp`，可以用 FastMCP（`from mcp.server.fastmcp import FastMCP`，`mcp` 包自带）
  写一个，用来测试客户端的边界情况（报错的工具、返回图片的工具、很慢的工具），写法参考 `kit/demo_mcp.py`。
  放在 `agent/` 或 `tests/` 下，在 `mcp.json` 里配置后接入
- **stdio 读回复**：同步地逐行读到 `id` 匹配为止（简单，但服务器卡住就一直等）；或后台线程读、主线程带超时等
- **并发调用同一个 stdio 连接**：加锁串行；或按 `id` 分发回复
- **子 Agent 用哪个模型**：和父 Agent 同一个，还是更便宜的？在 trace 里比较两种的 token

## 常见坑

- `notifications/initialized` 是通知，不要等它的回复
- 读到服务器打印的非 JSON 行（日志）就崩溃
- 服务器的 stderr 用了 `PIPE` 却从不读取：缓冲区满后服务器阻塞，看起来像卡死。继承或丢弃它
- handler 用 lambda 绑定工具名时的**闭包晚绑定**：循环里 `lambda **kw: server.call(spec["name"], kw)` 全部指向最后一个工具
- 子 Agent 没去掉 `task` 工具 → 递归；子 Agent 没继承权限 hooks → 绕过审批

## 接入 main.py

```python
servers = mcp.load_config(Path("mcp.json")) if Path("mcp.json").exists() else []   # cp mcp.example.json mcp.json
for server in servers:
    for t in server.tools():
        tools.add(t)
tools.add(task_tool(ctx.model, tools, on_event=ctx.on_event, hooks=hooks))
agent.close = lambda: [s.close() for s in servers]       # kit.cli 退出时调用
```

## 手动验收

```bash
cp mcp.example.json mcp.json
uv run python main.py -p "用 notes 服务器记一条笔记 plan=ship lab1，再读出来告诉我"
uv run python main.py -p "用 task 工具让子 Agent 总结 workspace 里每个 .py 文件的作用，然后告诉我哪个文件最复杂"
```

在 trace 里比较：同一个问题，用子 Agent 和不用，父 Agent 的 `input_tokens` 各是多少？

## 想一想（写进 notes.md）

1. MCP 服务器声明一个工具是只读的（`readOnlyHint`），你的权限检查应该相信它吗？
2. 什么样的子任务适合交给子 Agent？什么情况下反而更差（提示：子 Agent 看不到什么）？
3. 你的 `task` 工具的描述是怎么写的？模型实际什么时候会用它？
