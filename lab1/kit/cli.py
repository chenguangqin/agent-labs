"""对话外壳：读输入、处理斜杠命令、显示流式输出和工具调用、在需要时询问审批。

``main.py`` 里实现 ``build_agent(ctx)``，返回一个带 ``run(prompt) -> str`` 方法的对象，然后::

    raise SystemExit(kit.cli.run(build_agent))

``ctx``（:class:`Context`）里有你需要的一切：模型、工作目录、事件回调、审批函数、命令行参数。
Agent 通过 ``ctx.on_event(dict)`` 报告进度（事件格式见 ``docs/spec-s1-loop.md``），外壳负责显示和写 trace。
Agent 对象还可以有：

* ``commands``：``{"compact": fn, ...}``，用户输入 ``/compact 参数`` 时调用 ``fn("参数")``，返回的字符串会显示出来
* ``close()``：退出或 ``/reset`` 时调用（关闭 MCP 连接、保存会话等）
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from kit import trace

HELP = """命令：/help  /reset（新对话）  /stats（token 用量）  /exit
你的 Agent 提供的命令：{commands}"""

DIM, CYAN, GREEN, RED, RESET = "\033[2m", "\033[36m", "\033[32m", "\033[31m", "\033[0m"


@dataclass
class Context:
    model: Any
    workspace: Path
    on_event: Callable[[dict[str, Any]], None]
    approve: Callable[[str], bool]
    args: argparse.Namespace
    stream: bool = True
    extra: dict[str, Any] = field(default_factory=dict)


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Lab1 CLI agent")
    p.add_argument("-p", "--prompt", help="发送一条消息，回答后退出")
    p.add_argument("--workspace", type=Path, default=Path("workspace"), help="Agent 读写文件的目录（默认 ./workspace）")
    p.add_argument("--no-stream", action="store_true", help="用 converse 而不是 converse_stream")
    p.add_argument("--yes", action="store_true", help="所有审批自动同意（只在你信任的任务上用）")
    p.add_argument("--resume", metavar="SESSION", help="恢复一个会话（阶段 4）")
    p.add_argument("--continue", dest="continue_", action="store_true", help="恢复最近的会话（阶段 4）")
    p.add_argument("--model-id", help="覆盖 MODEL_ID")
    return p


def run(build_agent: Callable[[Context], Any], argv: list[str] | None = None, model: Any = None,
        add_arguments: Callable[[argparse.ArgumentParser], None] | None = None) -> int:
    p = parser()
    if add_arguments:
        add_arguments(p)
    args = p.parse_args(argv)
    args.workspace.mkdir(parents=True, exist_ok=True)
    trace_path = Path("reports") / f"trace-{time.strftime('%Y%m%d-%H%M%S')}.jsonl"
    trace.configure(trace_path, echo=False)
    if model is None:
        from kit.model import BedrockModel

        model = BedrockModel(model_id=args.model_id)
    printer = Printer()
    ctx = Context(model=model, workspace=args.workspace.resolve(), on_event=printer, approve=_approver(args.yes),
                  args=args, stream=not args.no_stream)
    agent = build_agent(ctx)
    try:
        if args.prompt:
            _ask(agent, args.prompt, printer)
            print(f"{DIM}stats: {json.dumps(trace.totals())} · trace → {trace_path}{RESET}")
            return 0
        print(f"workspace={ctx.workspace} · trace → {trace_path}")
        print(HELP.format(commands=_command_names(agent)))
        while True:
            try:
                line = input(f"\n{CYAN}you>{RESET} ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                return 0
            if not line:
                continue
            if line.startswith("/"):
                name, _, arg = line[1:].partition(" ")
                if name in ("exit", "quit"):
                    return 0
                if name == "help":
                    print(HELP.format(commands=_command_names(agent)))
                elif name == "stats":
                    print(json.dumps(trace.totals()))
                elif name == "reset":
                    _close(agent)
                    trace.reset_totals()
                    agent = build_agent(ctx)
                    print("--- 新对话 ---")
                elif name in getattr(agent, "commands", {}):
                    out = agent.commands[name](arg.strip())
                    if out:
                        print(out)
                else:
                    print(f"未知命令 /{name}")
                continue
            _ask(agent, line, printer)
    finally:
        _close(agent)


def _ask(agent: Any, prompt: str, printer: "Printer") -> None:
    printer.started = False
    try:
        reply = agent.run(prompt)
    except KeyboardInterrupt:
        print(f"\n{RED}(已中断){RESET}")
        return
    if not printer.started and reply:  # the agent emitted no text events: show the reply itself
        print(f"{GREEN}agent>{RESET} {reply}")
    print()


def _approver(auto_yes: bool) -> Callable[[str], bool]:
    def approve(description: str) -> bool:
        if auto_yes:
            return True
        try:
            answer = input(f"\n{RED}需要审批{RESET}: {description}\n允许吗？[y/N] ").strip().lower()
        except EOFError:
            return False
        return answer in ("y", "yes")

    return approve


def _command_names(agent: Any) -> str:
    names = sorted(getattr(agent, "commands", {}) or {})
    return "  ".join(f"/{n}" for n in names) or "（暂无）"


def _close(agent: Any) -> None:
    close = getattr(agent, "close", None)
    if callable(close):
        close()


class Printer:
    """Shows agent events in the terminal and records tool calls in the trace."""

    def __init__(self) -> None:
        self.started = False
        self._in_text = False

    def __call__(self, event: dict[str, Any]) -> None:
        kind, who = event.get("type"), event.get("agent", "main")
        prefix = "" if who == "main" else f"{DIM}[{who}]{RESET} "
        if kind == "text":
            if not self._in_text:
                print(f"{prefix}{GREEN}agent>{RESET} " if who == "main" else prefix, end="")
                self._in_text = True
            print(event.get("delta", ""), end="" if who == "main" else "", flush=True)
            self.started = self.started or who == "main"
            return
        if self._in_text:
            print()
            self._in_text = False
        if kind == "tool_start":
            print(f"{prefix}{DIM}  → {event.get('name')}({_short(event.get('input'), 120)}){RESET}")
        elif kind == "tool_end":
            ok = event.get("ok", True)
            output = str(event.get("output", ""))
            mark = f"{GREEN}✓{RESET}" if ok else f"{RED}✗{RESET}"
            print(f"{prefix}  {mark} {event.get('name')} → {len(output)} 字符 {DIM}{_short(output, 100)}{RESET}")
            trace.tool_call(event.get("name", "?"), event.get("input"), ok, output, agent=who,
                            seconds=event.get("seconds"))
        elif kind == "notice":
            print(f"{prefix}{DIM}  ◆ {event.get('message')}{RESET}")
            trace.event("notice", agent=who, message=event.get("message"))
        elif kind == "turn_end":
            pass
        else:
            trace.event(str(kind), **{k: v for k, v in event.items() if k != "type"})


def _short(value: Any, limit: int) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    text = text.replace("\n", " ")
    return text if len(text) <= limit else text[: limit - 1] + "…"


if __name__ == "__main__":
    sys.exit("run main.py instead: uv run python main.py")
