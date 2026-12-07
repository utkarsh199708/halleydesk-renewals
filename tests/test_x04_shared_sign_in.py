"""X-04 (Jira RR-149): the Halley Desk shared sign-in for the console, behind HD_SSO (off by default).

Every test drives the real addresses of the app against ``hd_sso_fake.FakeIdentityService``, a stand-in
identity service that runs inside the test process (no Docker, no network). The sign-in's clock is
injected, so "five minutes later" needs no sleeping. Sample people of Demo Motors only; every password is
a throwaway test value.
"""

from __future__ import annotations

import dataclasses
import hashlib
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import audit, db, tenancy
from app.auth import hd_sso, service, set_email, shared, store
from app.config import ConfigError
from app.models import RenewalDue
from tests.hd_sso_fake import FakeIdentityService

ROOT = Path(__file__).resolve().parent.parent
SECRET = "sample-secret-for-tests-only-0123456789"
PRODUCT_URL = "http://localhost:4300"
PASSWORD = "test-only-pass-0000"
SECOND_TENANT = "sample-orchid"  # the identity service's alias given to orchid-mobility in these tests only

# The copies of the platform helper (platform repo, sdk/python, at VERSION 1.0.2). Never edit them here:
# change the platform's file, raise its VERSION, copy it again and record the new digests.
HELPER_SHA256 = "2702f7f40c77e89964e2fab79275289c06510102f71234787c7c14d576b73db0"
FAKE_SHA256 = "fce1597ca8d843762af1962aa5f20ddea1a6e00eb16bd7d285a11856fafa8107"
HELPER_VERSION = "1.0.2"


class Clock:
    def __init__(self) -> None:
        self.now = time.time()

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def visit(url: str) -> str:
    """What the browser does at the identity service: returns where it is sent next."""
    try:
        urllib.request.build_opener(_NoRedirect).open(url, timeout=10)
    except urllib.error.HTTPError as response:
        assert response.code in (302, 303), response.code
        return response.headers["Location"]
    raise AssertionError("expected a redirect")


def address(kind: str = "ops") -> str:
    return f"{kind}-{uuid.uuid4().hex[:8]}@demo-motors.example"


@pytest.fixture
def fake():
    service_ = FakeIdentityService("renewals", SECRET, PRODUCT_URL).start()
    yield service_
    service_.stop()


@pytest.fixture
def hd(app, fake, monkeypatch):
    """The app with console sign-in on and the shared sign-in pointed at the fake."""
    monkeypatch.setenv("RENEWALS_AUTH", "on")
    clock = Clock()
    settings = hd_sso.Settings(enabled=True, issuer=fake.issuer, client_id="renewals", client_secret=SECRET,
                               tenant="demo-motors", public_url=PRODUCT_URL)
    shared.configure(settings, clock=clock)
    try:
        yield SimpleNamespace(app=app, fake=fake, clock=clock, settings=settings)
    finally:
        shared.configure(hd_sso.Settings())  # back to HD_SSO=off for every other test


@pytest.fixture
def two_tenants(monkeypatch):
    """orchid-mobility is linked to the identity service too (for these tests only)."""
    monkeypatch.setattr(tenancy, "halley_desk_tenants", lambda: {"demo-motors": "demo", SECOND_TENANT: "orchid-mobility"})


def browser(hd) -> TestClient:
    return TestClient(hd.app, follow_redirects=False)


def sign_in(hd, person, *, client: TestClient | None = None, return_to: str = "/console"):
    """The whole round trip: product -> identity service -> product callback."""
    client = client or browser(hd)
    hd.fake.sign_in_as(person)
    start = client.get("/auth/hd/login", params={"return_to": return_to})
    assert start.status_code == 302, start.text
    back = visit(start.headers["location"])
    assert back.startswith(PRODUCT_URL + "/auth/hd/callback?"), back
    answer = client.get("/auth/hd/callback?" + urllib.parse.urlsplit(back).query)
    return client, answer


def signed_in(hd, person, **kwargs) -> TestClient:
    client, answer = sign_in(hd, person, **kwargs)
    assert answer.status_code == 303, answer.text
    return client


def me(client: TestClient) -> dict:
    return client.get("/api/auth/me").json()


def in_tenant(tenant_id: str, query: str, params: tuple = ()) -> list:
    with tenancy.tenant_scope(tenant_id):
        conn = db.connect()
        try:
            store.ensure_schema(conn)
            return [dict(row) for row in conn.execute(query, params).fetchall()]
        finally:
            conn.close()


def audit_rows(action: str, tenant_id: str = "demo") -> list[dict]:
    with tenancy.tenant_scope(tenant_id):
        conn = db.connect()
        try:
            return audit.list(conn, action=action)
        finally:
            conn.close()


def add_user(username: str, role: str, tenant_id: str = "demo", email: str | None = None) -> None:
    with tenancy.tenant_scope(tenant_id):
        conn = db.connect()
        try:
            service.create_user(conn, username, PASSWORD, role)
        finally:
            conn.close()
    if email is not None:
        assert set_email.main(["--username", username, "--email", email, "--tenant", tenant_id]) == 0


def insert_renewal(tenant_id: str, record: dict) -> int:
    """A renewal in one tenant's own database."""
    validated = RenewalDue.model_validate(record)
    row = {
        "v2_renewal_id": validated.renewal_id, "record": db.to_json(validated.to_record()), "state": "due",
        "expiry_date": validated.policy.expiry_date.isoformat(), "owner_name": validated.customer.full_name,
        "owner_first_name": validated.customer.first_name, "mobile": validated.customer.mobile_e164,
        "dealer_code": validated.dealer.dealer_code, "language": "en", "consent_opted_in": 0,
    }
    with tenancy.tenant_scope(tenant_id):
        conn = db.connect()
        try:
            names, marks = ", ".join(row), ", ".join("?" for _ in row)
            return int(conn.execute(f"INSERT INTO renewals ({names}) VALUES ({marks})", list(row.values())).lastrowid)
        finally:
            conn.close()


# ------------------------------------------------------------------------------------- the copies


