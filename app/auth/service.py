"""Users, sign-in with lockout, sessions and role changes (RR-22).

Every function takes ``conn`` and a ``now`` that defaults to ``app.clock.now()``, so tests (and the
lockout) run on an injectable clock. Every sign-in, sign-out, failed sign-in, lockout, new user and
role change is written to the audit trail. No function returns, logs or audits a password, a hash, a
session id or a CSRF token, except that ``sign_in`` hands the new cookie and token to the caller.

The session cookie is ``<session id>.<signature>``: a random id signed with a key derived from the one
app secret (``app.security.sign_value``). The database keeps only SHA-256 of the id.
"""

from __future__ import annotations

import hashlib
import re
import secrets
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from app import audit, clock, db, security
from app.auth import DEFAULT_TENANT, demo_users_enabled, passwords, store
from app.auth.roles import ROLES

LOCKOUT_THRESHOLD = 5
LOCKOUT_WINDOW = timedelta(minutes=15)
LOCKOUT_DURATION = timedelta(minutes=15)
SESSION_IDLE = timedelta(minutes=30)
SESSION_MAX = timedelta(hours=12)
_TOUCH_EVERY = timedelta(seconds=60)

SESSION_COOKIE = "renewals_session"
CSRF_COOKIE = "renewals_csrf"
CSRF_HEADER = "x-csrf-token"
_SIGN_PURPOSE = "console-session"

USERNAME = re.compile(r"^[a-z0-9][a-z0-9._-]{2,39}$")

BAD_CREDENTIALS = "That username and password do not match."
LOCKED = "Too many wrong passwords for this username. Please wait 15 minutes and try again."
BUSY = "Too many wrong tries. Please wait a minute and try again."
SESSION_ROWS_KEPT = timedelta(days=7)
"""A session row is deleted this long after its end of life (at the next sign-in)."""


@dataclass(frozen=True)
class User:
    username: str
    role: str
    tenant_id: str
    is_demo: bool = False

    def public(self) -> dict[str, str]:
        """What the console may show about the signed-in user."""
        return {"username": self.username, "role": self.role, "tenant_id": self.tenant_id}


@dataclass(frozen=True)
class Session:
    user: User
    csrf_token: str = field(repr=False)
    expires_at: datetime


@dataclass(frozen=True)
class SignedIn:
    user: User
    cookie: str = ""
    csrf_token: str = ""

    def __repr__(self) -> str:  # never show the cookie or the token
        return f"SignedIn(user={self.user!r})"


class SignInRefused(Exception):
    """A sign-in was refused. ``reason`` is ``bad_credentials``, ``locked`` (this name) or ``busy``
    (too many wrong tries across all names)."""

    _MESSAGES = {"locked": LOCKED, "busy": BUSY}

    def __init__(self, reason: str) -> None:
        super().__init__(self._MESSAGES.get(reason, BAD_CREDENTIALS))
        self.reason = reason
        self.status = 429 if reason in self._MESSAGES else 401


class UserError(ValueError):
    """A user or role change cannot be made. ``status`` is the HTTP status that fits."""

    def __init__(self, message: str, status: int = 422) -> None:
        super().__init__(message)
        self.status = status


# --------------------------------------------------------------------------------------- helpers


def _now(now: datetime | None) -> datetime:
    return clock.to_ist(now) if now is not None else clock.now()


def normalise_username(text: Any) -> str | None:
    """The username in its stored form (trimmed, lower case), or None when it is not a valid name."""
    if not isinstance(text, str):
        return None
    name = text.strip().lower()
    return name if USERNAME.match(name) else None


def _lockout_key(text: Any) -> str:
    """The key a wrong password counts against, for a known name or not: a keyed hash of the name, so
    the table never holds what somebody typed (text that is not a valid name shares one key)."""
    name = normalise_username(text) or "(not a valid name)"
    return security.sign_value(name, "console-lockout")


def _user_from(row: sqlite3.Row) -> User:
    return User(row["username"], row["role"], row["tenant_id"], bool(row["is_demo"]))


def _usable(row: sqlite3.Row | None) -> bool:
    """A user that may sign in and keep a session: not switched off; a demo user only with the demo flag."""
    if row is None or row["disabled"]:
        return False
    return not row["is_demo"] or demo_users_enabled()


