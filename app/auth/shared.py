"""The Halley Desk shared sign-in for the console (X-04, Jira RR-149). Off unless ``HD_SSO=on``.

The platform helper ``app/auth/hd_sso.py`` talks to the identity service; it is a copy that is never
edited here. This module is what Renewals builds around it, following the helper's README:

* the ``HD_SSO_*`` settings, read once at start-up and refused when wrong (``configure_from_env``);
* ``RenewalsClient``: the helper's client with one change to its identity check. The helper accepts one
  fixed tenant (``HD_SSO_TENANT``); Renewals holds several tenants in one deployment, so it accepts the
  token's tenant when this deployment holds it (``held_tenants``) and refuses every other;
* mapping the shared roles onto the console's roles (``ROLE_MAP``; a dealer is refused);
* linking the person to their row in ``auth_users`` of the token's tenant (``link_person``);
* shared sessions in ``hd_sessions`` of that tenant's own database, checked again with the identity
  service once ``check_again_at`` has passed, with ten minutes of grace when it cannot be reached;
* ``SharedSessionMiddleware``: for a request with a live shared session, the tenant is the session's
  tenant. Any ``X-Tenant-ID`` header the browser sent is dropped before the tenant is chosen.

The tenants. ``app/data/tenants.json`` links a registry tenant to the identity service's tenant with
the optional key ``hd_tenant_id`` (``demo`` is linked to ``demo-motors``). A tenant this
deployment holds is a linked tenant of the registry; on a deployment pinned with ``RENEWALS_TENANT_ID``,
only the pinned one. ``HD_SSO_TENANT`` must name the identity service's tenant of the deployment's own
tenant (the pinned one, else ``demo``): start-up refuses any other value. It does not narrow who may
sign in on a deployment that is not pinned; the registry does.

With ``HD_SSO=off`` (the default) no client exists, the middleware passes every request straight on,
the four ``/auth/hd/`` addresses answer 404 and nothing here contacts the identity service.
"""

from __future__ import annotations

import asyncio
import dataclasses
import hashlib
import json
import logging
import os
import re
import secrets
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable, Iterable

from starlette.datastructures import MutableHeaders
from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app import audit, auth, clock, db, tenancy
from app.auth import hd_sso, store
from app.auth.roles import ROLES
from app.config import ConfigError, get_settings

log = logging.getLogger("renewals.shared_sign_in")

CLIENT_ID = "renewals"
SESSION_COOKIE = "renewals_hd_session"
SIGN_IN_KIND = "halley-desk"

# The session limits of the console's own sign-in (app.auth.service): 12 hours in all, 30 idle minutes.
MAX_SECONDS = 12 * 3600
IDLE_SECONDS = 30 * 60
TOUCH_SECONDS = 60  # last_seen_at is written at most this often
# When the identity service cannot be asked, carry on with what it last said, try again no sooner than
# RETRY_SECONDS later, and end the session GRACE_SECONDS after check_again_at (the helper's README).
RETRY_SECONDS = 30
GRACE_SECONDS = 10 * 60
# How long one request holds the right to ask again for a session: longer than one refresh can take.
CLAIM_SECONDS = 60

# docs/sign-in.md section 4. A dealer is refused: the console has no dealer view.
ROLE_MAP = {
    "administrator": "admin",
    "operations": "operator",
    "finance": "viewer",
    "compliance": "reviewer",
    "read-only": "viewer",
}
REFUSED_ROLES = ("dealer",)

# Stored as password_hash of a row made by the shared sign-in: it never matches a password.
NO_PASSWORD = "!halley-desk-sign-in-only"

DEALER_REFUSED = (
    "Your Halley Desk account is a dealer account. Ria Renewals has no dealer view, so a dealer account "
    "cannot open the console. Ask your administrator."
)
NO_ROLE = "Your Halley Desk role does not include the Ria Renewals console. Ask your administrator."
SWITCHED_OFF = "Your Ria Renewals account is switched off. Ask your administrator."
LINKED_ELSEWHERE = (
    "Your email address belongs to a Ria Renewals account that is linked to another Halley Desk account. "
    "Ask your administrator."
)
EMAIL_SHARED = (
    "More than one Ria Renewals account has your email address, so the sign-in cannot tell which is yours. "
    "Ask your administrator."
)
DEMO_ACCOUNT = "Your email address belongs to a demo account, which cannot be used with Halley Desk. Ask your administrator."
NOT_REACHED = "The Halley Desk sign-in could not be reached just now. Try again in a minute."


