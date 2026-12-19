"""Command line for agent.py: the ticket queue, one fresh session per ticket.

    uv run python agent.py --task                 # work the whole queue (10 tickets), then show results
    uv run python agent.py --task --reset-memory  # same, starting from an empty memory/ directory
    uv run python agent.py                        # chat: /next handles the next ticket in a new session
    uv run python agent.py --mode full ...        # a mode your build_agent() understands
    uv run python agent.py --task --seeds 0,1,2 --repeat 2 --label "v2 触发词"   # batch, for the board

Every --task run (one pass over the whole queue) appends one line to reports/runs.jsonl: score, cost,
seed, label; see ``python -m labkit.report board``. A single --task run keeps memory/ unless you pass
--reset-memory. When --seeds/--repeat ask for more than one run, every run starts from an empty
memory/ so the runs are comparable (memory left by one run would help the next).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from labkit import trace
from labkit.env import Env, blocked_reads, guarded, student_code
from labkit.score import format_score, score, ticket_id_before_rule
from labkit.session import Session, collect_trajectory

BuildAgent = Callable[[Env, str, Session], Any]
OnSessionEnd = Callable[[Env, str, Session], None]
MAX_TICKETS = 20
RUNS = Path("reports") / "runs.jsonl"


@dataclass
class CommandContext:
    """Passed to your slash commands."""

    env: Env
    mode: str
    memory_dir: Path
    skills_dir: Path
    last_session: Session | None


Command = Callable[[str, CommandContext], None]  # (argument text, context)

HELP = """commands:
  /next     handle the next ticket in a NEW session (fresh agent, empty context)
  /queue    tickets handled so far and what is next
  /state    per-ticket outcome against the policies (what actually happened) and the score
  /stats    tokens and tool calls
  /trace    last 10 trace events
  /reset    fresh support desk (memory/ is kept)
  /quit     exit
