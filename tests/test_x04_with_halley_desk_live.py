"""X-04: the shared sign-in against the real Halley Desk identity service, through its real sign-in pages.

Skipped unless the service is running. It is found through the platform repository's own test support code
(``identity/tests/support.py``), which also reads the service's settings and secrets from ``identity/.env``;
nothing here reads, prints or keeps them. Set ``HD_IDENTITY_DIR`` to the ``identity`` folder of the platform
checkout that runs the service; without it, a ``platform/identity`` folder next to this repository is tried.

Each run makes its own ``test-`` tenant and sample people (addresses ending ``.example``) and deletes them
afterwards. The seeded Demo Motors people and the other tenants are not touched. In the console the test
tenant stands in for Demo Motors: it is linked to the ``demo`` tenant for these tests only.
"""

from __future__ import annotations

import os
import sys
import time
import urllib.parse
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import db, tenancy
from app.auth import hd_sso, shared, store


def _identity_dir() -> Path | None:
    named = os.environ.get("HD_IDENTITY_DIR")
    if named:
        return Path(named)
    for parent in Path(__file__).resolve().parents:
        candidate = parent / "platform" / "identity"
        if candidate.is_dir():
            return candidate
    return None


IDENTITY = _identity_dir()
if IDENTITY is None or not (IDENTITY / ".env").is_file() or not (IDENTITY / "tests" / "support.py").is_file():
    pytest.skip("the Halley Desk identity service is not set up here (set HD_IDENTITY_DIR)", allow_module_level=True)

_saved_path = list(sys.path)
sys.path.insert(0, str(IDENTITY / "tests"))
try:
    import httpx  # noqa: E402
    import support  # noqa: E402  (the platform's identity test support code)
finally:
    sys.path[:] = _saved_path

PRODUCT = "renewals"
PRODUCT_URL = "http://localhost:4300"  # the address the identity service knows for this product in development
CALLBACK = PRODUCT_URL + hd_sso.CALLBACK_PATH


class Clock:
    def __init__(self) -> None:
        self.now = time.time()

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture(scope="module")
def admin():
    try:
        httpx.get(f"{support.ISSUER}/.well-known/openid-configuration", timeout=5).raise_for_status()
    except httpx.HTTPError:
        pytest.skip("the Halley Desk identity service is not running")
    return support.Admin()


def _tenant(admin):
    created = support.create_tenant(admin)  # alias test-<random>
    yield created
    for member in admin.get(f"/organizations/{created.id}/members", params={"max": 500}):
        admin.request("DELETE", f"/users/{member['id']}")
    admin.request("DELETE", f"/organizations/{created.id}")


tenant = pytest.fixture(scope="module")(_tenant)
other_tenant = pytest.fixture(scope="module")(_tenant)


@pytest.fixture
def live(app, admin, tenant, monkeypatch):
    """The app with console sign-in on and the shared sign-in pointed at the real service."""
    monkeypatch.setenv("RENEWALS_AUTH", "on")
    monkeypatch.setattr(tenancy, "halley_desk_tenants", lambda: {tenant.alias: "demo"})
    clock = Clock()
    settings = hd_sso.Settings(enabled=True, issuer=support.ISSUER, client_id=PRODUCT,
                               client_secret=support.product_secret(PRODUCT), tenant=tenant.alias,
                               public_url=PRODUCT_URL)
    shared.configure(settings, clock=clock)
    try:
        yield SimpleNamespace(app=app, admin=admin, tenant=tenant, clock=clock)
    finally:
        shared.configure(hd_sso.Settings())


