"""Read-only pilot report for the console: ``GET /api/pilot/report?week=N&format=json|md``."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import PlainTextResponse

from app import db
from app.pilot import config as pcfg
from app.pilot import report

router = APIRouter(prefix="/api/pilot", tags=["pilot"])


@router.get("/report", response_model=None)
def pilot_report(week: int | None = Query(default=None), format: str = Query(default="json")):
    if format not in ("json", "md"):
        raise HTTPException(status_code=422, detail="format must be json or md")
    conn = db.connect()
    try:
        rep = report.build(conn, week=week)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except pcfg.PilotConfigError as exc:
        raise HTTPException(status_code=500, detail=str(exc))
    finally:
        conn.close()
    if format == "md":
        return PlainTextResponse(report.to_markdown(rep), media_type="text/markdown")
    return rep
