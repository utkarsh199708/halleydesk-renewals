"""Signing, the access-code gate and the HTTP safety middleware (PRD 11.8).

* One secret. It comes from RENEWALS_SECRET; if that is unset it is read from
  ``var/secret``; if that file does not exist it is generated once and saved
  there, so pay links and document links survive a restart (FR-64).
* ``sign_token`` / ``verify_token`` make the signed, expiring links. A link is
  also bound to the reset generation, so Reset demo ends every older link, and a
  pay or document link to its row's stamp (``row_key``, ``verify_row_token``), so a
  row made again under the same id is not opened by an older link (RR-101).
* ``hmac_sign`` / ``hmac_verify`` sign raw bodies (payment events).
* Three small middlewares: response headers, a 64 KB body cap (5 MB for the outcome-feed
  import, RR-155), and the access code gate used when the app is reachable from other
  machines (FR-52, FR-56).

Nothing in this module logs or returns the secret, the access code or a token.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import json
import logging
import os
import re
import secrets
import time
from collections import deque
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import urlsplit

from starlette.datastructures import Headers, MutableHeaders
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app import clock
from app.config import get_settings, set_request_base

log = logging.getLogger("renewals.security")

MAX_BODY_BYTES = 64 * 1024
ACCESS_COOKIE = "renewals_access"
ACCESS_COOKIE_TTL = 12 * 60 * 60  # seconds
LOGIN_PATH = "/login"

_secret_cache: dict[str, bytes] = {}


# --------------------------------------------------------------------------
# The secret and the keys derived from it
# --------------------------------------------------------------------------


def _read_or_create_secret(path: Path) -> bytes:
    """Read the saved secret, or generate one and save it with owner-only permissions."""
    for _ in range(3):
        try:
            saved = path.read_text(encoding="ascii").strip()
        except FileNotFoundError:
            saved = ""
        if saved:
            return saved.encode("ascii")
        path.parent.mkdir(parents=True, exist_ok=True)
        fresh = secrets.token_urlsafe(48)
        try:
            handle = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            # Another process saved one first, or left an empty file behind.
            if path.stat().st_size == 0:
                path.unlink(missing_ok=True)
            continue
        with os.fdopen(handle, "w", encoding="ascii") as out:
            out.write(fresh)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass  # not every file system has owner-only permissions
        return fresh.encode("ascii")
    raise RuntimeError("Could not read or create the signing secret file.")


def _secret() -> bytes:
    settings = get_settings()
    if settings.secret:
        return settings.secret.encode("utf-8")
    key = str(settings.secret_path)
    if key not in _secret_cache:
        _secret_cache[key] = _read_or_create_secret(settings.secret_path)
    return _secret_cache[key]


def derive_key(purpose: str) -> bytes:
    """A signing key for one purpose ('link', 'event', ...), derived from the one secret."""
    return hmac.new(_secret(), b"renewals:" + purpose.encode("utf-8"), hashlib.sha256).digest()


# --------------------------------------------------------------------------
# The link generation (RR-101)
# --------------------------------------------------------------------------
#
# Reset demo empties every table, so row ids start again and the next owner's payment or policy gets
# the id an older link names. The secret survives a reset (FR-64), so the links are bound to a
# "generation" instead: a random word saved in a file beside the database, replaced on every reset.
# The key of a pay or document link is derived from the secret and that word, so a link made before a
# reset no longer verifies after it. A restart reads the same file, so links still survive a restart.
# No file (a database that was never reset) is the first generation and uses the plain link key.
# The access cookie keeps the plain link key: a reset does not log the founder out.


def _generation_path() -> Path:
    db_path = get_settings().db_path
    return db_path.with_name(db_path.name + ".link-generation")


def link_generation() -> str:
    """The current link generation: the saved word, or "" when no reset has made one yet."""
    try:
        return _generation_path().read_text(encoding="ascii").strip()
    except FileNotFoundError:
        return ""


def new_link_generation() -> None:
    """Start a new link generation: every pay and document link made before this stops verifying.

    Called by Reset demo before the demo is built again. The word is written to a temporary file and
    moved into place, so a reader sees the old word or the new one, never half a word.
    """
    path = _generation_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + f".{os.getpid()}.tmp")
    temporary.write_text(secrets.token_urlsafe(16), encoding="ascii")
    os.replace(temporary, path)


def _link_key() -> bytes:
    """The key of pay and document links: the plain link key bound to the current generation."""
    generation = link_generation()
    base = derive_key("link")
    if not generation:
        return base
    return hmac.new(base, b"generation:" + generation.encode("ascii"), hashlib.sha256).digest()


# --------------------------------------------------------------------------
# Signed, expiring tokens
# --------------------------------------------------------------------------


class TokenError(ValueError):
    """The token cannot be trusted."""


class TokenInvalid(TokenError):
    """The token is malformed or its signature does not match."""


class TokenExpired(TokenError):
    """The signature is right but the token is past its expiry time."""


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text.encode("ascii") + b"=" * (-len(text) % 4))


def sign_token(payload: dict[str, Any], ttl_seconds: int, *, key: bytes | None = None) -> str:
    """Sign ``payload`` with an expiry ``ttl_seconds`` from now.

    token = base64url(payload) + "." + base64url(HMAC-SHA256(key, payload)).
    The payload gets an ``exp`` field (seconds since 1970). It is readable by
    anyone who holds the token, so put ids in it, never personal details.
    ``key`` defaults to the link key of the current generation (RR-101), so a
    token made before a Reset demo does not verify after it.
    """
    body = dict(payload)
    body["exp"] = int(clock.now().timestamp()) + int(ttl_seconds)
    raw = json.dumps(body, separators=(",", ":"), sort_keys=True).encode("utf-8")
    signature = hmac.new(key if key is not None else _link_key(), raw, hashlib.sha256).digest()
    return f"{_b64(raw)}.{_b64(signature)}"


def verify_token(token: str, *, key: bytes | None = None, ignore_expiry: bool = False) -> dict[str, Any]:
    """Return the payload of a token made by ``sign_token`` with the same ``key``.

    Raises TokenInvalid for a malformed or tampered token, or one made before
    the last Reset demo, and TokenExpired for one that is past its time. Both
    are TokenError.
    """
    try:
        raw_part, signature_part = token.split(".")
        raw = _unb64(raw_part)
        signature = _unb64(signature_part)
    except (AttributeError, ValueError, UnicodeError):
        raise TokenInvalid("This link is not valid.") from None
    expected = hmac.new(key if key is not None else _link_key(), raw, hashlib.sha256).digest()
    if not hmac.compare_digest(signature, expected):
        raise TokenInvalid("This link is not valid.")
    try:
        payload = json.loads(raw)
        expires = int(payload["exp"])
    except (ValueError, KeyError, TypeError):
        raise TokenInvalid("This link is not valid.") from None
    if clock.now().timestamp() > expires and not ignore_expiry:
        raise TokenExpired("This link has expired.")
    return payload


# --------------------------------------------------------------------------
# Links bound to their row (RR-101)
# --------------------------------------------------------------------------
#
# A re-seeded book (a restart on Cloud Run loses the var directory, so also the saved generation, while the
# secret comes from RENEWALS_SECRET) starts the row ids again under the same key. So a pay link is also
# bound to its payment's ``created_at`` and a document link to its policy's ``issued_at``: the route reads
# the row the link names and checks the link against that row's stamp. A row made later under the same id
# has another stamp, and the old link does not open it.


def row_key(stamp: str | None) -> bytes:
    """The key of a link to one row: the link key of the current generation bound to the row's stamp."""
    return hmac.new(_link_key(), b"row:" + str(stamp or "").encode("utf-8"), hashlib.sha256).digest()


