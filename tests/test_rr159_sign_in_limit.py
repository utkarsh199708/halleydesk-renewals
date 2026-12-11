"""RR-159 (X-14): the wrong-try limit of Renewals' own sign-in is per client address.

Before, ten wrong access codes or passwords a minute from anyone refused every visitor for a minute (drill
finding F-SEC-2): behind a proxy one caller could keep the presenter and every console user out. Now the limit
counts per client address, taken from the entry the nearest proxy appended to X-Forwarded-For (never the
leftmost entry, which the caller writes), and a console user name keeps its own lockout (five wrong passwords).

Addresses are from the documentation ranges (RFC 5737, RFC 3849). Every password is a throwaway test value.
"""

from __future__ import annotations

from collections import deque

import pytest
from fastapi.testclient import TestClient

from app import security
from app.auth import service

PASSWORD = "test-only-pass-0000"
CALLER = "203.0.113.7"
OTHER = "198.51.100.9"
PROXY_HOPS = "RENEWALS_PROXY_HOPS"


@pytest.fixture(autouse=True)
def _fresh_limiter(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(security, "_failed_logins", deque(maxlen=4096))


@pytest.fixture
def behind_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RENEWALS_BIND_HOST", "0.0.0.0")
    monkeypatch.setenv("RENEWALS_ACCESS_CODE", "test-access-code")
    monkeypatch.delenv(PROXY_HOPS, raising=False)


@pytest.fixture
def gated(app, behind_proxy) -> TestClient:
    with TestClient(app, follow_redirects=False) as client:
        yield client


@pytest.fixture
def console(app, behind_proxy, conn, monkeypatch) -> TestClient:
    monkeypatch.setenv("RENEWALS_AUTH", "on")
    service.create_user(conn, "test-admin", PASSWORD, "admin")
    with TestClient(app, follow_redirects=False) as client:
        yield client


def via(address: str, written_by_caller: str = "") -> dict[str, str]:
    """The header a proxy sends: what the caller wrote (if anything), then the caller's real address."""
    return {"X-Forwarded-For": f"{written_by_caller}, {address}" if written_by_caller else address}


def wrong_codes(client: TestClient, address: str, count: int = 10, spoof: bool = False) -> list[int]:
    return [
        client.post("/login", data={"code": "wrong-code"},
                    headers=via(address, f"192.0.2.{n}" if spoof else "")).status_code
        for n in range(count)
    ]


# ------------------------------------------------------------------------------------------ the access code


def test_wrong_codes_from_one_caller_do_not_lock_out_another(gated) -> None:
    assert wrong_codes(gated, CALLER) == [401] * 10
    assert gated.post("/login", data={"code": "wrong-code"}, headers=via(CALLER)).status_code == 429
    # Another visitor (the presenter) still gets in with the right code.
    assert gated.post("/login", data={"code": "test-access-code"}, headers=via(OTHER)).status_code == 303


def test_the_caller_cannot_dodge_the_limit_by_writing_the_header_itself(gated) -> None:
    assert wrong_codes(gated, CALLER, spoof=True) == [401] * 10
    for written in ("192.0.2.200", "198.51.100.9", "unknown"):
        assert gated.post("/login", data={"code": "test-access-code"},
                          headers=via(CALLER, written)).status_code == 429, written
    # Two header lines: the proxy's own line is the last one.
    both = [("X-Forwarded-For", "192.0.2.201"), ("X-Forwarded-For", CALLER)]
    assert gated.post("/login", data={"code": "test-access-code"}, headers=both).status_code == 429


def test_an_ipv6_caller_counts_by_its_64_block(gated) -> None:
    for n in range(10):
        assert gated.post("/login", data={"code": "wrong-code"},
                          headers=via(f"2001:db8:1:2::{n + 1:x}")).status_code == 401
    assert gated.post("/login", data={"code": "wrong-code"}, headers=via("2001:db8:1:2:ffff::1")).status_code == 429
    assert gated.post("/login", data={"code": "test-access-code"},
                      headers=via("2001:db8:1:3::1")).status_code == 303


# ------------------------------------------------------------------------------------------ console sign-in


def test_wrong_passwords_from_one_caller_do_not_lock_out_another(console) -> None:
    for n in range(10):
        answer = console.post("/api/auth/login", json={"username": f"sample-nobody-{n}", "password": "wrong-pass-0000"},
                              headers=via(CALLER))
        assert answer.status_code == 401, n
    refused = console.post("/api/auth/login", json={"username": "test-admin", "password": PASSWORD},
                           headers=via(CALLER))
    assert refused.status_code == 429
    signed_in = console.post("/api/auth/login", json={"username": "test-admin", "password": PASSWORD},
                             headers=via(OTHER))
    assert signed_in.status_code == 200, signed_in.text


def test_the_form_sign_in_counts_per_caller_too(console) -> None:
    for n in range(10):
        assert console.post("/login", data={"username": f"sample-nobody-{n}", "password": "wrong-pass-0000"},
                            headers=via(CALLER)).status_code == 401
    assert console.post("/login", data={"username": "test-admin", "password": PASSWORD},
                        headers=via(CALLER)).status_code == 429
    answer = console.post("/login", data={"username": "test-admin", "password": PASSWORD}, headers=via(OTHER))
    assert answer.status_code == 303 and answer.headers["location"] == "/console"


def test_one_user_name_still_locks_after_five_wrong_passwords_from_many_callers(console) -> None:
    for n in range(5):
        console.post("/api/auth/login", json={"username": "test-admin", "password": "wrong-pass-0000"},
                     headers=via(f"192.0.2.{n + 1}"))
    answer = console.post("/api/auth/login", json={"username": "test-admin", "password": PASSWORD}, headers=via(OTHER))
    assert answer.status_code == 429 and answer.json()["detail"] == service.LOCKED


# ------------------------------------------------------------------------------------------ the address


def _scope(headers: list[tuple[str, str]], client: str = "10.0.0.1") -> dict:
    return {"type": "http", "client": (client, 1234),
            "headers": [(name.lower().encode(), value.encode()) for name, value in headers]}


def test_the_address_is_the_one_the_nearest_proxy_appended(behind_proxy, monkeypatch) -> None:
    assert security.client_address(_scope([("X-Forwarded-For", f"192.0.2.1, {CALLER}")])) == CALLER
    assert security.client_address(_scope([])) == "10.0.0.1"  # no proxy header: the connection's peer
    monkeypatch.setenv(PROXY_HOPS, "2")  # a load balancer in front of the platform's front end
    assert security.client_address(_scope([("X-Forwarded-For", f"192.0.2.1, {CALLER}, 10.1.2.3")])) == CALLER
    assert security.client_address(_scope([("X-Forwarded-For", CALLER)])) == CALLER  # fewer entries than hops
    assert security.client_address(_scope([("X-Forwarded-For", "::ffff:203.0.113.7")])) == CALLER


def test_on_this_machine_only_the_header_is_ignored(monkeypatch) -> None:
    monkeypatch.setenv("RENEWALS_BIND_HOST", "127.0.0.1")
    assert security.client_address(_scope([("X-Forwarded-For", CALLER)], client="127.0.0.1")) == "127.0.0.1"


# ------------------------------------------------------------------------------------------ cross-site changes


def test_with_the_access_code_a_change_marked_cross_site_is_refused(gated) -> None:
    """The access cookie is SameSite=Lax; a browser that says a change came from another site is refused too.
    (Origin cannot be used here: with Referrer-Policy no-referrer a browser sends Origin: null from this site.)"""
    assert gated.post("/login", data={"code": "test-access-code"}, headers=via(OTHER)).status_code == 303
    for fetch_site in ("cross-site", "same-site", "Cross-Site"):
        answer = gated.post("/api/console/pause/check", headers={"Sec-Fetch-Site": fetch_site, "Origin": "null"})
        assert answer.status_code == 403, fetch_site
    for fetch_site in ("same-origin", "none"):
        answer = gated.post("/api/console/pause/check", headers={"Sec-Fetch-Site": fetch_site, "Origin": "null"})
        assert answer.status_code == 200, (fetch_site, answer.text)
    assert gated.post("/api/console/pause/check").status_code == 200  # a script with no browser headers
    assert gated.get("/api/console/pause", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 200  # a read


def test_a_port_on_the_proxy_entry_does_not_make_a_new_address(behind_proxy, monkeypatch) -> None:
    assert security.client_address(_scope([("X-Forwarded-For", f"{CALLER}:5678")])) == CALLER
    assert security.client_address(_scope([("X-Forwarded-For", "[2001:db8:1:2::1]:443")])) == "2001:db8:1:2::/64"
    monkeypatch.setenv(PROXY_HOPS, "٢")  # a digit, but not an ASCII one: the default holds
    assert security.client_address(_scope([("X-Forwarded-For", f"192.0.2.1, {CALLER}")])) == CALLER
