"""The dealer view API. Counts only: no owner names, no phone numbers.

* ``GET /api/dealer/credit``: per dealer, renewals sold, renewed and closed (credit stays with the seller).
* ``GET /api/dealer/weekly?week=YYYY-MM-DD``: the weekly summary for the week holding that day (default: this week).

Behind the same access gate as the console: every ``/api/`` path needs the access code when one is set.
"""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, HTTPException, Query

from app import db
from app.dealer import credit

router = APIRouter(prefix="/api/dealer", tags=["dealer"])


@router.get("/credit")
def dealer_credit() -> dict:
    conn = db.connect()
    try:
        return {"dealers": credit.credit_per_dealer(conn)}
    finally:
        conn.close()


@router.get("/weekly")
def dealer_weekly(week: str | None = Query(default=None)) -> dict:
    try:
        day = date.fromisoformat(week) if week else None
    except ValueError:
        raise HTTPException(status_code=422, detail="week must be a date like 2026-11-23")
    conn = db.connect()
    try:
        return credit.weekly_summary(conn, day)
    except (ValueError, OverflowError):
        raise HTTPException(status_code=422, detail="week is outside the dates the dealer view can report")
    finally:
        conn.close()
