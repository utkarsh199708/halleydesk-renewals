"""RR-22 (T-44): every route has a minimum role while sign-in is on, and the table says what it is.

The table lives in app/auth/roles.py. A route a later branch adds fails here until it is given a role, so
nothing is served by default once sign-in is on (the gate also refuses a route that has no entry).
"""

from __future__ import annotations

import importlib
import pkgutil

import pytest

from app.auth import roles

# The minimum role of every route in app/api/*, as agreed for RR-22. "open" needs no sign-in.
EXPECTED = {
    ("GET", "/healthz"): "open",
    ("GET", "/api/healthz"): "open",
    ("GET", "/login"): "open",
    ("POST", "/login"): "open",
    ("GET", "/pay/{token}"): "open",
    ("POST", "/pay/{token}/submit"): "open",
    ("GET", "/api/policies/{policy_id}/pdf"): "open",
    ("POST", "/api/auth/login"): "open",
    ("GET", "/api/auth/me"): "open",
    ("GET", "/webhooks/whatsapp"): "open",
    ("POST", "/webhooks/whatsapp"): "open",
    ("GET", "/auth/hd/login"): "open",
    ("GET", "/auth/hd/callback"): "open",
    ("POST", "/auth/hd/backchannel-logout"): "open",
    ("GET", "/auth/hd/logout"): "open",
    ("POST", "/auth/hd/logout"): "open",
    ("POST", "/api/auth/logout"): "viewer",
    ("GET", "/api/console/summary"): "viewer",
    ("GET", "/api/console/renewals"): "viewer",
    ("GET", "/api/console/renewals/{renewal_id}"): "viewer",
    ("GET", "/api/console/messages/{message_id}"): "viewer",
    ("GET", "/api/console/audit"): "viewer",
    ("GET", "/api/console/dealers"): "viewer",
    ("GET", "/api/console/integration"): "viewer",
    ("GET", "/api/console/pause"): "viewer",
    ("GET", "/api/console/grievances"): "viewer",
    ("GET", "/api/console/rm-notifications"): "viewer",
    ("GET", "/api/dealer/credit"): "viewer",
    ("GET", "/api/dealer/weekly"): "viewer",
    ("GET", "/api/demo-motors/policies"): "viewer",
    ("GET", "/api/ranking/rules"): "viewer",
    ("GET", "/api/ranking/neutrality"): "viewer",
    ("GET", "/api/sim/conversations"): "viewer",
    ("GET", "/api/sim/conversations/{renewal_id}/messages"): "viewer",
    ("GET", "/api/auth/tenant-settings"): "viewer",
    ("GET", "/api/console/pilot-weekly"): "viewer",
    ("GET", "/api/review/counts"): "viewer",
    ("GET", "/api/console/section-ii/targets"): "viewer",
    ("GET", "/api/console/section-ii/inbox"): "viewer",
    ("GET", "/api/console/section-ii/rules"): "viewer",
    ("POST", "/api/console/baseline"): "operator",
    ("POST", "/api/console/grievances/{grievance_id}"): "operator",
    ("POST", "/api/console/renewals/{renewal_id}/remind"): "operator",
    ("POST", "/api/console/conversations/{renewal_id}/takeover"): "operator",
    ("POST", "/api/console/conversations/{renewal_id}/release"): "operator",
    ("POST", "/api/console/conversations/{renewal_id}/reply"): "operator",
    ("POST", "/api/console/reminders/bulk"): "operator",
    ("POST", "/api/console/section-ii/send"): "operator",
    ("POST", "/api/console/pause/incident"): "operator",
    ("POST", "/api/console/pause/check"): "operator",
    ("POST", "/api/sim/conversations/{renewal_id}/inbound"): "operator",
    ("POST", "/api/payments/callback"): "operator",
    ("POST", "/api/console/outcome-feed"): "operator",  # RR-155
    ("GET", "/api/console/outcome-feed/sample.csv"): "operator",  # RR-155
    ("GET", "/api/console/renewals.csv"): "reviewer",
    ("GET", "/api/console/audit.csv"): "reviewer",
    ("POST", "/api/console/pause/resume"): "reviewer",
    ("GET", "/api/ranking/log"): "reviewer",
    ("GET", "/api/ranking/export"): "reviewer",
    ("GET", "/api/console/pilot-weekly.csv"): "reviewer",
    ("GET", "/api/console/pilot-weekly.html"): "reviewer",
    ("GET", "/api/review/sample"): "reviewer",
    ("GET", "/api/review/transcripts"): "reviewer",
    ("GET", "/api/review/transcripts/{renewal_id}"): "reviewer",
    ("POST", "/api/review/worksheets"): "reviewer",
    ("POST", "/api/demo/reset"): "admin",
    ("GET", "/api/auth/users"): "admin",
    ("POST", "/api/auth/users"): "admin",
    ("POST", "/api/auth/users/{username}/active"): "admin",
    ("POST", "/api/auth/users/{username}/password"): "admin",
    ("POST", "/api/auth/users/{username}/role"): "admin",
    ("PUT", "/api/auth/tenant-settings"): "admin",
}


