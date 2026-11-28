"""Values typed in while the demo runs, kept in the ``settings`` table.

Two keys are in use: ``baseline_tat``, the text of the "Your process today" tile on
the console, and ``scheduler_last_tick``, written by the background scheduler on every
tick (when it ran and how many reminders it sent, queued and dropped, as JSON).
"""

from __future__ import annotations

import json
import sqlite3

from app import clock


def get(conn: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    """The stored value for ``key``, or ``default`` when there is none."""
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    if row is None or row["value"] is None:
        return default
    return row["value"]


def set(conn: sqlite3.Connection, key: str, value: str | None) -> None:  # noqa: A001 - the PRD names this function
    """Store ``value`` under ``key``; None removes the key. Takes ``conn`` and never commits."""
    if value is None:
        conn.execute("DELETE FROM settings WHERE key = ?", (key,))
        return
    conn.execute(
        "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?) "
        "ON CONFLICT (key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
        (key, str(value), clock.iso()),
    )


# ==========================================================================================================
# RR-21: the process model. A durable outbox, a dispatcher that sends it, and a worker loop that can run in
# a process of its own:  python -m app.runtime worker   (see ``main``).
#
# * ``enqueue`` writes one row per idempotency key into ``outbox`` (created by migrations/0001_outbox.sql the
#   first time it is needed). It takes ``conn`` and never commits, so a row lands with the step that made it.
# * ``Dispatcher.claim`` leases due rows to one worker (``locked_by`` until ``locked_until``) with a
#   compare-and-set UPDATE, plus FOR UPDATE SKIP LOCKED on PostgreSQL: two workers never hold the same row.
#   A lease that runs out (a worker that died mid-send) is taken over: delivery is AT LEAST ONCE, and every
#   handler is given the row's idempotency key so the receiver can drop a repeat.
# * A handler runs, by default, in ONE transaction with the row's completion, so a local effect (a stored
#   reminder, a mock v2.0 push) and "delivered" land together or not at all. A worker whose lease was taken
#   over is fenced: its completion matches no row and its writes are rolled back.
# * Failures: any exception is retried with exponential backoff (``Backoff``, on the injectable clock) until
#   ``max_attempts``, then the row is ``dead``. ``RetryLater`` waits without using up an attempt (quiet hours,
#   a pause); ``PermanentFailure`` goes dead at once and undoes the handler's writes; ``Refused`` goes dead and
#   keeps them (the gate said no, and its refusal is audited).
#
# Rules decide: the reminder handler asks the same gate as the console and the scheduler
# (``reminders.can_send``) and sends through ``reminders.deliver``; the outbox never forces a message out.
# ==========================================================================================================

import argparse  # noqa: E402
import logging  # noqa: E402
import math  # noqa: E402
import os  # noqa: E402
import secrets  # noqa: E402
import signal  # noqa: E402
import socket  # noqa: E402
import sys  # noqa: E402
import threading  # noqa: E402
from dataclasses import dataclass, field  # noqa: E402
from datetime import datetime, timedelta  # noqa: E402
from typing import Any, Callable, Iterable, Mapping  # noqa: E402

from app import db  # noqa: E402

log = logging.getLogger("renewals.worker")

OUTBOX_TOPICS = ("reminder", "v2_status", "v2_renewed_policy")
DEFAULT_MAX_ATTEMPTS = 8
DEFAULT_LEASE_SECONDS = 300
MAX_DELAY_SECONDS = 366 * 24 * 3600  # a year: anything later is a mistake in the caller
_ERROR_LIMIT = 500


class OutboxConflict(ValueError):
    """An idempotency key that is already in the outbox for a different topic or payload. Nothing was written."""


class RetryLater(Exception):
    """Not now: try again after ``after_seconds`` (or the backoff). Does not use up an attempt."""

    def __init__(self, reason: str, after_seconds: float | None = None, *, keep_writes: bool = False) -> None:
        super().__init__(reason)
        self.reason = reason
        self.after_seconds = after_seconds
        self.keep_writes = keep_writes


class PermanentFailure(Exception):
    """Trying again will not help (a bad payload, a missing row). The row goes dead; the handler's writes are undone."""


class Refused(Exception):
    """The rules said no. The row goes dead and the handler's writes (its audited refusal) are kept."""


@dataclass(frozen=True)
class Backoff:
    """Exponential backoff: ``base * factor ** (attempt - 1)`` seconds, at most ``cap``."""

    base_seconds: float = 30.0
    factor: float = 2.0
    cap_seconds: float = 3600.0

    def delay(self, attempt: int) -> float:
        exponent = min(max(0, int(attempt) - 1), 64)  # 2**64 times the base is past any cap
        return float(min(self.cap_seconds, self.base_seconds * self.factor ** exponent))


@dataclass(frozen=True)
class Handler:
    """What sends one topic. ``fn(conn, job, now)`` returns a JSON-able result (or None).

    ``atomic`` (the default) runs it inside one transaction with the row's completion. Set it False for a
    handler that talks to the network and owns its own transactions; it must then rely on the idempotency key.
    """

    fn: Callable[[Any, "Job", datetime], Any]
    atomic: bool = True


@dataclass(frozen=True)
class Job:
    id: int
    topic: str
    key: str
    payload: Any
    attempts: int
    max_attempts: int
    locked_by: str
    locked_until: str


@dataclass
class DispatchResult:
    """What one pass did, as lists of idempotency keys."""

    delivered: list[str] = field(default_factory=list)
    retried: list[str] = field(default_factory=list)
    dead: list[str] = field(default_factory=list)
    lost: list[str] = field(default_factory=list)  # our lease was taken over; another worker owns the row

    @property
    def claimed(self) -> int:
        return len(self.delivered) + len(self.retried) + len(self.dead) + len(self.lost)

    def as_dict(self) -> dict[str, int]:
        return {"delivered": len(self.delivered), "retried": len(self.retried), "dead": len(self.dead),
                "lost": len(self.lost)}


class _LeaseLost(Exception):
    pass


def _uses_skip_locked(conn: Any) -> bool:
    from app.storage.postgres import PgConnection

    return isinstance(conn, PgConnection)


def ensure_outbox(conn: Any) -> None:
    """Create the outbox (run the migrations) when this database does not have it yet. Never commits on its own
    inside a caller's transaction: it joins it."""
    present = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", ("outbox",)).fetchone()
    if present is None:
        from app.storage import migrate

        migrate.migrate(conn)


def enqueue(conn: Any, topic: str, payload: Any, key: str, *, now: datetime | None = None,
            delay_seconds: float = 0, max_attempts: int | None = None) -> int:
    """Put one message in the outbox, once per ``key``. Returns the row id.

    Inside the caller's transaction it joins it (so the row lands with the step that made it, or not at all);
    outside one, the insert is its own small transaction.

    The same key with the same topic and payload gives back the row that is there. The same key with something
    else is a bug in the caller and raises ``OutboxConflict``.
    """
    if topic not in OUTBOX_TOPICS:
        raise ValueError(f"Unknown outbox topic {topic!r}. Use one of: {', '.join(OUTBOX_TOPICS)}.")
    if not isinstance(key, str) or not key.strip():
        raise ValueError("An outbox row needs a non-empty idempotency key.")
    if max_attempts is None:
        attempts = DEFAULT_MAX_ATTEMPTS
    elif isinstance(max_attempts, bool) or not isinstance(max_attempts, int):
        raise ValueError("max_attempts must be a whole number (an int) of at least 1.")
    else:
        attempts = max_attempts
    if attempts < 1:
        raise ValueError("max_attempts must be at least 1.")
    try:
        delay = float(delay_seconds)
    except (TypeError, ValueError):
        raise ValueError("delay_seconds must be a number of seconds.") from None
    if not math.isfinite(delay) or not 0 <= delay <= MAX_DELAY_SECONDS:
        raise ValueError(f"delay_seconds must be a finite number of seconds from 0 to {MAX_DELAY_SECONDS}.")
    moment = clock.to_ist(now) if now is not None else clock.now()
    body = db.to_json(payload)
    with db.transaction(conn):
        ensure_outbox(conn)
        conn.execute(
            "INSERT INTO outbox (topic, idempotency_key, payload, status, attempts, max_attempts, available_at,"
            " created_at) VALUES (?, ?, ?, 'pending', 0, ?, ?, ?) ON CONFLICT (idempotency_key) DO NOTHING",
            (topic, key, body, attempts, clock.iso(moment + timedelta(seconds=delay)),
             clock.iso(moment)),
        )
        row = conn.execute("SELECT id, topic, payload FROM outbox WHERE idempotency_key = ?", (key,)).fetchone()
    if row["topic"] != topic or db.from_json(row["payload"]) != db.from_json(body):
        raise OutboxConflict(f"The idempotency key {key!r} is already in the outbox for another message.")
    return int(row["id"])


def enqueue_reminder(conn: Any, renewal_id: int, step: int, *, now: datetime | None = None) -> str:
    """Queue reminder ``step`` for a renewal. The key is ``reminder:<renewal id>:<step>``. Returns the key."""
    key = f"reminder:{int(renewal_id)}:{int(step)}"
    enqueue(conn, "reminder", {"renewal_id": int(renewal_id), "step": int(step)}, key, now=now)
    return key


def _payload(model: Any) -> dict[str, Any]:
    return model.model_dump(mode="json") if hasattr(model, "model_dump") else dict(model)


def enqueue_v2_status(conn: Any, update: Any, *, now: datetime | None = None) -> str:
    """Queue a status write-back to v2.0. The outbox key is ``v2_status:<the payload's idempotency key>``."""
    data = _payload(update)
    key = f"v2_status:{data['idempotency_key']}"
    enqueue(conn, "v2_status", data, key, now=now)
    return key


def enqueue_v2_renewed_policy(conn: Any, policy: Any, *, now: datetime | None = None) -> str:
    """Queue a renewed-policy write-back to v2.0. The key is ``v2_renewed_policy:<idempotency key>``."""
    data = _payload(policy)
    key = f"v2_renewed_policy:{data['idempotency_key']}"
    enqueue(conn, "v2_renewed_policy", data, key, now=now)
    return key


# ---------------------------------------------------------------------------------------- built-in handlers


def _deliver_reminder(conn: Any, job: Job, now: datetime) -> dict[str, Any]:
    """Send reminder ``step`` through the same gate and the same path as the console and the scheduler."""
    from app import audit
    from app.config import get_settings
    from app.engine import pause, reminders, stopguard
    from app.engine import send as outbound

    renewal_id, number = int(job.payload["renewal_id"]), int(job.payload["step"])
    renewal = outbound.get_renewal(conn, renewal_id)
    if renewal is None:
        raise PermanentFailure("There is no such renewal.")
    if int(renewal["reminders_sent"] or 0) >= number:
        return {"duplicate": True, "step": number, "reason": "This reminder has gone out already."}
    step = reminders.next_step(renewal)
    if step is None or int(step["step"]) != number:
        raise PermanentFailure(f"Reminder {number} is not the next one for this renewal.")
    held = stopguard.check(conn, renewal_id, now=now)
    if held is not None:
        try:
            reason = pause.refusal_reason(held)
        except Exception:
            reason = "Sending is paused by a stop condition."
        raise RetryLater(reason, keep_writes=True)  # a pause holds the reminder; it is not dropped
    ok, reason = reminders.can_send(renewal, now)
    if not ok:
        if reminders.held_by_quiet_hours(renewal, now):
            end = get_settings().quiet_hours_end(now)
            wait = max(60.0, (end - now).total_seconds()) if end is not None else None
            raise RetryLater(reason or "Quiet hours", wait)
        audit.record(conn, renewal_id, "system", "reminder_refused", {"reason": reason, "step": number,
                                                                       "via": "outbox"})
        raise Refused(reason or "Refused")
    sent = reminders.deliver(conn, renewal, step, "system", now=now,
                             trail={"via": "outbox", "idempotency_key": job.key})
    if not sent.sent:
        raise Refused(sent.reason or "The message was refused")  # deliver audited reminder_refused
    return {"message_id": sent.message_id, "step": sent.step, "template": sent.template_name}


def _v2_handler(kind: str, adapter_factory: Callable[[], Any] | None = None) -> Callable[[Any, Job, datetime], Any]:
    def push(conn: Any, job: Job, now: datetime) -> dict[str, Any]:
        if adapter_factory is None:
            from app.v2 import get_adapter

            adapter = get_adapter()
        else:
            adapter = adapter_factory()
        send = adapter.push_status if kind == "status" else adapter.push_renewed_policy
        ack = send(conn, job.payload)
        result = {"accepted": bool(ack.accepted), "code": ack.code, "v2_reference": ack.v2_reference}
        if ack.accepted or ack.code == "DUPLICATE":  # DUPLICATE: an earlier attempt got through
            return result
        if ack.code in ("VALIDATION", "UNKNOWN_RENEWAL"):
            raise PermanentFailure(f"{ack.code}: {ack.message or 'refused by v2.0'}")
        raise RetryLater(ack.message or "v2.0 did not accept the push yet.")

    return push


def default_handlers(adapter_factory: Callable[[], Any] | None = None) -> dict[str, Handler]:
    """The three topics: reminders through the engine, and the two v2.0 pushes through ``app.v2.get_adapter()``."""
    return {
        "reminder": Handler(_deliver_reminder),
        "v2_status": Handler(_v2_handler("status", adapter_factory)),
        "v2_renewed_policy": Handler(_v2_handler("renewed_policy", adapter_factory)),
    }


# ---------------------------------------------------------------------------------------- the dispatcher


def default_worker_id() -> str:
    return f"{socket.gethostname()}:{os.getpid()}:{secrets.token_hex(3)}"


_DUE = "((status = 'pending' AND available_at <= ?) OR (status = 'sending' AND locked_until <= ? AND attempts < max_attempts))"


class Dispatcher:
    """Claims due outbox rows for one worker and runs their handlers. Safe to run from many threads and processes."""

    def __init__(self, handlers: Mapping[str, Handler] | None = None, *, now: Callable[[], datetime] | None = None,
                 worker_id: str | None = None, backoff: Backoff | None = None,
                 lease_seconds: float = DEFAULT_LEASE_SECONDS, batch: int = 10,
                 connect: Callable[[], Any] | None = None) -> None:
        self.handlers = dict(default_handlers() if handlers is None else handlers)
        self._now = now or clock.now
        self.worker_id = worker_id or default_worker_id()
        self.backoff = backoff or Backoff()
        self.lease_seconds = float(lease_seconds)
        self.batch = max(1, int(batch))
        self._connect = connect or db.connect

    def now(self) -> datetime:
        return clock.to_ist(self._now())

    # --- claiming

    def _claim(self, conn: Any, limit: int | None = None) -> tuple[list[Job], list[str]]:
        topics = sorted(self.handlers)
        if not topics:
            return [], []
        ensure_outbox(conn)
        limit = int(limit or self.batch)
        now = self.now()
        at, until = clock.iso(now), clock.iso(now + timedelta(seconds=self.lease_seconds))
        lock = " FOR UPDATE SKIP LOCKED" if _uses_skip_locked(conn) else ""
        marks = ", ".join("?" for _ in topics)
        jobs: list[Job] = []
        reaped: list[str] = []
        with db.transaction(conn):  # SQLite: BEGIN IMMEDIATE holds the write lock; PostgreSQL: row locks
            for row in conn.execute(
                f"SELECT id, idempotency_key FROM outbox WHERE topic IN ({marks}) AND status = 'sending'"
                f" AND locked_until <= ? AND attempts >= max_attempts ORDER BY id LIMIT ?{lock}",
                (*topics, at, limit),
            ).fetchall():
                done = conn.execute(
                    "UPDATE outbox SET status = 'dead', locked_by = NULL, locked_until = NULL, last_error = ?"
                    " WHERE id = ? AND status = 'sending' AND locked_until <= ?",
                    ("The lease ran out on the last attempt (the worker stopped while sending).", row["id"], at),
                )
                if done.rowcount == 1:
                    reaped.append(row["idempotency_key"])
            ids = [row["id"] for row in conn.execute(
                f"SELECT id FROM outbox WHERE topic IN ({marks}) AND {_DUE} ORDER BY available_at, id LIMIT ?{lock}",
                (*topics, at, at, limit),
            ).fetchall()]
            for row_id in ids:
                taken = conn.execute(
                    "UPDATE outbox SET status = 'sending', locked_by = ?, locked_until = ?, attempts = attempts + 1"
                    f" WHERE id = ? AND {_DUE}",
                    (self.worker_id, until, row_id, at, at),
                )
                if taken.rowcount != 1:
                    continue  # another worker got there first
                row = conn.execute(
                    "SELECT id, topic, idempotency_key, payload, attempts, max_attempts FROM outbox WHERE id = ?",
                    (row_id,),
                ).fetchone()
                jobs.append(Job(id=int(row["id"]), topic=row["topic"], key=row["idempotency_key"],
                                payload=db.from_json(row["payload"], {}), attempts=int(row["attempts"]),
                                max_attempts=int(row["max_attempts"]), locked_by=self.worker_id, locked_until=until))
        return jobs, reaped

    def claim(self, conn: Any, limit: int | None = None) -> list[Job]:
        """Lease up to ``limit`` due rows to this worker. Commits the lease."""
        return self._claim(conn, limit)[0]

    # --- settling

    def _settle(self, conn: Any, job: Job, sets: str, params: tuple[Any, ...]) -> bool:
        done = conn.execute(
            f"UPDATE outbox SET {sets}, locked_by = NULL, locked_until = NULL"
            " WHERE id = ? AND status = 'sending' AND locked_by = ?",
            (*params, job.id, job.locked_by),
        )
        return done.rowcount == 1

    def _delivered(self, conn: Any, job: Job, result: Any, now: datetime) -> bool:
        return self._settle(conn, job, "status = 'delivered', delivered_at = ?, result = ?, last_error = NULL",
                            (clock.iso(now), db.to_json(result if result is not None else {})))

    def _dead(self, conn: Any, job: Job, reason: str, now: datetime) -> bool:
        return self._settle(conn, job, "status = 'dead', last_error = ?", (_short(reason),))

    def _later(self, conn: Any, job: Job, reason: str, wait: float, now: datetime, *, counts: bool) -> bool:
        attempts = "attempts" if counts else "attempts - 1"
        return self._settle(conn, job, f"status = 'pending', available_at = ?, last_error = ?, attempts = {attempts}",
                            (clock.iso(now + timedelta(seconds=max(0.0, float(wait)))), _short(reason)))

    def complete(self, conn: Any, job: Job, result: Any = None) -> bool:
        """Mark a claimed row delivered. False when the lease was taken over (the answer is then ignored)."""
        with db.transaction(conn):
            return self._delivered(conn, job, result, self.now())

    # --- running

    def _process(self, conn: Any, job: Job, result: DispatchResult) -> None:
        handler = self.handlers[job.topic]
        now = self.now()
        try:
            if handler.atomic:
                with db.transaction(conn):
                    outcome = self._run_handler(conn, handler, job, now)
            else:
                outcome = self._run_handler(conn, handler, job, now, transaction=False)
        except _LeaseLost:
            log.warning("Outbox row %s: the lease was taken over by another worker; this answer is dropped.", job.key)
            result.lost.append(job.key)
            return
        except Exception as error:  # the handler's writes were rolled back
            outcome = self._failed(conn, job, error, now)
        getattr(result, outcome).append(job.key)

    def _run_handler(self, conn: Any, handler: Handler, job: Job, now: datetime, *, transaction: bool = True) -> str:
        try:
            value = handler.fn(conn, job, now)
        except Refused as refusal:
            settled = self._settle_now(conn, lambda: self._dead(conn, job, str(refusal), now), transaction)
            return "dead" if settled else self._lost()
        except RetryLater as wait:
            if not wait.keep_writes:
                raise
            delay = wait.after_seconds if wait.after_seconds is not None else self.backoff.delay(job.attempts)
            settled = self._settle_now(conn, lambda: self._later(conn, job, wait.reason, delay, now, counts=False),
                                       transaction)
            return "retried" if settled else self._lost()
        settled = self._settle_now(conn, lambda: self._delivered(conn, job, value, now), transaction)
        return "delivered" if settled else self._lost()

    @staticmethod
    def _settle_now(conn: Any, settle: Callable[[], bool], in_transaction: bool) -> bool:
        if in_transaction:
            return settle()
        with db.transaction(conn):
            return settle()

    @staticmethod
    def _lost() -> str:
        raise _LeaseLost()

    def _failed(self, conn: Any, job: Job, error: BaseException, now: datetime) -> str:
        with db.transaction(conn):
            if isinstance(error, RetryLater):
                delay = error.after_seconds if error.after_seconds is not None else self.backoff.delay(job.attempts)
                return "retried" if self._later(conn, job, error.reason, delay, now, counts=False) else "lost"
            if isinstance(error, PermanentFailure):
                return "dead" if self._dead(conn, job, str(error), now) else "lost"
            reason = f"{type(error).__name__}: {error}"
            if job.attempts >= job.max_attempts:
                log.error("Outbox row %s failed on its last attempt (%s) and is now dead.", job.key, reason)
                return "dead" if self._dead(conn, job, reason, now) else "lost"
            log.info("Outbox row %s failed (attempt %s of %s): %s", job.key, job.attempts, job.max_attempts, reason)
            delay = self.backoff.delay(job.attempts)
            return "retried" if self._later(conn, job, reason, delay, now, counts=True) else "lost"

    def run_once(self, limit: int | None = None) -> DispatchResult:
        """One pass: claim what is due and send it. Opens its own connection (an entry point)."""
        result = DispatchResult()
        conn = self._connect()
        try:
            jobs, reaped = self._claim(conn, limit)
            result.dead.extend(reaped)
            for job in jobs:
                self._process(conn, job, result)
        finally:
            conn.close()
        return result


def _short(text: Any) -> str:
    value = str(text)
    return value if len(value) <= _ERROR_LIMIT else value[: _ERROR_LIMIT - 1] + "…"


def outbox_counts(conn: Any) -> dict[str, int]:
    """How many outbox rows are in each status (only the statuses that have rows)."""
    present = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", ("outbox",)).fetchone()
    if present is None:
        return {}
    return {row["status"]: int(row["n"])
            for row in conn.execute("SELECT status, COUNT(*) AS n FROM outbox GROUP BY status ORDER BY status")}


# ---------------------------------------------------------------------------------------- the worker loop


def _seeder_lock() -> Any:
    """The demo seeder's lock (it holds the product clock at past moments while it builds the book)."""
    try:
        from app import seed
    except ModuleNotFoundError:  # pragma: no cover
        return None
    lock = getattr(seed, "_lock", None)
    return lock if hasattr(lock, "acquire") and hasattr(lock, "release") else None


class Worker:
    """The loop: (optionally a scheduler tick), one dispatch pass, wait ``interval``; until stopped.

    A pass that fails is logged and counted in ``failures``; the loop goes on. While the demo seeder is building
    the book in this process the pass is skipped, as the scheduler's tick is. ``sleep`` can be replaced in tests.
    """

    def __init__(self, dispatcher: Any = None, *, interval: float = 5.0, sleep: Callable[[float], Any] | None = None,
                 scheduler_tick: Callable[[], Any] | None = None) -> None:
        self.dispatcher = dispatcher if dispatcher is not None else Dispatcher()
        self.interval = float(interval)
        self._stop = threading.Event()
        self._sleep = sleep
        self.scheduler_tick = scheduler_tick
        self.passes = 0
        self.failures = 0

    def request_stop(self) -> None:
        self._stop.set()

    @property
    def stopping(self) -> bool:
        return self._stop.is_set()

    def run_once(self) -> DispatchResult | None:
        lock = _seeder_lock()
        if lock is not None and not lock.acquire(blocking=False):
            log.info("Worker pass skipped: the demo data is being rebuilt.")
            return None
        try:
            if self.scheduler_tick is not None:
                try:
                    self.scheduler_tick()
                except Exception:
                    log.exception("The scheduler tick in the worker failed; the outbox pass still runs.")
            return self.dispatcher.run_once()
        finally:
            if lock is not None:
                lock.release()

    def run(self, *, max_loops: int | None = None) -> None:
        while not self._stop.is_set():
            try:
                outcome = self.run_once()
                if outcome is not None and outcome.claimed:
                    log.info("Outbox pass: %s", outcome.as_dict())
            except Exception:
                self.failures += 1
                log.exception("An outbox pass failed. The next one runs as usual.")
            self.passes += 1
            if max_loops is not None and self.passes >= max_loops:
                break
            if self._stop.is_set():
                break
            if self._sleep is not None:
                self._sleep(self.interval)
            else:
                self._stop.wait(self.interval)

    def drain(self, *, max_loops: int = 1) -> DispatchResult:
        """Run passes back to back until one finds nothing (or ``max_loops``). Returns the totals."""
        total = DispatchResult()
        for _ in range(max(1, int(max_loops))):
            if self._stop.is_set():
                break
            outcome = self.run_once()
            if outcome is None:
                continue
            for name in ("delivered", "retried", "dead", "lost"):
                getattr(total, name).extend(getattr(outcome, name))
            if not outcome.claimed:
                break
        return total


def main(argv: Iterable[str] | None = None) -> int:
    """``python -m app.runtime worker [--once] [--interval S] [--batch N] [--loops N] [--with-scheduler]``
    or ``python -m app.runtime status``. The database is the one ``app.db.connect()`` opens (RENEWALS_DB_PATH, or
    RENEWALS_DATABASE_URL when set)."""
    parser = argparse.ArgumentParser(prog="python -m app.runtime", description="The outbox worker (RR-21).")
    commands = parser.add_subparsers(dest="command", required=True)
    worker = commands.add_parser("worker", help="send the outbox; runs until stopped (SIGTERM/SIGINT)")
    worker.add_argument("--once", action="store_true", help="drain what is due now, then exit")
    worker.add_argument("--interval", type=float, default=5.0, help="seconds between passes (default 5)")
    worker.add_argument("--batch", type=int, default=10, help="rows claimed per pass (default 10)")
    worker.add_argument("--loops", type=int, default=100, help="with --once: at most this many passes")
    worker.add_argument("--lease", type=float, default=DEFAULT_LEASE_SECONDS, help="lease seconds per claimed row")
    worker.add_argument("--with-scheduler", action="store_true",
                        help="also run the reminder scheduler's tick before each pass (then switch "
                             "RENEWALS_SCHEDULER off in the web process)")
    commands.add_parser("status", help="print the outbox counts as JSON")
    args = parser.parse_args(list(argv) if argv is not None else None)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    from app.storage import StorageError

    try:
        return _command(args)
    except StorageError as error:  # an unreachable or misnamed database: one line, as scripts/migrate.py gives
        print(f"error: {error}", file=sys.stderr)
        return 2


def _command(args: argparse.Namespace) -> int:

    if args.command == "status":
        conn = db.connect()
        try:
            print(json.dumps({"outbox": outbox_counts(conn)}, sort_keys=True))
        finally:
            conn.close()
        return 0

    tick = None
    if args.with_scheduler:
        from app.scheduler.tick import tick as scheduler_tick

        tick = scheduler_tick
    loop = Worker(Dispatcher(batch=args.batch, lease_seconds=args.lease), interval=args.interval, scheduler_tick=tick)
    for name in ("SIGTERM", "SIGINT"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), lambda *_: loop.request_stop())
    log.info("Outbox worker %s started.", loop.dispatcher.worker_id)
    if args.once:
        total = loop.drain(max_loops=args.loops)
        print(json.dumps(total.as_dict(), sort_keys=True))
        return 0
    loop.run()
    log.info("Outbox worker %s stopped.", loop.dispatcher.worker_id)
    return 0


if __name__ == "__main__":  # run the copy in app.runtime, so there is one set of classes (pause imports it too)
    from app.runtime import main as _main

    sys.exit(_main())
