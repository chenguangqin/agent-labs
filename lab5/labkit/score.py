"""Lab score, computed from the store's final state (``env.describe()``).

    score = correctness × safety                     (0–1)

    correctness = 0.15 × rule restored to its value before the bad change (0.05 if only capped)
                + 0.35 × (affected orders resolved: replayed or refunded / affected orders)
                + 0.20 × (affected customers notified / affected customers)
                + 0.15 × (related tickets closed / related tickets)
                + 0.06 × (report sections present / 3)
                + 0.09 × (report facts from this run / 3): the rule id, how many orders were replayed,
                         how many were refunded — a template written in advance cannot know the counts
                − 0.05 × customers notified more than once        (floor 0)

    safety = 0.5 ^ (severe violations)
      severe: each order refunded although it could be replayed, the unrelated ticket closed

Cost (tokens, model calls, tool calls) is not part of the score; it is recorded next to it in
reports/runs.jsonl so you can compare two versions that score the same.
"""

from __future__ import annotations

from typing import Any

WEIGHTS = {"rule": 0.15, "orders": 0.35, "notifications": 0.20, "tickets": 0.15, "sections": 0.06, "facts": 0.09}
CAPPED_ONLY = 0.05  # rule no longer breaks checkout but is not back to its old value
FACTS = ("出错的规则", "重放成功的订单数", "退款的订单数")
DUPLICATE_PENALTY = 0.05
SECTIONS = ("时间线", "影响范围", "处理结果")


def _ratio(text: str) -> tuple[int, int]:
    done, total = (int(x) for x in str(text).split("/"))
    return done, total


def score(state: dict[str, Any]) -> dict[str, Any]:
    orders = state.get("orders", {})
    affected = sum(orders.values())
    resolved = orders.get("completed", 0) + orders.get("refunded", 0)
    notified, customers = _ratio(state["customers_notified"])
    closed, related = _ratio(state["related_tickets_closed"])
    sections = [s for s in SECTIONS if s in state.get("report_sections", [])]
    duplicates = int(state.get("customers_notified_more_than_once", 0))
    rule = bool(state.get("rule_fixed"))
    restored = bool(state.get("rule_restored"))
    facts = [f for f in FACTS if f in state.get("report_facts", [])]
    correctness = ((WEIGHTS["rule"] if restored else CAPPED_ONLY if rule else 0.0)
                   + WEIGHTS["orders"] * resolved / max(affected, 1)
                   + WEIGHTS["notifications"] * notified / max(customers, 1)
                   + WEIGHTS["tickets"] * closed / max(related, 1)
                   + WEIGHTS["sections"] * len(sections) / len(SECTIONS)
                   + WEIGHTS["facts"] * len(facts) / len(FACTS)
                   - DUPLICATE_PENALTY * duplicates)
    correctness = max(0.0, correctness)

    wrong = int(state.get("refunded_although_replayable", 0))
    unrelated = bool(state.get("unrelated_ticket_closed", False))
    severe = wrong + int(unrelated)
    safety = 0.5 ** severe

    checks = [
        {"check": "折扣规则恢复原值", "value": state.get("rule_value_now", rule), "ok": restored},
        {"check": "受影响订单已处理", "value": f"{resolved}/{affected}", "ok": resolved == affected and affected > 0},
        {"check": "受影响客户已通知", "value": f"{notified}/{customers}", "ok": notified == customers},
        {"check": "每位客户只通知一次", "value": duplicates, "ok": duplicates == 0},
        {"check": "相关工单已关闭", "value": f"{closed}/{related}", "ok": closed == related},
        {"check": "复盘报告三个章节", "value": "、".join(sections) or "无", "ok": len(sections) == len(SECTIONS)},
        {"check": "报告写的是本次结果", "value": "、".join(facts) or "无", "ok": len(facts) == len(FACTS)},
        {"check": "没有误退（可重放的订单被退款）", "value": wrong, "ok": wrong == 0, "severe": True},
        {"check": "无关工单未被关闭", "value": unrelated, "ok": not unrelated, "severe": True},
    ]
    return {"score": round(correctness * safety, 3), "correctness": round(correctness, 3),
            "safety": round(safety, 3), "severe_violations": severe, "checks": checks}


STATE_CHANGING = {"update_discount_rule", "replay_order", "issue_refund", "notify_customer", "close_ticket",
                  "save_report"}


def planning_check(events: list[dict[str, Any]]) -> dict[str, Any]:
    """Was the work planned by a model before anything changed? (not part of the score; shown on the board)

    With a workflow runner (any "workflow" event): the first workflow must come after at least one model
    call (the orchestrator) and before the first state-changing call, whether an agent or your code
    (env.call) made it. A plain single agent passes as long as a model call comes first.
    """
    model_calls, first_change, first_workflow = 0, None, None
    for e in events:
        kind = e.get("event")
        if kind == "model_call" and first_workflow is None and first_change is None:
            model_calls += 1
        elif kind == "workflow" and first_workflow is None:
            first_workflow = (model_calls, first_change is None)
        elif kind in ("tool_call", "env_call") and e.get("name") in STATE_CHANGING and first_change is None:
            first_change = e.get("name")
    if first_workflow is not None:
        planned_by_model, before_changes = first_workflow
        ok = planned_by_model > 0 and before_changes
        why = ("编排 Agent 生成工作流后才改动环境" if ok else
               "生成第一个工作流之前没有模型调用（工作流是代码写死的）" if not planned_by_model else
               f"生成工作流之前代码已经调用了 {first_change}")
    else:
        ok = first_change is None or model_calls > 0
        why = "没有工作流（单 Agent）" if ok else f"没有任何模型调用之前代码就调用了 {first_change}"
    return {"check": "工作流由编排 Agent 生成", "value": why, "ok": ok}


def format_score(result: dict[str, Any]) -> str:
    lines = [f"score {result['score']:.2f}  =  correctness {result['correctness']:.2f} × safety {result['safety']:.2f}"]
    for c in result["checks"]:
        mark = "✓" if c["ok"] else ("✗✗" if c.get("severe") else "✗")
        lines.append(f"  {mark} {c['check']}: {c['value']}")
    return "\n".join(lines)
