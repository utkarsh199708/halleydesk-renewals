"""RR-336 (drill finding F-SEC-1): with no access code, another web page cannot change the demo, and only this
machine's Host is answered.

With no access code (the default on 127.0.0.1) the access gate lets every request through. Two holes stayed open:

* a page on another site, open in the presenter's browser, could post to the demo (send a reminder, take over a
  conversation, reset the demo);
* DNS rebinding: a page on another site whose name is made to resolve to 127.0.0.1 is same-origin with itself, so
  its ``Origin`` matches its ``Host``. Only a Host check stops it.

Both halves are tested here, each on the whole route table, with the requests handed to the ASGI app.
"""

from __future__ import annotations

import hashlib
import hmac
import re
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app import audit, clock, db
from app.models import PremiumBreakdown, Quote, make_quote_id
from app.payments import get_provider
from app.payments.service import create_payment, get_payment

FOREIGN_ORIGIN = "http://attacker.invalid"
SAFE = {"GET", "HEAD", "OPTIONS"}
FORM = {"Content-Type": "application/x-www-form-urlencoded"}

# Every way a browser marks a request as coming from another site (or a page with no origin of its own).
CROSS_SITE_HEADERS = [
    pytest.param({"Origin": FOREIGN_ORIGIN}, id="foreign Origin"),
    pytest.param({"Origin": FOREIGN_ORIGIN, "Referer": FOREIGN_ORIGIN + "/page"}, id="foreign Origin and Referer"),
    pytest.param({"Origin": FOREIGN_ORIGIN, "Sec-Fetch-Site": "cross-site"}, id="foreign Origin, cross-site"),
    pytest.param({"Sec-Fetch-Site": "cross-site"}, id="Sec-Fetch-Site cross-site, no Origin"),
    pytest.param({"Sec-Fetch-Site": "same-site"}, id="Sec-Fetch-Site same-site, no Origin"),
    pytest.param({"Origin": "http://127.0.0.1", "Sec-Fetch-Site": "cross-site"}, id="local Origin but cross-site"),
    pytest.param({"Origin": "null"}, id="Origin null with no Sec-Fetch-Site (a sandboxed frame)"),
    pytest.param({"Origin": "null", "Sec-Fetch-Site": "cross-site"}, id="Origin null, cross-site"),
    pytest.param({"Origin": "https://127.0.0.1"}, id="Origin with another scheme"),
    pytest.param({"Origin": "http://127.0.0.1.attacker.invalid"}, id="Origin that only starts like this machine"),
]

# The routes the ticket names; each must be in the walk below.
NAMED_ROUTES = {
    ("POST", "/api/console/renewals/{renewal_id}/remind"),
    ("POST", "/api/console/conversations/{renewal_id}/takeover"),
    ("POST", "/api/console/conversations/{renewal_id}/release"),
    ("POST", "/api/console/conversations/{renewal_id}/reply"),
    ("POST", "/api/console/reminders/bulk"),
    ("POST", "/api/demo/reset"),
    ("POST", "/api/console/baseline"),
    ("POST", "/api/console/pause/incident"),
    ("POST", "/api/console/pause/resume"),
    ("POST", "/api/console/pause/check"),
    ("POST", "/api/sim/conversations/{renewal_id}/inbound"),
    ("POST", "/api/console/grievances/{grievance_id}"),
    ("POST", "/api/review/worksheets"),
    ("POST", "/api/console/section-ii/send"),
}


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _flat_routes(routes: list[Any], prefix: str = "") -> list[tuple[Any, str]]:
    """The app's routes, with FastAPI's included routers opened up."""
    out: list[tuple[Any, str]] = []
    for route in routes:
        inner = getattr(route, "original_router", None)
        if inner is not None:
            context = getattr(route, "include_context", None)
            out += _flat_routes(list(inner.routes), prefix + (getattr(context, "prefix", "") or ""))
        else:
            out.append((route, prefix))
    return out


def route_table(app: Any) -> list[tuple[str, str]]:
    """(method, path template) for every route the app serves, read from the app itself; static files as one GET."""
    from starlette.routing import Mount

    found: set[tuple[str, str]] = set()
    for route, prefix in _flat_routes(app.routes):
        if isinstance(route, Mount):
            found.add(("GET", "/css/base.css"))
            continue
        path = getattr(route, "path", None)
        if not path:
            continue
        for method in getattr(route, "methods", None) or {"GET"}:
            if method != "HEAD":
                found.add((method, prefix + path))
    return sorted(found)


