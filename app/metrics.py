"""Funnel and turnaround figures for the operations console (PRD section 6, FR-40, FR-41).

Every figure is computed from ``audit_log`` (joined to ``renewals`` for dealer, expiry and
current insurer). Nothing here is typed in by hand and nothing is stored: each call reads the
rows again. All functions take ``conn`` and only read.

The six marks of a renewal are the first audit row of each funnel action:

    T0 reminder_sent, T1 owner_replied, T2 quotes_shown,
    T3 insurer_chosen, T4 payment_confirmed, T5 policy_issued.

Engaged TAT is T5 minus T1 (the headline). Renewal TAT is T5 minus T0. Durations are whole seconds.
"""

from __future__ import annotations

import math
import sqlite3
import statistics
from datetime import date, datetime
from typing import Any, Sequence

from app import clock, db
from app.db import from_json
from app.audit import FUNNEL_ACTIONS

MARKS: tuple[tuple[str, str, str], ...] = (
    ("T0", "reminder_sent", "Reminder sent"),
    ("T1", "owner_replied", "First reply"),
    ("T2", "quotes_shown", "Quotes shown"),
    ("T3", "insurer_chosen", "Insurer chosen"),
    ("T4", "payment_confirmed", "Payment confirmed"),
    ("T5", "policy_issued", "Policy issued"),
)
"""The six marks: (name, audit action, label on the console)."""

FUNNEL_STAGES: tuple[tuple[str, str, str], ...] = (
    ("sent", "reminder_sent", "Reminder sent"),
    ("replied", "owner_replied", "Replied"),
    ("quote_viewed", "quotes_shown", "Quote viewed"),
    ("chosen", "insurer_chosen", "Insurer chosen"),
    ("paid", "payment_confirmed", "Paid"),
    ("issued", "policy_issued", "Policy issued"),
)
"""The six funnel stages: (key, audit action, label)."""

STAGES: tuple[tuple[str, str, str, str], ...] = (
    ("reminder_to_reply", "T0", "T1", "Reminder to reply"),
    ("reply_to_choice", "T1", "T3", "Reply to choice"),
    ("choice_to_payment", "T3", "T4", "Choice to payment"),
    ("payment_to_issue", "T4", "T5", "Payment to issue"),
)
"""The four stage bars: (key, from mark, to mark, label)."""

_ACTION_OF = {name: action for name, action, _ in MARKS}


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------


def median(values: Sequence[float]) -> float | None:
    """The median of a list (the mean of the middle two for an even count); None for an empty list."""
    return statistics.median(values) if values else None


