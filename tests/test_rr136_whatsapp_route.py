"""RR-136: GET and POST /webhooks/whatsapp. Recorded synthetic payloads, throwaway tokens set in each test."""

from __future__ import annotations

import hashlib
import hmac
import json
from pathlib import Path
from typing import Any

import pytest

from app import audit, db, security
from app.api import whatsapp as route
from app.channel import whatsapp_cloud as wc

FIXTURES = Path(__file__).parent / "fixtures" / "whatsapp_cloud"
SECRET = "placeholder-app-secret-for-tests-only"
VERIFY = "placeholder-verify-token-for-tests-only"
PATH = "/webhooks/whatsapp"


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(wc.APP_SECRET_ENV, SECRET)
    monkeypatch.setenv(wc.VERIFY_TOKEN_ENV, VERIFY)


def _sign(body: bytes, secret: str = SECRET) -> dict[str, str]:
    return {"X-Hub-Signature-256": "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()}


def _raw(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def _audit_rows(action: str) -> list[dict[str, Any]]:
    conn = db.connect()
    try:
        return audit.list(conn, action=action)
    finally:
        conn.close()


@pytest.fixture
def handled(monkeypatch: pytest.MonkeyPatch) -> list[tuple[int, Any]]:
    calls: list[tuple[int, Any]] = []

    async def fake(renewal_id, message, **_kw):
        calls.append((renewal_id, message))
        return []

    monkeypatch.setattr(route, "_engine_handler", lambda: fake)
    return calls


# ------------------------------------------------------------------ GET


def test_get_echoes_the_challenge_as_plain_text(client) -> None:
    r = client.get(PATH, params={"hub.mode": "subscribe", "hub.verify_token": VERIFY, "hub.challenge": "1158201444"})
    assert r.status_code == 200
    assert r.text == "1158201444"
    assert r.headers["content-type"].startswith("text/plain")


@pytest.mark.parametrize("params", [
    {"hub.mode": "subscribe", "hub.verify_token": "wrong", "hub.challenge": "1"},
    {"hub.mode": "subscribe", "hub.challenge": "1"},
    {"hub.mode": "unsubscribe", "hub.verify_token": VERIFY, "hub.challenge": "1"},
    {},
])
def test_get_with_a_wrong_or_missing_token_is_403(client, params) -> None:
    assert client.get(PATH, params=params).status_code == 403


def test_get_with_no_verify_token_configured_is_403(client, monkeypatch) -> None:
    monkeypatch.delenv(wc.VERIFY_TOKEN_ENV)
    r = client.get(PATH, params={"hub.mode": "subscribe", "hub.verify_token": "", "hub.challenge": "1"})
    assert r.status_code == 403


# ------------------------------------------------------------------ POST


def test_signed_inbound_text_is_handled_before_200(client, make_renewal, handled) -> None:
    renewal = make_renewal(mobile="+910000000101")
    body = _raw("inbound_text.json")
    r = client.post(PATH, content=body, headers=_sign(body))
    assert r.status_code == 200
    assert [(rid, m.text) for rid, m in handled] == [(renewal["id"], "What are my renewal options?")]


def test_a_failing_handle_inbound_is_not_a_200(client, make_renewal, monkeypatch) -> None:
    make_renewal(mobile="+910000000101")

    async def boom(*_a, **_kw):
        raise RuntimeError("engine down")

    monkeypatch.setattr(route, "_engine_handler", lambda: boom)
    body = _raw("inbound_text.json")
    r = client.post(PATH, content=body, headers=_sign(body))
    assert r.status_code == 500
    # Meta redelivers: the message is not dropped as a repeat.
    calls: list[int] = []

    async def ok(rid, _message, **_kw):
        calls.append(rid)
        return []

    monkeypatch.setattr(route, "_engine_handler", lambda: ok)
    assert client.post(PATH, content=body, headers=_sign(body)).status_code == 200
    assert len(calls) == 1


def test_status_only_delivery_is_200_and_not_handled(client, handled) -> None:
    body = _raw("status_read.json")
    assert client.post(PATH, content=body, headers=_sign(body)).status_code == 200
    assert handled == []


def test_signed_body_of_an_unexpected_shape_is_200(client, handled) -> None:
    for body in (b'{"entry": "nope"}', b"{}", b'{"entry": [1, "x", {"changes": 5}]}'):
        assert client.post(PATH, content=body, headers=_sign(body)).status_code == 200
    assert handled == []


@pytest.mark.parametrize("headers", [
    {},
    {"X-Hub-Signature-256": "sha256=" + "0" * 64},
    {"X-Hub-Signature-256": "nonsense"},
])
def test_unsigned_or_badly_signed_post_is_403_and_audited(client, make_renewal, handled, headers) -> None:
    make_renewal(mobile="+910000000101")
    body = _raw("inbound_text.json")
    r = client.post(PATH, content=body, headers=headers)
    assert r.status_code == 403
    assert handled == []
    rows = _audit_rows("whatsapp_webhook_rejected")
    assert len(rows) == 1
    assert SECRET not in json.dumps(rows[0], default=str)


def test_a_signature_under_another_secret_is_403(client) -> None:
    body = _raw("inbound_text.json")
    assert client.post(PATH, content=body, headers=_sign(body, "placeholder-other-secret")).status_code == 403


def test_with_no_app_secret_every_post_is_403(client, monkeypatch) -> None:
    monkeypatch.delenv(wc.APP_SECRET_ENV)
    body = _raw("inbound_text.json")
    assert client.post(PATH, content=body, headers=_sign(body)).status_code == 403


def test_a_repeat_delivery_is_handled_once(client, make_renewal, handled) -> None:
    make_renewal(mobile="+910000000101")
    body = _raw("inbound_text.json")
    for _ in range(2):
        assert client.post(PATH, content=body, headers=_sign(body)).status_code == 200
    assert len(handled) == 1


# ------------------------------------------------------------------ the access-code gate


def test_path_is_open_exactly() -> None:
    assert security.is_open_path(PATH)
    for path in (PATH + "/extra", PATH + "/", "/webhooks/whatsapp/../x", "/webhooks//whatsapp", "/webhooks/whatsapp%2f.."):
        assert not security.is_open_path(path), path


def test_reachable_without_an_access_cookie_when_a_code_is_set(app, monkeypatch) -> None:
    from fastapi.testclient import TestClient

    monkeypatch.setenv("RENEWALS_ACCESS_CODE", "throwaway-code")
    from app.main import create_app

    with TestClient(create_app(seed_on_start=False), follow_redirects=False) as c:
        ok = c.get(PATH, params={"hub.mode": "subscribe", "hub.verify_token": VERIFY, "hub.challenge": "42"})
        assert ok.status_code == 200 and ok.text == "42"
        assert c.get(PATH + "/extra").status_code in (303, 307, 401, 403)
        assert c.get(PATH + "/../console").status_code in (303, 307, 401, 403, 404)
