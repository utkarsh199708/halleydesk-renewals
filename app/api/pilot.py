"""Synthetic pilot weekly report and its downloads.

Like every other console export, each CSV or HTML download adds an ``export_downloaded`` audit row.
The figures are synthetic and computed by ``app.pilot`` through ``app.metrics``; they are not a measurement.
"""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import HTMLResponse, Response

from app import pilot
from app.api.console import _audit_export

router = APIRouter(prefix="/api/console", tags=["pilot"])


def _report(week: str | None) -> dict:
    try:
        day = date.fromisoformat(week) if week else None
    except ValueError:
        raise HTTPException(status_code=422, detail="week must be a date like 2026-11-23") from None
    try:
        return pilot.weekly_report(day)
    except ValueError:
        raise HTTPException(status_code=422, detail="week is outside the dates the pilot report can cover") from None


WeekParam = Query(default=None, max_length=10, pattern=r"^\d{4}-\d{2}-\d{2}$")


@router.get("/pilot-weekly")
def pilot_weekly(week: str | None = WeekParam) -> dict:
    """Synthetic weekly treatment and hold-out results for the pilot console tab."""
    return _report(week)


@router.get("/pilot-weekly.csv")
def pilot_weekly_csv(week: str | None = WeekParam) -> Response:
    """The same rule-derived weekly figures as a spreadsheet-safe CSV download."""
    report = _report(week)
    _audit_export("pilot_weekly_csv", len(report["groups"]))
    return Response(
        pilot.to_csv(report),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="pilot-weekly-{report["week_start"]}.csv"'},
    )


@router.get("/pilot-weekly.html", response_class=HTMLResponse)
def pilot_weekly_html(week: str | None = WeekParam) -> HTMLResponse:
    """A standalone HTML copy of the synthetic weekly report."""
    report = _report(week)
    _audit_export("pilot_weekly_html", len(report["groups"]))
    return HTMLResponse(
        pilot.to_html(report),
        headers={"Content-Disposition": f'attachment; filename="pilot-weekly-{report["week_start"]}.html"'},
    )
