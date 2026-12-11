"""One pass of the scheduler (RR-16): release what quiet hours held back, then send what is due.

``tick()`` is an entry point: it opens its own connection, and every renewal gets its own
transaction, so one renewal that fails cannot undo or block another. It reads the product's clock
(``app.clock``), which the tests hold still. It is safe to call twice, and from two processes on
one database: what is due is worked out again inside the transaction that sends, and a send moves
``reminders_sent`` and ``last_reminder_at`` in that same transaction.

Order inside one tick: first the queue, oldest first, then the renewals whose day has come, by id.
Inside quiet hours nothing is sent: the queue waits, and a reminder that comes due joins it.

A tick and a demo reset never overlap. The seeder (``app.seed``) holds the process-wide clock at
past moments while it drives the cast through the engine, so a tick runs only while it holds the
seeder's lock: a tick that comes during a reset is skipped, and a reset waits for a running tick.

While a stop condition pauses sending (RR-25) the queue waits and nothing is sent or dropped. That
holds for a pause that begins while a tick is running, too: the pause is looked for before every
renewal, and a send the send path refuses because of a pause is a wait, not a channel refusal.
The pass stops there; the queue rows stay queued and the day is not marked as dealt with, so the
first tick after a reviewed resume does the work.

Sample-history rows (``renewals.is_sample_history``, the background of the demo book) are skipped:
the scheduler neither sends to one nor queues one on its own. A reminder a person queued for such
a row from the console in quiet hours is still released, because the console said it would be.

A reminder the channel refuses for a passing reason (RR-334: the channel raised, the Cloud API
could not be reached, its rate limit; ``app.channel.refusals``) is not the day's answer: it waits in
the queue for a retry, the first one RENEWALS_SEND_RETRY_MINUTES later, and is released like any
queued reminder once its time has come, through the same gate. After RENEWALS_SEND_RETRY_MAX_TRIES
tries it is dropped with its last reason. That goes for a due reminder and for one released from the
quiet-hours queue alike. A refusal by rule is dropped at once, as before. An unknown outcome is not
a refusal: the send path counts it as sent, and it is never tried again.

What a tick writes to the audit trail: ``reminder_queued``, ``reminder_retry``, ``reminder_dropped``,
and the rows of a reminder that goes out (``message_out``, ``reminder_sent``, the status push), the same as from the
console. It writes nothing for a renewal the gate holds back: that reason is on the console row
already, and a row a minute would bury the trail.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app import clock, db, runtime
from app.channel import refusals
from app.config import get_settings
from app.engine import pause, reminders, state, stopguard
from app.engine import send as outbound
from app.scheduler import queue
from app.scheduler.due import Schedule, due_step

log = logging.getLogger("renewals.scheduler")

LAST_TICK_KEY = "scheduler_last_tick"
"""The ``settings`` key that holds the last tick: when it ran and what it did, as JSON."""
BY_SCHEDULER = "scheduler"
_PAUSED: tuple[str, int, int] = ("paused", 0, 0)
"""What ``_send_one`` and ``_release_one`` give back when a stop condition holds: the pass stops there."""


@dataclass
class TickResult:
    """What one tick did. Each list holds ``(renewal_id, step)`` in the order it happened."""

    at: datetime
    quiet: bool = False
    sent: list[tuple[int, int]] = field(default_factory=list)
    queued: list[tuple[int, int]] = field(default_factory=list)
    dropped: list[tuple[int, int]] = field(default_factory=list)
    retrying: list[tuple[int, int]] = field(default_factory=list)
    """RR-334: refused for a passing reason on this tick, and kept in the queue for a retry."""
    errors: int = 0
    paused: bool = False  # RR-25: a stop condition holds, so nothing was sent, released or dropped
    skipped: bool = False
    """True when the tick did not run at all, because the demo data was being built or reset."""

    def as_dict(self) -> dict[str, Any]:
        """The counts, as stored under ``LAST_TICK_KEY``."""
        return {
            "at": clock.iso(self.at), "sent": len(self.sent), "queued": len(self.queued),
            "dropped": len(self.dropped), "errors": self.errors, **({"paused": True} if self.paused else {}),
            **({"retrying": len(self.retrying)} if self.retrying else {}),
        }

    def note(self, outcome: tuple[str, int, int] | None) -> None:
        if outcome is not None:
            what, renewal_id, step = outcome
            getattr(self, what).append((renewal_id, step))


def _seeder_lock() -> Any:
    """The lock the demo seeder holds while it builds the book (``app.seed``), or None when there is no seeder.

    The seeder drives the cast through the real engine with the process-wide clock held at past
    moments. A tick must never run then: it would take a held moment for "now".
    """
    try:
        from app import seed
    except ModuleNotFoundError:
        return None
    lock = getattr(seed, "_lock", None)
    return lock if hasattr(lock, "acquire") and hasattr(lock, "release") else None


def tick() -> TickResult:
    """Run the scheduler once, now. Returns what it did.

    A tick runs only while it holds the seeder's lock. While the demo is being built or reset the
    tick is skipped: it reads no clock and no database and writes nothing, and the result says
    ``skipped``. The next tick does the work. The lock is held until the tick is over, so a reset
    that starts during a tick waits for it.
    """
    lock = _seeder_lock()
    if lock is not None and not lock.acquire(blocking=False):
        log.info("Scheduler tick skipped: the demo data is being rebuilt.")
        return TickResult(at=datetime.now(clock.IST), skipped=True)  # the wall clock: the product's is held just now
    try:
        return _tick()
    finally:
        if lock is not None:
            lock.release()


def _tick() -> TickResult:
    now = clock.now()
    settings = get_settings()
    result = TickResult(at=now, quiet=settings.in_quiet_hours(now))
    conn = db.connect()
    try:
        schedule = Schedule.load()
        result.paused = stopguard.check(conn, now=now) is not None  # RR-25: the checks run on every tick
        if not result.paused:  # while paused the queue waits, and nothing is sent or dropped
            _release_queue(conn, now, result)
        if not result.paused:  # a pause that began during the release holds the due reminders too
            _send_due(conn, now, schedule, result)
        queue.prune(conn, now=now)
        runtime.set(conn, LAST_TICK_KEY, json.dumps(result.as_dict()))
    finally:
        conn.close()
    if result.sent or result.queued or result.dropped or result.retrying or result.errors:
        log.info("Scheduler tick: %s", result.as_dict())
    return result


# --------------------------------------------------------------------------
# The queue
# --------------------------------------------------------------------------


def _release_queue(conn: sqlite3.Connection, now: datetime, result: TickResult) -> None:
    """Outside quiet hours: send or drop every queued reminder, oldest first. Inside them: it waits.

    A reminder waiting for a retry (RR-334) is left until its time has come.
    """
    held = queue.waiting(conn)
    if not held:
        return
    settings = get_settings()
    if settings.in_quiet_hours(now):
        release = settings.quiet_hours_end(now)
        for item in held:  # not released in time (the process was down): it waits for the next end
            if release is not None and item["release_at"] != clock.iso(release):
                if not queue.retry_due(item, release):
                    continue  # a retry set for after quiet hours end keeps its own, later time
                queue.postpone(conn, item["id"], release)
        return
    for item in held:
        if not queue.retry_due(item, now):
            continue  # a retry whose time has not come yet
        try:
            with db.transaction(conn):
                outcome = _release_one(conn, int(item["id"]), now)
            if outcome is _PAUSED:
                result.paused = True  # the rest of the queue waits for the resume, as it is
                return
            result.note(outcome)
        except Exception as error:
            log.exception("The queued reminder %s could not be released.", item["id"])
            result.errors += 1
            _give_up(conn, int(item["renewal_id"]), int(item["step"]), error, now, queued=item)


def _release_one(conn: sqlite3.Connection, queue_id: int, now: datetime) -> tuple[str, int, int] | None:
    """Send one queued reminder, or drop it with the reason. Runs inside the caller's transaction."""
    if pause.current(conn) is not None:
        return _PAUSED  # a stop condition began since this tick started: the queue waits
    held = queue.get(conn, queue_id)
    if held is None or held["status"] != queue.QUEUED or not queue.retry_due(held, now):
        return None  # another process dealt with it, or tried it and set its next time
    renewal_id, number = int(held["renewal_id"]), int(held["step"])
    renewal = outbound.get_renewal(conn, renewal_id)
    if renewal is None:
        queue.drop(conn, held, "There is no such renewal.", now)
        return ("dropped", renewal_id, number)

    why = queue.happened_since(conn, held)
    if why is not None:
        # The owner came back, or a person stepped in: a reminder they asked for is not owed any more.
        asked = reminders.snooze_end(renewal["snooze_until"])
        queued_at = clock.parse(held["queued_at"])
        if asked is not None and queued_at is not None and asked <= queued_at:
            conn.execute("UPDATE renewals SET snooze_until = NULL WHERE id = ?", (renewal_id,))
    else:
        why = reminders.blocked(renewal, now)  # the gate, asked again on the morning
    step = reminders.next_step(renewal)
    if why is None and (step is None or int(step["step"]) != number):
        why = queue.STEP_SENT_SINCE
    if why is None:
        trail = {"by": BY_SCHEDULER, "queue_id": queue_id, "queued_by": held["queued_by"], "queued_at": held["queued_at"]}
        actor = "operator" if held["queued_by"] == "operator" else "system"
        sent = reminders.deliver(conn, renewal, step, actor, now=now, trail=trail)
        if sent.sent:
            queue.mark_sent(conn, queue_id, sent.message_id, now)
            return ("sent", renewal_id, number)
        if pause.current(conn) is not None:
            return _PAUSED  # the send path found a stop condition and refused: the row stays queued
        why = sent.reason or "The message was refused"
        if refusals.is_transient(why):  # RR-334: not the answer; tried again later, up to the cap
            kept = queue.retry_later(conn, renewal_id, number, why, now, held=held)
            return ("retrying" if kept else "dropped", renewal_id, number)
    queue.drop(conn, held, why, now)
    return ("dropped", renewal_id, number)


