"""The send pause on the console (RR-25; PRD 11, the pilot's stop conditions).

* ``GET  /api/console/pause``: is sending paused, by which conditions, with the evidence ids, and
  every earlier pause with its reviewer. Read only: it runs no check.
* ``POST /api/console/pause/incident``: a person reports a data incident, which pauses sending.
  ``{reported_by, note, renewal_ids?}``; the name and the note are required.
* ``POST /api/console/pause/resume``: a reviewed resume, ``{reviewer, note}``, both required.
  The only way a pause is lifted. 409 when nothing is paused.
* ``POST /api/console/pause/check``: run the stop-condition checks over the whole book now (the
  scheduler does this on every tick when it is on).

Like the rest of the console these routes are behind the access code when one is set
(``app.security.AccessGateMiddleware``). The rules are in ``app.engine.pause`` and
``app.engine.stopguard``; this module only reads and passes on.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app import db
from app.engine import pause, stopguard

router = APIRouter(prefix="/api/console/pause", tags=["console"])

NO_STORE = {"Cache-Control": "no-store"}
HISTORY_SHOWN = 10
RENEWALS_MAX = 50


def _required(value: str) -> str:
    text = pause.clean_text(value, len(str(value or "")))  # invisible characters (category Cf) do not count
    if not text:
        raise ValueError("This field is required.")
    return text


class IncidentBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reported_by: str = Field(max_length=pause.NAME_MAX)
    note: str = Field(max_length=pause.DETAIL_MAX)
    renewal_ids: list[int] = Field(default_factory=list, max_length=RENEWALS_MAX)

    @field_validator("reported_by", "note")
    @classmethod
    def _filled(cls, value: str) -> str:
        return _required(value)


class ResumeBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reviewer: str = Field(max_length=pause.NAME_MAX)
    note: str = Field(max_length=pause.NOTE_MAX)

    @field_validator("reviewer", "note")
    @classmethod
    def _filled(cls, value: str) -> str:
        return _required(value)


def banner(state: dict[str, Any] | None) -> str:
    """The banner's words: the conditions, then the evidence ids."""
    if state is None:
        return ""
    labels = pause.labels_of(state)
    text = f"Sending is paused: {labels}. Paused {state.get('paused_at') or 'at a time that could not be read'} by {state.get('paused_by') or ''}."
    keys = pause.evidence_keys(state)
    if keys:
        text += " Evidence: " + ", ".join(keys[:20]) + (f" and {len(keys) - 20} more" if len(keys) > 20 else "") + "."
    return text + " A reviewer must resume sending."


def _status(conn: Any) -> dict[str, Any]:
    state = pause.current(conn)
    return {
        "paused": state is not None,
        "pause": state,
        "banner": banner(state),
        "history": list(reversed(pause.history(conn)))[:HISTORY_SHOWN],
        "conditions": dict(pause.CONDITIONS),
    }


def _answer(conn: Any) -> JSONResponse:
    return JSONResponse(_status(conn), headers=NO_STORE)


@router.get("")
def pause_status() -> JSONResponse:
    conn = db.connect()
    try:
        return _answer(conn)
    finally:
        conn.close()


@router.post("/incident")
def report_incident(body: IncidentBody) -> JSONResponse:
    conn = db.connect()
    try:
        evidence = [{"table": "renewals", "id": rid, "renewal_id": rid} for rid in dict.fromkeys(body.renewal_ids)]
        with db.transaction(conn):
            pause.trigger(
                conn, "data_incident", detail=body.note, evidence=evidence, by=body.reported_by, actor="operator",
            )
        return _answer(conn)
    except pause.PauseError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    finally:
        conn.close()


@router.post("/resume")
def resume_sending(body: ResumeBody) -> JSONResponse:
    conn = db.connect()
    try:
        if pause.current(conn) is None:
            raise HTTPException(status_code=409, detail="Sending is not paused, so there is nothing to resume.")
        with db.transaction(conn):
            pause.resume(conn, reviewer=body.reviewer, note=body.note)
        return _answer(conn)
    except pause.PauseError as error:
        raise HTTPException(status_code=409 if pause.current(conn) is None else 422, detail=str(error)) from None
    finally:
        conn.close()


@router.post("/check")
def run_checks() -> JSONResponse:
    stopguard.tick()
    conn = db.connect()
    try:
        return _answer(conn)
    finally:
        conn.close()
