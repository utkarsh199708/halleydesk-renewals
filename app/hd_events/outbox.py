"""The outcome-event outbox and what is remembered about each policy (X-10, RR-155).

Two tables in the product's own database, beside the records they are about:

* ``hd_events_outbox``   one row per event, keyed by its event id, so the same fact is never stored
                         twice. ``status`` is ``pending`` (waiting for ``next_attempt_at``),
                         ``delivered`` or ``failed`` (refused for good, or given up after 7 days).
                         ``body`` is the event exactly as it is sent: hashed keys, no personal data.
* ``hd_renewal_facts``   one row per policy: the group it was placed in at import (``ria`` or
                         ``holdout``) with the rule that placed it, and who completed the renewal
                         once that is known, so that one renewal is reported once.

The tables are created the first time an event is written, so a database that never had events on
has neither. ``migrations/0155_hd_outcome_events.sql`` holds the same SQL for the migration runner
(``tests/test_x10_outcome_events.py`` keeps the two the same).

Every function takes ``conn`` and never commits on its own inside a caller's transaction: a row
lands with the step that made it, or not at all. Times are ISO text in India time, as in every
other table.
"""

from __future__ import annotations

import itertools
from contextlib import contextmanager
from datetime import datetime, timedelta
from typing import Any, Iterator

from app import clock, db
from app.hd_events import contract

SCHEMA = """
CREATE TABLE IF NOT EXISTS hd_events_outbox (
    id               INTEGER PRIMARY KEY,
    event_id         TEXT    NOT NULL UNIQUE,
    event_name       TEXT    NOT NULL,
    tenant_id        TEXT    NOT NULL,
    occurred_at      TEXT    NOT NULL,
    body             TEXT    NOT NULL,
    status           TEXT    NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'delivered', 'failed')),
    attempts         INTEGER NOT NULL DEFAULT 0,
    next_attempt_at  TEXT    NOT NULL,
    first_attempt_at TEXT,
    last_code        INTEGER,
    last_result      TEXT,
    created_at       TEXT    NOT NULL,
    finished_at      TEXT
);

CREATE INDEX IF NOT EXISTS idx_hd_events_due ON hd_events_outbox (status, next_attempt_at, id);

CREATE TABLE IF NOT EXISTS hd_renewal_facts (
    renewal_ref      TEXT PRIMARY KEY,
    assigned_group   TEXT CHECK (assigned_group IS NULL OR assigned_group IN ('ria', 'holdout')),
    rule_version     TEXT,
    assigned_at      TEXT,
    completed_by     TEXT CHECK (completed_by IS NULL OR completed_by IN ('whatsapp', 'voice', 'customer_process')),
    completed_at     TEXT
);
"""

TABLES = ("hd_events_outbox", "hd_renewal_facts")

FIRST_WAIT_SECONDS = 30
LONGEST_WAIT_SECONDS = 3600
GIVE_UP_AFTER = timedelta(days=7)
LEASE_SECONDS = 120
"""How long a row is kept for the sender that picked it up. A sender that dies mid-send loses it after this."""

_savepoints = itertools.count(1)


def has_tables(conn: Any) -> bool:
    """True when this database has the outcome-event tables."""
    marks = ", ".join("?" for _ in TABLES)
    found = conn.execute(
        f"SELECT COUNT(*) FROM sqlite_master WHERE type = 'table' AND name IN ({marks})", TABLES
    ).fetchone()[0]
    return int(found) == len(TABLES)


def ensure_tables(conn: Any) -> None:
    """Create the two tables when this database lacks them. Joins the caller's transaction."""
    if has_tables(conn):
        return
    for statement in SCHEMA.split(";"):
        if statement.strip():
            conn.execute(statement)


@contextmanager
def all_or_nothing(conn: Any) -> Iterator[None]:
    """Run a block so that, if it fails, only its own writes are undone and the error goes on up."""
    name = f"hd_events_{next(_savepoints)}"
    with db.transaction(conn):
        conn.execute(f"SAVEPOINT {name}")
        try:
            yield
        except BaseException:
            conn.execute(f"ROLLBACK TO {name}")
            conn.execute(f"RELEASE {name}")
            raise
        conn.execute(f"RELEASE {name}")


def write(conn: Any, event: dict[str, Any]) -> bool:
    """Store one event for sending. Returns False, and writes nothing, when its event id is stored already."""
    ensure_tables(conn)
    if conn.execute("SELECT 1 FROM hd_events_outbox WHERE event_id = ?", (event["event_id"],)).fetchone():
        return False
    now = clock.iso()
    conn.execute(
        "INSERT INTO hd_events_outbox (event_id, event_name, tenant_id, occurred_at, body, status, attempts,"
        " next_attempt_at, created_at) VALUES (?, ?, ?, ?, ?, 'pending', 0, ?, ?)",
        (event["event_id"], event["event_name"], event["tenant_id"], event["occurred_at"],
         contract.encode(event).decode("utf-8"), now, now),
    )
    return True


def occurred_at(conn: Any, event_id: str) -> str | None:
    """When the stored event with this id happened, or None when there is no such event."""
    if not has_tables(conn):
        return None
    row = conn.execute("SELECT occurred_at FROM hd_events_outbox WHERE event_id = ?", (event_id,)).fetchone()
    return row["occurred_at"] if row is not None else None