def test_the_helper_and_the_fake_are_unedited_copies() -> None:
    helper = (ROOT / "app" / "auth" / "hd_sso.py").read_bytes()
    fake_file = (Path(__file__).with_name("hd_sso_fake.py")).read_bytes()
    assert hashlib.sha256(helper).hexdigest() == HELPER_SHA256, "app/auth/hd_sso.py was edited: copy it again from the platform"
    assert hashlib.sha256(fake_file).hexdigest() == FAKE_SHA256, "tests/hd_sso_fake.py was edited: copy it again"
    assert hd_sso.VERSION == HELPER_VERSION


def test_pyjwt_with_crypto_is_a_requirement() -> None:
    lines = (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
    assert any(line.lower().startswith("pyjwt[crypto]==") for line in lines)


def test_the_numbered_migration_is_the_text_the_store_applies() -> None:
    from app.storage import migrate

    found = {m.label: m for m in migrate.discover()}
    migration = found[f"{store.HALLEY_DESK_MIGRATION_VERSION}_{store.HALLEY_DESK_MIGRATION_NAME}"]
    assert migration.sql == store.HALLEY_DESK_MIGRATION
    assert migration.checksum == hashlib.sha256(store.HALLEY_DESK_MIGRATION.encode("utf-8")).hexdigest()


# ------------------------------------------------------------------------------------- off by default


@pytest.mark.parametrize("console_sign_in", ["off", "on"])
def test_with_hd_sso_off_the_four_addresses_are_404_and_nothing_is_contacted(app, fake, monkeypatch, console_sign_in) -> None:
    monkeypatch.setenv("RENEWALS_AUTH", console_sign_in)
    assert not shared.enabled()
    with TestClient(app, follow_redirects=False) as client:
        client.cookies.set(shared.SESSION_COOKIE, "demo.not-a-session")
        for method, path in (("GET", "/auth/hd/login?return_to=/console"), ("GET", "/auth/hd/callback?code=x&state=y"),
                             ("POST", "/auth/hd/backchannel-logout"), ("GET", "/auth/hd/logout")):
            answer = client.request(method, path, data={"logout_token": "x"} if method == "POST" else None)
            assert answer.status_code == 404, (path, answer.status_code)
            assert answer.headers["cache-control"] == "no-store"
        if console_sign_in == "on":
            assert me(client) == {"enabled": True, "signed_in": False}
            page = client.get("/login").text
            assert "Sign in with Halley Desk" not in page and "/auth/hd/login" not in page
            assert 'name="username"' in page
        else:
            assert me(client) == {"enabled": False, "signed_in": False}
            assert client.get("/api/console/summary").status_code == 200
    assert fake.requests == []


def test_start_up_reads_nothing_more_while_hd_sso_is_unset(app) -> None:
    assert not shared.enabled() and shared.password_sign_in_allowed()
    assert shared.settings() == hd_sso.Settings()


def test_the_existing_password_sign_in_works_beside_the_shared_one(hd) -> None:
    add_user("sample-viewer", "viewer")
    client = browser(hd)
    answer = client.post("/api/auth/login", json={"username": "sample-viewer", "password": PASSWORD})
    assert answer.status_code == 200
    who = me(client)
    assert who["user"]["username"] == "sample-viewer" and "sign_in" not in who
    assert who["halley_desk"]["on"] is True and who["halley_desk"]["password_sign_in"] is True


# ------------------------------------------------------------------------------------- start-up checks


def _env(monkeypatch, fake, **changes) -> None:
    values = {"HD_SSO": "on", "HD_SSO_ISSUER": fake.issuer, "HD_SSO_CLIENT_ID": "renewals", "HD_SSO_CLIENT_SECRET": SECRET,
              "HD_SSO_TENANT": "demo-motors", "HD_SSO_PUBLIC_URL": PRODUCT_URL, "RENEWALS_AUTH": "on", **changes}
    for name, value in values.items():
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)


def test_start_up_with_good_settings_turns_it_on_without_contacting_the_service(fake, monkeypatch) -> None:
    _env(monkeypatch, fake)
    try:
        settings = shared.configure_from_env()
        assert settings.enabled and shared.enabled() and shared.password_sign_in_allowed()
        assert shared.held_tenants() == {"demo-motors": "demo"}
    finally:
        shared.configure(hd_sso.Settings())
    assert fake.requests == []


@pytest.mark.parametrize(("changes", "words"), [
    ({"RENEWALS_AUTH": None}, "needs RENEWALS_AUTH=on"),
    ({"HD_SSO_CLIENT_ID": "ria"}, "must be renewals"),
    ({"HD_SSO_TENANT": "sample-brokers"}, "HD_SSO_TENANT is sample-brokers"),
    ({"RENEWALS_TENANT_ID": "cedar-auto"}, "not linked to a Halley Desk tenant"),
    ({"RENEWALS_DATABASE_URL": "sqlite:///var/one.db"}, "pinned to one tenant"),
    ({"HD_SSO_CLIENT_SECRET": "short"}, "at least 32 characters"),
    ({"HD_SSO": "maybe"}, "on or off"),
    ({"HD_SSO": None, "HD_SSO_ONLY": "on"}, "needs HD_SSO=on"),
])
def test_start_up_refuses_wrong_settings(fake, monkeypatch, changes, words) -> None:
    _env(monkeypatch, fake, **changes)
    with pytest.raises(ConfigError) as refused:
        shared.configure_from_env()
    assert words in str(refused.value)
    assert SECRET not in str(refused.value)
    assert not shared.enabled()


# ------------------------------------------------------------------------------------- the identity check


def _claims(**changes) -> dict:
    base = {"sub": "sample-sub", "sid": "sample-sid", "email": "Sample@Demo-Motors.example", "email_verified": True,
            "name": "Sample Person", "tenant": "demo-motors", "roles": ["operations"], "products": ["renewals"],
            "azp": "renewals", "amr": ["pwd", "otp"]}
    base.update(changes)
    return {k: v for k, v in base.items() if v is not None}


