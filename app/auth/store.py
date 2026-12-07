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
* ``hd_sessions``      one row per Halley Desk sign-in (X-04, ``app.auth.shared``); ``session_hash`` is
                       SHA-256 of the session token, and the identity service's tokens are kept sealed.

X-04 also gave ``auth_users`` two columns: ``email`` (filled in by hand for existing users, see
``python -m app.auth.set_email``) and ``hd_sub`` (the person's id at the Halley Desk sign-in). That
change is the numbered migration ``migrations/0149_auth_users_halley_desk.sql``. The image does not ship
``migrations/``, so its text is kept here as well (``HALLEY_DESK_MIGRATION``; a test keeps the two the
same) and ``ensure_schema`` applies it the first time a database lacks it, recording it in
``schema_migrations`` so ``scripts/migrate.py`` does not apply it twice.
"""

from __future__ import annotations

import hashlib
import re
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

HALLEY_DESK_MIGRATION_VERSION = "0149"
HALLEY_DESK_MIGRATION_NAME = "auth_users_halley_desk"
HALLEY_DESK_MIGRATION = """-- X-04 (Jira RR-149): the Halley Desk shared sign-in (app/auth/shared.py).
--
-- auth_users gets two columns. email: the person's email address, empty for every existing user until an
-- admin fills it in (python -m app.auth.set_email); the shared sign-in finds a user by it, ignoring case.
-- hd_sub: the person's id at the Halley Desk sign-in, stored at their first shared sign-in. The row's
-- username, role and password are never changed by the shared sign-in.
--
-- hd_sessions: one row per shared sign-in. session_hash is SHA-256 of the session token (never the token);
-- refresh_token and id_token are sealed by the helper (app/auth/hd_sso.py). Times are seconds since 1970.
--
-- The same text is kept in app/auth/store.py (HALLEY_DESK_MIGRATION), because the image does not ship this
-- folder; app.auth.store.ensure_schema applies it there and records it here. Never edit this file.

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

ALTER TABLE auth_users ADD COLUMN email TEXT;

ALTER TABLE auth_users ADD COLUMN hd_sub TEXT;

CREATE UNIQUE INDEX IF NOT EXISTS idx_auth_users_hd_sub ON auth_users (hd_sub);

CREATE TABLE IF NOT EXISTS hd_sessions (
    session_hash   TEXT PRIMARY KEY,
    tenant_id      TEXT NOT NULL,
    hd_tenant      TEXT NOT NULL,
    username       TEXT NOT NULL REFERENCES auth_users (username),
    hd_sub         TEXT NOT NULL,
    hd_sid         TEXT NOT NULL,
    refresh_token  TEXT NOT NULL,
    id_token       TEXT NOT NULL,
    identity       TEXT NOT NULL,
    role           TEXT NOT NULL,
    csrf_token     TEXT NOT NULL,
    check_again_at REAL NOT NULL,
    claimed_until  REAL NOT NULL DEFAULT 0,
    started_at     REAL NOT NULL,
    last_seen_at   REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_hd_sessions_sid ON hd_sessions (hd_sid);

CREATE INDEX IF NOT EXISTS idx_hd_sessions_sub ON hd_sessions (hd_sub);
"""

TABLES = ("auth_users", "auth_sessions", "auth_lockouts", "tenant_settings", "hd_sessions")

_LEDGER = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version    TEXT PRIMARY KEY,
    name       TEXT NOT NULL,
    checksum   TEXT NOT NULL,
    applied_at TEXT NOT NULL
)
"""
_ADD_COLUMN = re.compile(r"^\s*ALTER\s+TABLE\s+(\w+)\s+ADD\s+COLUMN\s+(\w+)\b", re.IGNORECASE)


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
    _apply_halley_desk_migration(conn)


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def _apply_halley_desk_migration(conn: sqlite3.Connection) -> None:
    """Apply migration 0149 to this database and record it, once. A column that is already there is not
    added again, so a database that ``scripts/migrate.py`` brought up to date first is left as it is."""
    from app import clock, db
    from app.storage import dialect

    checksum = hashlib.sha256(HALLEY_DESK_MIGRATION.encode("utf-8")).hexdigest()
    with db.transaction(conn):
        for statement in dialect.split_statements(HALLEY_DESK_MIGRATION):
            column = _ADD_COLUMN.match(statement)
            if column and column.group(2) in _columns(conn, column.group(1)):
                continue
            conn.execute(statement)
        conn.execute(_LEDGER)
        conn.execute(
            "INSERT OR IGNORE INTO schema_migrations (version, name, checksum, applied_at) VALUES (?, ?, ?, ?)",
            (HALLEY_DESK_MIGRATION_VERSION, HALLEY_DESK_MIGRATION_NAME, checksum, clock.iso()),
        )
