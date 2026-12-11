"""The queue for reminders that quiet hours held back (PRD 4.2, FR-4): the table ``reminder_queue``.

A row is one reminder that was due inside quiet hours. It is ``queued`` until quiet hours end; then
it is ``sent`` (with the message id) or ``dropped`` (with the reason in ``outcome``). At most one
row per renewal is ``queued`` at a time. The row holds the step number, not the words: the message
is written when it goes out, so "in 29 days" is true on the morning it is read.

A queued reminder is dropped, not sent, when something happened in the conversation after it was
queued: the owner opted out, paid, chose an insurer or replied, or a person took the conversation
over. That is read from the audit trail (rows after ``audit_mark``), so an opt-out that was taken
back with START before the morning still counts. The reminder gate is asked again as well.

A reminder the channel refused for a passing reason (RR-334: the channel raised, the Cloud API
could not be reached, its rate limit; ``app.channel.refusals``) is not the day's answer. It is
kept here as a ``queued`` row waiting for a retry (``retry_later``): ``held_reason`` begins with
``RETRY_PREFIX``, ``release_at`` is when it is tried again (RENEWALS_SEND_RETRY_MINUTES after the
first failure, each later wait twice the one before), and the ``reminder_retry`` audit row its
``audit_mark`` points at holds how many tries it has had. The tick releases it, through the same
gate as any queued reminder, once its time has come and quiet hours are not on. After
RENEWALS_SEND_RETRY_MAX_TRIES tries in all it is dropped with its last reason. A reminder quiet
hours held back that meets a passing refusal when it is released is kept for a retry the same way.

The table is also where the scheduler writes down a due reminder it could not send for good (a
refusal by rule, a retry past its cap, a record it could not read): a ``dropped`` row. That day
of the schedule is then dealt with, so the next tick does not try again; the step is tried on the
next day of the schedule, and a reminder an owner asked for is tried again the next day
(``app.scheduler.due``). A send refused because a stop condition pauses sending is not written
here at all: it waits (``app.scheduler.tick``).

Every function takes ``conn`` and never commits. ``reminder_queued``, ``reminder_retry`` and
``reminder_dropped`` are the audit actions written here; a reminder that goes out is audited by
the send path.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta
from typing import Any, Mapping

from app import audit, clock
from app.config import get_settings
from app.db import from_json

QUEUED, SENT, DROPPED = "queued", "sent", "dropped"
ACTION_QUEUED = "reminder_queued"
ACTION_DROPPED = "reminder_dropped"
ACTION_RETRY = "reminder_retry"

RETRY_PREFIX = "Waiting for a retry: "
"""How ``held_reason`` begins on a row waiting for a retry (RR-334); the rest is the last refusal."""

LAST_QUEUED_LIMIT = 2000
"""How many of the newest queue rows ``last_queued`` reads. The table is pruned too, so this is a belt
and braces bound; the first look it serves is re-checked exactly inside the send transaction."""

PRUNE_AFTER_DAYS = 3
"""A sent queue row is kept for this many days, then pruned on a tick. Queued and dropped rows are
never pruned: a queued row is still owed its release, and a dropped row is what stops the tick
re-attempting the step until its day of the schedule has passed."""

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
    """For each renewal, when a reminder was last queued for it, or a queued one sent or dropped.

    Only the ``LAST_QUEUED_LIMIT`` newest rows are read: this is the scheduler's first look, and a
    renewal it misses is read again, exactly, by ``last_queued_for`` inside the send transaction.
    """
    found: dict[int, datetime] = {}
    for row in conn.execute(
        "SELECT renewal_id, queued_at, done_at FROM reminder_queue ORDER BY id DESC LIMIT ?", (LAST_QUEUED_LIMIT,)
    ):
        moment = _touched(row)
        if moment is not None:
            found.setdefault(int(row["renewal_id"]), moment)  # the newest row for a renewal is seen first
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


def _reason_text(reason: str) -> str:
    return " ".join(str(reason or "Dropped").split())[:300]


def is_retry(queued: Mapping[str, Any]) -> bool:
    """True for a queued row that waits for a retry after a passing refusal, not for quiet hours to end."""
    return str(queued["held_reason"] or "").startswith(RETRY_PREFIX)


def retry_due(queued: Mapping[str, Any], now: datetime) -> bool:
    """A row waiting for a retry is tried once its time has come. A quiet-hours row: always (the tick decides)."""
    if not is_retry(queued):
        return True
    retry_at = clock.parse(queued["release_at"])
    return retry_at is None or retry_at <= now


def retry_info(conn: sqlite3.Connection, queued: Mapping[str, Any]) -> dict[str, Any] | None:
    """For a row waiting for a retry: ``{tries, max_tries, retry_at, last_reason}``; None for any other row."""
    if not is_retry(queued):
        return None
    found = conn.execute(
        "SELECT detail FROM audit_log WHERE id = ? AND action = ?", (queued["audit_mark"], ACTION_RETRY)
    ).fetchone()
    detail = from_json(found["detail"], {}) if found is not None else {}
    return {
        "tries": int(detail.get("tries") or 1),
        "max_tries": int(detail.get("max_tries") or get_settings().send_retry_max_tries),
        "retry_at": queued["release_at"],
        "last_reason": detail.get("reason") or str(queued["held_reason"])[len(RETRY_PREFIX):],
    }


def retry_later(
    conn: sqlite3.Connection, renewal_id: int, step: int, reason: str, now: datetime | None = None,
    *, held: Mapping[str, Any] | None = None,
) -> bool:
    """The channel refused this reminder for a passing reason: keep it for a retry, or drop it past the cap.

    ``held`` is the queued row the reminder came from (a quiet-hours row, or one already waiting for a
    retry); None for a due reminder the tick sent straight away, which then gets a new queued row. Returns
    True when the reminder waits for a retry (audited ``reminder_retry`` with ``{step, queue_id, tries,
    max_tries, retry_at, reason, by}``), False when this was the last try allowed and it is dropped with
    ``reason`` (audited ``reminder_dropped``). The caller has checked that the refusal is transient.
    """
    now = clock.to_ist(now) if now is not None else clock.now()
    settings = get_settings()
    reason = _reason_text(reason)
    info = retry_info(conn, held) if held is not None else None
    tries = (info["tries"] if info is not None else 0) + 1
    if tries >= settings.send_retry_max_tries:
        if held is not None:
            drop(conn, held, reason, now)
        else:
            record_dropped(conn, renewal_id, step, reason, now)
        return False
    retry_at = now + timedelta(minutes=settings.send_retry_minutes * 2 ** (tries - 1))
    held_reason = f"{RETRY_PREFIX}{reason}"
    if held is None:
        cursor = conn.execute(
            "INSERT INTO reminder_queue (renewal_id, step, status, held_reason, queued_by, queued_at, release_at)"
            " VALUES (?, ?, ?, ?, 'scheduler', ?, ?)",
            (renewal_id, int(step), QUEUED, held_reason, clock.iso(now), clock.iso(retry_at)),
        )
        queue_id = int(cursor.lastrowid)
    else:
        queue_id = int(held["id"])
    detail = {
        "step": int(step), "queue_id": queue_id, "tries": tries, "max_tries": settings.send_retry_max_tries,
        "retry_at": clock.iso(retry_at), "reason": reason, "by": "scheduler",
    }
    mark = audit.record(conn, renewal_id, "system", ACTION_RETRY, detail)
    # The mark moves to this row: what happened before it was checked by the try that just failed.
    conn.execute(
        "UPDATE reminder_queue SET held_reason = ?, release_at = ?, audit_mark = ? WHERE id = ? AND status = ?",
        (held_reason, clock.iso(retry_at), mark, queue_id, QUEUED),
    )
    return True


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
    reason = _reason_text(reason)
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


def prune(conn: sqlite3.Connection, *, now: datetime | None = None, days: int = PRUNE_AFTER_DAYS) -> int:
    """Delete ``sent`` rows older than ``days``. Queued and dropped rows are never pruned.

    A sent row is no longer needed once it is a few days old: what went out is recorded by
    ``renewals.last_reminder_at`` and the audit trail. A dropped row is kept, because it is the only
    thing that stops the tick re-attempting the step until its day of the schedule has passed. Returns
    how many rows were deleted. Called by the scheduler's tick.
    """
    now = clock.to_ist(now) if now is not None else clock.now()
    cutoff = clock.iso(now - timedelta(days=int(days)))
    cursor = conn.execute(
        "DELETE FROM reminder_queue WHERE status = ? AND done_at IS NOT NULL AND done_at < ?",
        (SENT, cutoff),
    )
    return int(cursor.rowcount)