@pytest.mark.parametrize("changes", [
    {}, {"roles": ["dealer"], "dealer": "DLR-0001"}, {"roles": ["dealer"]}, {"products": ["ria"]}, {"products": "renewals"},
    {"roles": []}, {"roles": ["nobody"]}, {"email_verified": False}, {"sid": None}, {"azp": "ria"}, {"tenant": None},
    {"tenant": ""}, {"tenant": ["demo-motors"]}, {"tenant": "sample-brokers"}, {"roles": "finance"},
])
def test_the_identity_check_is_the_helpers_own_for_a_tenant_we_hold(fake, changes) -> None:
    """RenewalsClient runs the helper's own check; only the tenant it compares with differs."""
    settings = hd_sso.Settings(enabled=True, issuer=fake.issuer, client_id="renewals", client_secret=SECRET,
                               tenant="demo-motors", public_url=PRODUCT_URL)
    ours, helpers = shared.RenewalsClient(settings), hd_sso.Client(settings)
    claims = _claims(**changes)
    outcomes = []
    for checker in (ours, helpers):
        try:
            outcomes.append(("accepted", checker._identity(dict(claims))))
        except hd_sso.Refused as refused:
            outcomes.append(("refused", refused.reason))
    assert outcomes[0] == outcomes[1]


def test_the_token_tenant_is_accepted_only_when_this_deployment_holds_it(fake, two_tenants, monkeypatch) -> None:
    settings = hd_sso.Settings(enabled=True, issuer=fake.issuer, client_id="renewals", client_secret=SECRET,
                               tenant="demo-motors", public_url=PRODUCT_URL)
    ours = shared.RenewalsClient(settings)
    assert ours._identity(_claims(tenant=SECOND_TENANT)).tenant == SECOND_TENANT
    for tenant in ("sample-brokers", "orchid-mobility", "demo"):
        with pytest.raises(hd_sso.Refused) as refused:
            ours._identity(_claims(tenant=tenant))
        assert refused.value.reason == "wrong_tenant"
    monkeypatch.setenv("RENEWALS_TENANT_ID", "orchid-mobility")  # pinned: only the pinned tenant is held
    assert shared.held_tenants() == {SECOND_TENANT: "orchid-mobility"}
    with pytest.raises(hd_sso.Refused):
        ours._identity(_claims(tenant="demo-motors"))


def _registry_with(monkeypatch, tenant_id: str, **keys) -> None:
    registry = tenancy._registry()
    changed = {**registry, "tenants": {**registry["tenants"], tenant_id: {**registry["tenants"][tenant_id], **keys}}}
    monkeypatch.setattr(tenancy, "_registry", lambda: changed)


def test_the_registry_link_must_be_an_alias_named_once(monkeypatch) -> None:
    _registry_with(monkeypatch, "cedar-auto", hd_tenant_id="demo-motors")
    with pytest.raises(ValueError):
        tenancy.halley_desk_tenants()


def test_the_registry_names_the_halley_desk_tenant_with_one_key(monkeypatch) -> None:
    """``hd_tenant_id`` is the one registry key for a tenant's Halley Desk tenant: outcome events (X-10)
    read the same key, with the same rule for its value. No second key is read."""
    assert tenancy.HD_TENANT_KEY == "hd_tenant_id"
    rows = tenancy._registry()["tenants"]
    assert rows["demo"]["hd_tenant_id"] == "demo-motors"
    assert not any("halley_desk_tenant" in row for row in rows.values())
    assert tenancy.halley_desk_tenants() == {"demo-motors": "demo"}
    _registry_with(monkeypatch, "cedar-auto", halley_desk_tenant="sample-cedar")  # the old key links nothing
    assert tenancy.halley_desk_tenants() == {"demo-motors": "demo"}
    _registry_with(monkeypatch, "cedar-auto", hd_tenant_id="sample-cedar")
    assert tenancy.halley_desk_tenants() == {"demo-motors": "demo", "sample-cedar": "cedar-auto"}


@pytest.mark.parametrize("value", ["a", "", "-sample", "Sample-Cedar", "sample_cedar", "s" * 64, 7, ["sample-cedar"]])
def test_the_registry_link_follows_the_rule_for_a_halley_desk_tenant_id(monkeypatch, value) -> None:
    """Two to 63 small letters, digits or hyphens, not starting with a hyphen."""
    _registry_with(monkeypatch, "cedar-auto", hd_tenant_id=value)
    with pytest.raises(ValueError) as refused:
        tenancy.halley_desk_tenants()
    assert "hd_tenant_id" in str(refused.value)
    _registry_with(monkeypatch, "cedar-auto", hd_tenant_id="s" * 63)
    assert tenancy.halley_desk_tenants()["s" * 63] == "cedar-auto"


# ------------------------------------------------------------------------------------- signing in


@pytest.mark.parametrize(("shared_role", "console_role"), [
    ("administrator", "admin"), ("operations", "operator"), ("finance", "viewer"), ("compliance", "reviewer"),
    ("read-only", "viewer"),
])
def test_each_allowed_role_signs_in_with_its_console_role(hd, shared_role, console_role) -> None:
    person = hd.fake.add_person(address(shared_role), roles=[shared_role], products=["renewals", "ria"],
                                name="Sample Person")
    client, answer = sign_in(hd, person, return_to="/console?tab=book")

    assert answer.status_code == 303 and answer.headers["location"] == "/console?tab=book"
    assert answer.headers["cache-control"] == "no-store"
    cookies = answer.headers.get_list("set-cookie")
    session_cookie = next(c for c in cookies if c.startswith(shared.SESSION_COOKIE + "=demo."))
    assert "HttpOnly" in session_cookie and "samesite=lax" in session_cookie.lower() and "Path=/" in session_cookie
    assert "Secure" not in session_cookie  # http://localhost: a developer's machine
    assert any(c.startswith(hd_sso.STATE_COOKIE + "=") and "Max-Age=0" in c for c in cookies)

    who = me(client)
    assert who["signed_in"] and who["user"]["role"] == console_role
    assert who["sign_in"] == "halley-desk" and who["tenant"] == "demo" and who["halley_desk_tenant"] == "demo-motors"
    assert who["csrf_token"] and who["halley_desk"]["sign_out"] == "/auth/hd/logout"
    assert client.get("/api/console/summary").status_code == 200
    assert client.get("/api/auth/users").status_code == (200 if console_role == "admin" else 403)
    assert client.get("/api/console/renewals.csv").status_code == (200 if console_role in ("reviewer", "admin") else 403)

    rows = in_tenant("demo", "SELECT * FROM hd_sessions")
    assert len(rows) == 1 and rows[0]["role"] == console_role and rows[0]["hd_sub"] == person.sub
    assert rows[0]["refresh_token"] and "." not in rows[0]["session_hash"]
    token = session_cookie.split("=", 1)[1].split(";", 1)[0].split(".", 1)[1]
    assert rows[0]["session_hash"] == hashlib.sha256(token.encode()).hexdigest()  # only the digest is kept
    signed = audit_rows("auth_hd_signed_in")
    assert signed and signed[-1]["detail"]["role"] == console_role and signed[-1]["detail"]["tenant_id"] == "demo"


