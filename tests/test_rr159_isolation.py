"""RR-159 (X-14): tenant isolation and session handling on every sign-in path of Renewals.

Two synthetic tenants of the registry, ``demo`` and ``orchid-mobility``, each with its own database. A person
signed in for one tenant tries to read and change the other's renewals, conversations, users and settings
through every API route of ``app/auth/roles.py`` (the list a new route must join), by both ways in:

* the console's own username and password sign-in (``RENEWALS_AUTH``), with a forged ``X-Tenant-ID``;
* the Halley Desk shared sign-in (``HD_SSO``), against the stand-in identity service of ``tests/hd_sso_fake``.

Then the sessions: sign-out ends the session on the server, an expired, revoked or tampered cookie is refused,
the sign-in redirect stays on this site, and cookie-authenticated changes need the CSRF token or this site's
origin. Sample people and throwaway test passwords only.
"""

from __future__ import annotations

import re
import urllib.parse
from collections import deque
from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app import clock, db, security, tenancy
from app.auth import hd_sso, roles, service, shared, store
from tests.test_x04_shared_sign_in import (  # noqa: F401  (fixtures used by name)
    SECOND_TENANT,
    address,
    browser,
    fake,
    hd,
    insert_renewal,
    me,
    sign_in,
    signed_in,
    two_tenants,
)

PASSWORD = "test-only-pass-0000"
NEW_PASSWORD = "test-only-pass-1111"
HOME, OTHER = "demo", "orchid-mobility"
OTHER_MARKERS = ("V2-RNW-000071", "V2-RNW-000072", "Sample Orchid", "sample-orchid-admin")


