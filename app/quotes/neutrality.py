"""Neutrality controls (RR-72, P-03): group-insurer share, the reason log, next-best disclosure, the monthly export.

* **Next-best disclosure.** When an insurer of the broker's own group (``group_insurer_codes`` in
  the ranking rule file) leads a comparison (it is shown first, or it has the lowest premium of all
  that answered), the lowest premium from an insurer outside the group is shown too: marked with
  the reason ``next_best_non_group`` when it is already on the card, added at the end when it is
  not. ``next_best_non_group: false`` in the rule file turns this off. It never re-orders anything.
* **Group share.** The share of placements with group insurers, counted in policies issued (not
  premium), over a rolling 12 months, against ``group_share_cap_percent`` (25 by default), with a
  financial-year view and a per-month view for the report. Sample-history policies are left out.
  ``REGULATION`` says where the cap comes from; the reference is to be confirmed with compliance.
  Monitoring and alerting only: ``alert`` is set near or over the cap, and the product never
  changes what an owner is shown to meet it.
* **Reason log.** Each ``quotes_shown`` audit row joined to the ranking decision that produced the
  card (``app.quotes.ranking_rules`` decision log): the rule version, its approver and why each
  insurer was shown. A showing with no logged decision says so.
* **Monthly export.** ``monthly_export`` gathers all of it for one month; ``scripts/neutrality_export.py``
  writes it as JSON and CSV and audits ``neutrality_export_made``.

Nothing here holds an owner's name or mobile number.
"""

from __future__ import annotations

import sqlite3
from datetime import date, datetime, time, timedelta
from fractions import Fraction
from typing import Any

from app import clock, db
from app.models import parse_quote_id
from app.quotes import catalog, ranking_rules
from app.quotes.ranking_rules import Decision, Reason, Row

REGULATION = (
    "IRDAI (Insurance Brokers) Regulations 2018, Reg 37: business placed with insurers of the broker's own group "
    "is capped at 25% (regulation reference to confirm with compliance). Measured here as the share of policies "
    "issued (count, not premium) over a rolling 12 months, with a financial-year view; sample-history policies are "
    "left out. Placements are policies issued through this product only. Monitoring and alerting only: what owners "
    "are shown never changes to meet the cap."
)

PERIOD_ROLLING = "rolling 12 months"
PERIOD_FINANCIAL_YEAR = "financial year to date"
PERIOD_MONTH = "calendar month"
MEASURED_ON = "policies issued (count), not premium"

NEXT_BEST = Reason(
    "next_best_non_group",
    "the lowest premium from an insurer outside the broker's group, shown because a group insurer leads",
)

STATUS_NO_GROUP = "no group insurer named in the rule file"
STATUS_NO_PLACEMENTS = "no placements in this period"
STATUS_OVER = "over the cap"
STATUS_NEAR = "near the cap"
STATUS_WITHIN = "within the cap"


# --------------------------------------------------------------------------
# Next-best disclosure
# --------------------------------------------------------------------------


def disclose_next_best(decision: Decision) -> Decision:
    """The decision with the next-best non-group option marked (or added) when a group insurer leads."""
    rules = decision.rules.rules
    group = set(rules.group_insurer_codes)
    quotes = list(decision.quote_set.quotes)
    leads = False
    if group and decision.rows:
        lowest = min(ranking_rules._total(q) for q in quotes) if quotes else None
        cheapest = {q.insurer_code for q in quotes if ranking_rules._total(q) == lowest}
        leads = decision.rows[0].quote.insurer_code in group or bool(cheapest & group)
    outside = ranking_rules.by_price([q for q in quotes if q.insurer_code not in group])
    if not (leads and rules.next_best_non_group and outside):
        return decision.with_rows(
            list(decision.rows), group_insurer_leads=leads, next_best_non_group=None, next_best_added=False
        )
    best = outside[0]
    rows = list(decision.rows)
    added = all(row.quote.insurer_code != best.insurer_code for row in rows)
    if added:
        rows.append(Row(best, (NEXT_BEST,)))
    else:
        rows = [Row(row.quote, row.reasons + (NEXT_BEST,)) if row.quote.insurer_code == best.insurer_code else row
                for row in rows]
    return decision.with_rows(rows, group_insurer_leads=True, next_best_non_group=best.insurer_code, next_best_added=added)


