"""The roles and the minimum role of every route while sign-in is on (RR-22).

The roles are ordered; each one may do everything the ones before it may:

* ``viewer``   reads the console: the book, conversations, the audit trail, the pause banner, settings.
* ``operator`` works the book: reminders, takeover, replies, hand-back, raising a stop condition.
* ``reviewer`` also downloads exports and resumes sending after a stop condition (RR-25).
* ``admin``    also adds users, switches them off and on, resets passwords, changes roles, edits the tenant settings and resets the demo.

``ROUTE_ROLES`` lists every API route with its minimum role ("open" needs no sign-in). A page or a
static file (any other GET) needs a viewer. A path that is not listed, including any new API route,
has no role and is refused while sign-in is on: a new route must be given a role here, and
``tests/test_rr44_auth_routes.py`` fails until it is.
"""

from __future__ import annotations

import re

ROLES = ("viewer", "operator", "reviewer", "admin")
OPEN = "open"

_RANK = {role: rank for rank, role in enumerate(ROLES)}

ROUTE_ROLES: tuple[tuple[str, str, str], ...] = (
    # Open: health, the sign-in itself, and the pay page and document links (they carry their own signed token).
    ("GET", "/healthz", OPEN),
    ("GET", "/api/healthz", OPEN),
    ("GET", "/login", OPEN),
    ("POST", "/login", OPEN),
    ("GET", "/pay/{token}", OPEN),
    ("POST", "/pay/{token}/submit", OPEN),
    ("GET", "/api/policies/{policy_id}/pdf", OPEN),
    ("POST", "/api/auth/login", OPEN),
    ("GET", "/api/auth/me", OPEN),
    # The WhatsApp webhook (RR-136): Meta cannot sign in. GET answers a verify token, POST checks X-Hub-Signature-256.
    ("GET", "/webhooks/whatsapp", OPEN),
    ("POST", "/webhooks/whatsapp", OPEN),
    # The Halley Desk shared sign-in (X-04): the person is not signed in yet, and the identity service
    # (not a browser) posts the back-channel logout. Each answers 404 while HD_SSO is off.
    ("GET", "/auth/hd/login", OPEN),
    ("GET", "/auth/hd/callback", OPEN),
    ("POST", "/auth/hd/backchannel-logout", OPEN),
    ("GET", "/auth/hd/logout", OPEN),
    ("POST", "/auth/hd/logout", OPEN),  # X-07: the top bar's form; the route checks the form's token itself
    # Viewer: read the console.
    ("POST", "/api/auth/logout", "viewer"),
    ("GET", "/api/console/summary", "viewer"),
    ("GET", "/api/console/renewals", "viewer"),
    ("GET", "/api/console/renewals/{renewal_id}", "viewer"),
    ("GET", "/api/console/messages/{message_id}", "viewer"),
    ("GET", "/api/console/audit", "viewer"),
    ("GET", "/api/console/dealers", "viewer"),
    ("GET", "/api/console/integration", "viewer"),
    ("GET", "/api/console/pause", "viewer"),
    ("GET", "/api/console/grievances", "viewer"),
    ("GET", "/api/console/rm-notifications", "viewer"),
    ("GET", "/api/dealer/credit", "viewer"),
    ("GET", "/api/dealer/weekly", "viewer"),
    ("GET", "/api/demo-motors/policies", "viewer"),
    ("GET", "/api/ranking/rules", "viewer"),
    ("GET", "/api/ranking/neutrality", "viewer"),
    ("GET", "/api/sim/conversations", "viewer"),
    ("GET", "/api/sim/conversations/{renewal_id}/messages", "viewer"),
    ("GET", "/api/auth/tenant-settings", "viewer"),
    ("GET", "/api/console/pilot-weekly", "viewer"),
    ("GET", "/api/review/counts", "viewer"),
    # RR-168 Section II campaign: reads for viewers; send is operator (same class as bulk remind).
    ("GET", "/api/console/section-ii/targets", "viewer"),
    ("GET", "/api/console/section-ii/inbox", "viewer"),
    ("GET", "/api/console/section-ii/rules", "viewer"),
    # Operator: work the book.
    ("POST", "/api/console/baseline", "operator"),
    ("POST", "/api/console/grievances/{grievance_id}", "operator"),
    ("POST", "/api/console/renewals/{renewal_id}/remind", "operator"),
    ("POST", "/api/console/conversations/{renewal_id}/takeover", "operator"),
    ("POST", "/api/console/conversations/{renewal_id}/release", "operator"),
    ("POST", "/api/console/conversations/{renewal_id}/reply", "operator"),
    ("POST", "/api/console/reminders/bulk", "operator"),
    ("POST", "/api/console/section-ii/send", "operator"),
    ("POST", "/api/console/pause/incident", "operator"),
    ("POST", "/api/console/pause/check", "operator"),
    ("POST", "/api/sim/conversations/{renewal_id}/inbound", "operator"),
    ("POST", "/api/payments/callback", "operator"),
    # RR-155: the outcome feed of renewals made outside Ria, and its synthetic sample.
    ("POST", "/api/console/outcome-feed", "operator"),
    ("GET", "/api/console/outcome-feed/sample.csv", "operator"),
    # Reviewer: every download (exports, the pilot report files), the decision log,
    # and resuming sends after a stop condition.
    ("GET", "/api/console/renewals.csv", "reviewer"),
    ("GET", "/api/console/audit.csv", "reviewer"),
    ("POST", "/api/console/pause/resume", "reviewer"),
    ("GET", "/api/ranking/log", "reviewer"),
    ("GET", "/api/ranking/export", "reviewer"),
    ("GET", "/api/console/pilot-weekly.csv", "reviewer"),
    ("GET", "/api/console/pilot-weekly.html", "reviewer"),
    # RR-78 transcript review: the masked weekly sample, transcripts and the worksheet files.
    ("GET", "/api/review/sample", "reviewer"),
    ("GET", "/api/review/transcripts", "reviewer"),
    ("GET", "/api/review/transcripts/{renewal_id}", "reviewer"),
    ("POST", "/api/review/worksheets", "reviewer"),
    # Admin: users, roles, tenant settings, and the demo reset (it empties every table).
    ("POST", "/api/demo/reset", "admin"),
    ("GET", "/api/auth/users", "admin"),
    ("POST", "/api/auth/users", "admin"),
    ("POST", "/api/auth/users/{username}/active", "admin"),
    ("POST", "/api/auth/users/{username}/password", "admin"),
    ("POST", "/api/auth/users/{username}/role", "admin"),
    ("PUT", "/api/auth/tenant-settings", "admin"),
)