def percentile(values: Sequence[float], percent: float) -> float | None:
    """The nearest-rank percentile: the value at rank ceil(percent/100 * n) of the sorted list."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(percent / 100 * len(ordered)))
    return ordered[min(rank, len(ordered)) - 1]


def _rate(part: int, whole: int) -> float | None:
    """``part / whole`` rounded to four places; None when there is no whole."""
    return round(part / whole, 4) if whole else None


def _seconds(start: datetime | None, end: datetime | None) -> int | None:
    """Whole seconds from ``start`` to ``end`` (never below zero); None if either is missing."""
    if start is None or end is None:
        return None
    return max(0, int(round((end - start).total_seconds())))


def _summary(values: Sequence[float]) -> dict[str, Any]:
    """Median, 90th percentile (nearest rank) and count of a list of seconds."""
    mid, top = median(values), percentile(values, 90)
    return {
        "median": None if mid is None else round(mid),
        "p90": None if top is None else round(top),
        "count": len(values),
    }


def _marks(conn: sqlite3.Connection, dealer: str | None = None, renewal_id: int | None = None) -> dict[int, dict[str, datetime]]:
    """For each renewal, the time of the first audit row of each funnel action: ``{renewal: {action: at}}``."""
    sql = (
        "SELECT a.renewal_id, a.action, a.at FROM audit_log a JOIN renewals r ON r.id = a.renewal_id"
        f" WHERE a.action IN ({', '.join('?' for _ in FUNNEL_ACTIONS)})"
    )
    params: list[Any] = list(FUNNEL_ACTIONS)
    if dealer:
        sql += " AND r.dealer_code = ?"
        params.append(dealer)
    if renewal_id is not None:
        sql += " AND a.renewal_id = ?"
        params.append(renewal_id)
    result: dict[int, dict[str, datetime]] = {}
    for row in conn.execute(sql + " ORDER BY a.id", params):
        at = clock.parse(row["at"])
        found = result.setdefault(row["renewal_id"], {})
        if at is not None and (row["action"] not in found or at < found[row["action"]]):
            found[row["action"]] = at
    return result


def _durations(marks: dict[int, dict[str, datetime]], start: str, end: str) -> list[int]:
    """Seconds from mark ``start`` to mark ``end`` for every renewal that has both."""
    first, last = _ACTION_OF[start], _ACTION_OF[end]
    found = (_seconds(item.get(first), item.get(last)) for item in marks.values())
    return [seconds for seconds in found if seconds is not None]


# --------------------------------------------------------------------------
# Funnel and turnaround time
# --------------------------------------------------------------------------


def funnel(conn: sqlite3.Connection, dealer: str | None = None) -> dict[str, Any]:
    """The six stage counts with step rates (FR-40).

    A stage counts each renewal once, however many audit rows it has. ``stages`` is a list of
    ``{key, action, label, count, rate_from_previous, rate_from_start}``; the rates are
    fractions between 0 and 1, or None when the earlier stage is empty. ``counts`` is the
    same counts by key.
    """
    marks = _marks(conn, dealer)
    stages: list[dict[str, Any]] = []
    previous: int | None = None
    first: int | None = None
    for key, action, label in FUNNEL_STAGES:
        count = sum(1 for item in marks.values() if action in item)
        if first is None:
            first = count
        stages.append(
            {
                "key": key,
                "action": action,
                "label": label,
                "count": count,
                "rate_from_previous": None if previous is None else _rate(count, previous),
                "rate_from_start": _rate(count, first),
            }
        )
        previous = count
    return {"dealer": dealer, "stages": stages, "counts": {item["key"]: item["count"] for item in stages}}


def tat(conn: sqlite3.Connection, dealer: str | None = None) -> dict[str, Any]:
    """Turnaround times (FR-41), all in seconds unless the name says days.

    * ``engaged``: T5 minus T1; ``renewal``: T5 minus T0. Each has ``median``, ``p90`` (nearest
      rank) and ``count``; ``renewal`` also has ``median_days`` and ``p90_days``.
    * ``stages``: the four stage medians (T0-T1, T1-T3, T3-T4, T4-T5), each with ``count``.
    * ``completion_rate``: issued divided by reminded. ``renewed_before_expiry``: of the issued
      renewals, the share issued on or before the policy's end date.
    """
    marks = _marks(conn, dealer)
    engaged = _summary(_durations(marks, "T1", "T5"))
    renewal = _summary(_durations(marks, "T0", "T5"))
    for name in ("median", "p90"):
        seconds = renewal[name]
        renewal[f"{name}_days"] = None if seconds is None else round(seconds / 86400, 2)

    stages = []
    for key, start, end, label in STAGES:
        values = _durations(marks, start, end)
        mid = median(values)
        stages.append(
            {"key": key, "label": label, "from": start, "to": end,
             "median": None if mid is None else round(mid), "count": len(values)}
        )

    reminded = sum(1 for item in marks.values() if "reminder_sent" in item)
    issued_ids = [renewal_id for renewal_id, item in marks.items() if "policy_issued" in item]
    expiry = _expiry_dates(conn, issued_ids)
    on_time = sum(
        1 for renewal_id in issued_ids
        if renewal_id in expiry and marks[renewal_id]["policy_issued"].date() <= expiry[renewal_id]
    )
    return {
        "dealer": dealer,
        "engaged": engaged,
        "renewal": renewal,
        "stages": stages,
        "reminded": reminded,
        "issued": len(issued_ids),
        "completion_rate": _rate(len(issued_ids), reminded),
        "renewed_before_expiry": _rate(on_time, len(issued_ids)),
        "renewed_before_expiry_count": on_time,
    }


def _expiry_dates(conn: sqlite3.Connection, renewal_ids: Sequence[int]) -> dict[int, Any]:
    """The policy end date of each renewal, as a date."""
    found: dict[int, Any] = {}
    for start in range(0, len(renewal_ids), 500):
        chunk = list(renewal_ids[start:start + 500])
        marks = ", ".join("?" for _ in chunk)
        for row in conn.execute(f"SELECT id, expiry_date FROM renewals WHERE id IN ({marks})", chunk):
            found[row["id"]] = date.fromisoformat(row["expiry_date"][:10])
    return found


def timeline(conn: sqlite3.Connection, renewal_id: int) -> list[dict[str, Any]]:
    """The six marks of one renewal, always six, in order.

    Each is ``{name, action, label, at, reached, seconds_from_reminder}``; ``at`` is None and
    ``reached`` False for a mark not yet made.
    """
    found = _marks(conn, renewal_id=renewal_id).get(renewal_id, {})
    start = found.get("reminder_sent")
    return [
        {
            "name": name,
            "action": action,
            "label": label,
            "at": clock.iso(found[action]) if action in found else None,
            "reached": action in found,
            "seconds_from_reminder": _seconds(start, found.get(action)),
        }
        for name, action, label in MARKS
    ]


def live_renewal(conn: sqlite3.Connection) -> dict[str, Any] | None:
    """The renewal behind the pinned "This renewal" strip (FR-57), or None.

    It is the renewal of the latest ``reminder_sent`` row whose actor is ``operator``, counted
    only after the last ``demo_reset`` row (any row when there is none). Returns the renewal's
    name and vehicle, its six marks, and, once the policy is issued, ``reminder_to_policy_seconds``
    (T5 minus T0) and ``reply_to_policy_seconds`` (T5 minus T1).
    """
    reset = conn.execute("SELECT MAX(id) FROM audit_log WHERE action = 'demo_reset'").fetchone()[0] or 0
    row = conn.execute(
        "SELECT renewal_id FROM audit_log WHERE action = 'reminder_sent' AND actor = 'operator'"
        " AND id > ? AND renewal_id IS NOT NULL ORDER BY id DESC LIMIT 1",
        (reset,),
    ).fetchone()
    if row is None:
        return None
    renewal_id = row["renewal_id"]
    renewal = conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal_id,)).fetchone()
    if renewal is None:
        return None
    marks = timeline(conn, renewal_id)
    by_name = {item["name"]: clock.parse(item["at"]) for item in marks}
    vehicle = db.from_json(renewal["record"], {}).get("vehicle", {})
    issued = by_name["T5"] is not None
    return {
        "renewal_id": renewal_id,
        "owner_name": renewal["owner_name"],
        "vehicle": f"{vehicle.get('make', '')} {vehicle.get('model', '')}".strip(),
        "registration": vehicle.get("registration_number", ""),
        "state": renewal["state"],
        "marks": marks,
        "marks_reached": sum(1 for item in marks if item["reached"]),
        "started_at": marks[0]["at"],
        "issued": issued,
        "reminder_to_policy_seconds": _seconds(by_name["T0"], by_name["T5"]) if issued else None,
        "reply_to_policy_seconds": _seconds(by_name["T1"], by_name["T5"]) if issued else None,
    }


# --------------------------------------------------------------------------
# Needs a person, dealers, insurers
# --------------------------------------------------------------------------


def _taken_over(conn: sqlite3.Connection, renewal_id: int, handoff_at: str | None) -> bool:
    """Has a person acted on this handoff yet (taken over or replied since it was raised)?"""
    found = conn.execute(
        "SELECT 1 FROM audit_log WHERE renewal_id = ? AND action IN ('operator_takeover', 'operator_reply')"
        " AND at >= ? LIMIT 1",
        (renewal_id, handoff_at or ""),
    ).fetchone()
    return found is not None


def needs_person(conn: sqlite3.Connection, dealer: str | None = None) -> list[dict[str, Any]]:
    """Open handoffs, oldest first, with the reason and how long each has waited (FR-42)."""
    sql = "SELECT * FROM renewals WHERE handoff_at IS NOT NULL"
    params: list[Any] = []
    if dealer:
        sql += " AND dealer_code = ?"
        params.append(dealer)
    rows = []
    for row in conn.execute(sql, params):
        since = clock.parse(row["handoff_at"])
        if since is not None:
            rows.append((since, row))
    now = clock.now()
    return [
        {
            "renewal_id": row["id"],
            "owner_name": row["owner_name"],
            "dealer_code": row["dealer_code"],
            "state": row["state"],
            "reason": row["handoff_reason"] or "A person is needed",
            "summary": row["handoff_summary"],
            "handled_by": row["handled_by"],
            "taken_over": _taken_over(conn, row["id"], row["handoff_at"]),
            "since": clock.iso(since),
            "wait_seconds": max(0, int((now - since).total_seconds())),
        }
        for since, row in sorted(rows, key=lambda pair: (pair[0], pair[1]["id"]))
    ]


def dealer_table(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """One row per dealer: due, sent, issued, completion rate, median Engaged TAT, open handoffs, opt-outs (FR-45)."""
    marks = _marks(conn)
    dealers: dict[str, dict[str, Any]] = {}
    for row in conn.execute("SELECT * FROM renewals ORDER BY id"):
        entry = dealers.get(row["dealer_code"])
        if entry is None:
            info = db.from_json(row["record"], {}).get("dealer", {})
            entry = dealers[row["dealer_code"]] = {
                "dealer_code": row["dealer_code"],
                "dealer_name": info.get("dealer_name", row["dealer_code"]),
                "city": info.get("city"),
                "brand_tier": info.get("brand_tier"),
                "luxury": info.get("brand_tier") == "luxury",
                "due": 0, "sent": 0, "issued": 0, "open_handoffs": 0, "opt_outs": 0, "_engaged": [],
            }
        entry["due"] += 1
        found = marks.get(row["id"], {})
        entry["sent"] += "reminder_sent" in found
        entry["issued"] += "policy_issued" in found
        entry["open_handoffs"] += row["handoff_at"] is not None
        entry["opt_outs"] += row["opted_out_at"] is not None
        seconds = _seconds(found.get("owner_replied"), found.get("policy_issued"))
        if seconds is not None:
            entry["_engaged"].append(seconds)
    table = []
    for code in sorted(dealers):
        entry = dealers[code]
        values = entry.pop("_engaged")
        mid = median(values)
        entry["completion_rate"] = _rate(entry["issued"], entry["sent"])
        entry["median_engaged_seconds"] = None if mid is None else round(mid)
        table.append(entry)
    return table


def insurer_mix(conn: sqlite3.Connection, dealer: str | None = None) -> dict[str, Any]:
    """Which insurers owners chose, and how often they stayed with the current one (FR-45).

    Each renewal counts once, by its latest ``insurer_chosen`` row. ``stayed`` is the share of
    choices that were the insurer already on the policy.
    """
    from app.quotes import catalog

    sql = (
        "SELECT a.renewal_id, a.detail FROM audit_log a JOIN renewals r ON r.id = a.renewal_id"
        " WHERE a.action = 'insurer_chosen'"
    )
    params: list[Any] = []
    if dealer:
        sql += " AND r.dealer_code = ?"
        params.append(dealer)
    latest: dict[int, dict[str, Any]] = {}
    for row in conn.execute(sql + " ORDER BY a.id", params):
        latest[row["renewal_id"]] = db.from_json(row["detail"], {})
    counts: dict[str, int] = {}
    stayed = 0
    for detail in latest.values():
        code = str(detail.get("insurer_code") or "unknown")
        counts[code] = counts.get(code, 0) + 1
        stayed += code == detail.get("current_insurer_code")
    total = len(latest)
    rows = [
        {"insurer_code": code, "insurer_name": catalog.insurer_name(code), "count": count, "share": _rate(count, total)}
        for code, count in sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))
    ]
    return {
        "dealer": dealer,
        "total": total,
        "rows": rows,
        "stayed": {"count": stayed, "share": _rate(stayed, total)},
    }


MONEY_LABEL = "Demo data: sample renewals and simulated payments. No real money."


def money_timing(conn: sqlite3.Connection, dealer: str | None = None) -> dict[str, Any]:
    """The money-and-timing tiles (FR-48), all read from existing rows, nothing typed in.

    * ``renewed_amount``: rupees of payments with status ``paid``.
    * ``pending_amount``: rupees of payments with status ``pending`` (a link sent, not yet paid).
    * ``median_days_to_renew``: median of first reminder to policy issued, in days (None until one is issued).
    * ``renewed_before_expiry``: share of issued renewals issued on or before the policy end date (None until one is issued).
    """
    sql = "SELECT p.status, SUM(p.amount) AS total FROM payments p JOIN renewals r ON r.id = p.renewal_id"
    params: list[Any] = []
    if dealer:
        sql += " WHERE r.dealer_code = ?"
        params.append(dealer)
    totals = {row["status"]: int(row["total"] or 0) for row in conn.execute(sql + " GROUP BY p.status", params)}
    figures = tat(conn, dealer)
    days = figures["renewal"]["median_days"]
    return {
        "dealer": dealer,
        "renewed_amount": totals.get("paid", 0),
        "pending_amount": totals.get("pending", 0),
        "median_days_to_renew": days,
        "renewed_before_expiry": figures["renewed_before_expiry"],
        "issued": figures["issued"],
        "currency": "INR",
        "label": MONEY_LABEL,
    }


# --------------------------------------------------------------------------
# RR-24 pilot helpers (additive, read only)
# --------------------------------------------------------------------------


def funnel_marks(conn: sqlite3.Connection, renewal_ids: Sequence[int] | None = None) -> dict[int, dict[str, datetime]]:
    """First time of each funnel action per renewal, optionally limited to some renewals."""
    marks = _marks(conn)
    if renewal_ids is None:
        return marks
    wanted = set(renewal_ids)
    return {rid: found for rid, found in marks.items() if rid in wanted}


def handoff_reasons(conn: sqlite3.Connection) -> dict[int, list[str]]:
    """Every handoff reason raised per renewal, from the audit trail (``handoff_raised`` rows)."""
    found: dict[int, list[str]] = {}
    for row in conn.execute("SELECT renewal_id, detail FROM audit_log WHERE action = 'handoff_raised' AND renewal_id IS NOT NULL ORDER BY id"):
        detail = from_json(row["detail"], {}) if row["detail"] else {}
        found.setdefault(row["renewal_id"], []).append(str(detail.get("reason") or "A person is needed"))
    return found