MAX_TOKEN_LENGTH = 512
"""The longest token ``peek_token`` will read. A real pay or document link is about 140 characters."""


def peek_token(token: str) -> dict[str, Any] | None:
    """The payload of a token WITHOUT checking it, or None when it cannot be read.

    Only for finding the row whose stamp the token must then be checked against (``verify_row_token``).
    Nothing read here may be shown or acted on before that check. The input is anyone's, and it is read
    before its signature is checked, so it is bounded first: a token longer than ``MAX_TOKEN_LENGTH`` is
    not read at all, and a payload that cannot be decoded (a deeply nested one raises RecursionError) is
    not valid. It never raises.
    """
    if not isinstance(token, str) or len(token) > MAX_TOKEN_LENGTH:
        return None
    try:
        raw_part, _ = token.split(".")
        payload = json.loads(_unb64(raw_part))
    except (AttributeError, ValueError, UnicodeError, RecursionError):
        return None
    return payload if isinstance(payload, dict) else None


MAX_ROW_ID = 2**63 - 1  # the largest id SQLite can hold


def row_id(value: Any) -> int | None:
    """An id read from an unverified token as a row id, or None when no row can have it (RR-101).

    Checked before the lookup: SQLite cannot take an integer beyond 64 bits, and such a link is simply
    not valid, never a server error.
    """
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= MAX_ROW_ID:
        return None
    return value