class NotAllowed(Exception):
    """Signed in at Halley Desk, but may not come in, for a reason of this product. ``message`` is safe
    to show the person; ``reason`` is a fixed code for the audit trail."""

    def __init__(self, reason: str, message: str):
        super().__init__(reason)
        self.reason = reason
        self.message = message


# --------------------------------------------------------------------------------------- tenants


def held_tenants() -> dict[str, str]:
    """The identity service's tenant alias -> registry tenant id, for every tenant this deployment holds
    and that is linked to the shared sign-in. Pinned (``RENEWALS_TENANT_ID``): the pinned tenant only."""
    links = tenancy.halley_desk_tenants()
    pinned = tenancy.pinned_tenant_id()
    if pinned:
        return {alias: tenant_id for alias, tenant_id in links.items() if tenant_id == pinned}
    return links


class _NeverATenant:
    """Put in place of HD_SSO_TENANT when a token names a tenant this deployment does not hold: it is
    equal to nothing, so the helper's own check refuses the token with ``wrong_tenant``."""

    def __eq__(self, other: object) -> bool:
        return False

    def __ne__(self, other: object) -> bool:
        return True

    __hash__ = object.__hash__


class _HelperView:
    """What the helper's identity check reads of its client: the settings, with the tenant set for one
    token. Anything else is the client's own."""

    def __init__(self, client: hd_sso.Client, tenant: Any):
        self._client = client
        self.settings = dataclasses.replace(client.settings, tenant=tenant)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._client, name)


class RenewalsClient(hd_sso.Client):
    """The shared helper's client for Renewals. Only ``_identity`` is overridden, and it runs the
    helper's own ``_identity`` (every check of docs/sign-in.md section 4, in the helper's order) with
    one difference: the tenant it compares with is the token's own tenant when this deployment holds
    it. A token naming any other tenant is refused with the helper's ``wrong_tenant``. A check added
    to the helper later applies here too, with no copy to keep in step."""

    def _identity(self, claims: dict) -> hd_sso.Identity:
        tenant = claims.get("tenant")
        held = isinstance(tenant, str) and tenant in held_tenants()
        return hd_sso.Client._identity(_HelperView(self, tenant if held else _NeverATenant()), claims)


# --------------------------------------------------------------------------------------- settings


@dataclass
class _State:
    settings: hd_sso.Settings
    client: RenewalsClient | None
    clock: Callable[[], float]


_state = _State(settings=hd_sso.Settings(), client=None, clock=time.time)


def configure(settings: hd_sso.Settings, *, clock: Callable[[], float] = time.time) -> None:
    """Use these settings from now on. Tests pass their own settings and clock."""
    client = RenewalsClient(settings, clock=clock) if settings.enabled else None
    _state.settings, _state.client, _state.clock = settings, client, clock


def check_deployment(settings: hd_sso.Settings) -> None:
    """The checks of this product, on top of the helper's own. Raises ConfigError."""
    if settings.client_id != CLIENT_ID:
        raise ConfigError(f"Refusing to start: HD_SSO_CLIENT_ID must be {CLIENT_ID} for Ria Renewals.")
    if not auth.enabled():
        raise ConfigError(
            "Refusing to start: HD_SSO=on needs RENEWALS_AUTH=on. The Halley Desk sign-in is a way into the "
            "console's sign-in, and its roles and checks are those of the console sign-in."
        )
    try:
        links = tenancy.halley_desk_tenants()
    except ValueError as error:
        raise ConfigError(f"Refusing to start: {error}") from None
    own = tenancy.deployment_tenant_id()
    own_alias = next((alias for alias, tenant_id in links.items() if tenant_id == own), None)
    if own_alias != settings.tenant:
        linked = f"linked to {own_alias}" if own_alias else "not linked to a Halley Desk tenant"
        raise ConfigError(
            f"Refusing to start: HD_SSO_TENANT is {settings.tenant}, but this deployment's own tenant {own} is "
            f"{linked} ({tenancy.HD_TENANT_KEY} in app/data/tenants.json)."
        )
    if (os.environ.get("RENEWALS_DATABASE_URL") or "").strip() and not tenancy.pinned_tenant_id():
        raise ConfigError(
            "Refusing to start: with RENEWALS_DATABASE_URL set, the tenants do not each have their own database, "
            "so HD_SSO=on needs the deployment pinned to one tenant (RENEWALS_TENANT_ID)."
        )