# --------------------------------------------------------------------------
# Periods
# --------------------------------------------------------------------------


def parse_month(text: str) -> tuple[date, date]:
    """'2026-11' as (first day, first day of the next month).

    Raises ValueError for text that is not YYYY-MM, and for a month whose report cannot be worked out
    (its year-before lookup or the next month falls outside the calendar), so callers can refuse it.
    """
    parts = (text or "").strip().split("-")
    if len(parts) != 2 or len(parts[0]) != 4 or len(parts[1]) != 2 or not all(part.isdigit() for part in parts):
        raise ValueError(f"{text!r} is not a month; write it as YYYY-MM, for example 2026-11.")
    year, month = int(parts[0]), int(parts[1])
    if not 1 <= month <= 12:
        raise ValueError(f"{text!r} is not a month; write it as YYYY-MM, for example 2026-11.")
    try:
        start = date(year, month, 1)
        end = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)
        # Every report on the month looks a year back (rolling 12 months, the financial year): check now.
        _a_year_before(start)
        financial_year_start(start)
    except ValueError as error:
        raise ValueError(f"{text!r} is out of range; a report needs a month from 0002-01 to 9999-11.") from error
    return start, end


def month_of(moment: datetime | date) -> str:
    return f"{moment.year:04d}-{moment.month:02d}"


def previous_month(at: datetime | None = None) -> str:
    first = (at or clock.now()).date().replace(day=1)
    return month_of(first - timedelta(days=1))


def financial_year_start(at: datetime | date) -> date:
    """1 April of the Indian financial year that ``at`` falls in."""
    day = at.date() if isinstance(at, datetime) else at
    return date(day.year if day.month >= 4 else day.year - 1, 4, 1)


def _start_of(day: date) -> str:
    return clock.iso(datetime.combine(day, time(0, 0), tzinfo=clock.IST))


# --------------------------------------------------------------------------
# Placements and the group share
# --------------------------------------------------------------------------


def placements(conn: sqlite3.Connection, start: date, end: date, at: datetime | None = None) -> list[dict[str, Any]]:
    """Policies issued from ``start`` up to (not including) ``end``, oldest first.

    ``group_insurer`` follows the rule file in force at ``at`` (now by default). Policies of
    sample-history renewals are left out.
    """
    return _placements(conn, start, end, at)[0]


def _placements(conn: sqlite3.Connection, start: date, end: date, at: datetime | None) -> tuple[list[dict[str, Any]], int]:
    """(real placements in the period, number of sample-history policies left out)."""
    group = set(ranking_rules.active(at).rules.group_insurer_codes)
    low, high = clock.to_ist(datetime.combine(start, time(0, 0))), clock.to_ist(datetime.combine(end, time(0, 0)))
    found = []
    left_out = 0
    rows = conn.execute(
        "SELECT p.renewal_id, p.policy_number, p.policy, p.issued_at, r.is_sample_history FROM policies p"
        " JOIN renewals r ON r.id = p.renewal_id ORDER BY p.issued_at, p.id"
    )
    for row in rows:
        issued = clock.parse(row["issued_at"])
        if issued is None or not low <= issued < high:
            continue
        if row["is_sample_history"]:
            left_out += 1
            continue
        body = db.from_json(row["policy"], {})
        code = body.get("insurer_code", "")
        found.append({
            "renewal_id": row["renewal_id"],
            "policy_number": row["policy_number"],
            "insurer_code": code,
            "insurer_name": catalog.insurer_name(code),
            "premium": int((body.get("premium") or {}).get("total") or 0),
            "issued_at": clock.iso(issued),
            "group_insurer": code in group,
        })
    return found, left_out


def _percent(part: int, whole: int) -> float | None:
    """The share rounded to one decimal, for display only: the status uses ``cap_status`` on the exact counts."""
    return round(100.0 * part / whole, 1) if whole else None


def _exact(percent: float | int) -> Fraction:
    """A cap or warning percent from the rule file as an exact fraction (33.3 is 333/10, not a float)."""
    return Fraction(str(percent))


