"""The owner's phone, as the simulator serves it (PRD 4.4, D-3).

* ``GET  /api/sim/conversations``: who the phone can pretend to be (the cast first).
* ``GET  /api/sim/conversations/{id}/messages?after=<message id>``: the chat, newest part only when polled.
* ``POST /api/sim/conversations/{id}/inbound``: the owner types or taps; the reply messages come back.

The conversation id is the renewal id. Typed text is never turned into a tap:
the kind of an inbound message is what the phone page says the owner did, and a
tap must carry the id of what was tapped.
"""

from __future__ import annotations

import importlib
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app import audit, clock, db, seed
from app.channel.templates import mask_registration
from app.models import MAX_OWNER_TEXT, InboundMessage

router = APIRouter(prefix="/api/sim", tags=["simulator"])

RESET_HEADER = "X-Demo-Reset"  # which demo reset the data comes from, so the phone notices a reset at once

ENGINE_MODULE = "app.engine.conversation"
ENGINE_MISSING = "The conversation engine is not available yet, so the simulator cannot answer. Please try again later."


class InboundBody(BaseModel):
    """What the phone page posts: ``{kind, text, id}``."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["text", "button", "list"] = "text"
    text: str = Field(default="", max_length=MAX_OWNER_TEXT)
    id: str | None = Field(default=None, max_length=200)


def _message_dict(row: Any) -> dict[str, Any]:
    """One ``messages`` row as the phone and console read it."""
    return {
        "id": row["id"],
        "renewal_id": row["renewal_id"],
        "direction": row["direction"],
        "kind": row["kind"],
        "category": row["category"],
        "body": db.from_json(row["body"], {}),
        "answered_by": row["answered_by"],
        "answered_by_kind": audit.AnsweredBy.reply(row["answered_by"], row["direction"]),
        "template_name": row["template_name"],
        "tool_calls": db.from_json(row["tool_calls"], []),
        "sources": db.from_json(row["sources"], []),
        "status": row["status"],
        "at": row["at"],
    }


def _reset_mark(conn: Any) -> str:
    """Which demo reset the data comes from: the id and time of the newest ``demo_reset`` audit row,
    and how many times this process has built the demo.

    A reset empties the audit log, so its row can get the same id as last time, and two quick
    resets can share a second; the count tells those apart. After a restart the count starts
    again, which costs the phone one redraw of an unchanged chat.
    """
    row = conn.execute(
        "SELECT id, at FROM audit_log WHERE action = 'demo_reset' ORDER BY id DESC LIMIT 1"
    ).fetchone()
    stored = f"{row['id']}@{row['at']}" if row is not None else "0"
    return f"{seed.builds()}:{stored}"


def _require_renewal(conn: Any, renewal_id: int) -> Any:
    row = conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="There is no such conversation.")
    return row


@router.get("/conversations")
def conversations() -> list[dict[str, Any]]:
    """Every conversation for the owner switcher: the named cast first, then the sample history rows.

    Each row includes ``message_count`` so the phone can open on a conversation that already
    has content (RR-191: no empty primary screen on first open).
    """
    conn = db.connect()
    try:
        rows = conn.execute(
            """
            SELECT r.*,
                   (SELECT COUNT(*) FROM messages m WHERE m.renewal_id = r.id) AS message_count
            FROM renewals r
            ORDER BY r.is_sample_history, r.id
            """
        ).fetchall()
    finally:
        conn.close()
    now = clock.now()
    result = []
    for row in rows:
        record = db.from_json(row["record"], {})
        vehicle = record.get("vehicle", {})
        window = clock.parse(row["window_expires_at"])
        result.append(
            {
                "id": row["id"],
                "owner_first_name": row["owner_first_name"],
                "owner_name": row["owner_name"],
                "vehicle": f"{vehicle.get('make', '')} {vehicle.get('model', '')}".strip(),
                "registration": mask_registration(vehicle.get("registration_number", "")),
                "state": row["state"],
                "window_open": window is not None and window > now,
                "is_sample_history": bool(row["is_sample_history"]),
                "message_count": int(row["message_count"] or 0),
            }
        )
    return result


@router.get("/conversations/{renewal_id}/messages")
def messages(renewal_id: int, response: Response, after: int = Query(0, ge=0)) -> list[dict[str, Any]]:
    """The messages of one conversation with an id greater than ``after``, oldest first.

    The ``X-Demo-Reset`` header names the demo reset the data comes from; it changes with
    every reset, so a phone polling ``after=<last id>`` sees a reset on its next poll.
    """
    conn = db.connect()
    try:
        _require_renewal(conn, renewal_id)
        rows = conn.execute(
            "SELECT * FROM messages WHERE renewal_id = ? AND id > ? ORDER BY id", (renewal_id, after)
        ).fetchall()
        response.headers[RESET_HEADER] = _reset_mark(conn)
    finally:
        conn.close()
    return [_message_dict(row) for row in rows]


def _engine_handler() -> Any:
    """``handle_inbound`` from the engine, imported now rather than at start-up; None while there is no engine."""
    try:
        module = importlib.import_module(ENGINE_MODULE)
    except ModuleNotFoundError as error:
        if error.name and (ENGINE_MODULE == error.name or ENGINE_MODULE.startswith(error.name + ".")):
            return None
        raise
    return getattr(module, "handle_inbound", None)


@router.post("/conversations/{renewal_id}/inbound")
async def inbound(renewal_id: int, body: InboundBody) -> list[dict[str, Any]]:
    """Pass the owner's message to the engine and return the messages it sent back."""
    if body.kind == "text" and not body.text.strip():
        raise HTTPException(status_code=422, detail="Please type a message first.")
    try:
        message = InboundMessage(kind=body.kind, text=body.text, id=body.id)
    except ValidationError:
        raise HTTPException(
            status_code=422,
            detail="A tap needs the id of what was tapped, and typed text carries no id.",
        ) from None

    conn = db.connect()
    try:
        _require_renewal(conn, renewal_id)
    finally:
        conn.close()

    handler = _engine_handler()
    if handler is None:
        raise HTTPException(status_code=503, detail=ENGINE_MISSING)
    return list(await handler(renewal_id, message))
