"""Read-only ranking and neutrality records for the console (RR-71, RR-72).

* ``GET /api/ranking/rules``: the approval record of the ranking rule file. Every version, its status,
  who drafted it, who approved it (name, role, time, digest) and which version is in force now.
* ``GET /api/ranking/neutrality?month=YYYY-MM``: the group-insurer share of policies issued against the cap,
  over the rolling 12 months (the cap measure, with ``alert`` near or over it), for this financial year to
  date and for one month (this month when none is given). Monitoring only.
* ``GET /api/ranking/log?month=YYYY-MM&renewal_id=&limit=``: the reason log, each showing of prices with
  the rule version and why each insurer was shown.
* ``GET /api/ranking/export?month=YYYY-MM``: the monthly export (``scripts/neutrality_export.py`` writes
  the same document to files and audits it; reading it here records nothing).

Behind the console's access gate like every ``/api/`` route. No route here changes anything.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query

from app import clock, db
from app.quotes import neutrality, ranking_rules

router = APIRouter(prefix="/api/ranking", tags=["ranking"])

LOG_MAX_LIMIT = 1000


def _month(month: str | None) -> str:
    """The month asked for (YYYY-MM), or this month; 400 when it is not a month."""
    if month is None:
        return neutrality.month_of(clock.now())
    try:
        start, _ = neutrality.parse_month(month)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return neutrality.month_of(start)


@router.get("/rules")
def rules() -> dict[str, Any]:
    """Who approved which version of the rule file, and which one orders insurers now."""
    return ranking_rules.approval_record()


@router.get("/neutrality")
def neutrality_share(month: str | None = None) -> dict[str, Any]:
    """The rolling 12-month group-insurer share (the cap measure), the financial-year view and one month."""
    chosen = _month(month)
    active = ranking_rules.active()
    conn = db.connect()
    try:
        return {
            "rolling_12_months": neutrality.running_share(conn),
            "financial_year_to_date": neutrality.financial_year_share(conn),
            "month": neutrality.month_share(conn, chosen),
            "group_insurer_codes": list(active.rules.group_insurer_codes),
            "next_best_non_group": active.rules.next_best_non_group,
            "rule_version": active.version,
            "regulation": neutrality.REGULATION,
        }
    finally:
        conn.close()


@router.get("/log")
def reason_log(
    month: str | None = None,
    renewal_id: int | None = None,
    limit: int = Query(200, ge=1, le=LOG_MAX_LIMIT),
) -> dict[str, Any]:
    """Each showing of prices in the month, with the rule version and why each insurer was shown."""
    chosen = _month(month)
    conn = db.connect()
    try:
        return {"month": chosen, "shown": neutrality.reason_log(conn, chosen, renewal_id=renewal_id, limit=limit)}
    finally:
        conn.close()


@router.get("/export")
def export(month: str | None = None) -> dict[str, Any]:
    """The monthly neutrality export as JSON (read only: the script is what files and audits it)."""
    chosen = _month(month)
    conn = db.connect()
    try:
        return neutrality.monthly_export(conn, chosen)
    finally:
        conn.close()