def test_the_state_cookie_and_the_redirect(hd) -> None:
    client = browser(hd)
    start = client.get("/auth/hd/login", params={"return_to": "//elsewhere.example/x"})
    assert start.status_code == 302 and start.headers["cache-control"] == "no-store"
    assert start.headers["location"].startswith(hd.fake.issuer + "/protocol/openid-connect/auth?")
    cookie = start.headers["set-cookie"]
    for part in ("hd_sso_state=", "HttpOnly", "Max-Age=600", "Path=/auth/hd"):
        assert part in cookie
    assert "samesite=lax" in cookie.lower()
    query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(start.headers["location"]).query))
    assert query["client_id"] == "renewals" and query["redirect_uri"] == PRODUCT_URL + "/auth/hd/callback"

    person = hd.fake.add_person(address(), roles=["operations"], products=["renewals"])
    hd.fake.sign_in_as(person)
    back = visit(start.headers["location"])
    answer = client.get("/auth/hd/callback?" + urllib.parse.urlsplit(back).query)
    assert answer.status_code == 303 and answer.headers["location"] == "/"  # not another site


def test_a_callback_without_the_state_cookie_is_refused_and_the_cookie_is_cleared(hd) -> None:
    answer = browser(hd).get("/auth/hd/callback?code=sample&state=sample")
    assert answer.status_code == 403 and "Start again" in answer.text
    assert "/auth/hd/logout" in answer.text and answer.headers["cache-control"] == "no-store"
    assert any(c.startswith("hd_sso_state=") for c in answer.headers.get_list("set-cookie"))
    assert in_tenant("demo", "SELECT * FROM hd_sessions") == []


@pytest.mark.parametrize("where", ["finish_sign_in", "the helper"])
def test_an_unexpected_error_in_the_callback_still_clears_the_state_cookie(hd, monkeypatch, caplog, where) -> None:
    """An error nobody planned for (a database error while the person's row is linked, say) is answered
    like a handled refusal: a plain page, ``no-store``, the state cookie deleted, no session. The log
    names the kind of error and where it was raised, and never the error's own text or a token."""
    seen: dict = {}

    def broken(*args, **kwargs):
        tokens = next((a for a in args if isinstance(a, hd_sso.Tokens)), None)
        if tokens is not None:
            seen.update(id_token=tokens.id_token, refresh_token=tokens.refresh_token)
        raise RuntimeError("sample-token-text-that-must-not-be-logged")

    if where == "finish_sign_in":
        monkeypatch.setattr(shared, "finish_sign_in", broken)
    else:
        monkeypatch.setattr(shared.RenewalsClient, "finish", broken)
    client = TestClient(hd.app, follow_redirects=False, raise_server_exceptions=False)
    person = hd.fake.add_person(address(), roles=["operations"], products=["renewals"])
    with caplog.at_level("DEBUG"):
        client, answer = sign_in(hd, person, client=client)
    assert answer.status_code == 500
    assert answer.headers["content-type"].startswith("text/html") and "Back to the sign-in page" in answer.text
    assert answer.headers["cache-control"] == "no-store"
    cookies = answer.headers.get_list("set-cookie")
    assert any(c.startswith(hd_sso.STATE_COOKIE + "=") and "Max-Age=0" in c for c in cookies)
    assert not any(c.startswith(shared.SESSION_COOKIE + "=") for c in cookies)
    assert client.cookies.get(hd_sso.STATE_COOKIE) is None  # the browser has dropped it
    assert me(client)["signed_in"] is False
    assert in_tenant("demo", "SELECT * FROM hd_sessions") == []
    logged = " | ".join(record.getMessage() + str(record.exc_info or "") + str(record.exc_text or "")
                       for record in caplog.records)
    assert "RuntimeError" in logged and "broken" in logged  # the kind of error, and where
    assert "sample-token-text-that-must-not-be-logged" not in logged and "sample-token-text" not in answer.text
    if where == "finish_sign_in":
        assert seen["id_token"] and seen["refresh_token"]
    for secret in seen.values():
        assert secret not in logged and secret not in answer.text


@pytest.mark.parametrize("roles", [["dealer"], ["dealer", "operations"]])
def test_a_dealer_is_refused_with_a_clear_page(hd, roles) -> None:
    person = hd.fake.add_person(address("dealer"), roles=roles, products=["renewals"], dealer="DLR-0001")
    client, answer = sign_in(hd, person)
    assert answer.status_code == 403
    assert "dealer account" in answer.text and "Ria Renewals has no dealer view" in answer.text
    assert "/auth/hd/logout" in answer.text
    assert not any(c.startswith(shared.SESSION_COOKIE + "=demo.") for c in answer.headers.get_list("set-cookie"))
    assert me(client)["signed_in"] is False
    assert in_tenant("demo", "SELECT * FROM hd_sessions") == []
    assert in_tenant("demo", "SELECT * FROM auth_users") == []  # no row is made for a refused person
    assert audit_rows("auth_hd_refused")[-1]["detail"]["reason"] == "dealer"


def test_a_person_without_renewals_in_their_products_is_refused(hd) -> None:
    person = hd.fake.add_person(address(), roles=["operations"], products=["reconmate-runs", "ria"])
    client, answer = sign_in(hd, person)
    assert answer.status_code == 403
    assert hd_sso.Refused.MESSAGES["no_access"] in answer.text
    assert me(client)["signed_in"] is False and in_tenant("demo", "SELECT * FROM hd_sessions") == []


def test_a_tenant_this_deployment_does_not_hold_is_refused(hd) -> None:
    person = hd.fake.add_person(address(), roles=["administrator"], products=["renewals"], tenant="sample-brokers")
    client, answer = sign_in(hd, person)
    assert answer.status_code == 403
    assert hd_sso.Refused.MESSAGES["wrong_tenant"] in answer.text
    assert me(client)["signed_in"] is False
    for tenant_id in tenancy.configured_tenant_ids():
        assert in_tenant(tenant_id, "SELECT * FROM hd_sessions") == []