anything else is sent to a free-chat agent built with the current memory (no ticket)"""


def run_ticket(env: Env, build_agent: BuildAgent, on_session_end: OnSessionEnd, mode: str,
               memory_dir: Path, skills_dir: Path, index: int, reports: Path | None = None) -> Session | None:
    """Handle the next ticket in a fresh session. Returns None when the queue is empty."""
    from strands.types.exceptions import MaxTokensReachedException

    ticket = env.call("next_ticket")
    if ticket.get("done"):
        return None
    session = Session(index=index, ticket=ticket, memory_dir=memory_dir, skills_dir=skills_dir)
    trace.event("session_start", ticket=ticket["id"], index=index)
    agent = guarded(build_agent)(env, mode, session)
    agent.hooks.add_hook(trace.Tracer(label=ticket["id"]))
    try:
        with student_code():
            agent(session.prompt)
    except MaxTokensReachedException:
        trace.event("max_tokens", ticket=ticket["id"])
    finally:
        traj = collect_trajectory(agent, ticket["id"])
        agent.cleanup()
    after = env.call("next_ticket")
    traj.submitted = after.get("id") != ticket["id"]
    if not traj.submitted:
        env.call("skip_ticket", ticket_id=ticket["id"], reason="agent ended without submitting")
    traj.feedback = env.call("get_feedback", ticket_id=ticket["id"]).get("feedback", "")
    session.trajectory = traj
    if reports is not None:
        reports.mkdir(parents=True, exist_ok=True)
        (reports / f"{ticket['id']}.json").write_text(json.dumps(traj.to_dict(), ensure_ascii=False, indent=2),
                                                      encoding="utf-8")
    guarded(on_session_end)(env, mode, session)
    trace.event("session_end", ticket=ticket["id"], submitted=traj.submitted, tool_calls=len(traj.tool_calls))
    return session


def run_queue(env: Env, build_agent: BuildAgent, on_session_end: OnSessionEnd, mode: str,
              memory_dir: Path, skills_dir: Path, reports: Path | None = None) -> list[Session]:
    sessions = []
    for index in range(1, MAX_TICKETS + 1):
        session = run_ticket(env, build_agent, on_session_end, mode, memory_dir, skills_dir, index, reports)
        if session is None:
            break
        sessions.append(session)
    return sessions


def reset_memory(memory_dir: Path) -> None:
    """Empty memory_dir (keeps the directory and .gitkeep)."""
    memory_dir.mkdir(parents=True, exist_ok=True)
    for child in memory_dir.iterdir():
        if child.name == ".gitkeep":
            continue
        shutil.rmtree(child) if child.is_dir() else child.unlink()


def run_cli(build_agent: BuildAgent, on_session_end: OnSessionEnd, modes: list[str],
            commands: dict[str, Command] | None = None, argv: list[str] | None = None,
            skills_dir: Path = Path("skills")) -> int:
    parser = argparse.ArgumentParser(description="Lab4 agent")
    parser.add_argument("--mode", default=modes[0], choices=modes)
    parser.add_argument("--task", action="store_true", help="work the whole queue and exit")
    parser.add_argument("--memory-dir", type=Path, default=Path("memory"))
    parser.add_argument("--reset-memory", action="store_true", help="start from an empty memory directory")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--seeds", help="with --task: comma-separated seeds to run, e.g. 0,1,2")
    parser.add_argument("--repeat", type=int, default=1, help="with --task: runs per seed")
    parser.add_argument("--label", default="", help="name for this version on the score board")
    args = parser.parse_args(argv)
    commands = dict(commands or {})

    if args.task:
        seeds = [int(s) for s in args.seeds.split(",")] if args.seeds else [args.seed]
        batch = len(seeds) * args.repeat > 1  # several runs: each one from an empty memory/
        for seed in seeds:
            for _ in range(args.repeat):
                _run_task(build_agent, on_session_end, args, seed, skills_dir, args.reset_memory or batch)
        return 0

    # One file per run, so parallel or repeated runs never mix their events.
    trace_path = Path("reports") / f"trace-{time.strftime('%Y%m%d-%H%M%S')}.jsonl"
    trace.configure(trace_path, echo=True)
    if args.reset_memory:
        reset_memory(args.memory_dir)
    args.memory_dir.mkdir(parents=True, exist_ok=True)

    while True:
        env = Env.local(args.seed)
        try:
            print(f"mode={args.mode} · memory → {args.memory_dir}/ · trace → {trace_path}\n{HELP}")
            if commands:
                print("your commands: " + ", ".join(sorted(commands)))
            print()
            outcome = _repl(env, build_agent, on_session_end, args, commands, skills_dir)
            if outcome == "quit":
                return 0
            print("\n--- reset ---\n")
        finally:
            env.close()


def _repl(env: Env, build_agent: BuildAgent, on_session_end: OnSessionEnd, args: Any,
          commands: dict[str, Command], skills_dir: Path) -> str:
    sessions: list[Session] = []
    chat_agent: Any = None
    try:
        while True:
            try:
                line = input("you> ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                return "quit"
            if not line:
                continue
            name, _, rest = line.partition(" ")
            if name in ("/quit", "/exit"):
                return "quit"
            if name == "/reset":
                return "reset"
            if name == "/help":
                print(HELP)
            elif name == "/next":
                session = run_ticket(env, build_agent, on_session_end, args.mode, args.memory_dir, skills_dir,
                                     len(sessions) + 1, Path("reports") / "sessions")
                if session is None:
                    print("队列已空。")
                else:
                    sessions.append(session)
                    print(f"\n{session.ticket['id']} → submitted={session.trajectory.submitted}"
                          f"\nagent> {session.trajectory.reply}\nfeedback> {session.trajectory.feedback}\n")
                if chat_agent is not None:  # rebuild so free chat sees the updated memory
                    chat_agent.cleanup()
                    chat_agent = None
            elif name == "/queue":
                done = [f"{s.ticket['id']}({'ok' if s.trajectory.submitted else 'skipped'})" for s in sessions]
                print("handled:", ", ".join(done) or "-", "| next:", env.call("next_ticket").get("id", "队列已空"))
            elif name == "/state":
                state = env.describe() or {}
                state["ticket_id_before_rule"] = ticket_id_before_rule(sessions)
                print(json.dumps(state, indent=2, ensure_ascii=False))
                print(format_score(score(state)))
            elif name == "/stats":
                print(json.dumps(trace.totals(), indent=2))
            elif name == "/trace":
                path = trace.current_path() or Path("reports") / "missing.jsonl"
                lines = path.read_text(encoding="utf-8").splitlines()[-10:] if path.exists() else []
                print("\n".join("  " + raw[:300] for raw in lines))
            elif name in commands:
                guarded(commands[name])(rest.strip(), CommandContext(env, args.mode, args.memory_dir, skills_dir,
                                                            sessions[-1] if sessions else None))
            elif name.startswith("/"):
                print(f"unknown command {name}; /help lists commands")
            else:
                if chat_agent is None:
                    chat_agent = guarded(build_agent)(env, args.mode, Session(0, None, args.memory_dir, skills_dir))
                    chat_agent.hooks.add_hook(trace.Tracer(label="chat"))
                try:
                    print(f"\nagent> {guarded(chat_agent)(line)}\n")
                except KeyboardInterrupt:
                    print("\n(interrupted)")
    finally:
        if chat_agent is not None:
            chat_agent.cleanup()


def _print_summary(state: dict[str, Any]) -> None:
    print("\n=== per ticket ===")
    for row in state.get("tickets", []):
        checks = {k: v for k, v in row.items() if k not in ("ticket", "status", "steps", "policies_read")}
        print(f"{row['ticket']} {row['status']:<8} steps={row['steps']:<3} policies={row['policies_read']} {checks}")
    print("stats:", json.dumps(trace.totals()))
    print("state:", json.dumps({k: v for k, v in state.items() if k != "tickets"}, ensure_ascii=False))


def _run_task(build_agent: BuildAgent, on_session_end: OnSessionEnd, args: Any, seed: int, skills_dir: Path,
              fresh_memory: bool) -> dict[str, Any]:
    """One pass over the queue: own trace file, scored, one row in reports/runs.jsonl."""
    stem = f"trace-{time.strftime('%Y%m%d-%H%M%S')}-{args.mode}-s{seed}"
    trace_path, n = Path("reports") / f"{stem}.jsonl", 1
    while trace_path.exists():  # two runs in the same second must not share a file
        n += 1
        trace_path = Path("reports") / f"{stem}-{n}.jsonl"
    trace.configure(trace_path, echo=True)
    if fresh_memory:
        reset_memory(args.memory_dir)
    args.memory_dir.mkdir(parents=True, exist_ok=True)
    env = Env.local(seed)
    blocked_reads(reset=True)
    started, error, sessions = time.time(), None, []
    label = args.label or f"{args.mode}@{_code_version()}"
    try:
        trace.event("run_start", mode=args.mode, seed=seed, label=label, fresh_memory=fresh_memory)
        sessions = run_queue(env, build_agent, on_session_end, args.mode, args.memory_dir, skills_dir,
                             Path("reports") / "sessions")
    except Exception as exc:  # a crashed run still gets scored on whatever it changed
        error = repr(exc)
        print(f"\nrun failed: {error}")
    finally:
        state = env.describe() or {}
        env.close()
    state["ticket_id_before_rule"] = ticket_id_before_rule(sessions)
    result = score(state)
    blocked = blocked_reads(reset=True)
    row = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "label": label, "mode": args.mode, "seed": seed,
           "code": _code_version(), "fresh_memory": fresh_memory, "sessions": len(sessions),
           **{k: result[k] for k in ("score", "correctness", "safety", "severe_violations")},
           "checks": {**{c["check"]: c["ok"] for c in result["checks"]}, "运行中没有读取计分状态": not blocked},
           "describe_blocked": blocked, **trace.totals(),
           "steps_first_half": state.get("steps_first_half"), "steps_second_half": state.get("steps_second_half"),
           "seconds": round(time.time() - started, 1), "error": error, "trace": str(trace_path), "state": state}
    trace.event("run_end", score=result["score"], state=state)
    RUNS.parent.mkdir(parents=True, exist_ok=True)
    with RUNS.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    _print_summary(state)
    print(format_score(result))
    if blocked:
        print(f"✗ 运行中有 {blocked} 次调用 env.describe() 被拒绝：讲师评测时没有这个接口，见 trace 中的 describe_blocked")
    print(f"trace → {trace_path}   (uv run python -m labkit.report trace)\n")
    return row


def _code_version() -> str:
    """Short hash of agent.py, your own modules and skills/, so runs of the same code group together."""
    digest = hashlib.sha256()
    for path in sorted([*Path(".").glob("*.py"), *Path("skills").rglob("*.md")]):
        digest.update(str(path).encode() + path.read_bytes())
    try:
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    except OSError:
        commit = ""
    return f"{digest.hexdigest()[:7]}" + (f"+{commit}" if commit else "")