def _user_row(conn: sqlite3.Connection, username: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM auth_users WHERE username = ?", (username,)).fetchone()


def _hash_session_id(session_id: str) -> str:
    return hashlib.sha256(session_id.encode("utf-8")).hexdigest()


def cookie_for(session_id: str) -> str:
    """The cookie value for a session id: the id and its signature."""
    return f"{session_id}.{security.sign_value(session_id, _SIGN_PURPOSE)}"


def _session_id_from(cookie: str | None) -> str | None:
    if not cookie or not isinstance(cookie, str) or cookie.count(".") != 1:
        return None
    session_id, signature = cookie.split(".")
    if not session_id or not security.signed_value_ok(session_id, signature, _SIGN_PURPOSE):
        return None
    return session_id


# --------------------------------------------------------------------------------------- users


def create_user(
    conn: sqlite3.Connection,
    username: str,
    password: str,
    role: str,
    *,
    tenant_id: str = DEFAULT_TENANT,
    by: str = "system",
    is_demo: bool = False,
    now: datetime | None = None,
) -> User:
    """Add a local user. Raises UserError for a bad name, role or password, or a name already taken."""
    store.ensure_schema(conn)
    name = normalise_username(username)
    if name is None:
        raise UserError("A username has 3 to 40 characters: small letters, digits, dot, dash or underscore.")
    if role not in ROLES:
        raise UserError(f"The role must be one of: {', '.join(ROLES)}.")
    try:
        passwords.check_strength(password)
    except passwords.PasswordRejected as error:
        raise UserError(str(error)) from None
    moment = clock.iso(_now(now))
    with db.transaction(conn):
        if _user_row(conn, name) is not None:
            raise UserError(f"The username {name!r} is taken.", status=409)
        conn.execute(
            "INSERT INTO auth_users (username, tenant_id, role, password_hash, is_demo, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (name, tenant_id, role, passwords.hash_password(password), int(is_demo), moment, moment),
        )
        audit.record(
            conn, None, "system" if by in ("system", "bootstrap") else "operator", "auth_user_created",
            {"username": name, "role": role, "tenant_id": tenant_id, "by": by},
        )
    return User(name, role, tenant_id, is_demo)


def list_users(conn: sqlite3.Connection, tenant_id: str = DEFAULT_TENANT) -> list[dict[str, Any]]:
    """The users of a tenant, without their hashes."""
    store.ensure_schema(conn)
    rows = conn.execute(
        "SELECT username, role, disabled, is_demo, created_at, updated_at FROM auth_users"
        " WHERE tenant_id = ? ORDER BY username",
        (tenant_id,),
    )
    return [
        {**dict(row), "disabled": bool(row["disabled"]), "is_demo": bool(row["is_demo"])} for row in rows
    ]


def count_admins(conn: sqlite3.Connection, tenant_id: str | None = None) -> int:
    """Admins that are not switched off (in one tenant, or in all)."""
    store.ensure_schema(conn)
    sql = "SELECT COUNT(*) FROM auth_users WHERE role = 'admin' AND disabled = 0"
    params: tuple[Any, ...] = ()
    if tenant_id is not None:
        sql += " AND tenant_id = ?"
        params = (tenant_id,)
    return int(conn.execute(sql, params).fetchone()[0])


def change_role(
    conn: sqlite3.Connection, username: str, role: str, *, by: User, now: datetime | None = None
) -> User:
    """Give a user of the same tenant another role. The last admin of a tenant keeps the admin role."""
    store.ensure_schema(conn)
    if role not in ROLES:
        raise UserError(f"The role must be one of: {', '.join(ROLES)}.")
    name = normalise_username(username)
    with db.transaction(conn):
        row = _user_row(conn, name) if name else None
        if row is None or row["tenant_id"] != by.tenant_id:
            raise UserError("There is no such user.", status=404)
        before = row["role"]
        if before == "admin" and role != "admin" and not row["disabled"] and count_admins(conn, by.tenant_id) <= 1:
            raise UserError("This is the last admin of the tenant. Make another admin first.", status=409)
        if before != role:
            conn.execute(
                "UPDATE auth_users SET role = ?, updated_at = ? WHERE username = ?",
                (role, clock.iso(_now(now)), name),
            )
            audit.record(
                conn, None, "operator", "auth_role_changed",
                {"username": name, "from": before, "to": role, "by": by.username, "tenant_id": by.tenant_id},
            )
    return User(name, role, row["tenant_id"], bool(row["is_demo"]))


def _same_tenant_row(conn: sqlite3.Connection, username: str, by: User) -> sqlite3.Row:
    name = normalise_username(username)
    row = _user_row(conn, name) if name else None
    if row is None or row["tenant_id"] != by.tenant_id:
        raise UserError("There is no such user.", status=404)
    return row


def _end_sessions(conn: sqlite3.Connection, username: str, now: datetime) -> int:
    """End every open session of a user for good. Returns how many were open."""
    cursor = conn.execute(
        "UPDATE auth_sessions SET ended_at = ? WHERE username = ? AND ended_at IS NULL", (clock.iso(now), username)
    )
    return int(cursor.rowcount or 0)


def set_active(
    conn: sqlite3.Connection, username: str, active: bool, *, by: User, now: datetime | None = None
) -> dict[str, Any]:
    """Switch a user of the same tenant off (no sign-in; open sessions end for good) or back on.

    An admin cannot switch themselves off, and the last active admin of a tenant stays on.
    """
    store.ensure_schema(conn)
    if not isinstance(active, bool):
        raise UserError("Send active: true or false.")
    moment = _now(now)
    with db.transaction(conn):
        row = _same_tenant_row(conn, username, by)
        name = row["username"]
        if not active and name == by.username:
            raise UserError("You cannot switch yourself off. Ask another admin.", status=409)
        if not active and row["role"] == "admin" and not row["disabled"] and count_admins(conn, by.tenant_id) <= 1:
            raise UserError("This is the last admin of the tenant. Make another admin first.", status=409)
        if bool(row["disabled"]) == (not active):
            return {**_user_from(row).public(), "active": active}
        conn.execute(
            "UPDATE auth_users SET disabled = ?, updated_at = ? WHERE username = ?",
            (int(not active), clock.iso(moment), name),
        )
        if not active:
            _end_sessions(conn, name, moment)
        audit.record(
            conn, None, "operator", "auth_user_switched_on" if active else "auth_user_switched_off",
            {"username": name, "by": by.username, "tenant_id": by.tenant_id},
        )
    return {**_user_from(row).public(), "active": active}


def reset_password(
    conn: sqlite3.Connection, username: str, password: Any, *, by: User, now: datetime | None = None
) -> User:
    """Give a user of the same tenant a new password. Their open sessions end for good, and a lockout
    on their name is lifted. The audit row names who did it, never the password."""
    store.ensure_schema(conn)
    try:
        passwords.check_strength(password)
    except passwords.PasswordRejected as error:
        raise UserError(str(error)) from None
    moment = _now(now)
    with db.transaction(conn):
        row = _same_tenant_row(conn, username, by)
        name = row["username"]
        conn.execute(
            "UPDATE auth_users SET password_hash = ?, updated_at = ? WHERE username = ?",
            (passwords.hash_password(password), clock.iso(moment), name),
        )
        _end_sessions(conn, name, moment)
        conn.execute("DELETE FROM auth_lockouts WHERE username = ?", (_lockout_key(name),))
        audit.record(
            conn, None, "operator", "auth_password_reset",
            {"username": name, "by": by.username, "tenant_id": by.tenant_id},
        )
    return _user_from(row)


# --------------------------------------------------------------------------------------- sign-in


def _locked_until(conn: sqlite3.Connection, key: str, now: datetime) -> datetime | None:
    row = conn.execute("SELECT locked_until FROM auth_lockouts WHERE username = ?", (key,)).fetchone()
    until = clock.parse(row["locked_until"]) if row else None
    return until if until is not None and now < until else None


def _note_failure(conn: sqlite3.Connection, key: str, name: str | None, now: datetime) -> None:
    """Count one wrong password against ``key``; lock it at the threshold. ``name`` is a known name or None."""
    row = conn.execute("SELECT failures, window_start FROM auth_lockouts WHERE username = ?", (key,)).fetchone()
    failures, start = 0, now
    if row is not None:
        started = clock.parse(row["window_start"])
        if started is not None and now - started < LOCKOUT_WINDOW:
            failures, start = int(row["failures"]), started
    failures += 1
    locked_until = None
    if failures >= LOCKOUT_THRESHOLD:
        locked_until = clock.iso(now + LOCKOUT_DURATION)
        failures, start = 0, now
        audit.record(
            conn, None, "system", "auth_locked_out",
            {"username": name, "known": name is not None, "until": locked_until},
        )
    conn.execute(
        "INSERT INTO auth_lockouts (username, failures, window_start, locked_until) VALUES (?, ?, ?, ?)"
        " ON CONFLICT (username) DO UPDATE SET failures = excluded.failures,"
        " window_start = excluded.window_start, locked_until = excluded.locked_until",
        (key, failures, clock.iso(start), locked_until),
    )


def sign_in(conn: sqlite3.Connection, username: Any, password: Any, *, now: datetime | None = None) -> SignedIn:
    """Check a username and password and start a session. Raises SignInRefused.

    A locked name is refused without looking at the password. An unknown name, a wrong password,
    a switched-off user and a demo user without the demo flag all get the same answer.
    """
    moment = _now(now)
    store.ensure_schema(conn)
    if demo_users_enabled():
        from app.auth import demo

        demo.ensure_demo_users(conn)
    key = _lockout_key(username)
    name = normalise_username(username)
    if _locked_until(conn, key, moment) is not None:
        raise SignInRefused("locked")
    row = _user_row(conn, name) if name else None
    if row is not None and _usable(row) and isinstance(password, str):
        ok = passwords.verify_password(password, row["password_hash"])
    else:
        passwords.spend_like_a_check(password)
        ok = False
    if not ok:
        with db.transaction(conn):
            known = row is not None
            audit.record(
                conn, None, "system", "auth_sign_in_failed",
                {"username": name if known else None, "known": known, "reason": "bad_credentials"},
            )
            _note_failure(conn, key, name if known else None, moment)
        raise SignInRefused("bad_credentials")

    user = _user_from(row)
    session_id = secrets.token_urlsafe(32)
    csrf_token = secrets.token_urlsafe(32)
    stamp = clock.iso(moment)
    with db.transaction(conn):
        conn.execute("DELETE FROM auth_lockouts WHERE username = ?", (key,))
        conn.execute("DELETE FROM auth_sessions WHERE expires_at < ?", (clock.iso(moment - SESSION_ROWS_KEPT),))
        conn.execute(
            "INSERT INTO auth_sessions (session_hash, username, tenant_id, csrf_token, created_at, last_seen_at,"
            " expires_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (_hash_session_id(session_id), user.username, user.tenant_id, csrf_token, stamp, stamp,
             clock.iso(moment + SESSION_MAX)),
        )
        audit.record(conn, None, "operator", "auth_signed_in", user.public())
    return SignedIn(user, cookie_for(session_id), csrf_token)