OPEN_ASSETS = frozenset({"/js/login.js", "/css/login.css", "/css/base.css", "/favicon.ico"})
"""Static files the sign-in page needs before anyone has signed in. Nothing in them is private."""

PAGE_ROLE = "viewer"

_PLACEHOLDER = re.compile(r"\{[a-z_]+\}")


def _compile(template: str) -> re.Pattern[str]:
    parts = _PLACEHOLDER.split(template)
    return re.compile("^" + "[^/]+".join(re.escape(part) for part in parts) + "$")


_COMPILED = tuple((method, _compile(template), role) for method, template, role in ROUTE_ROLES)


def at_least(role: str | None, minimum: str) -> bool:
    """True when ``role`` is ``minimum`` or a role after it. An unknown role is never enough."""
    if role not in _RANK or minimum not in _RANK:
        return False
    return _RANK[role] >= _RANK[minimum]


def required_role(method: str, path: str) -> str | None:
    """The minimum role for a request: a role name, "open", or None when no role is set (refused).

    HEAD counts as GET. A path that climbs (``..``), doubles a slash or holds a backslash has no role.
    """
    method = "GET" if method == "HEAD" else method
    if ".." in path or "//" in path or "\\" in path:
        return None
    for listed, pattern, role in _COMPILED:
        if listed == method and pattern.match(path):
            return role
    if path.startswith("/api/") or path == "/api":
        return None
    if method == "GET":
        return OPEN if path in OPEN_ASSETS else PAGE_ROLE
    return None
