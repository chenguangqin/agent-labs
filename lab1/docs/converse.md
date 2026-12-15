# Bedrock Converse API 速查

`kit.model.BedrockModel` 是 boto3 `bedrock-runtime` 客户端的薄包装：参数、返回值和 boto3 一样，
只是不用传 `modelId`，并且自动把 token 用量写进 trace。额外的关键字参数 `label="main"` 不会发给 Bedrock，
只用来在 trace 里标出这次调用属于哪个 Agent（子 Agent、压缩、evaluator……）。

```python
from kit.model import BedrockModel

model = BedrockModel()                       # 默认 Haiku 4.5，us-west-2；环境变量 MODEL_ID / AWS_REGION 可改
response = model.converse(
    messages=[{"role": "user", "content": [{"text": "你好"}]}],
    system=[{"text": "You are concise."}],
    toolConfig={"tools": [...]},             # 可选
    inferenceConfig={"maxTokens": 1024},     # 可选，默认 4096
)
```

## 消息

```python
{"role": "user" | "assistant", "content": [内容块, ...]}
```

| 内容块 | 谁发 | 格式 |
|---|---|---|
| 文本 | 双方 | `{"text": "..."}` |
| 工具调用 | assistant | `{"toolUse": {"toolUseId": "tooluse_abc", "name": "read_file", "input": {"path": "a.py"}}}` |
| 工具结果 | user | `{"toolResult": {"toolUseId": "tooluse_abc", "content": [{"text": "..."}], "status": "success" 或 "error"}}` |
| 推理过程 | assistant | `{"reasoningContent": {...}}`（开启 extended thinking 时；之后的请求里要原样带回） |

Converse 对消息列表的要求（违反会得到 `ValidationException`）：

- 第一条必须是 `user`，之后 `user` / `assistant` **严格交替**，不能连续两条同角色
- 每条消息至少一个内容块，文本不能是空字符串
- assistant 消息里的每个 `toolUse`，**下一条 user 消息**里必须有同 `toolUseId` 的 `toolResult`；
  一次回复里有多个 toolUse，就把多个 toolResult 放在同一条 user 消息里
- `toolResult` 不能出现在找不到对应 `toolUse` 的地方（例如压缩历史时只删了一半）

`kit.testing.check_conversation(messages)` 会检查这几条。

## 工具

```python
toolConfig = {"tools": [
    {"toolSpec": {
        "name": "read_file",                 # [a-zA-Z0-9_-]，最长 64
        "description": "Read a text file.",
        "inputSchema": {"json": {            # JSON Schema，type 必须是 object
            "type": "object",
            "properties": {"path": {"type": "string"}},
            "required": ["path"],
        }},
    }},
]}
```

## 响应

```python
{
    "output": {"message": {"role": "assistant", "content": [...]}},
    "stopReason": "end_turn",                # 见下表
    "usage": {"inputTokens": 812, "outputTokens": 95, "totalTokens": 907},
}
```

| stopReason | 含义 |
|---|---|
| `end_turn` | 模型说完了 |
| `tool_use` | 模型要调用工具（content 里有 toolUse） |
| `max_tokens` | 输出达到 `maxTokens` 被截断 |
| `stop_sequence` | 遇到停止序列 |
| `guardrail_intervened` / `content_filtered` | 被拦截 |
| `model_context_window_exceeded` | 输入超出上下文窗口 |

`usage.inputTokens` 就是这次请求的上下文大小。一次任务的总输入 token = 每次调用的上下文之和，
所以上下文越长，后面每一步都越贵。

## 流式：`converse_stream`

`model.converse_stream(...)` 参数相同，返回事件迭代器，按顺序：

```python
{"messageStart": {"role": "assistant"}}
{"contentBlockDelta": {"contentBlockIndex": 0, "delta": {"text": "我先"}}}         # 文本块没有 contentBlockStart
{"contentBlockDelta": {"contentBlockIndex": 0, "delta": {"text": "看看文件"}}}
{"contentBlockStop": {"contentBlockIndex": 0}}
{"contentBlockStart": {"contentBlockIndex": 1,
                       "start": {"toolUse": {"toolUseId": "tooluse_abc", "name": "read_file", "type": "tool_use"}}}}
{"contentBlockDelta": {"contentBlockIndex": 1, "delta": {"toolUse": {"input": ""}}}}       # 第一段常常是空串
{"contentBlockDelta": {"contentBlockIndex": 1, "delta": {"toolUse": {"input": "{\"pa"}}}}  # JSON 字符串的片段
{"contentBlockDelta": {"contentBlockIndex": 1, "delta": {"toolUse": {"input": "th\": \"a.py\"}"}}}}
{"contentBlockStop": {"contentBlockIndex": 1}}
{"messageStop": {"stopReason": "tool_use"}}
{"metadata": {"usage": {"inputTokens": 812, "outputTokens": 95, ...}, "metrics": {"latencyMs": 900}}}
```

没有「最终消息」：你要按 `contentBlockIndex` 自己把文本片段拼起来、把 toolUse 的 input 片段拼成字符串
再 `json.loads`（没有参数时拼出来是空串，对应 `{}`），组装出和 `converse` 一样的 assistant 消息，再放进历史。
toolUse 只取 `toolUseId`、`name`，加上解析好的 `input`。

## 错误

boto3 抛 `botocore.exceptions.ClientError`，错误码在 `exc.response["Error"]["Code"]`：

| 错误码 | 处理 |
|---|---|
| `ThrottlingException`、`ServiceUnavailableException`、`InternalServerException`、`ModelNotReadyException` | 可以退避重试 |
| `ValidationException` | 请求本身有问题（消息格式、上下文过长……），重试没用，修代码 |
| `AccessDeniedException` | 凭证或模型权限问题 |

`kit.model` 已经让 botocore 对限流自动重试少量次数；仍然失败的才会到你的代码。