def session_from_cookie(
    conn: sqlite3.Connection, cookie: str | None, *, now: datetime | None = None
) -> Session | None:
    """The live session for a cookie value, or None (bad signature, unknown, ended, idle, too old,
    or its user switched off). Notes the activity, at most once a minute."""
    session_id = _session_id_from(cookie)
    if session_id is None:
        return None
    moment = _now(now)
    store.ensure_schema(conn)
    digest = _hash_session_id(session_id)
    row = conn.execute("SELECT * FROM auth_sessions WHERE session_hash = ?", (digest,)).fetchone()
    if row is None or row["ended_at"]:
        return None
    expires = clock.parse(row["expires_at"])
    last_seen = clock.parse(row["last_seen_at"])
    if expires is None or last_seen is None or moment >= expires or moment - last_seen >= SESSION_IDLE:
        return None
    user_row = _user_row(conn, row["username"])
    if not _usable(user_row):
        return None
    if moment - last_seen >= _TOUCH_EVERY:
        conn.execute("UPDATE auth_sessions SET last_seen_at = ? WHERE session_hash = ?", (clock.iso(moment), digest))
    return Session(_user_from(user_row), row["csrf_token"], expires)


def sign_out(conn: sqlite3.Connection, cookie: str | None, *, now: datetime | None = None) -> User | None:
    """End the session of this cookie for good. Returns its user, or None when there was no live session."""
    session = session_from_cookie(conn, cookie, now=now)
    session_id = _session_id_from(cookie)
    if session is None or session_id is None:
        return None
    with db.transaction(conn):
        conn.execute(
            "UPDATE auth_sessions SET ended_at = ? WHERE session_hash = ? AND ended_at IS NULL",
            (clock.iso(_now(now)), _hash_session_id(session_id)),
        )
        audit.record(
            conn, None, "operator", "auth_signed_out",
            {"username": session.user.username, "tenant_id": session.user.tenant_id, "why": "signed_out"},
        )
    return session.user