# --------------------------------------------------------------------------
# The steps whose day has come
# --------------------------------------------------------------------------


def _send_due(conn: sqlite3.Connection, now: datetime, schedule: Schedule, result: TickResult) -> None:
    marks = ", ".join("?" for _ in state.FINISHED_STATES)
    # Sample-history rows (the background of the demo book) are never sent to by the scheduler on its own.
    rows = conn.execute(
        f"SELECT * FROM renewals WHERE state NOT IN ({marks}) AND is_sample_history = 0 ORDER BY id",
        state.FINISHED_STATES,
    ).fetchall()
    last_queued = queue.last_queued(conn)
    for row in rows:
        renewal = dict(row)
        renewal_id = int(renewal["id"])
        step = None
        try:
            # A first look with no lock: most renewals have nothing due, or are held back by the gate.
            step = due_step(renewal, now, schedule, last_queued.get(renewal_id))
            if step is None or reminders.blocked(renewal, now) is not None:
                continue
            with db.transaction(conn):
                outcome = _send_one(conn, renewal_id, now, schedule)
            if outcome is _PAUSED:
                result.paused = True  # the renewals that are left wait for the resume; their day is not dealt with
                return
            result.note(outcome)
        except Exception as error:
            log.exception("The reminder for renewal %s could not be sent.", renewal_id)
            result.errors += 1
            if step is not None:
                _give_up(conn, renewal_id, int(step["step"]), error, now)