def verify_row_token(token: str, stamp: str | None, *, ignore_expiry: bool = False) -> dict[str, Any]:
    """Verify a link against the row it names. Raises TokenInvalid or TokenExpired like ``verify_token``.

    A token that is not bound to this row never opens it. A token that is not bound to any row but is
    otherwise genuine (made before this rule) is only told apart when it has expired, so the owner reads
    "expired" (410), never another owner's row.

    ``ignore_expiry`` lets a genuine link to this row past its time through, for a reader that has a reason
    to answer about a settled row (a paid payment: the "already paid" page). The signature and the row
    binding are always checked; an unbound link never benefits.
    """
    try:
        return verify_token(token, key=row_key(stamp), ignore_expiry=ignore_expiry)
    except TokenInvalid:
        verify_token(token)  # raises TokenExpired (or TokenInvalid) for an unbound link
        raise TokenInvalid("This link is not valid.") from None


def new_link_generation_if_the_book_is_empty() -> None:
    """At start-up, before an empty book is seeded: a new link generation, so no link of an earlier book
    verifies on the rows of the new one. A start-up that finds a book changes nothing (FR-64)."""
    from app import db

    conn = db.connect()
    try:
        empty = conn.execute("SELECT 1 FROM renewals LIMIT 1").fetchone() is None
    finally:
        conn.close()
    if empty:
        new_link_generation()


def hmac_sign(raw_body: bytes, purpose: str = "event") -> str:
    """HMAC-SHA256 of a raw body, as hex."""
    return hmac.new(derive_key(purpose), raw_body, hashlib.sha256).hexdigest()


def hmac_verify(raw_body: bytes, signature: str | None, purpose: str = "event") -> bool:
    """True when ``signature`` is the HMAC of ``raw_body``. Constant-time compare."""
    if not signature or not isinstance(signature, str):
        return False
    return hmac.compare_digest(hmac_sign(raw_body, purpose), signature.strip().lower())


def sign_value(value: str, purpose: str) -> str:
    """A short HMAC signature of ``value`` for one purpose, as base64url (RR-22 session cookies)."""
    return _b64(hmac.new(derive_key(purpose), value.encode("utf-8"), hashlib.sha256).digest())


def signed_value_ok(value: str, signature: str | None, purpose: str) -> bool:
    """True when ``signature`` was made by ``sign_value`` for this value and purpose. Constant-time."""
    if not isinstance(value, str) or not isinstance(signature, str) or not signature:
        return False
    return hmac.compare_digest(sign_value(value, purpose).encode("ascii"), signature.encode("utf-8", "replace"))


# --------------------------------------------------------------------------
# The access code (FR-52, D-19)
# --------------------------------------------------------------------------

