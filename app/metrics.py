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
from app.config import PRICE_TABLE, get_settings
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
# Cost telemetry (RR-100): estimates from list prices, numbers only
# --------------------------------------------------------------------------

_TOKEN_PRICES = (
    ("input_tokens", "input"), ("output_tokens", "output"),
    ("cache_read_tokens", "cache_read"), ("cache_write_tokens", "cache_write"),
)


def turn_cost_usd(tokens: dict[str, Any], model: str | None = None) -> float:
    """What one turn's token counts cost in US dollars at list price. An unknown model uses the default model's prices."""
    prices = PRICE_TABLE["llm_usd_per_million"]
    table = prices.get(model or "") or prices[PRICE_TABLE["default_model"]]
    return sum(int(tokens.get(field) or 0) * table[kind] for field, kind in _TOKEN_PRICES) / 1_000_000


def cache_read_share(tokens: dict[str, Any]) -> float | None:
    """Cache-read tokens as a share of all prompt tokens (fresh input, cache read, cache write); None when there are none."""
    total = sum(int(tokens.get(f) or 0) for f in ("input_tokens", "cache_read_tokens", "cache_write_tokens"))
    return round(int(tokens.get("cache_read_tokens") or 0) / total, 4) if total else None


def template_rate_inr(name: str) -> float:
    """The list rate in rupees for one outbound template, from ``templates.rate_for`` (RR-94), plus the optional BSP mark-up."""
    from app.channel import templates

    try:
        rate = templates.rate_for(str(name))
    except KeyError:  # not a known template: priced as a utility one
        rate = templates.CATEGORY_RATE_INR["utility"]
    return rate + get_settings().bsp_markup_inr


def service_rate_inr() -> float:
    """The rupee rate of one outbound service message once the monthly free allowance is used, plus the BSP mark-up."""
    return PRICE_TABLE["service_inr"] + get_settings().bsp_markup_inr


def _template_category(name: str | None) -> str:
    from app.channel import templates

    try:
        return templates.category_for(str(name))
    except KeyError:
        return "utility"


def _whatsapp_cost(conn: sqlite3.Connection, dealer: str | None) -> tuple[dict[str, Any], dict[int, float], dict[str, float]]:
    """Cost of every outbound message, oldest first: (summary, rupees per renewal, rupees per day).

    Templates use the category and rate from ``app.channel.templates`` (RR-94); session messages are service
    messages: the first 1,000 of each calendar month are free, the rest cost the service rate. Inbound is free.
    A message that failed is not charged.
    """
    sql = ("SELECT m.renewal_id, m.category, m.template_name, m.at FROM messages m JOIN renewals r ON r.id = m.renewal_id"
           " WHERE m.direction = 'out' AND m.status != 'failed'")
    params: list[Any] = []
    if dealer:
        sql += " AND r.dealer_code = ?"
        params.append(dealer)
    counts = {"marketing": 0, "utility": 0, "service": 0}
    per_renewal: dict[int, float] = {}
    per_day: dict[str, float] = {}
    used: dict[str, int] = {}
    free_total = 0
    total = 0.0
    free_cap = PRICE_TABLE["free_service_messages_per_month"]
    for row in conn.execute(sql + " ORDER BY m.at, m.id", params):
        at = clock.parse(row["at"])
        day = at.date().isoformat() if at else "unknown"
        if row["category"] == "template":
            category = _template_category(row["template_name"])
            counts[category] += 1
            cost = template_rate_inr(row["template_name"])
        else:
            counts["service"] += 1
            month = day[:7]
            if used.get(month, 0) < free_cap:
                used[month] = used.get(month, 0) + 1
                free_total += 1
                cost = 0.0
            else:
                cost = service_rate_inr()
        total += cost
        per_renewal[row["renewal_id"]] = per_renewal.get(row["renewal_id"], 0.0) + cost
        per_day[day] = per_day.get(day, 0.0) + cost
    summary = {"messages": counts, "free_service_messages": free_total, "total_inr": round(total, 4)}
    return summary, per_renewal, per_day