def _send_one(conn: sqlite3.Connection, renewal_id: int, now: datetime, schedule: Schedule) -> tuple[str, int, int] | None:
    """Send, or queue, the due step of one renewal. Everything is read again inside the caller's transaction."""
    if pause.current(conn) is not None:
        return _PAUSED  # a stop condition began since this tick started: nothing more is sent or queued
    renewal = outbound.get_renewal(conn, renewal_id)
    if renewal is None or renewal["is_sample_history"] or queue.waiting_for(conn, renewal_id) is not None:
        return None
    step = due_step(renewal, now, schedule, queue.last_queued_for(conn, renewal_id))
    if step is None or reminders.blocked(renewal, now) is not None:
        return None  # another tick sent it, or the gate changed its mind since the first look
    number = int(step["step"])
    quiet = reminders.quiet_hours_reason(now)
    if quiet is not None:
        queue.hold(conn, renewal, number, by=BY_SCHEDULER, reason=quiet, now=now)
        return ("queued", renewal_id, number)
    sent = reminders.deliver(conn, renewal, step, "system", now=now, trail={"by": BY_SCHEDULER})
    if sent.sent:
        return ("sent", renewal_id, number)
    if pause.current(conn) is not None:
        return _PAUSED  # the send path found a stop condition and refused: held, not dropped
    reason = sent.reason or "The message was refused"
    if refusals.is_transient(reason):
        # RR-334: a passing refusal (audited by the send path) is not the day's answer. It waits in the queue for
        # a retry, which the release pass sends through the same gate once its time has come; past the cap it is
        # dropped with this reason.
        kept = queue.retry_later(conn, renewal_id, number, reason, now)
        return ("retrying" if kept else "dropped", renewal_id, number)
    # A refusal by rule (audited by the send path). Written down, so the next tick does not try again.
    queue.record_dropped(conn, renewal_id, number, reason, now)
    return ("dropped", renewal_id, number)


def _give_up(
    conn: sqlite3.Connection, renewal_id: int, step: int, error: Exception, now: datetime,
    queued: dict[str, Any] | None = None,
) -> None:
    """A reminder failed with an error and its transaction was undone. Write that down, so it is not tried every tick."""
    reason = f"The reminder could not be sent ({type(error).__name__})"
    try:
        with db.transaction(conn):
            if queued is not None:
                fresh = queue.get(conn, int(queued["id"]))
                if fresh is not None and fresh["status"] == queue.QUEUED:
                    queue.drop(conn, fresh, reason, now)
            else:
                queue.record_dropped(conn, renewal_id, step, reason, now)
    except Exception:
        log.exception("The failed reminder for renewal %s could not be written down.", renewal_id)
