"""The four pilot measures, treated against hold-out (PRD section 15).

1. Completion rate. 2. Time from first reminder to renewal. 3. Handoff rate with reasons.
4. Cost per renewal, from placeholder inputs only. Every rate comes with its denominator, and a
group smaller than ``min_group_size`` is flagged ``too_few_to_read``.
"""

from __future__ import annotations

import sqlite3
from datetime import date, datetime
from typing import Any

from app import metrics
from app.pilot import holdout

GROUPS = ("treated", "holdout")


def _in_scope(row: sqlite3.Row, cfg: dict[str, Any], until: date | None) -> bool:
    dealers = cfg.get("pilot_dealer_codes") or []
    if dealers and row["dealer_code"] not in dealers:
        return False
    return True


def _group_result(cfg: dict[str, Any], ids: list[int], marks: dict, reasons: dict) -> dict[str, Any]:
    cohort = len(ids)
    done_ids = [i for i in ids if "policy_issued" in marks.get(i, {})]
    spans = []
    for i in done_ids:
        start, end = marks[i].get("reminder_sent"), marks[i]["policy_issued"]
        if start is not None:
            spans.append(max(0.0, (end - start).total_seconds()) / 86400)
    handed = {i: reasons[i] for i in ids if i in reasons}
    counts: dict[str, int] = {}
    for items in handed.values():
        for reason in items:
            counts[reason] = counts.get(reason, 0) + 1
    mid, top = metrics.median(spans), metrics.percentile(spans, 90)
    return {
        "cohort": cohort,
        "too_few_to_read": cohort < int(cfg["min_group_size"]),
        "completed": len(done_ids),
        "completion_rate": metrics._rate(len(done_ids), cohort),
        "time_to_renewal_days": {
            "median": None if mid is None else round(mid, 2),
            "p90": None if top is None else round(top, 2),
            "count": len(spans),
        },
        "handoffs": {"count": len(handed), "of": cohort, "rate": metrics._rate(len(handed), cohort),
                     "reasons": dict(sorted(counts.items()))},
    }


def _cost(cfg: dict[str, Any], name: str, result: dict[str, Any]) -> dict[str, Any]:
    inputs = cfg.get("cost_inputs") or {}
    done = result["completed"]
    rate = inputs.get("staff_cost_per_minute", 0)
    if name == "treated":
        total = inputs.get("platform_cost_total", 0) + result["handoffs"]["count"] * inputs.get("staff_minutes_per_handoff", 0) * rate
    else:
        total = done * inputs.get("holdout_staff_minutes_per_renewal", 0) * rate
    return {"value": round(total / done, 2) if done else None, "of": done, "placeholder": True,
            "note": "Placeholder inputs from the config file, not a real cost."}


def compute(conn: sqlite3.Connection, cfg: dict[str, Any], until: date | None = None) -> dict[str, Any]:
    """The measures for each group, over renewals in scope (optionally with events up to ``until``)."""
    share, salt = float(cfg["holdout_share"]), str(cfg["holdout_salt"])
    ids: dict[str, list[int]] = {name: [] for name in GROUPS}
    for row in conn.execute("SELECT id, v2_renewal_id, dealer_code FROM renewals ORDER BY id"):
        if _in_scope(row, cfg, until):
            ids[holdout.group(row["v2_renewal_id"], share, salt)].append(row["id"])
    marks = metrics.funnel_marks(conn)
    reasons = metrics.handoff_reasons(conn)
    if until is not None:
        marks = {rid: {k: v for k, v in found.items() if v.date() <= until} for rid, found in marks.items()}
    result = {name: _group_result(cfg, ids[name], marks, reasons) for name in GROUPS}
    for name in GROUPS:
        result[name]["cost_per_renewal"] = _cost(cfg, name, result[name])
    return result