# ---------------------------------------------------------------------------------------- facts


def facts_of(conn: Any, renewal_ref: str) -> dict[str, Any] | None:
    """The stored facts row of one policy, or None when there is none."""
    if not has_tables(conn):
        return None
    row = conn.execute("SELECT * FROM hd_renewal_facts WHERE renewal_ref = ?", (renewal_ref,)).fetchone()
    return dict(row) if row is not None else None


def set_group(conn: Any, renewal_ref: str, group: str, rule_version: str) -> None:
    """Record the group a newly imported policy was placed in. A second import of the same reference
    (a demo reset) starts the row afresh."""
    ensure_tables(conn)
    conn.execute(
        "INSERT INTO hd_renewal_facts (renewal_ref, assigned_group, rule_version, assigned_at) VALUES (?, ?, ?, ?)"
        " ON CONFLICT (renewal_ref) DO UPDATE SET assigned_group = excluded.assigned_group,"
        " rule_version = excluded.rule_version, assigned_at = excluded.assigned_at,"
        " completed_by = NULL, completed_at = NULL",
        (renewal_ref, group, rule_version, clock.iso()),
    )


def holdout_refs(conn: Any) -> frozenset[str]:
    """The references of every policy in the hold-out group."""
    if not has_tables(conn):
        return frozenset()
    rows = conn.execute("SELECT renewal_ref FROM hd_renewal_facts WHERE assigned_group = 'holdout'").fetchall()
    return frozenset(row["renewal_ref"] for row in rows)


def mark_completed(conn: Any, renewal_ref: str, completed_by: str, completed_at: str) -> bool:
    """Note who completed this renewal. The first one recorded wins. True when this call recorded it."""
    ensure_tables(conn)
    row = facts_of(conn, renewal_ref)
    if row is not None and row["completed_by"]:
        return False
    conn.execute(
        "INSERT INTO hd_renewal_facts (renewal_ref, completed_by, completed_at) VALUES (?, ?, ?)"
        " ON CONFLICT (renewal_ref) DO UPDATE SET completed_by = excluded.completed_by,"
        " completed_at = excluded.completed_at",
        (renewal_ref, completed_by, completed_at),
    )
    return True


# ---------------------------------------------------------------------------------------- sending


def wait_seconds(attempts: int) -> int:
    """The wait before the next try: 30 seconds, doubling, at most an hour."""
    exponent = min(max(0, int(attempts) - 1), 30)
    return int(min(LONGEST_WAIT_SECONDS, FIRST_WAIT_SECONDS * 2 ** exponent))


def claim_next(conn: Any, now: datetime, after_id: int = 0) -> dict[str, Any] | None:
    """Take the oldest event that is due, and keep other senders off it for ``LEASE_SECONDS``.

    One short write transaction. Returns the row, or None when nothing (more) is due.
    """
    moment = clock.iso(now)
    with db.transaction(conn):
        row = conn.execute(
            "SELECT * FROM hd_events_outbox WHERE status = 'pending' AND next_attempt_at <= ? AND id > ?"
            " ORDER BY id LIMIT 1",
            (moment, int(after_id)),
        ).fetchone()
        if row is None:
            return None
        conn.execute(
            "UPDATE hd_events_outbox SET attempts = attempts + 1, next_attempt_at = ?,"
            " first_attempt_at = COALESCE(first_attempt_at, ?) WHERE id = ?",
            (clock.iso(now + timedelta(seconds=LEASE_SECONDS)), moment, row["id"]),
        )
        claimed = dict(row)
    claimed["attempts"] = int(claimed["attempts"]) + 1
    claimed["first_attempt_at"] = claimed["first_attempt_at"] or moment
    return claimed


def finish(conn: Any, row: dict[str, Any], verdict: str, code: int | None, note: str, now: datetime) -> str:
    """Record how one attempt ended. ``verdict`` is ``delivered``, ``failed`` or ``retry``.

    A ``retry`` waits longer each time; once 7 days have passed since the first attempt the row is
    kept, marked ``failed``. Returns the row's new status.
    """
    moment = clock.iso(now)
    status, next_at, finished = verdict, moment, moment
    if verdict == "retry":
        first = clock.parse(row["first_attempt_at"]) or now
        if now - first >= GIVE_UP_AFTER:
            status, note = "failed", f"gave up after 7 days; last: {note}"
        else:
            status, finished = "pending", None
            next_at = clock.iso(now + timedelta(seconds=wait_seconds(row["attempts"])))
    with db.transaction(conn):
        conn.execute(
            "UPDATE hd_events_outbox SET status = ?, next_attempt_at = ?, last_code = ?, last_result = ?,"
            " finished_at = ? WHERE id = ? AND status = 'pending'",
            (status, next_at, code, note[:200], finished, row["id"]),
        )
    return status


def counts(conn: Any) -> dict[str, int]:
    """How many events are pending, delivered and failed in this database."""
    result = {"pending": 0, "delivered": 0, "failed": 0}
    if has_tables(conn):
        for row in conn.execute("SELECT status, COUNT(*) AS n FROM hd_events_outbox GROUP BY status"):
            result[row["status"]] = int(row["n"])
    return result