def cap_status(group: int, total: int, cap_percent: float, warn_percent: float) -> str:
    """Over, near or within, judged on the exact share ``group / total``, never on a rounded figure.

    Over means above the cap (a share equal to the cap is not over); near means at or above the
    warning. ``total`` must be above 0.
    """
    exact = Fraction(100 * group, total)
    if exact > _exact(cap_percent):
        return STATUS_OVER
    if exact >= _exact(warn_percent):
        return STATUS_NEAR
    return STATUS_WITHIN


def shown_percent(group: int, total: int, cap_percent: float, warn_percent: float) -> str:
    """The share as text, rounded for display but never onto the other side of the cap or the warning.

    126 of 503 is 25.0497%: '25.0' would read as at the cap, so it is shown as '25.05'.
    """
    exact = Fraction(100 * group, total)
    for places in range(1, 7):
        text = f"{float(exact):.{places}f}"
        rounded = Fraction(text)
        if (rounded > _exact(cap_percent)) == (exact > _exact(cap_percent)) and (
                rounded >= _exact(warn_percent)) == (exact >= _exact(warn_percent)):
            return text
    return f"{group}/{total} x 100"


def _alert(
    status: str, group: int, total: int, cap: float, warn: float, period: str
) -> dict[str, Any] | None:
    """The alert for a near or over status, in plain words with the exact counts; None otherwise."""
    if status not in (STATUS_NEAR, STATUS_OVER):
        return None
    level = "over" if status == STATUS_OVER else "near"
    return {
        "level": level,
        "message": (
            f"Group insurers hold {group} of {total} policies issued "
            f"({shown_percent(group, total, cap, warn)}%, {period}), "
            f"{'above' if level == 'over' else 'at or close to'} the {cap:g}% cap. Monitoring only: nothing "
            "shown to owners changes. Compliance should review."
        ),
    }


def share(
    conn: sqlite3.Connection, start: date, end: date, at: datetime | None = None, period: str = PERIOD_MONTH
) -> dict[str, Any]:
    """The group share of policies issued from ``start`` up to (not including) ``end``, against the cap in force.

    The cap counts policies, not premium; the premium figures are for information only.
    """
    active = ranking_rules.active(at)
    rules = active.rules
    rows, left_out = _placements(conn, start, end, at)
    group_rows = [row for row in rows if row["group_insurer"]]
    count_share = _percent(len(group_rows), len(rows))
    if not rules.group_insurer_codes:
        status = STATUS_NO_GROUP
    elif not rows:
        status = STATUS_NO_PLACEMENTS
    else:
        status = cap_status(len(group_rows), len(rows), rules.group_share_cap_percent, rules.group_share_warn_percent)
    return {
        "period": period,
        "from": start.isoformat(),
        "to": (end - timedelta(days=1)).isoformat(),
        "placements": len(rows),
        "group_placements": len(group_rows),
        "count_share_percent": count_share,
        "sample_history_left_out": left_out,
        "premium_total_for_information": sum(row["premium"] for row in rows),
        "group_premium_for_information": sum(row["premium"] for row in group_rows),
        "cap_percent": rules.group_share_cap_percent,
        "warn_percent": rules.group_share_warn_percent,
        "status": status,
        "alert": _alert(
            status, len(group_rows), len(rows), rules.group_share_cap_percent, rules.group_share_warn_percent, period
        ),
        "measured_on": MEASURED_ON,
        "group_insurer_codes": list(rules.group_insurer_codes),
        "rule_version": active.version,
        "regulation": REGULATION,
    }


def _a_year_before(day: date) -> date:
    try:
        return day.replace(year=day.year - 1)
    except ValueError:  # 29 February
        return day.replace(year=day.year - 1, day=28)


def running_share(conn: sqlite3.Connection, at: datetime | None = None) -> dict[str, Any]:
    """The cap measure: the rolling 12 months that end on the day of ``at`` (today by default), inclusive."""
    moment = clock.to_ist(at) if at is not None else clock.now()
    today = moment.date()
    return share(conn, _a_year_before(today) + timedelta(days=1), today + timedelta(days=1), moment, PERIOD_ROLLING)