def cost_summary(conn: sqlite3.Connection, dealer: str | None = None) -> dict[str, Any]:
    """Cost per turn, per renewal, per day and per 1,000 conversations, from stored numbers only.

    LLM tokens come from the ``assistant_turn_cost`` audit rows (counts and ids, never text); WhatsApp from the
    ``messages`` rows. Everything is an estimate from list prices. The channel here is simulated: no message
    is really sent, so the WhatsApp figure is what the messages would cost.
    """
    settings = get_settings()
    rate = settings.usd_inr
    wa, wa_renewal, wa_day = _whatsapp_cost(conn, dealer)

    sql = ("SELECT a.renewal_id, a.at, a.detail FROM audit_log a JOIN renewals r ON r.id = a.renewal_id"
           " WHERE a.action = 'assistant_turn_cost'")
    params: list[Any] = []
    if dealer:
        sql += " AND r.dealer_code = ?"
        params.append(dealer)
    tokens = {field: 0 for field, _ in _TOKEN_PRICES}
    llm_renewal: dict[int, float] = {}
    llm_day: dict[str, float] = {}
    turns = 0
    llm_total = 0.0
    for row in conn.execute(sql + " ORDER BY a.id", params):
        detail = db.from_json(row["detail"], {})
        cost = turn_cost_usd(detail, detail.get("model"))
        for field in tokens:
            tokens[field] += int(detail.get(field) or 0)
        at = clock.parse(row["at"])
        day = at.date().isoformat() if at else "unknown"
        turns += 1
        llm_total += cost
        llm_renewal[row["renewal_id"]] = llm_renewal.get(row["renewal_id"], 0.0) + cost
        llm_day[day] = llm_day.get(day, 0.0) + cost

    split = {"model": 0, "rules": 0, "simulated": 0, "operator": 0}
    sql = ("SELECT m.answered_by, m.category, COUNT(*) AS n FROM messages m JOIN renewals r ON r.id = m.renewal_id"
           " WHERE m.direction = 'out'")
    if dealer:
        sql += " AND r.dealer_code = ?"
    for row in conn.execute(sql + " GROUP BY m.answered_by, m.category", [dealer] if dealer else []):
        if row["answered_by"] in ("model", "simulated", "operator"):
            split[row["answered_by"]] += row["n"]
        elif row["answered_by"] == "system":
            split["rules"] += row["n"]

    conv_sql = "SELECT COUNT(DISTINCT m.renewal_id) AS n FROM messages m JOIN renewals r ON r.id = m.renewal_id"
    conversations = conn.execute(conv_sql + (" WHERE r.dealer_code = ?" if dealer else ""), [dealer] if dealer else []).fetchone()["n"]

    def inr(usd: float, rupees: float) -> float:
        return round(usd * rate + rupees, 4)

    per_renewal = [
        {"renewal_id": rid, "llm_usd": round(llm_renewal.get(rid, 0.0), 6), "whatsapp_inr": round(wa_renewal.get(rid, 0.0), 4),
         "total_inr": inr(llm_renewal.get(rid, 0.0), wa_renewal.get(rid, 0.0))}
        for rid in sorted(set(llm_renewal) | set(wa_renewal))
    ]
    days = sorted(set(llm_day) | set(wa_day))
    per_day = [
        {"date": day, "llm_usd": round(llm_day.get(day, 0.0), 6), "whatsapp_inr": round(wa_day.get(day, 0.0), 4),
         "total_inr": inr(llm_day.get(day, 0.0), wa_day.get(day, 0.0))}
        for day in days
    ]
    total_inr = inr(llm_total, wa["total_inr"])
    return {
        "label": PRICE_TABLE["label"],
        "price_table": {"version": PRICE_TABLE["version"], "effective": PRICE_TABLE["effective"], "usd_inr": rate,
                        "bsp_markup_inr": settings.bsp_markup_inr},
        "simulated_channel": True,
        "llm": {"turns": turns, "total_usd": round(llm_total, 6), "tokens": tokens,
                "per_turn_usd": round(llm_total / turns, 6) if turns else None},
        "whatsapp": wa,
        "answered_by": split,
        "cache_read_share": cache_read_share(tokens),
        "conversations": conversations,
        "total_inr": total_inr,
        "per_1000_conversations_inr": round(total_inr / conversations * 1000, 2) if conversations else None,
        "per_renewal": per_renewal,
        "per_day": per_day,
    }