def test_a_pinned_deployment_holds_only_its_own_tenant(hd, two_tenants, monkeypatch) -> None:
    monkeypatch.setenv("RENEWALS_TENANT_ID", "orchid-mobility")
    person = hd.fake.add_person(address(), roles=["administrator"], products=["renewals"])  # demo-motors
    _, answer = sign_in(hd, person)
    assert answer.status_code == 403 and hd_sso.Refused.MESSAGES["wrong_tenant"] in answer.text
    other = hd.fake.add_person(address(), roles=["operations"], products=["renewals"], tenant=SECOND_TENANT)
    client = signed_in(hd, other)
    assert me(client)["tenant"] == "orchid-mobility"


# ------------------------------------------------------------------------------------- tenant isolation


@pytest.fixture
def two_books(hd, two_tenants, renewal_record):
    """One renewal in demo's database, two in orchid-mobility's (so id 2 exists there only)."""
    insert_renewal("demo", renewal_record(renewal_id="V2-RNW-000001"))
    insert_renewal("orchid-mobility", renewal_record(renewal_id="V2-RNW-000071", customer={"full_name": "Sample Orchid One"}))
    second = insert_renewal("orchid-mobility",
                            renewal_record(renewal_id="V2-RNW-000072", customer={"full_name": "Sample Orchid Two"}))
    return SimpleNamespace(orchid_only_id=second)


def test_a_forged_tenant_header_cannot_read_another_tenants_data(hd, two_books) -> None:
    person = hd.fake.add_person(address("admin"), roles=["administrator"], products=["renewals"])
    client = signed_in(hd, person)
    for header in ({}, {"X-Tenant-ID": "orchid-mobility"}, {"X-Tenant-ID": "cedar-auto"}, {"X-Tenant-ID": "nobody"}):
        book = client.get("/api/console/renewals", headers=header)
        assert book.status_code == 200, header
        text = book.text
        assert "V2-RNW-000001" in text and "V2-RNW-000071" not in text and "Sample Orchid" not in text, header
        assert "Orchid" not in client.get("/api/auth/tenant-settings", headers=header).json()["display_name"]
        assert me(client)["tenant"] == "demo"
    # Two headers at once are refused for an ordinary request; here they are dropped like one.
    both = client.get("/api/console/renewals", headers=[("X-Tenant-ID", "orchid-mobility"), ("X-Tenant-ID", "cedar-auto")])
    assert both.status_code == 200 and "V2-RNW-000071" not in both.text


def test_a_forged_tenant_header_cannot_change_another_tenants_data(hd, two_books) -> None:
    person = hd.fake.add_person(address("admin"), roles=["administrator"], products=["renewals"])
    client = signed_in(hd, person)
    csrf = me(client)["csrf_token"]
    forged = {"X-Tenant-ID": "orchid-mobility", "X-CSRF-Token": csrf}

    saved = client.put("/api/auth/tenant-settings", json={"display_name": "Sample Demo Desk"}, headers=forged)
    assert saved.status_code == 200 and saved.json()["display_name"] == "Sample Demo Desk"
    assert in_tenant("demo", "SELECT display_name FROM tenant_settings") == [{"display_name": "Sample Demo Desk"}]
    assert in_tenant("orchid-mobility", "SELECT display_name FROM tenant_settings") == []

    taken = client.post(f"/api/console/conversations/{two_books.orchid_only_id}/takeover", headers=forged)
    assert taken.status_code == 404
    rows = in_tenant("orchid-mobility", "SELECT handled_by FROM renewals WHERE id = ?", (two_books.orchid_only_id,))
    assert rows == [{"handled_by": "assistant"}]

    added = client.post("/api/auth/users", json={"username": "sample-added", "role": "viewer", "password": PASSWORD},
                        headers=forged)
    assert added.status_code == 201
    assert in_tenant("orchid-mobility", "SELECT username FROM auth_users") == []
    assert {"username": "sample-added"} in in_tenant("demo", "SELECT username FROM auth_users")


def test_a_session_of_the_other_tenant_sees_only_its_own_book(hd, two_books) -> None:
    person = hd.fake.add_person(address(), roles=["operations"], products=["renewals"], tenant=SECOND_TENANT)
    client = signed_in(hd, person)
    book = client.get("/api/console/renewals", headers={"X-Tenant-ID": "demo"})
    assert book.status_code == 200 and "V2-RNW-000071" in book.text and "V2-RNW-000001" not in book.text
    assert in_tenant("orchid-mobility", "SELECT tenant_id, hd_tenant FROM hd_sessions") == [
        {"tenant_id": "orchid-mobility", "hd_tenant": SECOND_TENANT}]
    assert in_tenant("demo", "SELECT * FROM hd_sessions") == []


def test_a_session_cookie_moved_to_another_tenant_opens_nothing(hd, two_books) -> None:
    person = hd.fake.add_person(address("admin"), roles=["administrator"], products=["renewals"])
    client = signed_in(hd, person)
    value = client.cookies.get(shared.SESSION_COOKIE)
    assert value.startswith("demo.")
    thief = browser(hd)
    thief.cookies.set(shared.SESSION_COOKIE, "orchid-mobility." + value.split(".", 1)[1])
    answer = thief.get("/api/console/renewals")
    assert answer.status_code == 401
    assert any(c.startswith(shared.SESSION_COOKIE + "=;") for c in answer.headers.get_list("set-cookie"))


# ------------------------------------------------------------------------------------- the person's row