def financial_year_share(conn: sqlite3.Connection, at: datetime | None = None) -> dict[str, Any]:
    """The report view: from 1 April of this financial year to the day of ``at`` inclusive."""
    moment = clock.to_ist(at) if at is not None else clock.now()
    return share(conn, financial_year_start(moment), moment.date() + timedelta(days=1), moment, PERIOD_FINANCIAL_YEAR)


def month_share(conn: sqlite3.Connection, month: str) -> dict[str, Any]:
    """The share for one calendar month (YYYY-MM)."""
    start, end = parse_month(month)
    return share(conn, start, end, _period_end(end), PERIOD_MONTH)


def _period_end(end: date) -> datetime:
    """The last moment of a period, or now when the period has not ended yet."""
    last = datetime.combine(end, time(0, 0), tzinfo=clock.IST) - timedelta(seconds=1)
    return min(last, clock.now())


# --------------------------------------------------------------------------
# The reason log
# --------------------------------------------------------------------------


def _card_codes(conn: sqlite3.Connection, renewal_id: int, quote_set_id: int, at: str) -> list[str] | None:
    """The insurers on the last prices card of this quote set sent up to ``at``, read from its Choose rows."""
    rows = conn.execute(
        "SELECT body FROM messages WHERE renewal_id = ? AND direction = 'out' AND kind = 'list' AND at <= ?"
        " ORDER BY id DESC LIMIT 20",
        (renewal_id, at),
    ).fetchall()
    for row in rows:
        ids = [str(item.get("id", "")) for item in db.from_json(row["body"], {}).get("rows", [])]
        parsed = [parse_quote_id(item[len("choose:"):]) for item in ids if item.startswith("choose:")]
        parsed = [item for item in parsed if item is not None]
        if parsed and all(set_id == quote_set_id for set_id, _ in parsed):
            return [code for _, code in parsed]
    return None


def _same_moment(first: str | None, second: str | None) -> bool:
    return bool(first and second) and clock.iso(clock.parse(first)) == clock.iso(clock.parse(second))


def reason_log(
    conn: sqlite3.Connection, month: str, *, renewal_id: int | None = None, limit: int | None = None
) -> list[dict[str, Any]]:
    """Every showing of prices in the month (audit ``quotes_shown``), with the rule version and the reasons.

    The decision is the latest logged one for the same renewal and quote set (made for a quote set
    created at the same moment, so an id reused after a demo reset never matches) at or before the
    showing, and with the same insurers as the card when the card can be read.
    """
    start, end = parse_month(month)
    sql = "SELECT id, at, renewal_id, detail FROM audit_log WHERE action = 'quotes_shown' AND at >= ? AND at < ?"
    params: list[Any] = [_start_of(start), _start_of(end)]
    if renewal_id is not None:
        sql += " AND renewal_id = ?"
        params.append(renewal_id)
    sql += " ORDER BY id"
    if limit is not None:
        sql += " LIMIT ?"
        params.append(int(limit))
    events = conn.execute(sql, params).fetchall()
    if not events:
        return []

    set_ids = sorted({db.from_json(row["detail"], {}).get("quote_set_id") for row in events} - {None})
    created: dict[int, str] = {}
    if set_ids:
        marks = ",".join("?" for _ in set_ids)
        for row in conn.execute(f"SELECT id, created_at FROM quote_sets WHERE id IN ({marks})", set_ids):
            created[row["id"]] = row["created_at"]
    decisions: dict[tuple[Any, Any], list[dict[str, Any]]] = {}
    for line in ranking_rules.read_log():
        decisions.setdefault((line.get("renewal_id"), line.get("quote_set_id")), []).append(line)

    found = []
    for event in events:
        detail = db.from_json(event["detail"], {})
        set_id = detail.get("quote_set_id")
        on_card = _card_codes(conn, event["renewal_id"], set_id, event["at"]) if set_id is not None else None
        moment = clock.parse(event["at"])
        candidates = [
            line for line in decisions.get((event["renewal_id"], set_id), [])
            if _same_moment(line.get("quote_set_created_at"), created.get(set_id))
            and clock.parse(line.get("at")) is not None and clock.parse(line["at"]) <= moment
        ]
        if on_card is not None:
            candidates = [line for line in candidates if [row["insurer_code"] for row in line.get("shown", [])] == on_card]
        decision = candidates[-1] if candidates else None
        found.append({
            "at": event["at"],
            "renewal_id": event["renewal_id"],
            "quote_set_id": set_id,
            "via": detail.get("via"),
            "repriced_from": detail.get("repriced_from"),
            "shown_on_card": on_card,
            "decision_logged": decision is not None,
            "purpose": decision.get("purpose") if decision else None,
            "rule_version": decision.get("rule_version") if decision else None,
            "rule_sha256": decision.get("rule_sha256") if decision else None,
            "rules_approved": decision.get("rules_approved") if decision else None,
            "approved_by": decision.get("approved_by") if decision else None,
            "current_insurer_code": decision.get("current_insurer_code") if decision else None,
            "group_insurer_leads": decision.get("group_insurer_leads") if decision else None,
            "next_best_non_group": decision.get("next_best_non_group") if decision else None,
            "next_best_added": decision.get("next_best_added") if decision else None,
            "shown": decision.get("shown", []) if decision else [],
        })
    return found


