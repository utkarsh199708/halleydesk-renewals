"""Grievances on the console (RR-75): the open list with days left, and resolve or note a ticket.

* ``GET  /api/console/grievances``       open tickets (``?include_resolved=true`` adds closed ones), with the officer.
* ``POST /api/console/grievances/{id}``  ``{"status": "open"|"resolved", "note": "..."}``.

Behind the console access code like every other route. Mobile numbers are masked.
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Path, Request
from pydantic import BaseModel, ConfigDict, Field

from app import db, hd_events
from app.api.console import SQLITE_MAX_INT, _acting_role, mask_mobile
from app.channel import grievance_line
from app.engine import grievance

router = APIRouter(prefix="/api/console", tags=["console"])


class GrievanceUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["open", "resolved"] | None = None
    note: str | None = Field(default=None, max_length=500)


def _public(item: dict) -> dict:
    return {**item, "mobile": mask_mobile(item.get("mobile"))}


@router.get("/grievances")
def list_grievances(include_resolved: bool = False) -> dict:
    conn = db.connect()
    try:
        items = grievance.list_grievances(conn, include_resolved=include_resolved)
    finally:
        conn.close()
    return {
        "grievances": [_public(item) for item in items],
        "officer": grievance_line.officer(),
        "response_days": grievance.SLA_DAYS,
        "bima_bharosa_url": grievance_line.BIMA_BHAROSA_URL,
    }


@router.post("/grievances/{grievance_id}")
def update_grievance(
    grievance_id: Annotated[int, Path(ge=1, le=SQLITE_MAX_INT)], body: GrievanceUpdate, request: Request
) -> dict:
    conn = db.connect()
    try:
        with db.transaction(conn), hd_events.acting_as(_acting_role(request)):  # X-10: the signed-in role
            try:
                found = grievance.update_grievance(conn, grievance_id, status=body.status, note=body.note)
            except grievance.GrievanceConflict as error:
                raise HTTPException(status_code=409, detail=str(error)) from error
            if not found:
                raise HTTPException(status_code=404, detail="There is no such grievance.")
        return _public(grievance.get_grievance(conn, grievance_id) or {})
    finally:
        conn.close()