_OPEN_EXACT = frozenset({"/healthz", "/api/healthz", LOGIN_PATH, "/webhooks/whatsapp"})
_OPEN_PDF = re.compile(r"^/api/policies/[^/]+/pdf$")

_failed_logins: deque[tuple[float, str]] = deque(maxlen=4096)
_FAILED_LOGIN_LIMIT = 10  # wrong codes or passwords allowed per minute, per client address (RR-159)
PROXY_HOPS_ENV = "RENEWALS_PROXY_HOPS"
"""How many proxies in front of the app append to X-Forwarded-For (default 1: Caddy, or Cloud Run's own front
end). Set 2 behind Cloud Run with an external load balancer in front."""


def is_open_path(path: str) -> bool:
    """Paths that need no access code: health, login, the pay page, signed document links.

    The pay page and the document links carry their own signed token.
    """
    if ".." in path or "\\" in path or "//" in path:
        return False
    if path in _OPEN_EXACT:
        return True
    if path.startswith("/pay/"):
        return True
    return bool(_OPEN_PDF.match(path))


def _code_mark(access_code: str) -> str:
    """A short fingerprint of the access code, so a changed code ends old sessions."""
    return hmac.new(derive_key("access"), access_code.encode("utf-8"), hashlib.sha256).hexdigest()[:16]


def check_access_code(candidate: str | None) -> bool:
    """Is this the configured access code? Constant-time compare; False when none is set."""
    expected = get_settings().access_code
    if not expected or not isinstance(candidate, str):
        return False
    return hmac.compare_digest(candidate.strip().encode("utf-8"), expected.encode("utf-8"))


def _proxy_hops() -> int:
    raw = (os.environ.get(PROXY_HOPS_ENV) or "").strip()
    return int(raw) if raw.isascii() and raw.isdigit() and 1 <= int(raw) <= 5 else 1


def client_address(scope: Scope) -> str:
    """The visitor's address, for the wrong-try limit (RR-159).

    On this machine only (bound to loopback) it is the connection's own peer. Behind a proxy it is the entry
    the nearest proxy appended to X-Forwarded-For (``RENEWALS_PROXY_HOPS`` from the right), never the leftmost
    entry, which the visitor writes (uvicorn's ``scope["client"]`` is that leftmost entry when every proxy is
    trusted). An IPv6 address counts by its /64, which one visitor usually holds whole.
    """
    peer = scope.get("client")
    address = str(peer[0]) if peer else ""
    if not get_settings().is_loopback:
        values = [value.decode("latin-1") for name, value in scope.get("headers", [])
                  if name.lower() == b"x-forwarded-for"]
        entries = [entry.strip() for entry in ",".join(values).split(",") if entry.strip()]
        if entries:
            address = entries[-min(_proxy_hops(), len(entries))]
    try:
        bracketed = re.fullmatch(r"\[([^\]]+)\](?::\d+)?", address)  # [v6]:port
        with_port = re.fullmatch(r"(\d+\.\d+\.\d+\.\d+):\d+", address)  # v4:port
        address = bracketed.group(1) if bracketed else with_port.group(1) if with_port else address
        parsed = ipaddress.ip_address(address)
    except ValueError:
        return address.lower()[:64] or "unknown"
    if isinstance(parsed, ipaddress.IPv6Address):
        if parsed.ipv4_mapped is not None:
            return str(parsed.ipv4_mapped)
        return str(ipaddress.ip_network(f"{parsed}/64", strict=False))
    return str(parsed)


def login_allowed(client: str = "") -> bool:
    """False for a minute after too many wrong codes or passwords from this client address.

    Counted per address, not across all visitors, so one caller cannot lock everyone out (RR-159; F-SEC-2).
    A console user name has its own lockout as well (``app.auth.service``).
    """
    cutoff = time.monotonic() - 60
    return sum(1 for moment, who in _failed_logins if moment > cutoff and who == client) < _FAILED_LOGIN_LIMIT


