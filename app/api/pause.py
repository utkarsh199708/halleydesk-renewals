"""The send pause on the console (RR-25; PRD 11 stop conditions).

* ``GET  /api/pause``: is sending paused, since when, why (each stop condition with its evidence
  ids), and the latest reviews.
* ``POST /api/pause/incident`` ``{reported_by, note}``: a person reports a data incident; sending
  pauses at once.
* ``POST /api/pause/resume`` ``{reviewer, note}``: the review is done; sending resumes. 400 without a
  reviewer or a note, 409 when nothing is paused.
* ``POST /api/pause/check``: run the stop-condition checks over the whole book now.

Every route is behind the console access code (``app.security.AccessGateMiddleware``), like the
rest of the console API. The rules are in ``app.engine.stopguard`` and ``app.engine.pause``; this
module only reads and writes through them.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app import db
from app.engine import pause, stopguard

router = APIRouter(prefix="/api/pause", tags=["pause"])

NO_STORE = {"Cache-Control": "no-store"}


def status(conn: Any) -> dict[str, Any]:
    """What the console banner shows."""
    current = pause.current(conn)
    return {
        "paused": current is not None,
        "since": (current or {}).get("since"),
        "triggers": list((current or {}).get("triggers", [])),
        "conditions": pause.conditions(current),
        "evidence": pause.evidence(current),
        "reason": pause.refusal_reason(current) if current is not None else None,
        "reviews": pause.reviews(conn),
    }


async def _fields(request: Request, *names: str) -> dict[str, str]:
    """The named text fields of a JSON body; anything missing or not text is empty."""
    try:
        data = await request.json()
    except Exception:
        data = {}
    data = data if isinstance(data, dict) else {}
    return {name: data[name] if isinstance(data.get(name), str) else "" for name in names}


def _answer(body: dict[str, Any], status_code: int = 200) -> JSONResponse:
    return JSONResponse(body, status_code=status_code, headers=NO_STORE)


@router.get("")
def read_pause() -> JSONResponse:
    conn = db.connect()
    try:
        return _answer(status(conn))
    finally:
        conn.close()


@router.post("/incident")
async def report_incident(request: Request) -> JSONResponse:
    fields = await _fields(request, "reported_by", "note")
    conn = db.connect()
    try:
        try:
            with db.transaction(conn):
                stopguard.report_incident(conn, fields["reported_by"], fields["note"])
        except pause.PauseError as error:
            return _answer({"detail": str(error)}, 400)
        return _answer(status(conn))
    finally:
        conn.close()


@router.post("/resume")
async def resume(request: Request) -> JSONResponse:
    fields = await _fields(request, "reviewer", "note")
    conn = db.connect()
    try:
        try:
            with db.transaction(conn):
                if not pause.is_paused(conn):
                    return _answer({"detail": "Sending is not paused."}, 409)
                pause.resume(conn, fields["reviewer"], fields["note"])
        except pause.PauseError as error:
            return _answer({"detail": str(error)}, 400)
        return _answer(status(conn))
    finally:
        conn.close()


@router.post("/check")
def run_check() -> JSONResponse:
    conn = db.connect()
    try:
        with db.transaction(conn):
            stopguard.check(conn)
        return _answer(status(conn))
    finally:
        conn.close()