def test_an_existing_user_is_linked_by_verified_email_ignoring_case(hd) -> None:
    add_user("sample-ops", "operator", email="Sample.Ops@Demo-Motors.example")
    before = in_tenant("demo", "SELECT * FROM auth_users WHERE username = 'sample-ops'")[0]
    assert before["email"] == "sample.ops@demo-motors.example" and before["hd_sub"] is None
    person = hd.fake.add_person("SAMPLE.OPS@demo-motors.example", roles=["compliance"], products=["renewals"],
                                name="Another Name")
    client = signed_in(hd, person)

    who = me(client)
    assert who["user"]["username"] == "sample-ops" and who["user"]["role"] == "reviewer"  # the role comes from the token
    after = in_tenant("demo", "SELECT * FROM auth_users WHERE username = 'sample-ops'")[0]
    assert after["hd_sub"] == person.sub
    for kept in ("username", "role", "password_hash", "tenant_id", "created_at", "email"):
        assert after[kept] == before[kept], kept
    linked = audit_rows("auth_hd_user_linked")
    assert len(linked) == 1 and linked[0]["detail"]["username"] == "sample-ops" and linked[0]["detail"]["matched_by"] == "email"
    assert audit_rows("auth_user_email_set")[-1]["detail"]["email_set"] is True

    signed_in(hd, person)  # the second time it is found by hd_sub: no second link
    assert len(audit_rows("auth_hd_user_linked")) == 1
    # Their password still works as before.
    assert browser(hd).post("/api/auth/login", json={"username": "sample-ops", "password": PASSWORD}).status_code == 200


def test_a_person_with_no_row_gets_a_new_one_with_no_password(hd) -> None:
    person = hd.fake.add_person("new.person@demo-motors.example", roles=["read-only"], products=["renewals"])
    client = signed_in(hd, person)
    assert me(client)["user"]["username"] == "new.person"
    row = in_tenant("demo", "SELECT * FROM auth_users WHERE username = 'new.person'")[0]
    assert row["hd_sub"] == person.sub and row["email"] == "new.person@demo-motors.example"
    assert row["tenant_id"] == "default" and row["role"] == "viewer" and row["password_hash"] == shared.NO_PASSWORD
    created = audit_rows("auth_hd_user_created")
    assert created and created[-1]["detail"]["username"] == "new.person"
    refused = browser(hd).post("/api/auth/login", json={"username": "new.person", "password": shared.NO_PASSWORD})
    assert refused.status_code == 401

    clash = hd.fake.add_person("new.person@other.demo-motors.example", roles=["read-only"], products=["renewals"])
    assert me(signed_in(hd, clash))["user"]["username"] == "new.person-2"


def test_a_match_is_looked_for_in_the_tokens_tenant_only(hd, two_tenants) -> None:
    add_user("sample-orchid-ops", "operator", tenant_id="orchid-mobility", email="shared.name@demo-motors.example")
    person = hd.fake.add_person("shared.name@demo-motors.example", roles=["operations"], products=["renewals"])
    client = signed_in(hd, person)
    assert me(client)["user"]["username"] == "shared.name"  # a new row in demo, not the orchid user
    assert in_tenant("orchid-mobility", "SELECT hd_sub FROM auth_users") == [{"hd_sub": None}]
    assert in_tenant("demo", "SELECT username FROM auth_users") == [{"username": "shared.name"}]


@pytest.mark.parametrize("case", ["two_rows", "linked_elsewhere", "switched_off"])
def test_a_row_that_cannot_be_linked_is_a_clear_refusal(hd, case) -> None:
    email = "sample.case@demo-motors.example"
    add_user("sample-case", "operator", email=email)
    if case == "two_rows":
        add_user("sample-case-two", "viewer")
        in_tenant("demo", "UPDATE auth_users SET email = ? WHERE username = 'sample-case-two'", (email.upper(),))
    elif case == "linked_elsewhere":
        in_tenant("demo", "UPDATE auth_users SET hd_sub = 'another-person' WHERE username = 'sample-case'")
    else:
        in_tenant("demo", "UPDATE auth_users SET disabled = 1 WHERE username = 'sample-case'")
    person = hd.fake.add_person(email, roles=["operations"], products=["renewals"])
    client, answer = sign_in(hd, person)
    assert answer.status_code == 403
    expected = {"two_rows": shared.EMAIL_SHARED, "linked_elsewhere": shared.LINKED_ELSEWHERE, "switched_off": shared.SWITCHED_OFF}
    assert expected[case].split(",")[0] in answer.text
    assert me(client)["signed_in"] is False
    assert in_tenant("demo", "SELECT hd_sub FROM auth_users WHERE username = 'sample-case'")[0]["hd_sub"] in (None, "another-person")


def test_set_email_refuses_a_taken_address_and_can_unlink(hd) -> None:
    add_user("sample-one", "viewer", email="one@demo-motors.example")
    add_user("sample-two", "viewer")
    assert set_email.main(["--username", "sample-two", "--email", "ONE@demo-motors.example"]) == 1
    assert set_email.main(["--username", "sample-two", "--email", "not an address"]) == 2
    assert set_email.main(["--username", "nobody-here", "--email", "x@demo-motors.example"]) == 1
    assert set_email.main(["--username", "sample-two", "--email", "x@demo-motors.example", "--tenant", "nowhere"]) == 2

    person = hd.fake.add_person("one@demo-motors.example", roles=["operations"], products=["renewals"])
    client = signed_in(hd, person)
    assert set_email.main(["--username", "sample-one", "--unlink"]) == 0
    assert in_tenant("demo", "SELECT hd_sub FROM auth_users WHERE username = 'sample-one'") == [{"hd_sub": None}]
    assert client.get("/api/console/summary").status_code == 401  # their shared session ended with the link
    assert set_email.main(["--username", "sample-one", "--clear"]) == 0
    assert in_tenant("demo", "SELECT email FROM auth_users WHERE username = 'sample-one'") == [{"email": None}]


# ------------------------------------------------------------------------------------- checking again


def test_a_changed_role_reaches_the_session_at_the_next_check(hd) -> None:
    person = hd.fake.add_person(address(), roles=["administrator"], products=["renewals"])
    client = signed_in(hd, person)
    assert me(client)["user"]["role"] == "admin"
    person.roles = ["read-only"]
    hd.clock.advance(200)
    assert me(client)["user"]["role"] == "admin"  # not due yet
    hd.clock.advance(101)
    assert me(client)["user"]["role"] == "viewer"
    assert client.get("/api/auth/users").status_code == 403


def test_the_check_ends_the_session_when_the_service_says_no(hd) -> None:
    person = hd.fake.add_person(address(), roles=["operations"], products=["renewals"])
    client = signed_in(hd, person)
    person.enabled = False
    hd.clock.advance(301)
    answer = client.get("/api/console/summary")
    assert answer.status_code == 401
    assert in_tenant("demo", "SELECT * FROM hd_sessions") == []
    assert audit_rows("auth_hd_signed_out")[-1]["detail"]["why"] == "refused at a check: session_ended"