def configure_from_env() -> hd_sso.Settings:
    """Read the HD_SSO_* settings at start-up. Raises ConfigError naming what is wrong."""
    try:
        settings = hd_sso.Settings.from_env()
    except ValueError as error:
        raise ConfigError(f"Refusing to start: {error}.") from None
    if settings.enabled:
        check_deployment(settings)
    configure(settings)
    if settings.enabled:
        log.info(
            "The Halley Desk sign-in is on (issuer %s, tenants %s, password sign-in %s).",
            settings.issuer, ", ".join(sorted(held_tenants())), "off" if settings.only else "on",
        )
    return settings


def settings() -> hd_sso.Settings:
    return _state.settings


def enabled() -> bool:
    """True when HD_SSO is on (a client exists)."""
    return _state.client is not None


def password_sign_in_allowed() -> bool:
    """False only with HD_SSO=on and HD_SSO_ONLY=on: then the username and password sign-in is off."""
    return not (_state.client is not None and _state.settings.only)


def client() -> RenewalsClient:
    if _state.client is None:
        raise RuntimeError("HD_SSO is off")
    return _state.client


def _now() -> float:
    return _state.clock()


# --------------------------------------------------------------------------------------- roles


def refusal_for_roles(roles: Iterable[str]) -> NotAllowed | None:
    """Why these shared roles cannot open the console, or None when they can."""
    roles = tuple(roles)
    if any(role in REFUSED_ROLES for role in roles):
        return NotAllowed("dealer", DEALER_REFUSED)
    if not any(role in ROLE_MAP for role in roles):
        return NotAllowed("no_role", NO_ROLE)
    return None


def product_role(roles: Iterable[str]) -> str | None:
    """The console role for a set of shared roles: the highest mapping wins. None when the roles are
    refused: a dealer (even with another role: the console cannot limit a dealer to their own records),
    or no role that maps."""
    roles = tuple(roles)
    if refusal_for_roles(roles) is not None:
        return None
    return max((ROLE_MAP[role] for role in roles if role in ROLE_MAP), key=ROLES.index)


# --------------------------------------------------------------------------------------- the person's row

_NOT_A_NAME_CHARACTER = re.compile(r"[^a-z0-9._-]+")


def _free_username(conn: Any, email: str, sub: str) -> str:
    """A username for a new row, from the email address before the @, not taken in this tenant."""
    stem = _NOT_A_NAME_CHARACTER.sub("-", email.split("@", 1)[0].lower()).strip("._-")[:34]
    if len(stem) < 3:
        stem = f"hd-{stem}".strip("._-") if stem else "hd-user"
    candidates = [stem] + [f"{stem}-{number}" for number in range(2, 100)]
    candidates.append("hd-" + hashlib.sha256(sub.encode("utf-8")).hexdigest()[:16])
    for name in candidates:
        if conn.execute("SELECT 1 FROM auth_users WHERE username = ?", (name,)).fetchone() is None:
            return name
    raise NotAllowed("no_username", "No account could be made for you. Ask your administrator.")


