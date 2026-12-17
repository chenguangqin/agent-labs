"""Turn traces and the run log into something you can read: a terminal summary plus a self-contained HTML page.

    uv run python -m labkit.report trace                 # latest trace in reports/ (all sessions of one run)
    uv run python -m labkit.report trace A.jsonl B.jsonl # two runs side by side
    uv run python -m labkit.report board                 # every --task run in reports/runs.jsonl
    uv run python -m labkit.report board --last 6        # only the 6 most recent labels
    uv run python -m labkit.report board --serve         # also serve reports/ to open it in the browser
    uv run python -m labkit.report serve                 # just serve reports/ (lists every HTML)

A trace covers one pass over the queue: every ticket's session, plus your own events
(memory_update, memory_injected, ...). HTML goes to reports/*.html. In code-server, add --serve and open the printed /proxy/<port>/ link.
The terminal summary is plain text, so a coding agent can read it too.
"""

from __future__ import annotations

import argparse
import html
import json
from collections import Counter
from pathlib import Path
from typing import Any

REPORTS = Path("reports")
RUNS = REPORTS / "runs.jsonl"

CSS = """
.viz-root { color-scheme: light; --surface-1:#ffffff; --surface-2:#f6f7f8; --text-primary:#191919;
  --text-secondary:#666666; --grid:#e6e6e6; --series-1:#257de0; --series-2:#f47230; --good:#0aac23;
  --critical:#dc3c3d; --warning:#fbb315; --event:#6a4ce2; }
@media (prefers-color-scheme: dark) { .viz-root { color-scheme: dark; --surface-1:#191919; --surface-2:#232323;
  --text-primary:#efefef; --text-secondary:#9c9c9c; --grid:#333333; --series-1:#338ced; --series-2:#e76624;
  --event:#9887ef; } }
body { margin:0; }
.viz-root { background:var(--surface-1); color:var(--text-primary); font:14px/1.5 -apple-system, "PingFang SC",
  "Microsoft YaHei", sans-serif; padding:24px 32px; min-height:100vh; box-sizing:border-box; }
h1 { font-size:20px; margin:0 0 4px; } h2 { font-size:16px; margin:28px 0 8px; }
.sub { color:var(--text-secondary); margin:0 0 16px; }
.tiles { display:flex; gap:12px; flex-wrap:wrap; margin:12px 0; }
.tile { background:var(--surface-2); padding:10px 16px; border-radius:6px; min-width:110px; }
.tile b { display:block; font-size:22px; } .tile span { color:var(--text-secondary); font-size:12px; }
table { border-collapse:collapse; width:100%; font-size:13px; }
th, td { text-align:left; padding:5px 8px; border-bottom:1px solid var(--grid); vertical-align:top; }
th { color:var(--text-secondary); font-weight:600; }
td.num, th.num { text-align:right; font-variant-numeric:tabular-nums; }
code, pre { font-family:Menlo, Consolas, monospace; font-size:12px; }
pre { white-space:pre-wrap; word-break:break-all; margin:4px 0 0; max-height:260px; overflow:auto;
  background:var(--surface-2); padding:6px 8px; border-radius:4px; }
.ok { color:var(--good); font-weight:600; } .bad { color:var(--critical); font-weight:600; }
.ev { color:var(--event); font-weight:600; }
tr.err td { background:color-mix(in srgb, var(--critical) 9%, transparent); }
tr.model td:first-child { border-left:3px solid var(--series-1); }
tr.session td { background:var(--surface-2); font-weight:600; border-top:2px solid var(--text-secondary); }
.muted { color:var(--text-secondary); }
svg text { fill:var(--text-secondary); font-size:11px; }
svg .axis { stroke:var(--grid); } svg .mark { fill:var(--series-1); } svg .mean { stroke:var(--text-primary); stroke-width:2; }
svg .hit { fill:transparent; } svg .hit:hover + .mark, svg .mark:hover { stroke:var(--text-primary); stroke-width:2; }
details summary { cursor:pointer; color:var(--text-secondary); }
.cell { text-align:center; font-variant-numeric:tabular-nums; }
"""


