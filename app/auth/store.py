"""The sign-in tables, kept apart from the nine product tables in ``app.db``.

They live in the same SQLite file and are opened with the ``app.db`` helpers, but they are not in
``db.TABLES``: the demo reset empties the product tables and leaves users, sessions and tenant
settings alone. ``ensure_schema`` adds them to any database file; it only adds what is missing.

* ``auth_users``       one row per local user; ``password_hash`` is the scrypt text, never a password.
* ``auth_sessions``    one row per sign-in; ``session_hash`` is SHA-256 of the session id, so the
                       file alone cannot be turned into a live session cookie.
* ``auth_lockouts``    wrong-password counts per name (known or not), for the lockout. The
                       ``username`` column holds a keyed hash of the name, never the typed text.
* ``tenant_settings``  one row per tenant; until RR-82 lands the only tenant is ``default``.
"""

from __future__ import annotations

import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS auth_users (
    username      TEXT    PRIMARY KEY,
    tenant_id     TEXT    NOT NULL DEFAULT 'default',
    role          TEXT    NOT NULL CHECK (role IN ('viewer', 'operator', 'reviewer', 'admin')),
    password_hash TEXT    NOT NULL,
    disabled      INTEGER NOT NULL DEFAULT 0,
    is_demo       INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT    NOT NULL,
    updated_at    TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS auth_sessions (
    session_hash TEXT PRIMARY KEY,
    username     TEXT NOT NULL REFERENCES auth_users (username),
    tenant_id    TEXT NOT NULL,
    csrf_token   TEXT NOT NULL,
    created_at   TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    expires_at   TEXT NOT NULL,
    ended_at     TEXT
);
CREATE INDEX IF NOT EXISTS idx_auth_sessions_user ON auth_sessions (username);

CREATE TABLE IF NOT EXISTS auth_lockouts (
    username     TEXT    PRIMARY KEY,
    failures     INTEGER NOT NULL DEFAULT 0,
    window_start TEXT    NOT NULL,
    locked_until TEXT
);

CREATE TABLE IF NOT EXISTS tenant_settings (
    tenant_id              TEXT PRIMARY KEY,
    display_name           TEXT NOT NULL,
    assistant_mode_default TEXT NOT NULL CHECK (assistant_mode_default IN ('auto', 'claude', 'simulated')),
    quiet_hours            TEXT NOT NULL,
    updated_at             TEXT NOT NULL,
    updated_by             TEXT NOT NULL
);
"""

TABLES = ("auth_users", "auth_sessions", "auth_lockouts", "tenant_settings")


def ensure_schema(conn: sqlite3.Connection) -> None:
    """Create the sign-in tables when they are missing (one cheap look at the catalogue otherwise)."""
    have = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    if set(TABLES) <= have:
        return
    if conn.in_transaction:
        for statement in SCHEMA.split(";"):
            if statement.strip():
                conn.execute(statement)
    else:
        conn.executescript(SCHEMA)