@pytest.fixture(autouse=True)
def _fresh_limiter(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(security, "_failed_logins", deque(maxlen=4096))


def _create_user(tenant_id: str, username: str, role: str) -> None:
    with tenancy.tenant_scope(tenant_id):
        conn = db.connect()
        try:
            service.create_user(conn, username, PASSWORD, role)
        finally:
            conn.close()


@pytest.fixture
def books(renewal_record) -> dict[str, Any]:
    """A renewal in demo; two renewals, an admin and an operator in orchid-mobility (ids 1 and 2 there)."""
    insert_renewal(HOME, renewal_record(renewal_id="V2-RNW-000001"))
    insert_renewal(OTHER, renewal_record(renewal_id="V2-RNW-000071", customer={"full_name": "Sample Orchid One"}))
    second = insert_renewal(OTHER, renewal_record(renewal_id="V2-RNW-000072", customer={"full_name": "Sample Orchid Two"}))
    _create_user(OTHER, "sample-orchid-admin", "admin")
    _create_user(OTHER, "sample-orchid-ops", "operator")
    with tenancy.tenant_scope(OTHER):  # the other tenant's own display name is a marker of a leak too
        conn = db.connect()
        try:
            from app.auth import tenant

            tenant.update(conn, OTHER, {"display_name": "Sample Orchid Desk"}, by="sample-orchid-admin")
        finally:
            conn.close()
    return {"other_id": second}


def snapshot(tenant_id: str) -> dict[str, list]:
    """Every row of every table in one tenant's database (product and sign-in tables)."""
    with tenancy.tenant_scope(tenant_id):
        conn = db.connect()
        try:
            store.ensure_schema(conn)
            names = [row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
            return {name: sorted(map(repr, map(tuple, conn.execute(f"SELECT * FROM {name}").fetchall())))
                    for name in names}
        finally:
            conn.close()


_BODIES = {
    "/api/auth/users": {"username": "sample-added", "role": "admin", "password": NEW_PASSWORD},
    "/api/auth/users/{username}/role": {"role": "viewer"},
    "/api/auth/users/{username}/active": {"active": False},
    "/api/auth/users/{username}/password": {"password": NEW_PASSWORD},
    "/api/auth/tenant-settings": {"display_name": "Sample Taken Over"},
    "/api/console/conversations/{renewal_id}/reply": {"text": "Sample reply"},
    "/api/console/reminders/bulk": {"renewal_ids": [1, 2]},
    "/api/console/grievances/{grievance_id}": {"status": "closed"},
    "/api/console/baseline": {"text": "Sample baseline"},
    "/api/sim/conversations/{renewal_id}/inbound": {"text": "Sample inbound"},
}


def every_route(other_id: int, *, skip_sign_out: bool = True) -> list[tuple[str, str, str, Any]]:
    """(method, template, path, json body) for every listed route that needs a signed-in user, with the ids of
    the other tenant's records. Sign-out comes last or not at all, so it cannot end the session mid-sweep."""
    values = {"renewal_id": str(other_id), "message_id": "1", "grievance_id": "1", "username": "sample-orchid-admin"}
    found = []
    for method, template, role in roles.ROUTE_ROLES:
        if role == roles.OPEN or (skip_sign_out and template == "/api/auth/logout"):
            continue
        path = re.sub(r"\{([a-z_]+)\}", lambda match: values[match.group(1)], template)
        found.append((method, template, path, _BODIES.get(template, {})))
    return found


def send(client: TestClient, method: str, path: str, body: Any, headers: dict[str, str]):
    if method in ("GET", "HEAD"):
        return client.request(method, path, headers=headers)
    return client.request(method, path, json=body, headers=headers)


# ----------------------------------------------------------------------------- the console's own sign-in


@pytest.fixture
def console(app, monkeypatch) -> TestClient:
    monkeypatch.setenv("RENEWALS_AUTH", "on")
    with TestClient(app, follow_redirects=False, raise_server_exceptions=False) as client:
        yield client


def password_sign_in(client: TestClient, username: str, tenant_id: str | None = None) -> str:
    headers = {"X-Tenant-ID": tenant_id} if tenant_id else {}
    answer = client.post("/api/auth/login", json={"username": username, "password": PASSWORD}, headers=headers)
    assert answer.status_code == 200, answer.text
    return answer.json()["csrf_token"]


def test_a_password_session_opens_no_route_of_another_tenant(console, books) -> None:
    _create_user(HOME, "sample-demo-admin", "admin")
    csrf = password_sign_in(console, "sample-demo-admin")
    before = snapshot(OTHER)
    forged = {"X-Tenant-ID": OTHER, "X-CSRF-Token": csrf, "Origin": "http://testserver"}
    for method, template, path, body in every_route(books["other_id"]) + [("POST", "", "/api/auth/logout", {})]:
        answer = send(console, method, path, body, forged)
        assert answer.status_code == 401, (method, template, answer.status_code, answer.text[:200])
        assert not any(marker in answer.text for marker in OTHER_MARKERS), (method, template)
    assert snapshot(OTHER) == before
    # The same session still works at home (so the 401s above were the tenant, not a broken session).
    home = console.get("/api/console/renewals")
    assert home.status_code == 200 and "V2-RNW-000001" in home.text
    assert not any(marker in home.text for marker in OTHER_MARKERS)


def test_a_password_session_of_the_other_tenant_opens_nothing_at_home(console, books) -> None:
    password_sign_in(console, "sample-orchid-admin", OTHER)
    there = console.get("/api/console/renewals", headers={"X-Tenant-ID": OTHER})
    assert there.status_code == 200 and "V2-RNW-000071" in there.text and "V2-RNW-000001" not in there.text
    before = snapshot(HOME)
    for method, template, path, body in every_route(1):
        answer = send(console, method, path, body, {"Origin": "http://testserver"})
        assert answer.status_code == 401, (method, template, answer.status_code)
    assert snapshot(HOME) == before


def test_an_admin_cannot_reach_a_user_of_another_tenant(console, books) -> None:
    _create_user(HOME, "sample-demo-admin", "admin")
    csrf = password_sign_in(console, "sample-demo-admin")
    mine = {"X-CSRF-Token": csrf}
    assert "sample-orchid-admin" not in console.get("/api/auth/users").text
    for suffix, body in (("role", {"role": "viewer"}), ("active", {"active": False}), ("password", {"password": NEW_PASSWORD})):
        answer = console.post(f"/api/auth/users/sample-orchid-admin/{suffix}", json=body, headers=mine)
        assert answer.status_code == 404, suffix
    with tenancy.tenant_scope(OTHER):
        conn = db.connect()
        try:
            row = conn.execute("SELECT role, disabled FROM auth_users WHERE username = 'sample-orchid-admin'").fetchone()
        finally:
            conn.close()
    assert (row["role"], row["disabled"]) == ("admin", 0)


def test_signed_links_of_one_tenant_do_not_verify_in_another(app, monkeypatch) -> None:
    monkeypatch.setenv("RENEWALS_SECRET", "sample-secret-for-tests-only-0123456789")
    with tenancy.tenant_scope(HOME):
        token = security.sign_token({"policy_id": 1, "scope": "pdf"}, 600)
        cookie = service.cookie_for("sample-session-id")
    with tenancy.tenant_scope(OTHER):
        with pytest.raises(security.TokenError):
            security.verify_token(token)
        assert service._session_id_from(cookie) is None


# ----------------------------------------------------------------------------- the Halley Desk sign-in


def test_a_shared_session_reads_and_changes_only_its_own_tenant_by_every_route(hd, two_tenants, books) -> None:
    person = hd.fake.add_person(address("admin"), roles=["administrator"], products=["renewals"])
    client = signed_in(hd, person)
    client = TestClient(hd.app, follow_redirects=False, raise_server_exceptions=False, cookies=client.cookies)
    csrf = me(client)["csrf_token"]
    before = snapshot(OTHER)
    forged = {"X-Tenant-ID": OTHER, "X-CSRF-Token": csrf}
    statuses = {}
    for method, template, path, body in every_route(books["other_id"]):
        answer = send(client, method, path, body, forged)
        statuses[(method, template)] = answer.status_code
        assert not any(marker in answer.text for marker in OTHER_MARKERS), (method, template, answer.text[:200])
    assert snapshot(OTHER) == before, "a forged tenant header changed the other tenant's database"
    assert me(client)["tenant"] == HOME  # the session was used throughout, at home
    assert statuses[("GET", "/api/console/renewals")] == 200


# ----------------------------------------------------------------------------- sessions


def test_sign_out_ends_the_password_session_on_the_server(console) -> None:
    _create_user(HOME, "sample-demo-ops", "operator")
    csrf = password_sign_in(console, "sample-demo-ops")
    stolen = console.cookies.get(service.SESSION_COOKIE)
    assert console.post("/api/auth/logout", headers={"X-CSRF-Token": csrf}).status_code == 200
    thief = TestClient(console.app, follow_redirects=False)
    thief.cookies.set(service.SESSION_COOKIE, stolen)
    assert thief.get("/api/console/summary").status_code == 401
    assert thief.post("/api/auth/logout", headers={"X-CSRF-Token": csrf}).status_code == 401
    conn = db.connect()
    try:
        assert conn.execute("SELECT COUNT(*) FROM auth_sessions WHERE ended_at IS NULL").fetchone()[0] == 0
    finally:
        conn.close()


def test_sign_out_ends_the_shared_session_on_the_server(hd) -> None:
    person = hd.fake.add_person(address(), roles=["operations"], products=["renewals"])
    client = signed_in(hd, person)
    stolen = client.cookies.get(shared.SESSION_COOKIE)
    assert client.get(hd_sso.LOGOUT_PATH).status_code == 303
    thief = browser(hd)
    thief.cookies.set(shared.SESSION_COOKIE, stolen)
    assert thief.get("/api/console/summary").status_code == 401


@pytest.mark.parametrize("later", [timedelta(minutes=30), timedelta(hours=12)])
def test_an_expired_password_session_is_refused(console, later) -> None:
    _create_user(HOME, "sample-demo-ops", "operator")
    password_sign_in(console, "sample-demo-ops")
    assert console.get("/api/console/summary").status_code == 200
    if later > service.SESSION_IDLE:  # keep it busy, so only the 12-hour limit can end it
        for _ in range(int(later / timedelta(minutes=20))):
            clock.advance(minutes=20)
            console.get("/api/console/summary")
    else:
        clock.advance(minutes=30)
    assert console.get("/api/console/summary").status_code == 401


def test_a_tampered_password_cookie_is_refused(console) -> None:
    _create_user(HOME, "sample-demo-ops", "operator")
    password_sign_in(console, "sample-demo-ops")
    good = console.cookies.get(service.SESSION_COOKIE)
    session_id, signature = good.split(".")
    flipped = "A" if signature[-1] != "A" else "B"
    for bad in (f"{session_id}.{signature[:-1]}{flipped}", f"{session_id[:-1]}x.{signature}", session_id,
                f"{session_id}.{signature}.extra", f"{session_id}.", ".", "", "x" * 300):
        thief = TestClient(console.app, follow_redirects=False)
        thief.cookies.set(service.SESSION_COOKIE, bad)
        assert thief.get("/api/console/summary").status_code == 401, bad


@pytest.mark.parametrize("revoke", ["switch_off", "password_reset", "role_change"])
def test_a_revoked_password_session_is_refused_at_once(console, revoke) -> None:
    _create_user(HOME, "sample-demo-admin", "admin")
    _create_user(HOME, "sample-demo-ops", "operator")
    victim = TestClient(console.app, follow_redirects=False)
    password_sign_in(victim, "sample-demo-ops")
    assert victim.post("/api/console/pause/check", headers={"Origin": "http://testserver"}).status_code != 401
    csrf = password_sign_in(console, "sample-demo-admin")
    admin = {"X-CSRF-Token": csrf}
    if revoke == "switch_off":
        assert console.post("/api/auth/users/sample-demo-ops/active", json={"active": False}, headers=admin).status_code == 200
        assert victim.get("/api/console/summary").status_code == 401
    elif revoke == "password_reset":
        assert console.post("/api/auth/users/sample-demo-ops/password", json={"password": NEW_PASSWORD},
                            headers=admin).status_code == 200
        assert victim.get("/api/console/summary").status_code == 401
    else:
        assert console.post("/api/auth/users/sample-demo-ops/role", json={"role": "viewer"}, headers=admin).status_code == 200
        assert victim.post("/api/console/pause/check", headers={"Origin": "http://testserver"}).status_code == 403


def test_the_session_cookies_are_http_only_and_same_site(console, hd) -> None:
    _create_user(HOME, "sample-demo-ops", "operator")
    answer = console.post("/api/auth/login", json={"username": "sample-demo-ops", "password": PASSWORD})
    cookies = {c.split("=", 1)[0]: c.lower() for c in answer.headers.get_list("set-cookie")}
    assert "httponly" in cookies[service.SESSION_COOKIE] and "samesite=strict" in cookies[service.SESSION_COOKIE]
    assert "samesite=strict" in cookies[service.CSRF_COOKIE]
    person = hd.fake.add_person(address(), roles=["operations"], products=["renewals"])
    _, back = sign_in(hd, person)
    shared_cookie = next(c.lower() for c in back.headers.get_list("set-cookie") if c.startswith(shared.SESSION_COOKIE + "="))
    assert "httponly" in shared_cookie and "samesite=lax" in shared_cookie


# ----------------------------------------------------------------------------- cross-site requests


def test_a_cookie_alone_cannot_change_anything_from_another_site(console) -> None:
    _create_user(HOME, "sample-demo-admin", "admin")
    csrf = password_sign_in(console, "sample-demo-admin")
    attempts = [
        ({"Origin": "http://other.invalid"}, "/api/console/pause/check"),
        ({"Origin": "null"}, "/api/console/pause/check"),
        ({"Referer": "http://other.invalid/page"}, "/api/console/pause/check"),
        ({"Origin": "http://testserver", "Sec-Fetch-Site": "cross-site"}, "/api/console/pause/check"),
        ({"Origin": "http://testserver", "Sec-Fetch-Site": "same-site"}, "/api/console/pause/check"),
        ({}, "/api/console/pause/check"),
        ({"Origin": "https://testserver"}, "/api/console/pause/check"),  # another scheme is another origin
        ({"Origin": "http://testserver.other.invalid"}, "/api/console/pause/check"),
        ({"Origin": "http://testserver"}, "/api/auth/tenant-settings"),  # the sign-in routes need the token
        ({"X-CSRF-Token": csrf + "x"}, "/api/console/pause/check"),
        ({"X-CSRF-Token": ""}, "/api/console/pause/check"),
    ]
    for headers, path in attempts:
        method = "PUT" if path == "/api/auth/tenant-settings" else "POST"
        answer = console.request(method, path, json={"display_name": "Sample Cross Site"}, headers=headers)
        assert answer.status_code == 403, (headers, path, answer.status_code)
    assert console.post("/api/console/pause/check", headers={"X-CSRF-Token": csrf}).status_code != 403


def test_sign_in_from_another_site_is_refused(console) -> None:
    _create_user(HOME, "sample-demo-ops", "operator")
    for headers in ({"Origin": "http://other.invalid"}, {"Sec-Fetch-Site": "cross-site"}):
        answer = console.post("/api/auth/login", json={"username": "sample-demo-ops", "password": PASSWORD}, headers=headers)
        assert answer.status_code == 403 and service.SESSION_COOKIE not in answer.headers.get("set-cookie", "")
        form = console.post("/login", data={"username": "sample-demo-ops", "password": PASSWORD}, headers=headers)
        assert form.status_code == 403


# ----------------------------------------------------------------------------- the redirect after sign-in


HOSTILE = [
    "https://evil.example/", "http://evil.example", "//evil.example", "///evil.example", "/\\evil.example",
    "\\\\evil.example", "\\/evil.example", "/\t/evil.example", "/\n/evil.example", " //evil.example",
    "evil.example", "javascript:alert(1)", "http:evil.example", "%2F%2Fevil.example", "/" + "a" * 600,
]


@pytest.mark.parametrize("value", HOSTILE)
def test_the_return_address_is_only_a_path_of_this_site(value) -> None:
    kept = hd_sso.safe_return_to(value)
    parts = urllib.parse.urlsplit(kept)
    assert kept.startswith("/") and not kept.startswith("//") and "\\" not in kept
    assert not parts.scheme and not parts.netloc
    if not value.startswith("/") or value.startswith("//") or "\\" in value or len(value) > 512 or any(ord(c) < 32 for c in value):
        assert kept == "/", value


@pytest.mark.parametrize("value", ["//evil.example/x", "https://evil.example", "/\\evil.example", "/%2F%2Fevil.example"])
def test_the_shared_sign_in_comes_back_to_this_site_only(hd, value) -> None:
    person = hd.fake.add_person(address(), roles=["operations"], products=["renewals"])
    _, answer = sign_in(hd, person, return_to=value)
    assert answer.status_code == 303
    location = answer.headers["location"]
    parts = urllib.parse.urlsplit(location)
    assert location.startswith("/") and not location.startswith("//") and not parts.netloc and "\\" not in location
    # An encoded path stays a path here; the app refuses a path with a doubled slash.
    if location != "/":
        assert urllib.parse.unquote(location).startswith("//")
        assert roles.required_role("GET", urllib.parse.unquote(location)) is None


def test_the_form_sign_in_always_goes_to_the_console(console) -> None:
    _create_user(HOME, "sample-demo-ops", "operator")
    for query in ("?next=https://evil.example", "?return_to=//evil.example", "?redirect=/\\evil.example"):
        answer = console.post("/login" + query, data={"username": "sample-demo-ops", "password": PASSWORD})
        assert answer.status_code == 303 and answer.headers["location"] == "/console"