def link_person(conn: Any, identity: hd_sso.Identity, role: str) -> str:
    """The username of the person's row in this tenant's database: found by ``hd_sub``, then by verified
    email ignoring case (``hd_sub`` is then stored on it and the link audited), or a new row with no
    password. A row's username, role and password are never changed. Raises NotAllowed."""
    store.ensure_schema(conn)
    with db.transaction(conn):
        row = conn.execute("SELECT * FROM auth_users WHERE hd_sub = ?", (identity.sub,)).fetchone()
        matched_by_email = False
        if row is None:
            # Compared here, not in SQL: SQLite's lower() folds only A to Z.
            found = [
                candidate for candidate in conn.execute("SELECT * FROM auth_users WHERE email IS NOT NULL")
                if str(candidate["email"]).strip().lower() == identity.email
            ]
            if len(found) > 1:
                raise NotAllowed("email_shared", EMAIL_SHARED)
            if found:
                row, matched_by_email = found[0], True
        if row is not None:
            if row["is_demo"]:
                raise NotAllowed("demo_account", DEMO_ACCOUNT)
            if row["disabled"]:
                raise NotAllowed("switched_off", SWITCHED_OFF)
            if row["hd_sub"] and row["hd_sub"] != identity.sub:
                raise NotAllowed("linked_elsewhere", LINKED_ELSEWHERE)
            if matched_by_email:
                conn.execute(
                    "UPDATE auth_users SET hd_sub = ?, updated_at = ? WHERE username = ? AND hd_sub IS NULL",
                    (identity.sub, clock.iso(), row["username"]),
                )
                audit.record(
                    conn, None, "system", "auth_hd_user_linked",
                    {"username": row["username"], "tenant_id": row["tenant_id"], "matched_by": "email",
                     "hd_sub": identity.sub},
                )
                log.info("Linked console user %s to a Halley Desk person by email", row["username"])
            return str(row["username"])
        username = _free_username(conn, identity.email, identity.sub)
        stamp = clock.iso()
        conn.execute(
            "INSERT INTO auth_users (username, tenant_id, role, password_hash, disabled, is_demo, created_at,"
            " updated_at, email, hd_sub) VALUES (?, ?, ?, ?, 0, 0, ?, ?, ?, ?)",
            (username, auth.DEFAULT_TENANT, role, NO_PASSWORD, stamp, stamp, identity.email, identity.sub),
        )
        audit.record(
            conn, None, "system", "auth_hd_user_created",
            {"username": username, "role": role, "tenant_id": auth.DEFAULT_TENANT, "hd_sub": identity.sub,
             "by": SIGN_IN_KIND},
        )
        log.info("Made console user %s at a first Halley Desk sign-in", username)
        return username


# --------------------------------------------------------------------------------------- sessions


@dataclass(frozen=True)
class SharedSession:
    """A live shared session, as the gate and the routes see it."""

    tenant_id: str  # the registry tenant: this request's tenant, whatever the browser's header said
    hd_tenant: str  # the identity service's tenant
    username: str
    user_tenant_id: str  # auth_users.tenant_id of the row
    role: str
    csrf_token: str = dataclasses.field(repr=False)
    name: str
    email: str
    expires_at: float
    products: tuple[str, ...] = ()  # the ``products`` claim as the identity service last gave it (top bar)

    def as_auth_session(self) -> Any:
        """The same shape as a password session (``app.auth.service.Session``)."""
        from app.auth import service

        user = service.User(self.username, self.role, self.user_tenant_id, False)
        return service.Session(user, self.csrf_token, datetime.fromtimestamp(self.expires_at, clock.IST))

    def public(self) -> dict[str, Any]:
        return {"sign_in": SIGN_IN_KIND, "tenant": self.tenant_id, "halley_desk_tenant": self.hd_tenant,
                "name": self.name}


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _identity_json(identity: hd_sso.Identity) -> str:
    return db.to_json({"email": identity.email, "name": identity.name, "roles": list(identity.roles),
                       "amr": list(identity.amr), "products": list(identity.products)})


def _end(conn: Any, row: Any, why: str | None) -> None:
    """Delete one session; audit it when ``why`` is given (not for a session that only ran out)."""
    with db.transaction(conn):
        gone = conn.execute("DELETE FROM hd_sessions WHERE session_hash = ?", (row["session_hash"],)).rowcount
        if gone and why:
            audit.record(conn, None, "system", "auth_hd_signed_out",
                         {"username": row["username"], "tenant_id": row["tenant_id"], "why": why})


