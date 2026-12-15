"""运行记录：每次模型调用、工具调用和你自己的事件，各写一行 JSON 到 ``reports/trace-<时间>.jsonl``。

模型调用由 ``kit.model.BedrockModel`` 自动记录；工具调用由 ``kit.cli`` 根据 Agent 发出的
``tool_end`` 事件记录。你也可以自己记录事件::

    from kit import trace
    trace.event("compacted", before=120_000, after=8_000)
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

HEAD, TAIL = 1000, 600
_lock = threading.Lock()
_state: dict[str, Any] = {"path": None, "echo": False, "totals": {}}


def configure(path: Path | None, echo: bool = False) -> None:
    if path is not None:
        path.parent.mkdir(parents=True, exist_ok=True)
    _state.update(path=path, echo=echo)
    reset_totals()


def reset_totals() -> None:
    _state["totals"] = {"model_calls": 0, "input_tokens": 0, "output_tokens": 0, "peak_context_tokens": 0,
                        "tool_calls": 0, "tool_errors": 0}


reset_totals()


def totals() -> dict[str, int]:
    return dict(_state["totals"])


def path() -> Path | None:
    return _state["path"]


def event(name: str, **fields: Any) -> None:
    """记录一个自定义事件（对话中显示为 ◆ name）。"""
    _write({"event": name, **fields})
    if _state["echo"]:
        print(f"  ◆ {name}: {_short(fields, 200)}")


def model_call(usage: dict[str, Any], stop_reason: str | None, agent: str = "main", **fields: Any) -> None:
    t = _state["totals"]
    inp, out = int(usage.get("inputTokens", 0)), int(usage.get("outputTokens", 0))
    with _lock:
        t["model_calls"] += 1
        t["input_tokens"] += inp
        t["output_tokens"] += out
        t["peak_context_tokens"] = max(t["peak_context_tokens"], inp)
    _write({"event": "model_call", "agent": agent, "input_tokens": inp, "output_tokens": out,
            "stop_reason": stop_reason, **fields})


def tool_call(name: str, input: Any, ok: bool, output: str, agent: str = "main", seconds: float | None = None) -> None:
    t = _state["totals"]
    with _lock:
        t["tool_calls"] += 1
        t["tool_errors"] += 0 if ok else 1
    _write({"event": "tool_call", "agent": agent, "name": name, "input": input, "ok": ok,
            "chars": len(output), "result": clip(output), "seconds": seconds})


def clip(text: str) -> str:
    """长文本只留开头和结尾，中间标出省略了多少。"""
    if len(text) <= HEAD + TAIL:
        return text
    return f"{text[:HEAD]}\n… [省略中间 {len(text) - HEAD - TAIL} 字符] …\n{text[-TAIL:]}"


def _write(record: dict[str, Any]) -> None:
    target = _state["path"]
    if target is None:
        return
    line = json.dumps({"ts": round(time.time(), 3), **record}, ensure_ascii=False, default=str)
    with _lock, target.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")


def _short(value: Any, limit: int) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    text = text.replace("\n", " ")
    return text if len(text) <= limit else text[: limit - 1] + "…"