def note_failed_login(client: str = "") -> None:
    _failed_logins.append((time.monotonic(), client))


def make_access_cookie() -> str:
    """The value of the access cookie for someone who gave the right code."""
    code = get_settings().access_code or ""
    return sign_token({"scope": "access", "mark": _code_mark(code)}, ACCESS_COOKIE_TTL, key=derive_key("link"))


def access_cookie_ok(value: str | None) -> bool:
    """Is this cookie value a live session for the current access code?"""
    code = get_settings().access_code
    if not code or not value:
        return False
    try:
        payload = verify_token(value, key=derive_key("link"))  # not bound to the reset generation
    except TokenError:
        return False
    return payload.get("scope") == "access" and hmac.compare_digest(str(payload.get("mark", "")), _code_mark(code))


def request_scheme(scope: Scope) -> str:
    """http or https, as the visitor's browser sees it (a proxy says so in a header)."""
    forwarded = Headers(scope=scope).get("x-forwarded-proto", "")
    scheme = forwarded.split(",")[0].strip().lower() or scope.get("scheme", "http")
    return scheme if scheme in ("http", "https") else "http"


# --------------------------------------------------------------------------
# Response headers (FR-56)
# --------------------------------------------------------------------------

_INLINE_SCRIPT = re.compile(rb"<script\b([^>]*)>(.*?)</script\s*>", re.IGNORECASE | re.DOTALL)
_HAS_SRC = re.compile(rb"\bsrc\s*=", re.IGNORECASE)
_HTML_BUFFER_LIMIT = 2 * 1024 * 1024

_BASE_HEADERS = (
    ("x-content-type-options", "nosniff"),
    ("referrer-policy", "no-referrer"),
    ("x-frame-options", "SAMEORIGIN"),
    ("cache-control", "no-store"),
)


def inline_script_hashes(html: bytes) -> list[str]:
    """CSP hash sources for the inline scripts in a page the server itself wrote."""
    hashes = []
    for attributes, content in _INLINE_SCRIPT.findall(html):
        if _HAS_SRC.search(attributes) or not content.strip():
            continue
        text = content.replace(b"\r\n", b"\n").replace(b"\r", b"\n")  # as the browser reads it
        digest = base64.b64encode(hashlib.sha256(text).digest()).decode("ascii")
        hashes.append(f"'sha256-{digest}'")
    return hashes


def content_security_policy(script_hashes: Iterable[str] = (), form_targets: Iterable[str] = ()) -> str:
    """The content security policy for an HTML page.

    Everything loads from this origin only. Scripts run only from our own files,
    or when they are part of the HTML the server sent (allowed by hash). A script
    or an event handler added in the browser, for example through message text,
    does not run. A page that builds HTML on the server must still escape
    anything it did not write itself.

    ``form_targets`` are other origins a form on the page may end up at: while the
    Halley Desk sign-in is on, the identity service's, because the top bar's "Sign
    out" form is answered with a redirect there (X-07). Otherwise there are none.
    """
    script_src = " ".join(["'self'", *script_hashes])
    form_action = " ".join(["'self'", *form_targets])
    return "; ".join(
        [
            "default-src 'self'",
            f"script-src {script_src}",
            "style-src 'self' 'unsafe-inline'",
            "img-src 'self' data:",
            "connect-src 'self'",
            "frame-src 'self'",
            "frame-ancestors 'self'",
            "object-src 'self'",
            "base-uri 'none'",
            f"form-action {form_action}",
        ]
    )


def sign_in_form_targets() -> list[str]:
    """The identity service's origin while the Halley Desk sign-in is on (X-07), else nothing."""
    from app.auth import shared

    if not shared.enabled():
        return []
    parts = urlsplit(shared.settings().issuer)
    return [f"{parts.scheme}://{parts.netloc}"] if parts.scheme and parts.netloc else []


def _safe_path(path: str) -> str:
    """A request path for a log line, with long parts (tokens) cut out."""
    return "/".join(part if len(part) <= 24 else "..." for part in path.split("/"))