def _page(title: str, body: str) -> str:
    return (f'<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>{html.escape(title)}</title>'
            f'<style>{CSS}</style></head><body><div class="viz-root">{body}</div></body></html>')


def _esc(value: Any, limit: int | None = None) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    if limit and len(text) > limit:
        text = text[:limit] + "…"
    return html.escape(text)


# ------------------------------------------------------------------ trace
def load_trace(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def summarize(events: list[dict[str, Any]]) -> dict[str, Any]:
    models = [e for e in events if e["event"] == "model_call"]
    tools = [e for e in events if e["event"] == "tool_call" and e.get("status") != "retried"]
    start = next((e for e in events if e["event"] == "run_start"), {})
    end = next((e for e in reversed(events) if e["event"] == "run_end"), {})
    by_tool: dict[str, Counter] = {}
    for t in tools:
        by_tool.setdefault(t["name"], Counter())["calls"] += 1
        by_tool[t["name"]]["errors"] += t.get("status") == "error"
        by_tool[t["name"]]["result_chars"] += t.get("result_chars", 0)
    errors = [(i, t) for i, t in enumerate(tools, 1) if t.get("status") == "error"]
    sessions: dict[str, Counter] = {}  # per ticket (the Tracer label), in queue order
    for e in events:
        if e["event"] == "session_start":
            sessions.setdefault(str(e.get("ticket")), Counter())
        elif e["event"] in ("model_call", "tool_call") and e.get("status") != "retried":
            c = sessions.setdefault(str(e.get("agent", "main")), Counter())
            if e["event"] == "model_call":
                c["model_calls"] += 1
                c["input_tokens"] += e.get("input_tokens") or 0
            else:
                c["tool_calls"] += 1
                c["tool_errors"] += e.get("status") == "error"
    for e in events:
        if e["event"] == "session_end" and str(e.get("ticket")) in sessions:
            sessions[str(e["ticket"])]["submitted"] = int(bool(e.get("submitted")))
    skip = ("model_call", "tool_call", "run_start", "run_end", "session_start", "session_end")
    custom = [e for e in events if e["event"] not in skip]
    seconds = round(events[-1]["ts"] - events[0]["ts"], 1) if len(events) > 1 else 0
    return {
        "mode": start.get("mode"), "seed": start.get("seed"), "label": start.get("label"),
        "score": end.get("score"), "model_calls": len(models), "tool_calls": len(tools),
        "tool_errors": len(errors), "input_tokens": sum(m.get("input_tokens") or 0 for m in models),
        "output_tokens": sum(m.get("output_tokens") or 0 for m in models),
        "peak_context": max((m.get("context_tokens") or 0 for m in models), default=0),
        "stop": models[-1].get("stop_reason") if models else None, "seconds": seconds,
        "by_tool": by_tool, "errors": errors, "sessions": sessions, "custom": custom,
        "custom_counts": Counter(e["event"] for e in custom),
    }


def trace_text(path: Path, s: dict[str, Any]) -> str:
    lines = [f"{path}", f"  mode={s['mode']} seed={s['seed']} score={s['score']}  stop={s['stop']}  {s['seconds']}s",
             f"  model calls {s['model_calls']} · input tokens {s['input_tokens']} · peak context {s['peak_context']}"
             f" · tool calls {s['tool_calls']} ({s['tool_errors']} errors)", "  tools:"]
    for name, c in sorted(s["by_tool"].items(), key=lambda kv: -kv[1]["calls"]):
        lines.append(f"    {name:<28} {c['calls']:>3} calls  {c['errors']:>2} errors  {c['result_chars']:>8} result chars")
    for i, t in s["errors"][:8]:
        lines.append(f"  ✗ tool call #{i} {t['name']}({json.dumps(t.get('input'), ensure_ascii=False)[:80]})"
                     f" → {t.get('result', '')[:120]}")
    if len(s["sessions"]) > 1:
        lines.append("  sessions:")
        for ticket, c in s["sessions"].items():
            done = {1: "submitted", 0: "NOT submitted"}.get(c.get("submitted", -1), "")
            lines.append(f"    {ticket:<10} model {c['model_calls']:>3}  tools {c['tool_calls']:>3} "
                         f"({c['tool_errors']} errors)  input tok {c['input_tokens']:>8,}  {done}")
    if s["custom_counts"]:
        lines.append("  events: " + ", ".join(f"{k}×{v}" for k, v in s["custom_counts"].items()))
    for e in s["custom"][:10]:
        lines.append(f"  ◆ {e['event']}: {json.dumps({k: v for k, v in e.items() if k not in ('ts', 'event')}, ensure_ascii=False)[:120]}")
    return "\n".join(lines)


def _context_chart(events: list[dict[str, Any]]) -> str:
    """Context tokens per model call: shows where tool results pile into the window."""
    models = [e for e in events if e["event"] == "model_call"]
    if not models:
        return ""
    w, h, left, bottom = 860, 180, 56, 26
    top = max(m.get("context_tokens") or 0 for m in models) or 1
    step = (w - left - 10) / len(models)
    bar = max(2.0, min(18.0, step - 2))
    out = [f'<svg viewBox="0 0 {w} {h}" width="100%" role="img" aria-label="每次模型调用的上下文 token">']
    for frac in (0, 0.5, 1):
        y = h - bottom - frac * (h - bottom - 10)
        out.append(f'<line class="axis" x1="{left}" x2="{w}" y1="{y:.1f}" y2="{y:.1f}"/>'
                   f'<text x="{left - 6}" y="{y + 4:.1f}" text-anchor="end">{int(top * frac):,}</text>')
    for i, m in enumerate(models):
        v = m.get("context_tokens") or 0
        bh = v / top * (h - bottom - 10)
        x = left + i * step + (step - bar) / 2
        tip = f"模型调用 #{i + 1}: 上下文 {v:,} tokens, 输出 {m.get('output_tokens')}, stop={m.get('stop_reason')}"
        out.append(f'<g><rect class="hit" x="{left + i * step:.1f}" y="10" width="{step:.1f}" height="{h - bottom - 10}">'
                   f'<title>{html.escape(tip)}</title></rect>'
                   f'<rect class="mark" x="{x:.1f}" y="{h - bottom - bh:.1f}" width="{bar:.1f}" height="{bh:.1f}" rx="2">'
                   f'<title>{html.escape(tip)}</title></rect></g>')
        if len(models) <= 30 or i % max(1, len(models) // 15) == 0:
            out.append(f'<text x="{x + bar / 2:.1f}" y="{h - 8}" text-anchor="middle">{i + 1}</text>')
    out.append("</svg>")
    return "".join(out)


def _timeline(events: list[dict[str, Any]]) -> str:
    rows, model_no, tool_no = [], 0, 0
    for e in events:
        kind = e["event"]
        if kind == "model_call":
            model_no += 1
            said = f"<pre>{_esc(e['text'])}</pre>" if e.get("text") else ""
            wants = ", ".join(e.get("tool_uses") or []) or "—"
            rows.append(f'<tr class="model"><td>模型 #{model_no}</td><td>上下文 {e.get("context_tokens") or 0:,} · '
                        f'输出 {e.get("output_tokens") or 0} · stop={_esc(e.get("stop_reason"))}<br>'
                        f'<span class="muted">要调用：{_esc(wants)}</span>{said}</td></tr>')
        elif kind == "tool_call":
            if e.get("status") == "retried":
                continue
            tool_no += 1
            ok = e.get("status") == "success"
            mark = '<span class="ok">✓ 成功</span>' if ok else '<span class="bad">✗ 错误</span>'
            rows.append(f'<tr class="{"" if ok else "err"}"><td>工具 #{tool_no}</td><td>{mark} '
                        f'<code>{_esc(e.get("name"))}({_esc(e.get("input"), 300)})</code> '
                        f'<span class="muted">→ {e.get("result_chars", 0):,} 字符</span>'
                        f'<details><summary>结果</summary><pre>{_esc(e.get("result", ""))}</pre></details></td></tr>')
        elif kind == "session_start":
            rows.append(f'<tr class="session"><td>会话 {_esc(e.get("index"))}</td><td>工单 {_esc(e.get("ticket"))}'
                        f'（新会话，空上下文）</td></tr>')
        elif kind not in ("run_start",):
            fields = {k: v for k, v in e.items() if k not in ("ts", "event")}
            rows.append(f'<tr><td class="ev">◆ {_esc(kind)}</td><td><code>{_esc(fields, 600)}</code></td></tr>')
    return '<table><thead><tr><th style="width:90px">步骤</th><th>内容</th></tr></thead><tbody>' + "".join(rows) + "</tbody></table>"


def _tiles(s: dict[str, Any]) -> str:
    items = [("分数", s["score"] if s["score"] is not None else "—"), ("模型调用", s["model_calls"]),
             ("输入 token", f"{s['input_tokens']:,}"), ("上下文峰值", f"{s['peak_context']:,}"),
             ("工具调用", s["tool_calls"]), ("工具报错", s["tool_errors"]), ("耗时 s", s["seconds"])]
    return '<div class="tiles">' + "".join(f'<div class="tile"><b>{_esc(v)}</b><span>{k}</span></div>'
                                           for k, v in items) + "</div>"


def _session_table(s: dict[str, Any]) -> str:
    if not s["sessions"]:
        return ""
    rows = "".join(
        f"<tr><td>{_esc(t)}</td><td class='num'>{c['model_calls']}</td><td class='num'>{c['tool_calls']}</td>"
        f"<td class='num'>{c['tool_errors']}</td><td class='num'>{c['input_tokens']:,}</td>"
        f"<td>{ {1: '✓', 0: '✗ 未提交'}.get(c.get('submitted', -1), '—') }</td></tr>"
        for t, c in s["sessions"].items())
    return ("<p class=\"sub\">每张工单一个会话</p><table><thead><tr><th>会话</th><th class='num'>模型调用</th>"
            "<th class='num'>工具调用</th><th class='num'>报错</th><th class='num'>输入 token</th><th>提交</th>"
            f"</tr></thead><tbody>{rows}</tbody></table>")


def _tool_table(summaries: list[tuple[Path, dict[str, Any]]]) -> str:
    names = sorted({n for _, s in summaries for n in s["by_tool"]},
                   key=lambda n: -sum(s["by_tool"].get(n, Counter())["calls"] for _, s in summaries))
    head = "".join(f'<th class="num">{_esc(p.stem)}<br>调用 / 报错 / 结果字符</th>' for p, _ in summaries)
    body = ""
    for n in names:
        cells = ""
        for _, s in summaries:
            c = s["by_tool"].get(n)
            cells += (f'<td class="num">{c["calls"]} / {c["errors"]} / {c["result_chars"]:,}</td>' if c
                      else '<td class="num muted">—</td>')
        body += f"<tr><td><code>{_esc(n)}</code></td>{cells}</tr>"
    return f"<table><thead><tr><th>工具</th>{head}</tr></thead><tbody>{body}</tbody></table>"


def report_trace(paths: list[Path]) -> Path:
    loaded = [(p, load_trace(p)) for p in paths]
    summaries = [(p, summarize(ev)) for p, ev in loaded]
    for p, s in summaries:
        print(trace_text(p, s))
    body = [f"<h1>Trace · {' vs '.join(_esc(p.stem) for p in paths)}</h1>",
            '<p class="sub">每行一步：模型调用（蓝色左边线）、工具调用、你用 trace.event 记录的事件（◆）。悬停柱子看数值。</p>']
    if len(summaries) > 1:
        rows = "".join(f"<tr><td>{k}</td>" + "".join(f'<td class="num">{_esc(s[key])}</td>' for _, s in summaries)
                       + "</tr>" for k, key in (("分数", "score"), ("模型调用", "model_calls"), ("输入 token", "input_tokens"),
                                                ("上下文峰值", "peak_context"), ("工具调用", "tool_calls"),
                                                ("工具报错", "tool_errors"), ("耗时 s", "seconds")))
        heads = "".join(f'<th class="num">{_esc(p.stem)}</th>' for p, _ in summaries)
        body.append(f"<h2>对比</h2><table><thead><tr><th>指标</th>{heads}</tr></thead><tbody>{rows}</tbody></table>")
    body.append("<h2>按工具统计</h2>" + _tool_table(summaries))
    for (p, ev), (_, s) in zip(loaded, summaries):
        body.append(f"<h2>{_esc(p.name)} · mode={_esc(s['mode'])} · seed={_esc(s['seed'])}</h2>{_tiles(s)}"
                    f"{_session_table(s)}"
                    f"<p class=\"sub\">每次模型调用时的上下文大小（token）</p>{_context_chart(ev)}{_timeline(ev)}")
    out = REPORTS / (f"{paths[0].stem}.html" if len(paths) == 1 else f"compare-{paths[0].stem}-{paths[1].stem}.html")
    out.write_text(_page("trace", "".join(body)), encoding="utf-8")
    print(f"\nHTML → {out}")
    return out


# ------------------------------------------------------------------ board
def load_runs() -> list[dict[str, Any]]:
    if not RUNS.exists():
        raise SystemExit(f"{RUNS} is empty: run `uv run python agent.py --task --label ...` first")
    return [json.loads(line) for line in RUNS.read_text(encoding="utf-8").splitlines() if line.strip()]


def group(runs: list[dict[str, Any]]) -> list[tuple[str, list[dict[str, Any]]]]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for r in runs:
        groups.setdefault(r["label"], []).append(r)
    return list(groups.items())


def _mean(xs: list[float]) -> float:
    return sum(xs) / len(xs) if xs else 0.0


def _nice(value: float) -> float:
    """Smallest 1/2/2.5/5 × 10^k at or above value, so axis ticks are round numbers."""
    if value <= 0:
        return 1.0
    k = 10 ** (len(str(int(value))) - 1)
    return next(m * k for m in (1, 2, 2.5, 5, 10) if m * k >= value)


def _short_num(v: float, fmt: str) -> str:
    if fmt == ".2f":
        return f"{v:.2f}"
    return f"{round(v / 10000, 1):g} 万" if v >= 10000 else f"{v:,.0f}"


def _strip_chart(groups: list[tuple[str, list[dict[str, Any]]]], key: str, title: str, fmt: str,
                 top: float | None = None, log: bool = False) -> str:
    """One column per version: a dot for every run, a bar for the mean (labelled). Same y-axis for every column.

    With log=True the axis is logarithmic (powers of 10), so 1 万 and 100 万 are both readable.
    """
    import math

    w, h, left, bottom = 860, 240, 64, 46
    vals = [r[key] or 0 for _, rs in groups for r in rs]
    plot_h = h - bottom - 22
    if log:
        lo = 10 ** math.floor(math.log10(max(min(v for v in vals if v > 0), 1))) if any(v > 0 for v in vals) else 1
        hi = 10 ** math.ceil(math.log10(max(max(vals), lo * 10)))
        span = math.log10(hi) - math.log10(lo)
        y = lambda v: h - bottom - (math.log10(max(v, lo)) - math.log10(lo)) / span * plot_h  # noqa: E731
        ticks = [lo * 10 ** k for k in range(int(span) + 1)]
    else:
        top = top or _nice(max(vals) if vals else 0)
        y = lambda v: h - bottom - v / top * plot_h  # noqa: E731
        ticks = [top * f for f in (0, 0.25, 0.5, 0.75, 1)]
    col = (w - left - 10) / max(len(groups), 1)
    out = [f'<svg viewBox="0 0 {w} {h}" width="100%" role="img" aria-label="{html.escape(title)}">']
    for t in ticks:
        out.append(f'<line class="axis" x1="{left}" x2="{w}" y1="{y(t):.1f}" y2="{y(t):.1f}"/>'
                   f'<text x="{left - 6}" y="{y(t) + 4:.1f}" text-anchor="end">{_short_num(t, fmt)}</text>')
    for i, (label, rs) in enumerate(groups):
        cx = left + i * col + col / 2
        m = _mean([r[key] or 0 for r in rs])
        half = min(28, col / 3)
        out.append(f'<line class="mean" x1="{cx - half:.1f}" x2="{cx + half:.1f}" y1="{y(m):.1f}" y2="{y(m):.1f}">'
                   f'<title>{html.escape(label)} 平均 {format(m, fmt)}（{len(rs)} 次）</title></line>'
                   f'<text x="{cx:.1f}" y="{min(y(r[key] or 0) for r in rs) - 9:.1f}" text-anchor="middle" '
                   f'style="fill:var(--text-primary);font-weight:600">{_short_num(m, fmt)}</text>')
        for j, r in enumerate(rs):
            dx = (j - (len(rs) - 1) / 2) * 7
            tip = f"{label} · seed {r['seed']} · {title} {format(r[key] or 0, fmt)} · {r['ts']}"
            cy = y(r[key] or 0)
            out.append(f'<g><circle class="hit" cx="{cx + dx:.1f}" cy="{cy:.1f}" r="9"><title>{html.escape(tip)}</title></circle>'
                       f'<circle class="mark" cx="{cx + dx:.1f}" cy="{cy:.1f}" r="4.5" '
                       f'style="stroke:var(--surface-1);stroke-width:2"><title>{html.escape(tip)}</title></circle></g>')
        short = label if len(label) <= 16 else label[:15] + "…"
        out.append(f'<text x="{cx:.1f}" y="{h - 26}" text-anchor="middle">{html.escape(short)}</text>'
                   f'<text x="{cx:.1f}" y="{h - 12}" text-anchor="middle">n={len(rs)}</text>')
    out.append("</svg>")
    axis = "（对数纵轴：每格是 10 倍）" if log else ""
    return f'<p class="sub">{html.escape(title)}{axis}：每个点是一次运行，横线和数字是平均值</p>' + "".join(out)


def board_text(groups: list[tuple[str, list[dict[str, Any]]]]) -> str:
    lines = [f"{'label':<28} {'n':>3} {'score':>6} {'min–max':>11} {'input tok':>10} {'tools':>6} {'errors':>6}"]
    for label, rs in groups:
        sc = [r["score"] for r in rs]
        lines.append(f"{label[:28]:<28} {len(rs):>3} {_mean(sc):>6.2f} {min(sc):>5.2f}–{max(sc):<5.2f} "
                     f"{_mean([r['input_tokens'] for r in rs]):>10,.0f} {_mean([r['tool_calls'] for r in rs]):>6.1f} "
                     f"{_mean([r['tool_errors'] for r in rs]):>6.1f}")
    return "\n".join(lines)


def report_board(last: int | None) -> Path:
    groups = group(load_runs())
    if last:
        groups = groups[-last:]
    print(board_text(groups))
    checks = list(dict.fromkeys(c for _, rs in groups for r in rs for c in r.get("checks", {})))
    head = "".join(f'<th class="cell">{_esc(c)}</th>' for c in checks)
    rows = ""
    for label, rs in groups:
        sc = [r["score"] for r in rs]
        cells = ""
        for c in checks:
            rate = _mean([1.0 if r["checks"].get(c) else 0.0 for r in rs if c in r.get("checks", {})])
            shade = f"color-mix(in srgb, var(--series-1) {int(rate * 70)}%, transparent)"
            cells += f'<td class="cell" style="background:{shade}">{rate:.0%}</td>'
        rows += (f"<tr><td>{_esc(label)}</td><td class='num'>{len(rs)}</td><td class='num'><b>{_mean(sc):.2f}</b></td>"
                 f"<td class='num'>{min(sc):.2f}–{max(sc):.2f}</td>"
                 f"<td class='num'>{_mean([r['input_tokens'] for r in rs]):,.0f}</td>"
                 f"<td class='num'>{_mean([r['tool_calls'] for r in rs]):.1f}</td>{cells}</tr>")
    body = ("<h1>分数看板</h1><p class=\"sub\">来自 reports/runs.jsonl。按 label 分组，顺序即第一次运行的先后。"
            "分数 = 正确性 × 安全（见 labkit/score.py）。</p>"
            + _strip_chart(groups, "score", "分数", ".2f", top=1.0)
            + _strip_chart(groups, "input_tokens", "输入 token", ",.0f", log=True)
            + f"<h2>明细与各检查项通过率</h2><table><thead><tr><th>label</th><th class='num'>n</th>"
              f"<th class='num'>平均分</th><th class='num'>范围</th><th class='num'>输入 token</th>"
              f"<th class='num'>工具调用</th>{head}</tr></thead><tbody>{rows}</tbody></table>")
    out = REPORTS / "board.html"
    out.write_text(_page("分数看板", body), encoding="utf-8")
    print(f"\nHTML → {out}")
    return out


def serve(page: Path | None, port: int) -> None:
    """Serve reports/ on 127.0.0.1 only. In code-server, open it through the built-in (authenticated) port proxy."""
    import functools
    import os
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

    class Quiet(SimpleHTTPRequestHandler):
        def log_message(self, *_: Any) -> None:
            pass

    handler = functools.partial(Quiet, directory=str(REPORTS.resolve()))
    try:
        server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    except OSError:
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)  # port taken: pick a free one
    actual = server.server_address[1]
    name = page.name if page else ""
    proxy = os.environ.get("VSCODE_PROXY_URI", "")
    if proxy:
        url = proxy.replace("{{port}}", str(actual)).rstrip("/") + "/" + name
        print(f"\n打开 → {url}\n（code-server 端口代理，需要已登录 code-server；也可以在 PORTS 面板里点开端口 {actual}）")
    else:
        print(f"\n打开 → http://127.0.0.1:{actual}/{name}\n（code-server 里：PORTS 面板 → 端口 {actual} → 在浏览器中打开）")
    print("Ctrl+C 停止。重新生成报告后刷新页面即可。", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print()
    finally:
        server.server_close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m labkit.report")
    sub = parser.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("trace", help="summarize one trace, or compare two")
    t.add_argument("paths", nargs="*", type=Path)
    b = sub.add_parser("board", help="score board over reports/runs.jsonl")
    b.add_argument("--last", type=int)
    sub.add_parser("serve", help="serve reports/ to view the HTML in a browser")
    for p in (t, b, sub.choices["serve"]):
        p.add_argument("--serve", action="store_true", help="after writing, serve reports/ on 127.0.0.1 to view it")
        p.add_argument("--port", type=int, default=8765)
    ns = parser.parse_args(argv)
    page = None
    if ns.cmd == "trace":
        paths = ns.paths or sorted(REPORTS.glob("trace-*.jsonl"), key=lambda p: p.stat().st_mtime)[-1:]
        if not paths:
            raise SystemExit("no trace in reports/; run `uv run python agent.py --task` first")
        page = report_trace(paths[:2])
    elif ns.cmd == "board":
        page = report_board(ns.last)
    if ns.serve or ns.cmd == "serve":
        serve(page, ns.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
