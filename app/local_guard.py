"""With no access code: answer only this machine, and refuse a change from another site (RR-336, drill F-SEC-1).

With no access code the demo runs on this machine only (``app.config.check_startable``), and the access gate
(``app.security.AccessGateMiddleware``) lets every request through. Two holes stayed open behind it:

* **A post from another site.** Any page open in the presenter's browser could submit a form to the demo: send a
  reminder, take over or release a conversation, reset the demo. A form post with no body needs no CORS preflight.
* **DNS rebinding.** A page on another site whose name is made to resolve to 127.0.0.1 is same-origin with itself:
  its ``Origin`` matches its ``Host`` (``app.auth.gate.same_origin`` compares the two). Only a Host check stops it.

So, with no access code:

1. ``foreign_host``: every request whose ``Host`` is not this machine (127.0.0.1, localhost, [::1], the loopback
   address the demo is bound to) or the host of ``RENEWALS_PUBLIC_BASE_URL`` gets 403, on every route.
2. ``cross_site_change``: while console sign-in is off, every request other than GET, HEAD and OPTIONS that a
   browser marks as from another site gets 403: a foreign ``Origin``, or a ``Sec-Fetch-Site`` other than
   ``same-origin`` or ``none`` (``app.auth.gate.cross_site``). With sign-in on, RR-22's CSRF check decides.

A request with neither ``Origin`` nor ``Sec-Fetch-Site`` (curl, Invoke-RestMethod, the payment provider, Meta's
webhook) still goes through. A form on one of the demo's own pages (the pay page) is posted with ``Origin: null``,
because every page is served with ``Referrer-Policy: no-referrer``; ``Sec-Fetch-Site: same-origin``, which no
page can set, vouches for it.

One path is answered for any Host: ``POST /auth/hd/backchannel-logout`` (``HOST_FREE_PATHS``). Only the Halley Desk
identity service calls it, server to server, with a logout token it signs, and in local development it calls from
Docker as ``host.docker.internal`` (halleydesk-platform ``identity/compose.yml``). A page after DNS rebinding cannot
sign a logout token, so the route gives it nothing.

A refusal records nothing; one log line names the method, the path and the half that refused it, never the
headers it was given. With an access code set nothing here runs: the access-code gate decides, as before.
"""

from __future__ import annotations

import logging
from urllib.parse import urlsplit

from starlette.datastructures import Headers
from starlette.responses import JSONResponse, Response
from starlette.types import Scope

from app.auth.gate import SAFE_METHODS, cross_site
from app.config import get_settings, is_loopback

log = logging.getLogger("renewals.security")

LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
HOST_FREE_PATHS = frozenset({"/auth/hd/backchannel-logout"})  # signed server-to-server calls (see the module text)

HOST_REFUSED = ("This address is not this machine, so the demo does not answer it. Open the demo at "
                "http://127.0.0.1 or http://localhost on its port, or set RENEWALS_PUBLIC_BASE_URL to the address "
                "you serve it from.")
CROSS_SITE_REFUSED = ("This change did not come from a page of this demo, so it was refused. Use the demo's own "
                      "pages, or call it from a terminal.")

_NOT_IN_A_HOST = set("@/\\?#") | {chr(code) for code in range(33)} | {chr(127)}


def host_name(value: str | None) -> str | None:
    """The host name of a ``Host`` header (lower case, no port, no brackets), or None when it is not a plain
    ``name[:port]``."""
    value = (value or "").strip()
    if not value or any(char in _NOT_IN_A_HOST for char in value):
        return None
    try:
        parts = urlsplit("//" + value)
        parts.port  # noqa: B018 - raises ValueError for a port that is not a number from 0 to 65535
    except ValueError:
        return None
    return parts.hostname or None


def allowed_hosts() -> frozenset[str]:
    """This machine's names, the loopback address the demo is bound to, and the public base URL's host."""
    settings = get_settings()
    names = set(LOCAL_HOSTS)
    if is_loopback(settings.bind_host):
        bound = host_name(settings.bind_host if ":" not in settings.bind_host else f"[{settings.bind_host.strip('[]')}]")
        if bound:
            names.add(bound)
    if settings.public_base_url:
        public = urlsplit(settings.public_base_url).hostname
        if public:
            names.add(public)
    return frozenset(names)


def foreign_host(scope: Scope) -> bool:
    """True when the request's ``Host`` is missing, malformed or not one of ``allowed_hosts()``."""
    name = host_name(Headers(scope=scope).get("host"))
    return name is None or name not in allowed_hosts()


def cross_site_change(scope: Scope) -> bool:
    """True for a state-changing request that a browser marks as from another site (see the module text)."""
    if scope.get("method", "GET") in SAFE_METHODS:
        return False
    headers = Headers(scope=scope)
    origin = (headers.get("origin") or "").strip().lower()
    fetch_site = (headers.get("sec-fetch-site") or "").strip().lower()
    if origin == "null" and fetch_site == "same-origin":
        return False  # a form on this demo's own page, under Referrer-Policy no-referrer
    return cross_site(scope)


def refusal(scope: Scope, *, sign_in_on: bool) -> Response | None:
    """The 403 for this request, or None to let it through. Call only when no access code is set."""
    if foreign_host(scope) and scope.get("path") not in HOST_FREE_PATHS:
        reason, detail = "the Host is not this machine", HOST_REFUSED
    elif not sign_in_on and cross_site_change(scope):
        reason, detail = "a change from another site", CROSS_SITE_REFUSED
    else:
        return None
    path = "/".join(part if len(part) <= 24 else "..." for part in str(scope.get("path", "")).split("/"))
    log.warning("refused %s %r: %s (no access code is set)", str(scope.get("method", "?"))[:10], path[:200], reason)
    return JSONResponse({"detail": detail}, status_code=403)
