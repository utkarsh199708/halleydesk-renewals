-- X-04 (Jira RR-149): the Halley Desk shared sign-in (app/auth/shared.py).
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
