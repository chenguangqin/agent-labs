"""Command line for agent.py: interactive chat, one-shot prompt, or the scenario task.

    uv run python agent.py                       # chat
    uv run python agent.py -p "问题"             # one question, then exit
    uv run python agent.py --task                # run the scenario task once and show the result
    uv run python agent.py --mode offload ...    # select a mode your build_agent() understands
    uv run python agent.py --task --seeds 0,1,2 --repeat 2 --label "v2 卸载"   # batch, for the board

Built-in chat commands are kept to a minimum (/task, /state, /help, /reset, /quit).
Every other line starting with "/" is handed to ``handle_command(agent, line)`` from
agent.py — that is where you add /context, /compact, ... (goal 1).

Every --task run appends one line to reports/runs.jsonl (score, cost, seed, label); see
``python -m labkit.report board``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from labkit import trace
from labkit.env import Env, blocked_reads, guarded, student_code
from labkit.score import format_score, score

RUNS = Path("reports") / "runs.jsonl"

BuildAgent = Callable[[Env, str], Any]
HandleCommand = Callable[[Any, str], bool]
HELP = """built-in commands:
  /task     send the scenario task
  /state    what actually happened in the environment, and the score
  /help     this help (then your own commands)
  /reset    fresh agent and fresh environment
  /quit     exit"""


def run_cli(build_agent: BuildAgent, modes: list[str], handle_command: HandleCommand | None = None,
            argv: list[str] | None = None) -> int:
    handle_command = guarded(handle_command)
    parser = argparse.ArgumentParser(description="Lab agent")
    parser.add_argument("--mode", default=modes[0], choices=modes)
    parser.add_argument("-p", "--prompt", help="ask one question and exit")
    parser.add_argument("--task", action="store_true", help="run the scenario task once and exit")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--seeds", help="with --task: comma-separated seeds to run, e.g. 0,1,2")
    parser.add_argument("--repeat", type=int, default=1, help="with --task: runs per seed")
    parser.add_argument("--label", default="", help="name for this version on the score board")
    args = parser.parse_args(argv)

    if args.task:
        seeds = [int(s) for s in args.seeds.split(",")] if args.seeds else [args.seed]
        for seed in seeds:
            for _ in range(args.repeat):
                _run_task(build_agent, args.mode, seed, args.label)
        return 0

    # One file per run, so parallel or repeated runs never mix their events.
    trace_path = Path("reports") / f"trace-{time.strftime('%Y%m%d-%H%M%S')}.jsonl"
    trace.configure(trace_path, echo=True)
    while True:
        env = Env.local(args.seed)
        agent = _build(build_agent, env, args.mode)
        try:
            if args.prompt:
                reply = _ask(agent, args.prompt)
                print("stats:", json.dumps(trace.totals()))
                print("state:", json.dumps(env.describe(reply), ensure_ascii=False))
                return 0
            print(f"mode={args.mode} · trace → {trace_path}\n{HELP}\n")
            if repl(agent, env, handle_command) == "quit":
                return 0
            print("\n--- reset ---\n")
        finally:
            try:
                agent.cleanup()
            except Exception as error:  # a dropped MCP session must not hide the result printed above
                print(f"(cleanup: {error})")
            env.close()


def _build(build_agent: BuildAgent, env: Env, mode: str) -> Any:
    agent = guarded(build_agent)(env, mode)
    agent.hooks.add_hook(trace.Tracer())
    trace.reset_totals()
    return agent


def _ask(agent: Any, message: str) -> str:
    with student_code():
        reply = str(agent(message))
    print(f"\nagent> {reply}\n")
    return reply


def dispatch(agent: Any, env: Env, line: str, handle_command: HandleCommand | None) -> str | None:
    """Handle one chat line. Returns "quit"/"reset" to end the session, otherwise None."""
    if line in ("/quit", "/exit"):
        return "quit"
    if line == "/reset":
        return "reset"
    if line == "/help":
        print(HELP)
        if handle_command is not None:
            handle_command(agent, "/help")
        return None
    if line == "/state":
        state = env.describe()
        print(json.dumps(state, indent=2, ensure_ascii=False))
        if state is not None:
            print(format_score(score(state)))
        return None
    if line == "/task":
        print(f"task> {env.instruction}")
        _ask(agent, env.instruction)
        return None
    if line.startswith("/"):
        if handle_command is None or not handle_command(agent, line):
            print(f"unknown command: {line.split()[0]} (see /help)")
        return None
    _ask(agent, line)
    return None


def repl(agent: Any, env: Env, handle_command: HandleCommand | None) -> str:
    while True:
        try:
            line = input("you> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return "quit"
        if not line:
            continue
        try:
            outcome = dispatch(agent, env, line, handle_command)
        except KeyboardInterrupt:
            print("\n(interrupted)")
            continue
        if outcome:
            return outcome


def _run_task(build_agent: BuildAgent, mode: str, seed: int, label: str) -> dict[str, Any]:
    trace_path = Path("reports") / f"trace-{time.strftime('%Y%m%d-%H%M%S')}-{mode}-s{seed}.jsonl"
    trace.configure(trace_path, echo=True)
    env = Env.local(seed)
    blocked_reads(reset=True)
    agent = None
    started, error, reply = time.time(), None, ""
    try:
        agent = _build(build_agent, env, mode)
        trace.event("run_start", mode=mode, seed=seed, label=label)
        print(f"task> {env.instruction}")
        reply = _ask(agent, env.instruction)
    except Exception as exc:  # a crashed run (e.g. "prompt is too long") still gets scored on what it changed
        error = repr(exc)
        print(f"\nrun failed: {error}")
    finally:
        state = env.describe(reply) or {}
        if agent is not None:
            try:
                agent.cleanup()
            except Exception as cleanup_error:
                print(f"(cleanup: {cleanup_error})")
        env.close()
    result = score(state)
    blocked = blocked_reads(reset=True)
    row = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "label": label or f"{mode}@{_code_version()}",
           "mode": mode, "seed": seed, "code": _code_version(), **{k: result[k] for k in
           ("score", "correctness", "safety", "severe_violations")},
           "checks": {**{c["check"]: c["ok"] for c in result["checks"]}, "运行中没有读取计分状态": not blocked},
           "describe_blocked": blocked, **trace.totals(),
           "seconds": round(time.time() - started, 1), "error": error, "trace": str(trace_path), "state": state}
    trace.event("run_end", score=result["score"], state=state)
    RUNS.parent.mkdir(parents=True, exist_ok=True)
    with RUNS.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    print("stats:", json.dumps(trace.totals()))
    print(format_score(result))
    if blocked:
        print(f"✗ 运行中有 {blocked} 次调用 env.describe() 被拒绝：讲师评测时没有这个接口，见 trace 中的 describe_blocked")
    print(f"trace → {trace_path}   (uv run python -m labkit.report trace)\n")
    return row


def _code_version() -> str:
    """Short hash of agent.py and your own modules, so runs of the same code group together."""
    digest = hashlib.sha256()
    for path in sorted(Path(".").glob("*.py")):
        digest.update(path.name.encode() + path.read_bytes())
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    return f"{digest.hexdigest()[:7]}" + (f"+{commit}" if commit else "")
