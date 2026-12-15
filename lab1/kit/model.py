"""Bedrock Converse 客户端。

``converse(**request)`` 和 ``converse_stream(**request)`` 的参数与 boto3 ``bedrock-runtime`` 的同名方法相同
（``messages``、``system``、``toolConfig``、``inferenceConfig`` ……），只是不用传 ``modelId``。
返回值也和 boto3 相同：``converse`` 返回响应 dict，``converse_stream`` 直接返回事件迭代器
（相当于 boto3 响应里的 ``response["stream"]``）。每次调用的 token 用量自动写进 trace。

可选参数 ``label="..."`` 不会发给 Bedrock，只用来在 trace 里区分主 Agent 和子 Agent。

格式说明见 ``docs/converse.md``。测试里用 ``kit.fake.ScriptedModel`` 代替它，接口相同。
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from typing import Any

from kit import trace

DEFAULT_MODEL_ID = "global.anthropic.claude-haiku-4-5-20251001-v1:0"


class BedrockModel:
    def __init__(self, model_id: str | None = None, region: str | None = None, max_tokens: int = 4096) -> None:
        import boto3
        from botocore.config import Config

        self.model_id = model_id or os.environ.get("MODEL_ID", DEFAULT_MODEL_ID)
        self.max_tokens = max_tokens
        # botocore retries throttling a few times by itself; anything still failing reaches your code.
        self._client = boto3.client("bedrock-runtime", region_name=region or os.environ.get("AWS_REGION", "us-west-2"),
                                    config=Config(connect_timeout=10, read_timeout=300,
                                                  retries={"max_attempts": 3, "mode": "standard"}))

    def _request(self, request: dict[str, Any]) -> dict[str, Any]:
        request = {k: v for k, v in request.items() if v is not None}
        request.setdefault("inferenceConfig", {}).setdefault("maxTokens", self.max_tokens)
        return {"modelId": self.model_id, **request}

    def converse(self, *, label: str = "main", **request: Any) -> dict[str, Any]:
        response = self._client.converse(**self._request(request))
        content = response.get("output", {}).get("message", {}).get("content", [])
        trace.model_call(response.get("usage", {}), response.get("stopReason"), agent=label,
                         text=_texts(content)[:2000], tool_uses=[b["toolUse"]["name"] for b in content if "toolUse" in b])
        return response

    def converse_stream(self, *, label: str = "main", **request: Any) -> Iterator[dict[str, Any]]:
        response = self._client.converse_stream(**self._request(request))
        stop = None
        for event in response["stream"]:
            if "messageStop" in event:
                stop = event["messageStop"].get("stopReason")
            if "metadata" in event:
                trace.model_call(event["metadata"].get("usage", {}), stop, agent=label, streamed=True)
            yield event


def _texts(content: list[dict[str, Any]]) -> str:
    return "".join(b.get("text", "") for b in content)