# --------------------------------------------------------------------------
# The monthly export
# --------------------------------------------------------------------------


def monthly_export(conn: sqlite3.Connection, month: str) -> dict[str, Any]:
    """Everything an auditor needs for one month: the rule file, the shares, placements and the reason log."""
    start, end = parse_month(month)
    until = _period_end(end)
    book = ranking_rules.approval_record(until)
    decisions = [
        line for line in ranking_rules.read_log()
        if (stamp := clock.parse(line.get("at"))) is not None and start <= stamp.date() < end
    ]
    try:
        broker = ranking_rules.load().broker
    except ranking_rules.RankingRulesError:
        broker = None
    return {
        "month": month_of(start),
        "from": start.isoformat(),
        "to": (end - timedelta(days=1)).isoformat(),
        "generated_at": clock.iso(),
        "broker": broker,
        "regulation": REGULATION,
        "rules": book,
        "month_share": month_share(conn, month),
        "rolling_12_months_share": running_share(conn, until),
        "financial_year_share": financial_year_share(conn, until),
        "placements": placements(conn, start, end, until),
        "shown": reason_log(conn, month),
        "decisions_logged": len(decisions),
        "notes": [
            "Placements are policies issued through this product; sample-history policies are left out.",
            "The cap counts policies over a rolling 12 months; the financial-year and month views are for the report.",
            "Monitoring and alerting only: nothing shown to owners changes to meet the cap.",
            "Shown: every time the prices card was sent, with the rule version and why each insurer was on it.",
            "Demo: sample data, no real customers or policies.",
        ],
    }


CSV_COLUMNS = (
    "month", "at", "renewal_id", "quote_set_id", "via", "rule_version", "rules_approved", "approved_by",
    "position", "insurer_code", "insurer_name", "premium", "group_insurer", "reasons",
    "group_insurer_leads", "next_best_non_group",
)


def csv_rows(export: dict[str, Any]) -> list[dict[str, Any]]:
    """One row per insurer shown per showing, for a spreadsheet."""
    rows = []
    for event in export["shown"]:
        common = {
            "month": export["month"], "at": event["at"], "renewal_id": event["renewal_id"],
            "quote_set_id": event["quote_set_id"], "via": event["via"],
            "rule_version": "" if event["rule_version"] is None else event["rule_version"],
            "rules_approved": {True: "yes", False: "no"}.get(event["rules_approved"], ""),
            "approved_by": event["approved_by"] or "",
            "group_insurer_leads": {True: "yes", False: "no"}.get(event["group_insurer_leads"], ""),
            "next_best_non_group": event["next_best_non_group"] or "",
        }
        if event["shown"]:
            for item in event["shown"]:
                rows.append({
                    **common, "position": item["position"], "insurer_code": item["insurer_code"],
                    "insurer_name": item["insurer_name"], "premium": item["premium"],
                    "group_insurer": "yes" if item.get("group_insurer") else "no",
                    "reasons": ";".join(reason["code"] for reason in item["reasons"]),
                })
        else:
            for position, code in enumerate(event["shown_on_card"] or [], start=1):
                rows.append({
                    **common, "position": position, "insurer_code": code, "insurer_name": catalog.insurer_name(code),
                    "premium": "", "group_insurer": "", "reasons": "no decision logged",
                })
    return rows
