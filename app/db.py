"""SQLite access: one file, product tables, written-down locking rules (PRD 11.4 and 12).

The rules every task follows:

* ``connect()`` gives a new autocommit connection. Use it for one call, then close it.
* ``transaction(conn)`` wraps writes that must land together. It can be nested:
  an inner use joins the outer one.
* Building blocks take ``conn`` and never commit. Entry points open their own
  connection and own their transactions.
* No transaction is held across an ``await``.
* ":memory:" is not supported: every new connection to it is a separate empty database.

Times are stored as ISO text in India time (see ``app.clock.iso``); JSON columns
hold text written with ``to_json``.

The first build had eight tables. The ninth, ``reminder_queue``, holds the reminders that quiet
hours kept back (RR-16). It only adds: no earlier table changed, and a database file made before
it gets the table the next time it is opened.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from app.config import get_settings
from app.tenancy import TenantScopeError

BUSY_TIMEOUT_MS = 5000

TABLES = (
    "renewals",
    "messages",
    "quote_sets",
    "payments",
    "policies",
    "audit_log",
    "v2_outbox",
    "settings",
    "reminder_queue",
    "grievances",
    "addon_campaign_offers",
    "solutionai_cases",
)
"""The product tables, parents first. Empty them in reverse order to respect foreign keys."""

STATES = (
    "due",
    "reminded",
    "engaged",
    "quotes_shown",
    "insurer_chosen",
    "payment_pending",
    "paid",
    "issued",
    "closed",
)
"""Journey states (PRD 11.5). Opt-out and handoff are flags, not states."""

SCHEMA = """
CREATE TABLE IF NOT EXISTS renewals (
    id                INTEGER PRIMARY KEY,
    v2_renewal_id     TEXT    NOT NULL UNIQUE,
    record            TEXT    NOT NULL,
    state             TEXT    NOT NULL DEFAULT 'due'
                      CHECK (state IN ('due', 'reminded', 'engaged', 'quotes_shown', 'insurer_chosen',
                                       'payment_pending', 'paid', 'issued', 'closed')),
    closed_reason     TEXT,
    expiry_date       TEXT    NOT NULL,
    owner_name        TEXT    NOT NULL,
    owner_first_name  TEXT    NOT NULL,
    mobile            TEXT    NOT NULL DEFAULT '',
    dealer_code       TEXT    NOT NULL,
    language          TEXT    NOT NULL DEFAULT 'en',
    consent_opted_in  INTEGER NOT NULL DEFAULT 0,
    consent_at        TEXT,
    consent_source    TEXT,
    opted_out_at      TEXT,
    opt_out_text      TEXT,
    handled_by        TEXT    NOT NULL DEFAULT 'assistant' CHECK (handled_by IN ('assistant', 'operator')),
    handoff_reason    TEXT,
    handoff_at        TEXT,
    handoff_summary   TEXT,
    window_expires_at TEXT,
    reminders_sent    INTEGER NOT NULL DEFAULT 0,
    last_reminder_at  TEXT,
    snooze_until      TEXT,
    chosen_quote_id   TEXT,
    llm_history       TEXT,
    llm_history_key   TEXT,
    scenario          TEXT,
    is_sample_history INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_renewals_state  ON renewals (state);
CREATE INDEX IF NOT EXISTS idx_renewals_dealer ON renewals (dealer_code);

CREATE TABLE IF NOT EXISTS messages (
    id            INTEGER PRIMARY KEY,
    renewal_id    INTEGER NOT NULL REFERENCES renewals (id),
    direction     TEXT    NOT NULL CHECK (direction IN ('in', 'out')),
    kind          TEXT    NOT NULL
                  CHECK (kind IN ('text', 'button', 'buttons', 'list', 'link_button', 'document', 'template')),
    category      TEXT    CHECK (category IS NULL OR category IN ('template', 'session')),
    body          TEXT    NOT NULL,
    answered_by   TEXT    NOT NULL DEFAULT 'system'
                  CHECK (answered_by IN ('owner', 'system', 'model', 'simulated', 'operator')),
    template_name TEXT,
    tool_calls    TEXT,
    sources       TEXT,
    status        TEXT    NOT NULL DEFAULT 'sent',
    at            TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_renewal ON messages (renewal_id, id);

CREATE TABLE IF NOT EXISTS quote_sets (
    id          INTEGER PRIMARY KEY,
    renewal_id  INTEGER NOT NULL REFERENCES renewals (id),
    inputs      TEXT    NOT NULL,
    quotes      TEXT    NOT NULL,
    valid_until TEXT    NOT NULL,
    created_at  TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_quote_sets_renewal ON quote_sets (renewal_id, id);

CREATE TABLE IF NOT EXISTS payments (
    id              INTEGER PRIMARY KEY,
    renewal_id      INTEGER NOT NULL REFERENCES renewals (id),
    quote_set_id    INTEGER NOT NULL REFERENCES quote_sets (id),
    quote_id        TEXT    NOT NULL,
    insurer_code    TEXT    NOT NULL,
    amount          INTEGER NOT NULL CHECK (amount > 0),
    status          TEXT    NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'failed', 'paid')),
    provider_ref    TEXT    UNIQUE,
    attempts        INTEGER NOT NULL DEFAULT 0,
    method          TEXT,
    link_expires_at TEXT,
    created_at      TEXT,
    paid_at         TEXT
);
CREATE INDEX IF NOT EXISTS idx_payments_renewal ON payments (renewal_id, id);

CREATE TABLE IF NOT EXISTS policies (
    id            INTEGER PRIMARY KEY,
    renewal_id    INTEGER NOT NULL UNIQUE REFERENCES renewals (id),
    payment_id    INTEGER NOT NULL UNIQUE REFERENCES payments (id),
    policy_number TEXT    NOT NULL UNIQUE,
    policy        TEXT    NOT NULL,
    issued_at     TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_log (
    id         INTEGER PRIMARY KEY,
    at         TEXT    NOT NULL,
    renewal_id INTEGER,
    actor      TEXT    NOT NULL,
    action     TEXT    NOT NULL,
    detail     TEXT    NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_audit_renewal ON audit_log (renewal_id, id);
CREATE INDEX IF NOT EXISTS idx_audit_action  ON audit_log (action, id);

CREATE TABLE IF NOT EXISTS v2_outbox (
    id              INTEGER PRIMARY KEY,
    kind            TEXT    NOT NULL CHECK (kind IN ('status', 'renewed_policy')),
    renewal_id      INTEGER NOT NULL REFERENCES renewals (id),
    payload         TEXT    NOT NULL,
    idempotency_key TEXT    NOT NULL UNIQUE,
    ack             TEXT,
    at              TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_outbox_renewal ON v2_outbox (renewal_id, id);

CREATE TABLE IF NOT EXISTS settings (
    key        TEXT PRIMARY KEY,
    value      TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS reminder_queue (
    id          INTEGER PRIMARY KEY,
    renewal_id  INTEGER NOT NULL REFERENCES renewals (id),
    step        INTEGER NOT NULL,
    status      TEXT    NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'sent', 'dropped')),
    held_reason TEXT    NOT NULL,
    queued_by   TEXT    NOT NULL CHECK (queued_by IN ('scheduler', 'operator')),
    queued_at   TEXT    NOT NULL,
    release_at  TEXT    NOT NULL,
    audit_mark  INTEGER NOT NULL DEFAULT 0,
    done_at     TEXT,
    outcome     TEXT,
    message_id  INTEGER REFERENCES messages (id)
);
CREATE INDEX IF NOT EXISTS idx_queue_status ON reminder_queue (status, id);
CREATE INDEX IF NOT EXISTS idx_queue_renewal ON reminder_queue (renewal_id, id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_queue_one_waiting ON reminder_queue (renewal_id) WHERE status = 'queued';

CREATE TABLE IF NOT EXISTS grievances (
    id             INTEGER PRIMARY KEY,
    renewal_id     INTEGER NOT NULL REFERENCES renewals (id),
    complaint_text TEXT    NOT NULL DEFAULT '',
    status         TEXT    NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'resolved')),
    opened_at      TEXT    NOT NULL,
    due_at         TEXT    NOT NULL,
    resolved_at    TEXT,
    note           TEXT    NOT NULL DEFAULT '',
    officer_name   TEXT    NOT NULL DEFAULT '',
    officer_email  TEXT    NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_grievance_status ON grievances (status, due_at);
CREATE UNIQUE INDEX IF NOT EXISTS idx_grievance_one_open ON grievances (renewal_id) WHERE status = 'open';

CREATE TABLE IF NOT EXISTS addon_campaign_offers (
    id                        INTEGER PRIMARY KEY,
    renewal_id                INTEGER NOT NULL REFERENCES renewals (id),
    insurer_code              TEXT    NOT NULL,
    cover_kind                TEXT    NOT NULL CHECK (cover_kind IN ('occupant', 'pillion')),
    premium_inr               INTEGER NOT NULL CHECK (premium_inr > 0),
    premium_source            TEXT    NOT NULL,
    status                    TEXT    NOT NULL DEFAULT 'offered'
                              CHECK (status IN ('offered', 'accepted', 'declined')),
    offered_at                TEXT    NOT NULL,
    responded_at              TEXT,
    endorsement_case_id       TEXT,
    endorsement_effective_at  TEXT,
    message_id                INTEGER REFERENCES messages (id)
);
CREATE INDEX IF NOT EXISTS idx_addon_offers_renewal ON addon_campaign_offers (renewal_id, id);
CREATE INDEX IF NOT EXISTS idx_addon_offers_status ON addon_campaign_offers (status, id);

CREATE TABLE IF NOT EXISTS solutionai_cases (
    id                 INTEGER PRIMARY KEY,
    case_id            TEXT    NOT NULL UNIQUE,
    renewal_id         INTEGER REFERENCES renewals (id),
    endorsement_type   TEXT    NOT NULL,
    insurer_code       TEXT    NOT NULL,
    cover_kind         TEXT    NOT NULL,
    premium_inr        INTEGER NOT NULL CHECK (premium_inr > 0),
    premium_source     TEXT    NOT NULL,
    effective_at       TEXT    NOT NULL,
    payload            TEXT    NOT NULL,
    created_at         TEXT    NOT NULL,
    transport          TEXT    NOT NULL CHECK (transport IN ('mock', 'http'))
);
CREATE INDEX IF NOT EXISTS idx_solutionai_cases_created ON solutionai_cases (created_at, id);
CREATE INDEX IF NOT EXISTS idx_solutionai_cases_renewal ON solutionai_cases (renewal_id, id);
"""


def connect(path: str | Path | None = None) -> sqlite3.Connection:
    """Open a new autocommit connection to the database file.

    Write-ahead logging, a 5-second busy timeout, foreign keys on, rows readable
    by column name. The tables are created on first use, so a script can call
    this before the web app has ever started. Close the connection when done.
    """
    if path is None and os.environ.get("RENEWALS_DATABASE_URL", "").strip():  # RR-21: optional other backend
        from app import storage

        return storage.connect()
    settings = get_settings()
    target = Path(path) if path is not None else settings.db_path
    if ":memory:" in str(target):
        raise ValueError("An in-memory database is not supported. Use a file (a temporary one in tests).")
    target.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(
        str(target),
        timeout=BUSY_TIMEOUT_MS / 1000,
        isolation_level=None,  # autocommit: a transaction starts only in transaction()
        check_same_thread=False,  # a call may hand its connection to a worker thread; never share it
    )
    conn.row_factory = sqlite3.Row
    conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.execute("PRAGMA foreign_keys = ON")
    # A file made by an earlier build lacks a newer table: when any table is missing, add what is missing.
    marks = ", ".join("?" * len(TABLES))
    found = conn.execute(
        f"SELECT COUNT(*) FROM sqlite_master WHERE type = 'table' AND name IN ({marks})", TABLES
    ).fetchone()[0]
    if found < len(TABLES):
        init_schema(conn)
    # SQLite's application_id is stored in the database header. It binds an
    # existing file to one tenant without adding a business table or row.
    expected_scope = _tenant_application_id(settings.tenant_id)
    actual_scope = int(conn.execute("PRAGMA application_id").fetchone()[0])
    if actual_scope == 0:
        conn.execute(f"PRAGMA application_id = {expected_scope}")
    elif actual_scope != expected_scope:
        conn.close()
        raise TenantScopeError("The selected database belongs to a different tenant.")
    return conn


def _tenant_application_id(tenant_id: str) -> int:
    """Stable positive SQLite header id for a configured tenant."""
    value = int.from_bytes(hashlib.blake2s(tenant_id.encode("utf-8"), digest_size=4).digest(), "big") & 0x7FFFFFFF
    return value or 1


def init_schema(conn: sqlite3.Connection) -> None:
    """Create the product tables and their indexes. Safe to call again: it only adds what is missing."""
    if conn.in_transaction:
        for statement in SCHEMA.split(";"):
            if statement.strip():
                conn.execute(statement)
    else:
        conn.executescript(SCHEMA)


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Run a block of writes as one unit: BEGIN IMMEDIATE, then COMMIT, or ROLLBACK on an error.

    Re-entrant: used inside an open transaction it joins that one, and the
    outermost use decides whether everything is kept.
    """
    if conn.in_transaction:
        yield conn
        return
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")


def to_json(value: Any) -> str:
    """JSON text for a JSON column. Dates and other odd values are written as text."""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)


def from_json(text: str | None, default: Any = None) -> Any:
    """Read a JSON column. An empty column gives ``default``."""
    if text is None or text == "":
        return default
    return json.loads(text)


def row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    """A row as a plain dict (None stays None)."""
    return dict(row) if row is not None else None
