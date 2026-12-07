"""The request gate while console sign-in is on (RR-22).

``app.security.AccessGateMiddleware`` calls ``enforce`` for every HTTP request once ``RENEWALS_AUTH``
is on. In order:

1. The route's minimum role (``app.auth.roles``). An open route goes straight through.
2. A live session from the session cookie. Without one an API call gets 401 and a page goes to /login.
   The access-code cookie alone is not a session.
3. A route with no role is refused (403), so a route nobody has given a role is never served.
4. The user's role must be the minimum role or a later one (403 otherwise).
5. A state-changing call (anything but GET, HEAD and OPTIONS) must pass the CSRF check: the
   ``X-CSRF-Token`` header equals the session's token. The console pages written before RR-22 send no
   token yet, so outside ``/api/auth/`` a same-origin ``Origin`` header (or ``Referer`` when there is
   no ``Origin``) also passes, unless ``Sec-Fetch-Site`` says the call came from another site. A wrong
   token is always refused. The session cookie is also SameSite=Strict.

The signed-in user is put in ``request.state.auth_user`` for the routes in ``app/api/auth.py``.
"""

from __future__ import annotations

import hmac
from urllib.parse import urlsplit

from starlette.datastructures import Headers
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app import db, security
from app.auth import roles, service

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
TOKEN_ONLY_PREFIX = "/api/auth/"

SIGN_IN_FIRST = "Please sign in first."
NO_ROLE = "No role is set for this route, so it is closed while sign-in is on."
CSRF_REFUSED = "This change did not pass the CSRF check. Reload the page and try again."


def same_origin(scope: Scope) -> bool:
    """True when the request says it came from a page of this same site.

    ``Origin`` is used when present, else ``Referer``. ``Sec-Fetch-Site`` (sent by current browsers),
    when present, must be ``same-origin`` or ``none``.
    """
    headers = Headers(scope=scope)
    fetch_site = headers.get("sec-fetch-site")
    if fetch_site is not None and fetch_site.strip().lower() not in ("same-origin", "none"):
        return False
    source = headers.get("origin") or headers.get("referer")
    if not source or source.strip().lower() == "null":
        return False
    parts = urlsplit(source.strip())
    host = headers.get("host", "")
    return bool(host) and parts.scheme == security.request_scheme(scope) and parts.netloc.lower() == host.lower()


def cross_site(scope: Scope) -> bool:
    """True when the request says it came from another site (an Origin header for another site)."""
    headers = Headers(scope=scope)
    if headers.get("origin") is None and headers.get("sec-fetch-site") is None:
        return False
    return not same_origin(scope)


def csrf_ok(scope: Scope, session: service.Session) -> bool:
    """The CSRF check for a state-changing call (see the module text)."""
    token = Headers(scope=scope).get(service.CSRF_HEADER)
    if token is not None:
        return hmac.compare_digest(token.encode("utf-8"), session.csrf_token.encode("utf-8"))
    if scope.get("path", "").startswith(TOKEN_ONLY_PREFIX):
        return False
    return same_origin(scope)


def current_session(scope: Scope) -> service.Session | None:
    """The live session of this request's cookie, or None.

    A Halley Desk shared session (X-04), found by ``app.auth.shared.SharedSessionMiddleware``, comes
    first. With ``HD_SSO_ONLY=on`` a username and password session no longer counts.
    """
    from app.auth import shared

    hd_session = shared.session_of(scope)
    if hd_session is not None:
        return hd_session.as_auth_session()
    if not shared.password_sign_in_allowed():
        return None
    cookie = Request(scope).cookies.get(service.SESSION_COOKIE)
    if not cookie:
        return None
    conn = db.connect()
    try:
        return service.session_from_cookie(conn, cookie)
    finally:
        conn.close()


async def enforce(app: ASGIApp, scope: Scope, receive: Receive, send: Send) -> None:
    """Let the request through, or answer it with 401, 403 or a redirect to /login."""
    method = scope.get("method", "GET")
    path = scope.get("path", "")
    need = roles.required_role(method, path)
    if need == roles.OPEN:
        await app(scope, receive, send)
        return
    session = current_session(scope)
    if session is None:
        if path.startswith("/api/") or method not in ("GET", "HEAD"):
            response = JSONResponse({"detail": SIGN_IN_FIRST}, status_code=401)
        else:
            response = RedirectResponse(security.LOGIN_PATH, status_code=303)
        await response(scope, receive, send)
        return
    if need is None:
        await JSONResponse({"detail": NO_ROLE}, status_code=403)(scope, receive, send)
        return
    if not roles.at_least(session.user.role, need):
        detail = f"This needs the {need} role. You are signed in as {session.user.role}."
        await JSONResponse({"detail": detail}, status_code=403)(scope, receive, send)
        return
    if method not in SAFE_METHODS and not csrf_ok(scope, session):
        await JSONResponse({"detail": CSRF_REFUSED}, status_code=403)(scope, receive, send)
        return
    scope.setdefault("state", {})["auth_user"] = session.user
    scope["state"]["auth_session"] = session
    await app(scope, receive, send)