@pytest.mark.parametrize(("change", "why"), [
    ({"products": ["ria"]}, "refused at a check: no_access"),
    ({"roles": ["dealer"], "dealer": "DLR-0001"}, "role refused at a check"),
])
def test_the_check_ends_the_session_when_access_is_taken_away(hd, change, why) -> None:
    person = hd.fake.add_person(address(), roles=["operations"], products=["renewals"])
    client = signed_in(hd, person)
    for name, value in change.items():
        setattr(person, name, value)
    hd.clock.advance(301)
    assert client.get("/api/console/summary").status_code == 401
    assert audit_rows("auth_hd_signed_out")[-1]["detail"]["why"] == why


def test_when_the_service_cannot_be_reached_the_session_carries_on_for_ten_minutes(hd) -> None:
    person = hd.fake.add_person(address(), roles=["operations"], products=["renewals"])
    client = signed_in(hd, person)
    hd.fake.down = True
    token_calls = lambda: sum(1 for path in hd.fake.requests if path.endswith("/token"))  # noqa: E731
    before = token_calls()

    hd.clock.advance(301)
    assert client.get("/api/console/summary").status_code == 200  # grace: carry on with the stored role
    assert token_calls() == before + 1
    hd.clock.advance(10)
    for _ in range(3):
        assert client.get("/api/console/summary").status_code == 200
    assert token_calls() == before + 1  # not asked again within 30 seconds
    hd.clock.advance(25)
    assert client.get("/api/console/summary").status_code == 200
    assert token_calls() == before + 2

    hd.clock.advance(600)  # now more than ten minutes after check_again_at
    assert client.get("/api/console/summary").status_code == 401
    assert audit_rows("auth_hd_signed_out")[-1]["detail"]["why"] == "identity service not reached for ten minutes"


def test_the_service_coming_back_inside_the_grace_keeps_the_session(hd) -> None:
    person = hd.fake.add_person(address(), roles=["operations"], products=["renewals"])
    client = signed_in(hd, person)
    hd.fake.down = True
    hd.clock.advance(301)
    assert client.get("/api/console/summary").status_code == 200
    hd.fake.down = False
    hd.clock.advance(31)
    assert client.get("/api/console/summary").status_code == 200
    row = in_tenant("demo", "SELECT check_again_at, claimed_until FROM hd_sessions")[0]
    assert row["check_again_at"] > hd.clock.now and row["claimed_until"] == 0


def test_a_session_ends_when_idle_or_too_old(hd) -> None:
    person = hd.fake.add_person(address(), roles=["read-only"], products=["renewals"])
    client = signed_in(hd, person)
    hd.clock.advance(shared.IDLE_SECONDS + 1)
    assert client.get("/api/console/summary").status_code == 401
    client = signed_in(hd, person)
    for _ in range(int(shared.MAX_SECONDS / (shared.IDLE_SECONDS - 60)) + 1):
        hd.clock.advance(shared.IDLE_SECONDS - 60)
        if client.get("/api/console/summary").status_code == 401:
            break
    else:
        raise AssertionError("the session outlived its 12 hours")
    assert in_tenant("demo", "SELECT * FROM hd_sessions") == []


def test_switching_the_user_off_ends_their_shared_session(hd) -> None:
    admin = hd.fake.add_person(address("admin"), roles=["administrator"], products=["renewals"])
    worker = hd.fake.add_person("sample.worker@demo-motors.example", roles=["operations"], products=["renewals"])
    admin_client, worker_client = signed_in(hd, admin), signed_in(hd, worker)
    csrf = me(admin_client)["csrf_token"]
    off = admin_client.post("/api/auth/users/sample.worker/active", json={"active": False}, headers={"X-CSRF-Token": csrf})
    assert off.status_code == 200
    assert worker_client.get("/api/console/summary").status_code == 401
    _, again = sign_in(hd, worker)
    assert again.status_code == 403 and "switched off" in again.text


# ------------------------------------------------------------------------------------- signing out


def test_back_channel_logout_ends_the_sessions_of_that_sid_only(hd, two_tenants) -> None:
    person = hd.fake.add_person(address(), roles=["operations"], products=["renewals"])
    first = signed_in(hd, person)
    second = signed_in(hd, person)  # the same identity session: one sign-in opens every browser tab
    other_person = hd.fake.add_person(address(), roles=["operations"], products=["renewals"], tenant=SECOND_TENANT)
    other = signed_in(hd, other_person)
    add_user("sample-password", "viewer")
    password_client = browser(hd)
    assert password_client.post("/api/auth/login", json={"username": "sample-password", "password": PASSWORD}).status_code == 200

    sid = in_tenant("demo", "SELECT DISTINCT hd_sid FROM hd_sessions")
    assert len(sid) == 1
    answer = browser(hd).post("/auth/hd/backchannel-logout",
                              data={"logout_token": hd.fake.logout_token(person.sub, sid[0]["hd_sid"])})
    assert answer.status_code == 200 and answer.json() == {"ended": 2}
    assert answer.headers["cache-control"] == "no-store"
    assert first.get("/api/console/summary").status_code == 401
    assert second.get("/api/console/summary").status_code == 401
    assert other.get("/api/console/summary").status_code == 200
    assert password_client.get("/api/console/summary").status_code == 200
    assert audit_rows("auth_hd_signed_out")[-1]["detail"]["why"] == "signed out at Halley Desk"


def test_back_channel_logout_without_a_sid_ends_every_session_of_the_person(hd) -> None:
    person = hd.fake.add_person(address(), roles=["operations"], products=["renewals"])
    client = signed_in(hd, person)
    answer = browser(hd).post("/auth/hd/backchannel-logout", data={"logout_token": hd.fake.logout_token(person.sub, None)})
    assert answer.status_code == 200 and answer.json() == {"ended": 1}
    assert client.get("/api/console/summary").status_code == 401


