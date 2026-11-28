"""The queue for reminders that quiet hours held back (PRD 4.2, FR-4): the table ``reminder_queue``.

A row is one reminder that was due inside quiet hours. It is ``queued`` until quiet hours end; then
it is ``sent`` (with the message id) or ``dropped`` (with the reason in ``outcome``). At most one
row per renewal is ``queued`` at a time. The row holds the step number, not the words: the message
is written when it goes out, so "in 29 days" is true on the morning it is read.

A queued reminder is dropped, not sent, when something happened in the conversation after it was
queued: the owner opted out, paid, chose an insurer or replied, or a person took the conversation
over. That is read from the audit trail (rows after ``audit_mark``), so an opt-out that was taken
back with START before the morning still counts. The reminder gate is asked again as well.

The table is also where the scheduler writes down a due reminder it could not send (a channel
refusal, a record it could not read): a ``dropped`` row. That day of the schedule is then dealt
with, so the next tick does not try again; the step is tried on the next day of the schedule, and
a reminder an owner asked for is tried again the next day (``app.scheduler.due``). There is no
retry worker. A send refused because a stop condition pauses sending is not written here at all:
it waits (``app.scheduler.tick``).

Every function takes ``conn`` and never commits. ``reminder_queued`` and ``reminder_dropped`` are
the two audit actions written here; a reminder that goes out is audited by the send path.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from typing import Any, Mapping

from app import audit, clock
from app.config import get_settings

QUEUED, SENT, DROPPED = "queued", "sent", "dropped"
ACTION_QUEUED = "reminder_queued"
ACTION_DROPPED = "reminder_dropped"

OPTED_OUT_SINCE = "The owner opted out after this reminder was queued"
PAID_SINCE = "The owner paid after this reminder was queued"
CHOSEN_SINCE = "The owner has chosen an insurer since this reminder was queued"
PERSON_SINCE = "A person took the conversation over after this reminder was queued"
REPLIED_SINCE = "The owner replied after this reminder was queued"
STEP_SENT_SINCE = "That step was sent after this reminder was queued"

# What ends a queued reminder, strongest first: the first one found in the audit trail is the reason.
_SINCE: tuple[tuple[str, tuple[str, ...]], ...] = (
    (OPTED_OUT_SINCE, ("opted_out",)),
    (PAID_SINCE, ("payment_confirmed",)),
    (CHOSEN_SINCE, ("insurer_chosen",)),
    (PERSON_SINCE, ("handoff_raised", "operator_takeover", "operator_reply")),
    (REPLIED_SINCE, ("message_in", "owner_replied")),
)


def _row(row: Any) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


def get(conn: sqlite3.Connection, queue_id: int) -> dict[str, Any] | None:
    """One queue row, or None."""
    return _row(conn.execute("SELECT * FROM reminder_queue WHERE id = ?", (queue_id,)).fetchone())


def waiting(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Every reminder that is still queued, in the order it was queued."""
    rows = conn.execute("SELECT * FROM reminder_queue WHERE status = ? ORDER BY id", (QUEUED,)).fetchall()
    return [dict(row) for row in rows]


def waiting_for(conn: sqlite3.Connection, renewal_id: int) -> dict[str, Any] | None:
    """The reminder queued for this renewal, or None."""
    return _row(
        conn.execute("SELECT * FROM reminder_queue WHERE renewal_id = ? AND status = ?", (renewal_id, QUEUED)).fetchone()
    )


def _touched(row: Any) -> datetime | None:
    """When a queue row was last acted on: when it was sent or dropped, else when it was queued."""
    moments = [moment for moment in (clock.parse(row["queued_at"]), clock.parse(row["done_at"])) if moment is not None]
    return max(moments) if moments else None


def last_queued(conn: sqlite3.Connection) -> dict[int, datetime]:
    """For each renewal, when a reminder was last queued for it, or a queued one sent or dropped."""
    found: dict[int, datetime] = {}
    for row in conn.execute("SELECT renewal_id, queued_at, done_at FROM reminder_queue ORDER BY id"):
        moment = _touched(row)
        if moment is not None:
            found[int(row["renewal_id"])] = moment  # a later row replaces an earlier one
    return found