def sign_in(live, user, *, return_to: str = "/console"):
    """Start at the product, answer the real pages as the person, come back to the product's callback."""
    client = TestClient(live.app, follow_redirects=False)
    start = client.get("/auth/hd/login", params={"return_to": return_to})
    assert start.status_code == 302, start.text
    to_service = start.headers["location"]
    assert to_service.startswith(support.ISSUER + "/")
    state = urllib.parse.parse_qs(urllib.parse.urlsplit(to_service).query)["state"][0]
    browser = support.Browser()
    seen = support.SignIn(redirect_uri=CALLBACK, client_id=PRODUCT)
    support.walk(browser, support.follow(browser, browser.get(to_service), CALLBACK, seen), user, seen)
    assert seen.code, f"the sign-in pages did not finish: {seen.pages}"
    answer = client.get(hd_sso.CALLBACK_PATH, params={"code": seen.code, "state": state})
    return client, answer, browser


def me(client: TestClient) -> dict:
    return client.get("/api/auth/me").json()


def users_row(email: str) -> dict | None:
    with tenancy.tenant_scope("demo"):
        conn = db.connect()
        try:
            store.ensure_schema(conn)
            row = conn.execute("SELECT * FROM auth_users WHERE email = ?", (email.lower(),)).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()


def test_sign_in_through_the_real_pages(live) -> None:
    user = support.create_user(live.admin, live.tenant, ["operations"], [PRODUCT])

    client, answer, _ = sign_in(live, user, return_to="/console?tab=book")

    assert answer.status_code == 303 and answer.headers["location"] == "/console?tab=book"
    who = me(client)
    assert who["signed_in"] and who["sign_in"] == "halley-desk" and who["user"]["role"] == "operator"
    assert who["tenant"] == "demo" and who["halley_desk_tenant"] == live.tenant.alias
    assert client.get("/api/console/summary").status_code == 200
    # A forged tenant header changes nothing for a shared session.
    assert me_with_header(client)["tenant"] == "demo"
    row = users_row(user.email)
    assert row is not None and row["hd_sub"] == user.id


def me_with_header(client: TestClient) -> dict:
    return client.get("/api/auth/me", headers={tenancy.TENANT_HEADER: "orchid-mobility"}).json()


def test_people_who_may_not_come_in_are_refused(live, other_tenant) -> None:
    for user, says in (
        (support.create_user(live.admin, live.tenant, ["dealer"], [PRODUCT], dealer="DLR-0042"), "dealer account"),
        (support.create_user(live.admin, live.tenant, ["operations"], ["ria-voice"]), None),  # no Renewals
        (support.create_user(live.admin, other_tenant, ["operations"], [PRODUCT]), None),  # a tenant not held
    ):
        client, answer, _ = sign_in(live, user)
        assert answer.status_code == 403, (user.email, answer.status_code)
        assert says is None or says in answer.text
        assert "/auth/hd/logout" in answer.text
        assert not me(client)["signed_in"]
        assert users_row(user.email) is None


def test_a_changed_role_then_a_switched_off_account_reach_the_session(live) -> None:
    user = support.create_user(live.admin, live.tenant, ["operations"], [PRODUCT])
    client, answer, _ = sign_in(live, user)
    assert answer.status_code == 303 and me(client)["user"]["role"] == "operator"

    support.set_roles(live.admin, user.id, ["compliance"])
    live.clock.advance(301)  # past the time the token says to check again
    assert me(client)["user"]["role"] == "reviewer"

    assert live.admin.request("PUT", f"/users/{user.id}", json={"enabled": False}).status_code == 204
    live.clock.advance(301)
    assert not me(client)["signed_in"]
    assert client.get("/api/console/summary").status_code == 401


def test_signing_out_ends_the_session_here_and_at_the_service(live) -> None:
    user = support.create_user(live.admin, live.tenant, ["finance"], [PRODUCT])
    client, answer, browser = sign_in(live, user)
    assert answer.status_code == 303 and me(client)["user"]["role"] == "viewer"
    assert live.admin.get(f"/users/{user.id}/sessions")

    out = client.get(hd_sso.LOGOUT_PATH)

    assert out.status_code == 303 and out.headers["location"].startswith(support.ISSUER + "/")
    assert not me(client)["signed_in"]
    back = browser.get(out.headers["location"])
    assert back.status_code == 302 and back.headers["location"] == PRODUCT_URL + "/login"
    assert live.admin.get(f"/users/{user.id}/sessions") == []