def _served_api_routes() -> set[tuple[str, str]]:
    """(method, path) of every route the app/api modules serve (HEAD folded into GET)."""
    package = importlib.import_module("app.api")
    found: set[tuple[str, str]] = set()
    for info in pkgutil.iter_modules(package.__path__):
        if info.name.startswith("_"):
            continue
        router = getattr(importlib.import_module(f"app.api.{info.name}"), "router", None)
        for route in getattr(router, "routes", []):
            for method in getattr(route, "methods", ()) or ():
                if method != "HEAD":
                    found.add((method, route.path))
    return found


def test_the_roles_are_ordered_viewer_operator_reviewer_admin() -> None:
    assert roles.ROLES == ("viewer", "operator", "reviewer", "admin")
    assert roles.at_least("admin", "reviewer") and roles.at_least("reviewer", "operator")
    assert roles.at_least("operator", "viewer") and not roles.at_least("viewer", "operator")
    assert not roles.at_least("operator", "reviewer") and not roles.at_least("nobody", "viewer")


def test_every_served_api_route_has_a_minimum_role() -> None:
    missing = sorted(key for key in _served_api_routes() if roles.required_role(*key) is None)
    assert missing == [], f"Give these routes a minimum role in app/auth/roles.py: {missing}"


def test_the_route_table_is_the_agreed_one() -> None:
    assert {(method, path): role for method, path, role in roles.ROUTE_ROLES} == EXPECTED


@pytest.mark.parametrize(("key", "role"), sorted(EXPECTED.items()))
def test_a_concrete_path_finds_its_role(key: tuple[str, str], role: str) -> None:
    method, template = key
    path = template.replace("{renewal_id}", "12").replace("{message_id}", "7").replace("{token}", "abc.def")
    path = path.replace("{policy_id}", "3").replace("{grievance_id}", "5").replace("{username}", "demo-viewer")
    assert roles.required_role(method, path) == role
    if method == "GET":
        assert roles.required_role("HEAD", path) == role


def test_pages_need_a_viewer_and_unknown_api_paths_have_no_role() -> None:
    for page in ("/", "/console", "/phone", "/js/console.js", "/css/console.css", "/index.html"):
        assert roles.required_role("GET", page) == "viewer", page
    for asset in ("/js/login.js", "/css/login.css", "/css/base.css", "/favicon.ico"):
        assert roles.required_role("GET", asset) == "open", asset
    assert roles.required_role("GET", "/api/no/such/route") is None
    assert roles.required_role("DELETE", "/api/console/summary") is None
    assert roles.required_role("GET", "/api/console/renewals/1/extra") is None
    for method, climbing in (("POST", "/pay/../api/demo/reset"), ("GET", "/api/console//summary"),
                             ("GET", "/pay/x\\y"), ("GET", "/pay/..")):
        assert roles.required_role(method, climbing) is None, climbing