def last_queued_for(conn: sqlite3.Connection, renewal_id: int) -> datetime | None:
    """When a reminder was last queued for this renewal, or a queued one sent or dropped; or None."""
    row = conn.execute(
        "SELECT queued_at, done_at FROM reminder_queue WHERE renewal_id = ? ORDER BY id DESC LIMIT 1", (renewal_id,)
    ).fetchone()
    return _touched(row) if row is not None else None


def hold(
    conn: sqlite3.Connection, renewal: Mapping[str, Any], step: int, *, by: str, reason: str, now: datetime | None = None
) -> dict[str, Any]:
    """Queue this step until quiet hours end. ``by`` is ``scheduler`` or ``operator`` (the console's button).

    Audited as ``reminder_queued`` with ``{step, release_at, reason, by}``. The caller has checked
    that nothing is queued for this renewal yet and that quiet hours are the only thing in the way.
    """
    now = clock.to_ist(now) if now is not None else clock.now()
    release = get_settings().quiet_hours_end(now) or now
    renewal_id = int(renewal["id"])
    detail = {"step": int(step), "release_at": clock.iso(release), "reason": reason, "by": by}
    mark = audit.record(conn, renewal_id, "operator" if by == "operator" else "system", ACTION_QUEUED, detail)
    cursor = conn.execute(
        "INSERT INTO reminder_queue (renewal_id, step, status, held_reason, queued_by, queued_at, release_at, audit_mark)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (renewal_id, int(step), QUEUED, reason, by, clock.iso(now), clock.iso(release), mark),
    )
    return get(conn, int(cursor.lastrowid)) or {}


def postpone(conn: sqlite3.Connection, queue_id: int, release: datetime) -> None:
    """Quiet hours are on again before the queue was released: it now waits for their next end."""
    conn.execute(
        "UPDATE reminder_queue SET release_at = ? WHERE id = ? AND status = ?", (clock.iso(release), queue_id, QUEUED)
    )


def happened_since(conn: sqlite3.Connection, queued: Mapping[str, Any]) -> str | None:
    """Why a queued reminder must not go out, read from what the audit trail gained after it was queued; or None."""
    rows = conn.execute(
        "SELECT DISTINCT action FROM audit_log WHERE renewal_id = ? AND id > ?",
        (queued["renewal_id"], queued["audit_mark"]),
    ).fetchall()
    seen = {row["action"] for row in rows}
    for reason, marks in _SINCE:
        if seen.intersection(marks):
            return reason
    return None


def mark_sent(conn: sqlite3.Connection, queue_id: int, message_id: int | None, now: datetime | None = None) -> None:
    """The queued reminder went out as this message."""
    conn.execute(
        "UPDATE reminder_queue SET status = ?, message_id = ?, done_at = ? WHERE id = ?",
        (SENT, message_id, clock.iso(now), queue_id),
    )


def drop(conn: sqlite3.Connection, queued: Mapping[str, Any], reason: str, now: datetime | None = None) -> None:
    """The queued reminder is not sent. Audited as ``reminder_dropped`` with ``{step, queue_id, reason}``."""
    reason = " ".join(str(reason or "Dropped").split())[:300]
    conn.execute(
        "UPDATE reminder_queue SET status = ?, outcome = ?, done_at = ? WHERE id = ?",
        (DROPPED, reason, clock.iso(now), queued["id"]),
    )
    audit.record(
        conn, int(queued["renewal_id"]), "system", ACTION_DROPPED,
        {"step": int(queued["step"]), "queue_id": int(queued["id"]), "reason": reason},
    )


def record_dropped(
    conn: sqlite3.Connection, renewal_id: int, step: int, reason: str, now: datetime | None = None
) -> dict[str, Any]:
    """Write down a due reminder that could not be sent and was never queued. That day is then dealt with."""
    now = clock.to_ist(now) if now is not None else clock.now()
    reason = " ".join(str(reason or "Dropped").split())[:300]
    cursor = conn.execute(
        "INSERT INTO reminder_queue (renewal_id, step, status, held_reason, queued_by, queued_at, release_at, done_at,"
        " outcome) VALUES (?, ?, ?, ?, 'scheduler', ?, ?, ?, ?)",
        (renewal_id, int(step), DROPPED, reason, clock.iso(now), clock.iso(now), clock.iso(now), reason),
    )
    queue_id = int(cursor.lastrowid)
    audit.record(conn, renewal_id, "system", ACTION_DROPPED, {"step": int(step), "queue_id": queue_id, "reason": reason})
    return get(conn, queue_id) or {}