def start_session(conn: Any, tenant_id: str, username: str, role: str, tokens: hd_sso.Tokens) -> tuple[str, str]:
    """Store a new shared session. Returns (cookie value, CSRF token). The cookie names the tenant, so
    the session is looked up in that tenant's database only."""
    sso, now, identity = client(), _now(), tokens.identity
    token, csrf_token = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    store.ensure_schema(conn)
    with db.transaction(conn):
        conn.execute("DELETE FROM hd_sessions WHERE started_at < ?", (now - MAX_SECONDS,))
        conn.execute(
            "INSERT INTO hd_sessions (session_hash, tenant_id, hd_tenant, username, hd_sub, hd_sid, refresh_token,"
            " id_token, identity, role, csrf_token, check_again_at, claimed_until, started_at, last_seen_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)",
            (_hash(token), tenant_id, identity.tenant, username, identity.sub, identity.sid,
             sso.seal(tokens.refresh_token), sso.seal(tokens.id_token), _identity_json(identity), role,
             csrf_token, tokens.check_again_at, now, now),
        )
        audit.record(
            conn, None, "operator", "auth_hd_signed_in",
            {"username": username, "role": role, "tenant_id": tenant_id, "halley_desk_tenant": identity.tenant,
             "shared_roles": list(identity.roles), "amr": list(identity.amr)},
        )
    return f"{tenant_id}.{token}", csrf_token


def _session_row(conn: Any, session_hash: str) -> Any:
    return conn.execute("SELECT * FROM hd_sessions WHERE session_hash = ?", (session_hash,)).fetchone()


def _check_again(conn: Any, row: Any, now: float) -> Any:
    """Ask the identity service again for a session whose check_again_at has passed. Returns the row in
    force afterwards, or None when the session has ended (it is then deleted). One check at a time per
    session: a request claims the check in the database first."""
    sso, digest = client(), row["session_hash"]
    with db.transaction(conn):
        claimed = conn.execute(
            "UPDATE hd_sessions SET claimed_until = ? WHERE session_hash = ? AND check_again_at <= ?"
            " AND claimed_until <= ?",
            (now + CLAIM_SECONDS, digest, now, now),
        ).rowcount == 1
    if not claimed:
        # Another request is checking, or tried a moment ago and could not reach the service: carry on
        # with what the row holds now (gone: the session has ended).
        return _session_row(conn, digest)
    refresh_token = sso.unseal(row["refresh_token"])
    if not refresh_token:  # sealed with a secret that has since changed
        _end(conn, row, "tokens could not be unsealed")
        return None
    try:
        tokens = sso.refresh(refresh_token, row["hd_sub"])
    except hd_sso.Refused as refused:
        log.info("Shared session of %s ended at a check: %s (%s)", row["username"], refused.reason, refused.detail)
        _end(conn, row, f"refused at a check: {refused.reason}")
        return None
    except hd_sso.SsoError as error:
        if _now() >= row["check_again_at"] + GRACE_SECONDS:
            log.warning("Shared session of %s ended: the identity service was not reached for ten minutes (%s)",
                        row["username"], error)
            _end(conn, row, "identity service not reached for ten minutes")
            return None
        log.warning("The identity service was not reached for %s; carrying on, next try in %d s (%s)",
                    row["username"], RETRY_SECONDS, error)
        conn.execute("UPDATE hd_sessions SET claimed_until = ? WHERE session_hash = ?", (_now() + RETRY_SECONDS, digest))
        return _session_row(conn, digest)
    identity = tokens.identity
    role = product_role(identity.roles)
    if role is None or identity.tenant != row["hd_tenant"]:
        why = "role refused at a check" if role is None else "tenant changed at a check"
        _end(conn, row, why)
        return None
    with db.transaction(conn):
        stored = conn.execute(
            "UPDATE hd_sessions SET refresh_token = ?, id_token = ?, identity = ?, role = ?, check_again_at = ?,"
            " claimed_until = 0 WHERE session_hash = ?",
            (sso.seal(tokens.refresh_token), sso.seal(tokens.id_token), _identity_json(identity), role,
             tokens.check_again_at, digest),
        ).rowcount
    return _session_row(conn, digest) if stored == 1 else None  # 0: ended meanwhile (signed out elsewhere)