def test_back_channel_logout_refuses_a_bad_token(hd) -> None:
    person = hd.fake.add_person(address(), roles=["operations"], products=["renewals"])
    client = signed_in(hd, person)
    sid = in_tenant("demo", "SELECT hd_sid FROM hd_sessions")[0]["hd_sid"]
    web = browser(hd)
    assert web.post("/auth/hd/backchannel-logout", data={}).status_code == 400
    assert web.post("/auth/hd/backchannel-logout", data={"logout_token": "not-a-token"}).status_code == 400
    old = hd.fake.logout_token(person.sub, sid, iat=int(time.time()) - 3600, exp=int(time.time()) + 60)
    assert web.post("/auth/hd/backchannel-logout", data={"logout_token": old}).status_code == 400
    id_token = hd.fake.id_token(person, sid)  # an id token is not a logout token
    assert web.post("/auth/hd/backchannel-logout", data={"logout_token": id_token}).status_code == 400
    assert client.get("/api/console/summary").status_code == 200


def test_signing_out_ends_the_session_here_and_at_the_service(hd) -> None:
    person = hd.fake.add_person(address(), roles=["operations"], products=["renewals"])
    client = signed_in(hd, person)
    sid = in_tenant("demo", "SELECT hd_sid FROM hd_sessions")[0]["hd_sid"]
    out = client.get("/auth/hd/logout")
    assert out.status_code == 303 and out.headers["cache-control"] == "no-store"
    target = urllib.parse.urlsplit(out.headers["location"])
    query = dict(urllib.parse.parse_qsl(target.query))
    assert out.headers["location"].startswith(hd.fake.issuer + "/protocol/openid-connect/logout?")
    assert query["post_logout_redirect_uri"] == PRODUCT_URL + "/login" and query["id_token_hint"]
    assert any(c.startswith(shared.SESSION_COOKIE + "=") and "Max-Age=0" in c for c in out.headers.get_list("set-cookie"))
    assert in_tenant("demo", "SELECT * FROM hd_sessions") == []
    assert audit_rows("auth_hd_signed_out")[-1]["detail"]["why"] == "signed out"
    assert visit(out.headers["location"]) == PRODUCT_URL + "/login"
    assert hd.fake.sessions[sid].alive is False
    client.cookies.clear()
    assert client.get("/api/console/summary").status_code == 401


def test_the_console_sign_out_call_also_ends_a_shared_session(hd) -> None:
    person = hd.fake.add_person(address(), roles=["read-only"], products=["renewals"])
    client = signed_in(hd, person)
    csrf = me(client)["csrf_token"]
    out = client.post("/api/auth/logout", headers={"X-CSRF-Token": csrf})
    assert out.status_code == 200 and out.json() == {"signed_in": False, "halley_desk_sign_out": "/auth/hd/logout"}
    assert in_tenant("demo", "SELECT * FROM hd_sessions") == []
    assert me(client)["signed_in"] is False


# ------------------------------------------------------------------------------------- the sign-in page and HD_SSO_ONLY


def test_the_sign_in_page_offers_halley_desk_only_when_it_is_on(hd, app, monkeypatch) -> None:
    page = browser(hd).get("/login").text
    assert "Sign in with Halley Desk" in page and 'href="/auth/hd/login?return_to=/console"' in page
    assert 'name="username"' in page and "<!--hd-start-->" not in page
    assert me(browser(hd))["halley_desk"] == {"on": True, "sign_in": "/auth/hd/login?return_to=/console",
                                              "password_sign_in": True}
    shared.configure(hd_sso.Settings())
    page = browser(hd).get("/login").text
    assert "Sign in with Halley Desk" not in page and 'name="username"' in page


def test_with_hd_sso_only_the_password_sign_in_is_off(hd) -> None:
    add_user("sample-viewer", "viewer")
    before = browser(hd)
    assert before.post("/api/auth/login", json={"username": "sample-viewer", "password": PASSWORD}).status_code == 200
    shared.configure(dataclasses.replace(hd.settings, only=True), clock=hd.clock)

    assert before.get("/api/console/summary").status_code == 401  # an open password session no longer counts
    refused = browser(hd).post("/api/auth/login", json={"username": "sample-viewer", "password": PASSWORD})
    assert refused.status_code == 403 and "Sign in with Halley Desk" in refused.json()["detail"]
    form = browser(hd).post("/login", data={"username": "sample-viewer", "password": PASSWORD})
    assert form.status_code == 403
    page = browser(hd).get("/login").text
    assert 'name="username"' not in page and "Sign in with Halley Desk" in page
    assert me(browser(hd))["halley_desk"]["password_sign_in"] is False
    person = hd.fake.add_person(address(), roles=["operations"], products=["renewals"])
    assert me(signed_in(hd, person))["user"]["role"] == "operator"


# ------------------------------------------------------------------------------------- the migration


OLD_AUTH_USERS = """
CREATE TABLE auth_users (
    username TEXT PRIMARY KEY, tenant_id TEXT NOT NULL DEFAULT 'default',
    role TEXT NOT NULL CHECK (role IN ('viewer', 'operator', 'reviewer', 'admin')), password_hash TEXT NOT NULL,
    disabled INTEGER NOT NULL DEFAULT 0, is_demo INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
)
"""


def test_an_older_database_gets_the_two_columns_and_keeps_its_users(conn) -> None:
    conn.execute(OLD_AUTH_USERS)
    conn.execute("INSERT INTO auth_users (username, role, password_hash, created_at, updated_at)"
                 " VALUES ('sample-admin', 'admin', 'scrypt$x', 'then', 'then')")
    store.ensure_schema(conn)
    row = dict(conn.execute("SELECT * FROM auth_users").fetchone())
    assert row["username"] == "sample-admin" and row["email"] is None and row["hd_sub"] is None
    ledger = conn.execute("SELECT version, name FROM schema_migrations").fetchall()
    assert [tuple(r) for r in ledger] == [("0149", "auth_users_halley_desk")]

    from app.storage import migrate

    result = migrate.migrate(conn)  # the runner finds 0149 recorded and does not apply it again
    assert "0149" in {m.version for m in result.already} and "0149" not in {m.version for m in result.applied}


def test_the_runner_first_then_the_store_also_works(conn) -> None:
    from app.storage import migrate

    migrate.migrate(conn)
    columns = {row[1] for row in conn.execute("PRAGMA table_info(auth_users)")}
    assert {"email", "hd_sub"} <= columns
    store.ensure_schema(conn)  # nothing to add, nothing fails
    service.create_user(conn, "sample-after", PASSWORD, "viewer")
    assert conn.execute("SELECT hd_sub FROM auth_users").fetchone()[0] is None
