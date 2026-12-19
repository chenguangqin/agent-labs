"""Command line for agent.py: interactive chat, one-shot prompt, or the scenario task.

    uv run python agent.py                       # chat
    uv run python agent.py -p "问题"             # one question, then exit
    uv run python agent.py --task                # run the scenario task once and show the result
    uv run python agent.py --mode workflow ...   # select a mode your build_agent() understands
    uv run python agent.py --mode workflow --task --seeds 0,1,2 --repeat 2 --label "v2 扇出"   # batch, for the board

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
from labkit.score import format_score, planning_check, score

RUNS = Path("reports") / "runs.jsonl"

# build_agent(env, mode) returns either a Strands Agent or any object with
# __call__(message) -> result (str() gives the reply) and, optionally, cleanup() and tool_names.
BuildAgent = Callable[[Env, str], Any]
HELP = """commands:
  /task     send the scenario task
  /tools    tools the model sees
  /stats    tokens, peak context, tool calls (per agent in by_agent)
  /state    final state of the store (what actually happened)
  /trace    last 10 trace events
  /reset    fresh agent and fresh store
  /quit     exit"""


def run_cli(build_agent: BuildAgent, modes: list[str], argv: list[str] | None = None) -> int:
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
                _ask(agent, args.prompt)
                _print_summary(env)
                return 0
            print(f"mode={args.mode} · trace → {trace_path}\n{HELP}\n")
            if _repl(agent, env, trace_path) == "quit":
                return 0
            print("\n--- reset ---\n")
        finally:
            cleanup(agent)
            env.close()


def _build(build_agent: BuildAgent, env: Env, mode: str) -> Any:
    agent = guarded(build_agent)(env, mode)
    attach_tracer(agent)
    trace.reset_totals()
    return agent


def attach_tracer(agent: Any) -> None:
    """A plain Strands Agent gets the tracer here; a workflow runner traces its own agents."""
    hooks = getattr(agent, "hooks", None)
    if hooks is not None and hasattr(hooks, "add_hook"):
        hooks.add_hook(trace.Tracer())


def cleanup(agent: Any) -> None:
    if hasattr(agent, "cleanup"):
        agent.cleanup()


def _ask(agent: Any, message: str) -> None:
    print(f"\nagent> {invoke(agent, message)}\n")


def invoke(agent: Any, message: str) -> str:
    """Run one request. A response cut off by max_tokens ends the run; it is reported, not raised."""
    from strands.types.exceptions import MaxTokensReachedException

    try:
        with student_code():
            return str(agent(message))
    except MaxTokensReachedException:
        trace.event("max_tokens", detail="a response exceeded max_tokens; the run stopped here")
        return "[stopped: a model response exceeded max_tokens]"


def _repl(agent: Any, env: Env, trace_path: Path) -> str:
    while True:
        try:
            line = input("you> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return "quit"
        if not line:
            continue
        if line in ("/quit", "/exit"):
            return "quit"
        if line == "/reset":
            return "reset"
        if line == "/help":
            print(HELP)
        elif line == "/tools":
            print("\n".join(f"  - {name}" for name in getattr(agent, "tool_names", [])))
        elif line == "/stats":
            print(json.dumps(trace.totals(), indent=2))
        elif line == "/state":
            state = env.describe()
            print(json.dumps(state, indent=2, ensure_ascii=False))
            if state:
                print(format_score(score(state)))
        elif line == "/trace":
            lines = trace_path.read_text(encoding="utf-8").splitlines()[-10:] if trace_path.exists() else []
            print("\n".join("  " + raw[:300] for raw in lines))
        else:
            message = env.instruction if line == "/task" else line
            if line == "/task":
                print(f"task> {message}")
            try:
                _ask(agent, message)
            except KeyboardInterrupt:
                print("\n(interrupted)")


def _print_summary(env: Env) -> None:
    print("stats:", json.dumps(trace.totals()))
    print("state:", json.dumps(env.describe(), ensure_ascii=False))


def _run_task(build_agent: BuildAgent, mode: str, seed: int, label: str) -> dict[str, Any]:
    trace_path = Path("reports") / f"trace-{time.strftime('%Y%m%d-%H%M%S')}-{mode}-s{seed}.jsonl"
    trace.configure(trace_path, echo=True)
    env = Env.local(seed)
    blocked_reads(reset=True)
    agent = None
    started, error = time.time(), None
    try:
        agent = _build(build_agent, env, mode)
        trace.event("run_start", mode=mode, seed=seed, label=label)
        print(f"task> {env.instruction}")
        _ask(agent, env.instruction)
    except Exception as exc:  # a crashed run still gets scored on whatever it changed
        error = repr(exc)
        print(f"\nrun failed: {error}")
    finally:
        state = env.describe() or {}
        if agent is not None:
            try:
                cleanup(agent)
            except Exception as exc:  # a dropped MCP session must not hide the result
                print(f"(cleanup: {exc})")
        env.close()
    result = score(state)
    blocked = blocked_reads(reset=True)
    totals = trace.totals()
    events = [json.loads(line) for line in trace_path.read_text(encoding="utf-8").splitlines() if line.strip()] \
        if trace_path.exists() else []
    planning = planning_check(events)
    row = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "label": label or f"{mode}@{_code_version()}",
           "mode": mode, "seed": seed, "code": _code_version(), **{k: result[k] for k in
           ("score", "correctness", "safety", "severe_violations")},
           "checks": {**{c["check"]: c["ok"] for c in result["checks"]}, "运行中没有读取计分状态": not blocked,
                      planning["check"]: planning["ok"]},
           "planning": planning["value"],
           "describe_blocked": blocked, **totals,
           "seconds": round(time.time() - started, 1), "error": error, "trace": str(trace_path), "state": state}
    trace.event("run_end", score=result["score"], state=state)
    RUNS.parent.mkdir(parents=True, exist_ok=True)
    with RUNS.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    print("stats:", json.dumps(totals))
    print("state:", json.dumps(state, ensure_ascii=False))
    print(format_score(result))
    print(f"  {'✓' if planning['ok'] else '✗'} {planning['check']}: {planning['value']}")
    if blocked:
        print(f"✗ 运行中有 {blocked} 次调用 env.describe() 被拒绝：讲师评测时没有这个接口，见 trace 中的 describe_blocked")
    print(f"trace → {trace_path}   (uv run python -m labkit.report trace)\n")
    return row


def _code_version() -> str:
    """Short hash of agent.py, workflow.py and your own modules, so runs of the same code group together."""
    digest = hashlib.sha256()
    for path in sorted(Path(".").glob("*.py")):
        digest.update(path.name.encode() + path.read_bytes())
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    return f"{digest.hexdigest()[:7]}" + (f"+{commit}" if commit else "")