def resolve(tenant_id: str, token: str) -> SharedSession | None:
    """The live shared session for a token, in the current tenant scope (which must be ``tenant_id``),
    or None. Checks again with the identity service when it is due. Blocking: call from a worker thread."""
    now = _now()
    conn = db.connect()
    try:
        store.ensure_schema(conn)
        row = conn.execute(
            "SELECT * FROM hd_sessions WHERE session_hash = ? AND tenant_id = ?", (_hash(token), tenant_id)
        ).fetchone()
        if row is None:
            return None
        if now >= row["started_at"] + MAX_SECONDS or now - row["last_seen_at"] >= IDLE_SECONDS:
            _end(conn, row, None)
            return None
        user = conn.execute("SELECT * FROM auth_users WHERE username = ?", (row["username"],)).fetchone()
        if user is None or user["disabled"] or user["hd_sub"] != row["hd_sub"]:
            _end(conn, row, "the console account was switched off or unlinked")
            return None
        if now >= row["check_again_at"]:
            row = _check_again(conn, row, now)
            if row is None:
                return None
        if now - row["last_seen_at"] >= TOUCH_SECONDS:
            conn.execute("UPDATE hd_sessions SET last_seen_at = ? WHERE session_hash = ?", (now, row["session_hash"]))
        identity = db.from_json(row["identity"], {})
        products = identity.get("products")
        if not isinstance(products, list):  # a session stored before the top bar: this product until the next check
            products = [CLIENT_ID]
        return SharedSession(
            tenant_id=row["tenant_id"], hd_tenant=row["hd_tenant"], username=row["username"],
            user_tenant_id=user["tenant_id"], role=row["role"], csrf_token=row["csrf_token"],
            name=str(identity.get("name") or ""), email=str(identity.get("email") or ""),
            expires_at=float(row["started_at"]) + MAX_SECONDS,
            products=tuple(str(product) for product in products),
        )
    finally:
        conn.close()


def _split_cookie(cookie: str | None) -> tuple[str, str] | None:
    """(tenant id, token) of a session cookie whose tenant this deployment holds, or None."""
    if not cookie or not isinstance(cookie, str) or len(cookie) > 200:
        return None
    tenant_id, _, token = cookie.partition(".")
    if not token or tenant_id not in held_tenants().values():
        return None
    return tenant_id, token


def find_session(cookie: str | None) -> SharedSession | None:
    """The live shared session behind a cookie, or None. Blocking: call from a worker thread."""
    parts = _split_cookie(cookie) if enabled() else None
    if parts is None:
        return None
    with tenancy.tenant_scope(parts[0]):
        return resolve(*parts)


def end_session_for_cookie(cookie: str | None, why: str) -> str | None:
    """Sign-out: delete the session behind this cookie. Returns its id token (the identity service's
    sign-out page takes it as a hint), or None. Blocking."""
    parts = _split_cookie(cookie) if enabled() else None
    if parts is None:
        return None
    tenant_id, token = parts
    with tenancy.tenant_scope(tenant_id):
        conn = db.connect()
        try:
            store.ensure_schema(conn)
            row = conn.execute(
                "SELECT * FROM hd_sessions WHERE session_hash = ? AND tenant_id = ?", (_hash(token), tenant_id)
            ).fetchone()
            if row is None:
                return None
            _end(conn, row, why)
            return client().unseal(row["id_token"])
        finally:
            conn.close()


def end_sessions(*, sid: str | None, sub: str | None) -> int:
    """Back-channel logout: end every session of that identity session (or of that person when the
    notice names no session), in every tenant this deployment holds. Password sessions are not touched."""
    if not sid and not sub:
        return 0
    ended = 0
    for tenant_id in sorted(set(held_tenants().values())):
        with tenancy.tenant_scope(tenant_id):
            if not (os.environ.get("RENEWALS_DATABASE_URL") or "").strip() and not get_settings().db_path.exists():
                continue  # this tenant's database was never made, so it holds no session
            conn = db.connect()
            try:
                store.ensure_schema(conn)
                column, value = ("hd_sid", sid) if sid else ("hd_sub", sub)
                for row in conn.execute(f"SELECT * FROM hd_sessions WHERE {column} = ?", (value,)).fetchall():
                    _end(conn, row, "signed out at Halley Desk")
                    ended += 1
            finally:
                conn.close()
    return ended