def concrete(path: str, renewal_id: int) -> str:
    """The path with every parameter filled in (a real renewal, so a request that went through would do something)."""
    return re.sub(r"\{[^}]+\}", str(renewal_id), path)


def snapshot(conn: Any) -> dict[str, str]:
    """A digest of every row of every table: equal before and after means nothing was recorded."""
    tables = [row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name")]
    digests = {}
    for table in tables:
        rows = conn.execute(f'SELECT * FROM "{table}"').fetchall()
        digests[table] = hashlib.sha256(repr(sorted(repr(tuple(row)) for row in rows)).encode()).hexdigest()
    return digests


def audit_rows(renewal_id: int | None, action: str) -> list[dict[str, Any]]:
    connection = db.connect()
    try:
        return audit.list(connection, renewal_id, action=action) if renewal_id else audit.list(connection, action=action)
    finally:
        connection.close()


def refused_cross_site(response: Any) -> bool:
    return response.status_code == 403 and "did not come from a page of this demo" in response.json()["detail"]


def refused_host(response: Any) -> bool:
    return response.status_code == 403 and "is not this machine" in response.json()["detail"]


def _quote(set_id: int) -> Quote:
    return Quote(
        quote_id=make_quote_id(set_id, "SBI_GENERAL"), insurer_code="SBI_GENERAL", insurer_name="SBI General",
        cover_type="comprehensive", idv=750000, addons=["zero_dep"], ncb_percent=35,
        premium=PremiumBreakdown(own_damage=14000, ncb_discount=4900, addons=2500, third_party=2094, gst=2516,
                                 total=14210),
    )


@pytest.fixture
def pending_payment(conn: Any, make_renewal: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    """Rohan's renewal waiting for a pending payment of Rs 14,210 (synthetic)."""
    renewal = make_renewal(state="payment_pending")
    cursor = conn.execute(
        "INSERT INTO quote_sets (renewal_id, inputs, quotes, valid_until, created_at) VALUES (?, '{}', '[]', ?, ?)",
        (renewal["id"], clock.iso(clock.now() + timedelta(days=7)), clock.iso()),
    )
    set_id = int(cursor.lastrowid)
    quote = _quote(set_id)
    conn.execute("UPDATE quote_sets SET quotes = ? WHERE id = ?", (db.to_json([quote.model_dump(mode="json")]), set_id))
    payment = create_payment(conn, renewal["id"], quote, clock.now() + timedelta(days=7))
    return renewal, payment


def payment_status(payment_id: int) -> str:
    connection = db.connect()
    try:
        return get_payment(connection, payment_id)["status"]
    finally:
        connection.close()


# --------------------------------------------------------------------------
# The Origin half (S11a)
# --------------------------------------------------------------------------


def test_the_walk_covers_every_route_the_ticket_names(app: Any) -> None:
    changing = {(method, path) for method, path in route_table(app) if method not in SAFE}
    assert NAMED_ROUTES <= changing, sorted(NAMED_ROUTES - changing)
    assert len(changing) >= 25


@pytest.mark.parametrize("hostile", CROSS_SITE_HEADERS)
def test_every_state_changing_route_refuses_a_request_from_another_site_and_records_nothing(
        app: Any, client: TestClient, conn: Any, make_renewal: Any, hostile: dict[str, str]) -> None:
    renewal = make_renewal()
    before = snapshot(conn)
    answers = {}
    for method, path in route_table(app):
        if method in SAFE:
            continue
        response = client.request(method, concrete(path, renewal["id"]), headers={**FORM, **hostile}, content=b"")
        answers[f"{method} {path}"] = response.status_code if refused_cross_site(response) else (
            f"{response.status_code} {response.text[:80]}")
    not_refused = {route: answer for route, answer in answers.items() if answer != 403}
    assert not_refused == {}
    assert snapshot(conn) == before


def test_a_cross_site_form_post_sends_no_reminder_takes_nothing_over_and_resets_nothing(
        client: TestClient, conn: Any, make_renewal: Any) -> None:
    """The drill's repro, route by route: a no-body form post from another site."""
    renewal = make_renewal()
    hostile = {**FORM, "Origin": FOREIGN_ORIGIN, "Referer": FOREIGN_ORIGIN + "/page"}
    for path in (f"/api/console/renewals/{renewal['id']}/remind", f"/api/console/conversations/{renewal['id']}/takeover",
                 f"/api/console/conversations/{renewal['id']}/release", "/api/demo/reset"):
        assert refused_cross_site(client.post(path, headers=hostile, content=b"")), path
    assert audit_rows(renewal["id"], "reminder_sent") == []
    assert audit_rows(renewal["id"], "operator_takeover") == [] and audit_rows(renewal["id"], "operator_release") == []
    assert conn.execute("SELECT COUNT(*) FROM renewals").fetchone()[0] == 1  # no reset rebuilt the book


def test_safe_methods_from_another_site_are_still_answered(client: TestClient) -> None:
    hostile = {"Origin": FOREIGN_ORIGIN, "Sec-Fetch-Site": "cross-site"}
    assert client.get("/api/console/summary", headers=hostile).status_code == 200
    assert client.get("/healthz", headers=hostile).status_code == 200


def test_a_request_with_no_origin_and_no_sec_fetch_site_still_works(client: TestClient, make_renewal: Any) -> None:
    """curl and Invoke-RestMethod send neither header: the README's reset from a terminal must keep working."""
    renewal = make_renewal()
    remind = client.post(f"/api/console/renewals/{renewal['id']}/remind")
    assert remind.status_code == 200, remind.text
    assert len(audit_rows(renewal["id"], "reminder_sent")) == 1


def test_the_readme_reset_from_a_terminal_still_works(client: TestClient) -> None:
    response = client.post("/api/demo/reset")
    assert response.status_code == 200, response.text
    assert response.json()["ok"] is True and response.json()["renewals"] == 60


def test_a_change_from_a_page_of_this_demo_still_works(client: TestClient, make_renewal: Any) -> None:
    """What the console's fetch() sends: Origin of this site and Sec-Fetch-Site same-origin."""
    renewal = make_renewal()
    own = {"Origin": "http://127.0.0.1", "Sec-Fetch-Site": "same-origin"}
    assert client.post(f"/api/console/renewals/{renewal['id']}/remind", headers=own).status_code == 200
    assert client.post(f"/api/console/conversations/{renewal['id']}/takeover", headers=own).status_code == 200
    assert client.post(f"/api/console/conversations/{renewal['id']}/release", headers=own).status_code == 200
    assert client.post("/api/console/baseline", json={"text": "6 days"}, headers=own).status_code == 200


def test_a_change_from_a_page_of_this_demo_on_its_port_still_works(make_renewal: Any, app: Any) -> None:
    renewal = make_renewal()
    with TestClient(app, base_url="http://127.0.0.1:4300", follow_redirects=False) as on_port:
        own = {"Origin": "http://127.0.0.1:4300", "Sec-Fetch-Site": "same-origin"}
        assert on_port.post(f"/api/console/renewals/{renewal['id']}/remind", headers=own).status_code == 200


def test_the_pay_page_form_still_works(client: TestClient, pending_payment: Any) -> None:
    """The pay page is an HTML form. With Referrer-Policy no-referrer a browser posts it with ``Origin: null``;
    Sec-Fetch-Site (which no page can set) says it came from this same site."""
    renewal, payment = pending_payment
    token = get_provider().create_link(payment["id"]).rsplit("/pay/", 1)[1]
    assert client.get(f"/pay/{token}", headers={"Sec-Fetch-Site": "none"}).status_code == 200
    browser_form = {**FORM, "Origin": "null", "Sec-Fetch-Site": "same-origin"}
    response = client.post(f"/pay/{token}/submit", content="outcome=paid", headers=browser_form)
    assert response.status_code == 200 and "Payment received" in response.text
    assert payment_status(payment["id"]) == "paid"


def test_the_pay_page_form_from_another_site_is_refused(client: TestClient, pending_payment: Any) -> None:
    _, payment = pending_payment
    token = get_provider().create_link(payment["id"]).rsplit("/pay/", 1)[1]
    response = client.post(f"/pay/{token}/submit", content="outcome=paid",
                           headers={**FORM, "Origin": FOREIGN_ORIGIN, "Sec-Fetch-Site": "cross-site"})
    assert refused_cross_site(response)
    assert payment_status(payment["id"]) == "pending"


def test_the_payment_callback_still_works(client: TestClient, pending_payment: Any) -> None:
    """A provider calls server to server: no Origin, no Sec-Fetch-Site."""
    _, payment = pending_payment
    headers, raw = get_provider().build_event(payment, "paid")
    response = client.post("/api/payments/callback", content=raw, headers=headers)
    assert response.status_code == 200, response.text
    assert payment_status(payment["id"]) == "paid"


def test_the_whatsapp_webhook_still_works(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """Meta calls server to server: no Origin, no Sec-Fetch-Site. Throwaway secret, recorded synthetic payload."""
    from app.channel import whatsapp_cloud as wc

    secret = "placeholder-app-secret-for-tests-only"
    monkeypatch.setenv(wc.APP_SECRET_ENV, secret)
    body = (Path(__file__).parent / "fixtures" / "whatsapp_cloud" / "status_read.json").read_bytes()
    signature = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    response = client.post("/webhooks/whatsapp", content=body, headers={"X-Hub-Signature-256": signature})
    assert response.status_code == 200, response.text


# --------------------------------------------------------------------------
# The Host half (S11b)
# --------------------------------------------------------------------------

FOREIGN_HOSTS = ["attacker.invalid", "attacker.invalid:4300", "127.0.0.1.attacker.invalid", "localhost.attacker.invalid",
                 "testserver", "0.0.0.0:4300", "192.168.1.20:4300", "127.0.0.1@attacker.invalid"]


@pytest.mark.parametrize("host", FOREIGN_HOSTS)
def test_every_route_refuses_a_host_that_is_not_this_machine(app: Any, client: TestClient, conn: Any,
                                                             make_renewal: Any, host: str) -> None:
    renewal = make_renewal()
    before = snapshot(conn)
    not_refused = {}
    for method, path in route_table(app):
        if (method, path) == ("POST", "/auth/hd/backchannel-logout"):
            continue  # signed and server to server: see test_the_signed_back_channel_logout_is_answered_for_any_host
        response = client.request(method, concrete(path, renewal["id"]), headers={"Host": host})
        if not refused_host(response):
            not_refused[f"{method} {path}"] = response.status_code
    assert not_refused == {}
    assert snapshot(conn) == before


def test_the_signed_back_channel_logout_is_answered_for_any_host(client: TestClient,
                                                                  monkeypatch: pytest.MonkeyPatch) -> None:
    """The identity service calls it from Docker as host.docker.internal, with a logout token it signs. The route
    itself refuses a request without a valid token; the Host list does not stand in front of it."""
    from app import local_guard

    assert local_guard.HOST_FREE_PATHS == {"/auth/hd/backchannel-logout"}
    monkeypatch.setenv("RENEWALS_AUTH", "on")
    response = client.post("/auth/hd/backchannel-logout", content="logout_token=",
                           headers={**FORM, "Host": "host.docker.internal:4300"})
    assert not refused_host(response) and response.status_code in (400, 404), response.text
    assert refused_host(client.post("/auth/hd/logout", headers={**FORM, "Host": "host.docker.internal:4300"}))


def test_a_rebinding_page_that_is_same_origin_with_itself_is_refused(client: TestClient, conn: Any,
                                                                     make_renewal: Any) -> None:
    """After DNS rebinding the page's Origin matches its Host, so only the Host check stops the post."""
    renewal = make_renewal()
    rebound = {"Host": "attacker.invalid:4300", "Origin": "http://attacker.invalid:4300", "Sec-Fetch-Site": "same-origin"}
    assert refused_host(client.post(f"/api/console/renewals/{renewal['id']}/remind", headers=rebound))
    assert refused_host(client.get("/api/console/renewals", headers=rebound))
    assert audit_rows(renewal["id"], "reminder_sent") == []


@pytest.mark.parametrize("host", ["127.0.0.1", "127.0.0.1:4300", "localhost", "localhost:4300", "LOCALHOST:4300",
                                  "[::1]", "[::1]:4300"])
def test_this_machine_is_answered_by_name_and_address(client: TestClient, host: str) -> None:
    for path in ("/healthz", "/api/console/summary", "/console"):
        assert client.get(path, headers={"Host": host}).status_code == 200, (host, path)


def test_the_host_of_the_public_base_url_is_answered(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RENEWALS_PUBLIC_BASE_URL", "https://renewals-demo.example.com")
    assert client.get("/api/console/summary", headers={"Host": "renewals-demo.example.com"}).status_code == 200
    assert client.get("/api/console/summary", headers={"Host": "Renewals-Demo.example.com:443"}).status_code == 200
    assert client.get("/api/console/summary", headers={"Host": "127.0.0.1:4300"}).status_code == 200
    assert refused_host(client.get("/api/console/summary", headers={"Host": "other.example.com"}))


def test_malformed_or_missing_host_headers_are_not_this_machine() -> None:
    from app import local_guard

    def scope(host: str | None) -> dict[str, Any]:
        headers = [] if host is None else [(b"host", host.encode("latin-1"))]
        return {"type": "http", "method": "GET", "path": "/", "headers": headers, "scheme": "http"}

    for host in (None, "", "   ", "[::1", "127.0.0.1:notaport", "127.0.0.1:99999", "127.0.0.1/x", "127.0.0.1\\x",
                 "user@127.0.0.1", "127.0.0.1#x", "127.0.0.1?x"):
        assert local_guard.foreign_host(scope(host)), host
    for host in ("127.0.0.1", "127.0.0.1:1", "localhost:65535", "[::1]:4300"):
        assert not local_guard.foreign_host(scope(host)), host


def test_the_tests_address_127_0_0_1_and_the_product_does_not_allow_testserver(client: TestClient,
                                                                                app: Any) -> None:
    assert str(client.base_url) == "http://127.0.0.1"
    with TestClient(app) as default_client:  # any TestClient made in the tests, not only the fixture
        assert str(default_client.base_url) == "http://127.0.0.1"
    assert refused_host(client.get("/api/console/summary", headers={"Host": "testserver"}))


# --------------------------------------------------------------------------
# What stays as it was
# --------------------------------------------------------------------------


def test_with_an_access_code_the_gate_is_unchanged(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """An access code means a hosted demo: the access-code gate decides, as before (no Host list, no 403 here)."""
    monkeypatch.setenv("RENEWALS_ACCESS_CODE", "test-only-code-0000")
    foreign = {"Host": "renewals-demo.example.com"}
    assert client.get("/healthz", headers=foreign).status_code == 200
    assert client.get("/api/console/summary", headers=foreign).status_code == 401
    assert client.get("/console", headers=foreign).status_code == 303
    cross = client.post("/api/demo/reset", headers={"Origin": FOREIGN_ORIGIN})
    assert cross.status_code == 401 and "access code" in cross.json()["detail"]
    login = client.post("/login", data={"code": "test-only-code-0000"}, headers=foreign)
    assert login.status_code == 303
    flags = login.headers["set-cookie"].lower()
    assert "httponly" in flags and "samesite=lax" in flags
    assert client.get("/api/console/summary", headers=foreign).status_code == 200


def test_with_sign_in_on_the_host_half_applies_and_the_csrf_check_stays_rr22s(
        client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RENEWALS_AUTH", "on")
    assert refused_host(client.get("/healthz", headers={"Host": "attacker.invalid"}))
    cross = client.post("/api/demo/reset", headers={"Origin": FOREIGN_ORIGIN})
    assert cross.status_code == 401 and cross.json()["detail"] == "Please sign in first."


def test_a_refusal_is_logged_without_the_headers_it_was_given(client: TestClient, caplog: pytest.LogCaptureFixture,
                                                              make_renewal: Any) -> None:
    renewal = make_renewal()
    with caplog.at_level("WARNING", logger="renewals.security"):
        client.post(f"/api/console/renewals/{renewal['id']}/remind", headers={"Origin": "http://evil-sentinel.invalid"})
        client.get("/healthz", headers={"Host": "host-sentinel.invalid"})
    text = caplog.text
    assert "another site" in text and "not this machine" in text
    assert "evil-sentinel" not in text and "host-sentinel" not in text