class SecurityHeadersMiddleware:
    """Adds the safety headers to every response, and a content security policy to every page.

    A route that sets one of these headers itself keeps its own value. Also
    notes the address the request came to, for links built during the request.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        set_request_base(request_scheme(scope), Headers(scope=scope).get("host"))

        held_start: Message | None = None
        chunks: list[bytes] = []
        started = False

        async def flush_html(more_body: bool) -> None:
            nonlocal held_start, started
            body = b"".join(chunks)
            chunks.clear()
            headers = MutableHeaders(raw=held_start["headers"])
            hashes = [] if more_body else inline_script_hashes(body)
            headers["content-security-policy"] = content_security_policy(hashes, sign_in_form_targets())
            start, held_start = held_start, None
            started = True
            await send(start)
            await send({"type": "http.response.body", "body": body, "more_body": more_body})

        async def send_with_headers(message: Message) -> None:
            nonlocal held_start, started
            if message["type"] == "http.response.start":
                message["headers"] = list(message.get("headers", []))
                headers = MutableHeaders(raw=message["headers"])
                for name, value in _BASE_HEADERS:
                    if name not in headers:
                        headers[name] = value
                is_page = headers.get("content-type", "").lower().startswith("text/html")
                if is_page and "content-security-policy" not in headers and "content-encoding" not in headers:
                    held_start = message  # wait for the body, to allow its own inline scripts by hash
                    return
                started = True
                await send(message)
            elif message["type"] == "http.response.body" and held_start is not None:
                chunks.append(message.get("body", b""))
                more_body = bool(message.get("more_body", False))
                if not more_body or sum(len(chunk) for chunk in chunks) > _HTML_BUFFER_LIMIT:
                    await flush_html(more_body)
            else:
                await send(message)

        try:
            await self.app(scope, receive, send_with_headers)
        except Exception:
            log.error("Unhandled error on %s %s", scope.get("method"), _safe_path(scope.get("path", "")))
            if not started:
                response = JSONResponse({"detail": "Something went wrong on the server."}, status_code=500)
                held_start = None
                await response(scope, receive, send_with_headers)
            raise


# --------------------------------------------------------------------------
# Body cap (FR-56)
# --------------------------------------------------------------------------


class BodyLimitMiddleware:
    """Refuses a request body over 64 KB with HTTP 413, before any route runs.

    ``larger`` names the few routes that take more, each with its own limit and refusal text: today only
    the outcome-feed import (RR-155), a CSV file of up to 5 MB, wired in ``app.main``. Such a body is not
    held here: a declared length over the route's limit is refused at once, and the rest is passed on as
    it arrives and counted, so the access gate behind this middleware refuses a caller before any of it
    is read, and the route reads it as a stream.
    """

    def __init__(
        self,
        app: ASGIApp,
        max_bytes: int = MAX_BODY_BYTES,
        larger: dict[tuple[str, str], tuple[int, str]] | None = None,
    ) -> None:
        self.app = app
        self.max_bytes = max_bytes
        self.larger = dict(larger or {})

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("method") in ("GET", "HEAD", "OPTIONS"):
            await self.app(scope, receive, send)
            return

        route_limit = self.larger.get((scope.get("method", ""), scope.get("path", "")))
        if route_limit is not None:
            await self._counted(scope, receive, send, *route_limit)
            return

        too_large = JSONResponse(
            {"detail": f"The request is too large. The limit is {self.max_bytes // 1024} KB."}, status_code=413
        )
        declared = Headers(scope=scope).get("content-length")
        if declared is not None:
            try:
                if int(declared) > self.max_bytes:
                    await too_large(scope, receive, send)
                    return
            except ValueError:
                await JSONResponse({"detail": "Bad Content-Length header."}, status_code=400)(scope, receive, send)
                return

        # Read the whole (small) body first, so a body with no declared length is capped too.
        body = b""
        while True:
            message = await receive()
            if message["type"] != "http.request":
                break  # the client went away
            body += message.get("body", b"")
            if len(body) > self.max_bytes:
                await too_large(scope, receive, send)
                return
            if not message.get("more_body", False):
                break

        replayed = False

        async def replay() -> Message:
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        await self.app(scope, replay, send)

    async def _counted(self, scope: Scope, receive: Receive, send: Send, limit: int, detail: str) -> None:
        """A route with a larger limit: refuse a declared length over it, count the rest as it is read."""
        too_large = JSONResponse({"detail": detail}, status_code=413)
        declared = Headers(scope=scope).get("content-length")
        if declared is not None:
            try:
                if int(declared) > limit:
                    await too_large(scope, receive, send)
                    return
            except ValueError:
                await JSONResponse({"detail": "Bad Content-Length header."}, status_code=400)(scope, receive, send)
                return

        size = 0
        started = False

        async def counted_receive() -> Message:
            nonlocal size
            message = await receive()
            if message["type"] == "http.request":
                size += len(message.get("body", b""))
                if size > limit:
                    raise HTTPException(status_code=413, detail=detail)
            return message

        async def watched_send(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, counted_receive, watched_send)
        except HTTPException as error:
            if started or error.status_code != 413:
                raise
            await too_large(scope, receive, send)


# --------------------------------------------------------------------------
# Access-code gate (FR-52)
# --------------------------------------------------------------------------


def _console_sign_in_on() -> bool:
    """True when console sign-in (RR-22, ``RENEWALS_AUTH``) is on. Off by default."""
    from app import auth

    return auth.enabled()


def _marked_cross_site(scope: Scope) -> bool:
    """True when the browser's Sec-Fetch-Site says the request came from another origin. Origin is not used:
    with Referrer-Policy no-referrer a browser sends ``Origin: null`` for a post from this very site."""
    fetch_site = Headers(scope=scope).get("sec-fetch-site")
    return fetch_site is not None and fetch_site.strip().lower() not in ("same-origin", "none")


class AccessGateMiddleware:
    """When an access code is set, every page and API needs the access cookie.

    When console sign-in is on (RR-22) the request goes to ``app.auth.gate`` instead: a signed-in user
    with the route's minimum role, and the CSRF check; the access cookie alone opens nothing then.

    Open without it: /healthz (also /api/healthz), /login, the pay page and signed document links.
    A page request without the cookie is sent to /login; an API call gets 401.
    With no access code set (a run on this machine only) the gate asks for no code, but answers only this
    machine's Host and refuses a change from another site (RR-336, ``app.local_guard``).
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and not get_settings().access_code:  # RR-336: this machine, this site only
            from app import local_guard

            refused = local_guard.refusal(scope, sign_in_on=_console_sign_in_on())
            if refused is not None:
                await refused(scope, receive, send)
                return
        if scope["type"] == "http" and _console_sign_in_on():  # RR-22: sign-in and roles replace the code
            from app.auth.gate import enforce

            await enforce(self.app, scope, receive, send)
            return
        if scope["type"] != "http" or not get_settings().access_code:
            await self.app(scope, receive, send)
            return
        path = scope.get("path", "")
        if is_open_path(path):
            await self.app(scope, receive, send)
            return
        if access_cookie_ok(Request(scope).cookies.get(ACCESS_COOKIE)):
            if scope.get("method") not in ("GET", "HEAD", "OPTIONS") and _marked_cross_site(scope):
                # RR-159: the cookie is SameSite=Lax; a change the browser marks as from another site is refused too.
                await JSONResponse({"detail": "This change did not come from this site."}, status_code=403)(
                    scope, receive, send)
                return
            await self.app(scope, receive, send)
            return
        if path.startswith("/api/") or scope.get("method") not in ("GET", "HEAD"):
            response = JSONResponse({"detail": "An access code is needed. Open /login first."}, status_code=401)
        else:
            response = RedirectResponse(LOGIN_PATH, status_code=303)
        await response(scope, receive, send)