def record_refusal(tenant_id: str, reason: str, identity: hd_sso.Identity) -> None:
    """Audit a person this product refused (a dealer, a switched-off account, ...) in their tenant."""
    with tenancy.tenant_scope(tenant_id):
        conn = db.connect()
        try:
            with db.transaction(conn):
                audit.record(conn, None, "system", "auth_hd_refused",
                             {"reason": reason, "tenant_id": tenant_id, "hd_sub": identity.sub})
        finally:
            conn.close()


def finish_sign_in(tokens: hd_sso.Tokens) -> tuple[str, str]:
    """After the helper accepted a sign-in: map the role, link the row and start the session in the
    token's tenant. Returns (cookie value, CSRF token). Raises NotAllowed. Blocking."""
    identity = tokens.identity
    tenant_id = held_tenants().get(identity.tenant)
    if tenant_id is None:  # the client already refused it; this is a second lock on the same door
        raise NotAllowed("wrong_tenant", hd_sso.Refused.MESSAGES["wrong_tenant"])
    refusal = refusal_for_roles(identity.roles)
    if refusal is not None:
        record_refusal(tenant_id, refusal.reason, identity)
        raise refusal
    role = product_role(identity.roles)
    with tenancy.tenant_scope(tenant_id):
        conn = db.connect()
        try:
            try:
                username = link_person(conn, identity, role)
            except NotAllowed as refused:
                with db.transaction(conn):
                    audit.record(conn, None, "system", "auth_hd_refused",
                                 {"reason": refused.reason, "tenant_id": tenant_id, "hd_sub": identity.sub})
                raise
            return start_session(conn, tenant_id, username, role, tokens)
        finally:
            conn.close()


# --------------------------------------------------------------------------------------- the middleware

TENANT_HEADER = tenancy.TENANT_HEADER


def _with_cookie_cleared(send: Send) -> Send:
    """Forget the session cookie on the way out, unless the answer sets it itself (a new sign-in)."""

    async def wrapped(message: Message) -> None:
        if message["type"] == "http.response.start":
            headers = MutableHeaders(raw=list(message.get("headers", [])))
            prefix = SESSION_COOKIE + "="
            if not any(value.startswith(prefix) for value in headers.getlist("set-cookie")):
                headers.append("set-cookie", f"{SESSION_COOKIE}=; Max-Age=0; Path=/; HttpOnly; SameSite=Lax")
            message = {**message, "headers": headers.raw}
        await send(message)

    return wrapped


class SharedSessionMiddleware:
    """Runs before the tenant is chosen. For a request with a live shared session: drop every
    ``X-Tenant-ID`` header the browser sent and name the session's tenant instead, and hand the session
    to the gate (``scope["state"]["hd_session"]``). With HD_SSO off, or no shared session cookie, the
    request goes on untouched."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not enabled():
            await self.app(scope, receive, send)
            return
        cookie = Request(scope).cookies.get(SESSION_COOKIE)
        if not cookie:
            await self.app(scope, receive, send)
            return
        session = await asyncio.to_thread(find_session, cookie)
        if session is None:
            await self.app(scope, receive, _with_cookie_cleared(send))
            return
        headers = [(name, value) for name, value in scope.get("headers", []) if name.lower() != TENANT_HEADER]
        headers.append((TENANT_HEADER, session.tenant_id.encode("ascii")))
        scope = {**scope, "headers": headers}
        scope.setdefault("state", {})["hd_session"] = session
        await self.app(scope, receive, send)


def session_of(scope: Scope) -> SharedSession | None:
    """The shared session the middleware found for this request, or None."""
    state = scope.get("state")
    found = state.get("hd_session") if isinstance(state, dict) else None
    return found if isinstance(found, SharedSession) else None


__all__ = [
    "CLIENT_ID", "ROLE_MAP", "SESSION_COOKIE", "NotAllowed", "RenewalsClient", "SharedSession",
    "SharedSessionMiddleware", "check_deployment", "client", "configure", "configure_from_env", "enabled",
    "end_session_for_cookie", "end_sessions", "find_session", "finish_sign_in", "held_tenants", "link_person",
    "password_sign_in_allowed", "product_role", "refusal_for_roles", "resolve", "session_of", "settings",
    "start_session",
]
