"""Direct Cloud API integration, exercised only against a per-test local mock server."""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import threading
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlencode

import pytest

from app import clock, db
from app.channel import get_channel
from app.channel.simulator import SimulatorChannel
from app.channel.templates import render
from app.channel.whatsapp_cloud import WhatsAppCloudChannel, deliver_pending
from app.config import ConfigError, get_settings
from app.interfaces import ChannelRefused
from app.models import Button, InboundMessage, ListRow, OutboundMessage


@pytest.fixture
def mock_cloud(monkeypatch: pytest.MonkeyPatch):
    """A local HTTP endpoint that accepts Cloud API calls and records their safe test payloads."""
    captured: list[dict[str, Any]] = []
    response_status = {"value": 200}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802 - stdlib handler API
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length))
            captured.append(
                {
                    "path": self.path,
                    "authorization_present": bool(self.headers.get("Authorization")),
                    "body": body,
                }
            )
            status = response_status["value"]
            response = {"messages": [{"id": f"wamid.local-{len(captured)}"}]} if status < 400 else {"error": "sample failure"}
            data = json.dumps(response).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_: Any) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    # These ephemeral values exist only in this process and never contact Meta.
    app_secret = secrets.token_urlsafe(32)
    monkeypatch.setenv("RENEWALS_WHATSAPP_MODE", "cloud")
    monkeypatch.setenv("RENEWALS_WHATSAPP_PHONE_NUMBER_ID", "synthetic-phone-id")
    monkeypatch.setenv("RENEWALS_WHATSAPP_ACCESS_TOKEN", secrets.token_urlsafe(32))
    monkeypatch.setenv("RENEWALS_WHATSAPP_APP_SECRET", app_secret)
    monkeypatch.setenv("RENEWALS_WHATSAPP_VERIFY_TOKEN", secrets.token_urlsafe(24))
    monkeypatch.setenv("RENEWALS_WHATSAPP_API_BASE_URL", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setenv("RENEWALS_WHATSAPP_GRAPH_API_VERSION", "v23.0")
    try:
        yield {
            "server": server,
            "captured": captured,
            "response_status": response_status,
            "app_secret": app_secret,
        }
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def _signature(secret: str, body: bytes) -> str:
    digest = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def _send_webhook(client, mock_cloud, payload: dict[str, Any], *, signature: str | None = None):
    raw = json.dumps(payload, separators=(",", ":")).encode()
    headers = {"X-Hub-Signature-256": signature or _signature(mock_cloud["app_secret"], raw)}
    return client.post("/webhooks/whatsapp", content=raw, headers=headers)


def _envelope(change_value: dict[str, Any]) -> dict[str, Any]:
    return {"object": "whatsapp_business_account", "entry": [{"changes": [{"field": "messages", "value": change_value}]}]}


def test_simulated_channel_stays_the_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RENEWALS_WHATSAPP_MODE", raising=False)
    assert isinstance(get_channel(), SimulatorChannel)


def test_cloud_mode_requires_explicit_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RENEWALS_WHATSAPP_MODE", "cloud")
    with pytest.raises(ConfigError, match="needs RENEWALS_WHATSAPP_PHONE_NUMBER_ID"):
        get_settings()


def test_settings_never_reveal_cloud_credentials(mock_cloud) -> None:
    settings = get_settings()
    assert settings.whatsapp_mode == "cloud"
    assert settings.whatsapp_access_token not in repr(settings)
    assert settings.whatsapp_app_secret not in repr(settings)
    assert settings.whatsapp_verify_token not in repr(settings)


def test_session_message_uses_direct_api_and_stores_provider_id(conn, make_renewal, mock_cloud) -> None:
    renewal = make_renewal(window_expires_at=clock.iso(clock.now() + timedelta(hours=1)))
    message_id = get_channel().send(conn, renewal["id"], OutboundMessage(text="A sample update."))
    assert mock_cloud["captured"] == []  # queued only: the request goes out after the step commits
    deliver_pending()

    row = conn.execute("SELECT * FROM messages WHERE id = ?", (message_id,)).fetchone()
    request = mock_cloud["captured"][0]
    assert isinstance(get_channel(), WhatsAppCloudChannel)
    assert request["path"].endswith("/v23.0/synthetic-phone-id/messages")
    assert request["authorization_present"] is True
    assert request["body"]["messaging_product"] == "whatsapp"
    assert request["body"]["to"] == "910000000101"
    assert request["body"]["type"] == "text"
    assert request["body"]["text"]["body"] == "A sample update."
    assert row["provider_message_id"] == "wamid.local-1"
    assert row["status"] == "sent"


def test_session_buttons_and_lists_use_interactive_cloud_payloads(conn, make_renewal, mock_cloud) -> None:
    renewal = make_renewal(window_expires_at=clock.iso(clock.now() + timedelta(hours=1)))
    channel = get_channel()
    channel.send(
        conn,
        renewal["id"],
        OutboundMessage(kind="buttons", text="Choose", buttons=[Button(id="yes", title="Continue")]),
    )
    channel.send(
        conn,
        renewal["id"],
        OutboundMessage(kind="list", text="Choose one", list_button="Options", rows=[ListRow(id="one", title="One")]),
    )
    deliver_pending()

    button_payload, list_payload = [request["body"] for request in mock_cloud["captured"]]
    assert button_payload["interactive"]["action"]["buttons"][0]["reply"] == {"id": "yes", "title": "Continue"}
    assert list_payload["interactive"]["type"] == "list"
    assert list_payload["interactive"]["action"]["sections"][0]["rows"][0] == {"id": "one", "title": "One"}


def test_template_message_is_allowed_when_window_is_closed(conn, make_renewal, mock_cloud) -> None:
    renewal = make_renewal()
    message = render("payment_received", renewal, amount=14210, provider_ref="SAMPLE-RECEIPT")
    get_channel().send(conn, renewal["id"], message)
    deliver_pending()

    payload = mock_cloud["captured"][0]["body"]
    assert payload["type"] == "template"
    assert payload["template"]["name"] == "payment_received"
    assert payload["template"]["language"]["code"] == "en_US"
    params = payload["template"]["components"][0]["parameters"]
    assert [item["text"] for item in params] == ["₹14,210", "SAMPLE-RECEIPT"]


def test_template_url_button_sends_only_the_dynamic_suffix(conn, make_renewal, mock_cloud, monkeypatch) -> None:
    monkeypatch.setenv("RENEWALS_PUBLIC_BASE_URL", "https://sample.example")
    monkeypatch.setenv("RENEWALS_WHATSAPP_TEMPLATE_URL_PREFIX", "https://sample.example/pay/")
    renewal = make_renewal()
    message = render("payment_failed", renewal, pay_url="https://sample.example/pay/sample-link")
    get_channel().send(conn, renewal["id"], message)
    deliver_pending()

    component = mock_cloud["captured"][0]["body"]["template"]["components"][0]
    assert component["type"] == "button" and component["sub_type"] == "url"
    assert component["parameters"] == [{"type": "text", "text": "sample-link"}]


def test_session_outside_window_is_refused_before_local_http_call(conn, make_renewal, mock_cloud) -> None:
    renewal = make_renewal()
    with pytest.raises(ChannelRefused, match="24-hour window"):
        get_channel().send(conn, renewal["id"], OutboundMessage(text="Closed-window sample."))
    assert mock_cloud["captured"] == []
    assert conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0] == 0


def test_cloud_failure_marks_the_message_failed_and_exposes_no_credentials(conn, make_renewal, mock_cloud) -> None:
    mock_cloud["response_status"]["value"] = 502
    renewal = make_renewal(window_expires_at=clock.iso(clock.now() + timedelta(hours=1)))
    credentials = get_settings().whatsapp_access_token
    message_id = get_channel().send(conn, renewal["id"], OutboundMessage(text="Sample request."))
    assert deliver_pending() == 0
    row = conn.execute("SELECT * FROM messages WHERE id = ?", (message_id,)).fetchone()
    assert row["status"] == "failed" and row["provider_message_id"] is None
    audited = " ".join(item["detail"] for item in conn.execute("SELECT detail FROM audit_log"))
    assert credentials not in audited and "Sample request." not in audited


def test_webhook_get_challenge_requires_the_configured_verify_token(client, mock_cloud) -> None:
    settings = get_settings()
    good = urlencode(
        {"hub.mode": "subscribe", "hub.verify_token": settings.whatsapp_verify_token, "hub.challenge": "sample-challenge"}
    )
    response = client.get(f"/webhooks/whatsapp?{good}")
    assert response.status_code == 200 and response.text == "sample-challenge"
    bad = urlencode({"hub.mode": "subscribe", "hub.verify_token": "wrong", "hub.challenge": "sample"})
    assert client.get(f"/webhooks/whatsapp?{bad}").status_code == 403


def test_invalid_signature_is_rejected_before_payload_processing(client, mock_cloud) -> None:
    response = _send_webhook(client, mock_cloud, _envelope({"messages": []}), signature="sha256=invalid")
    assert response.status_code == 401


def test_signed_stop_is_processed_once_and_records_the_24_hour_window(client, conn, make_renewal, mock_cloud) -> None:
    renewal = make_renewal()
    value = {
        "metadata": {"phone_number_id": "synthetic-phone-id"},
        "messages": [
            {
                "from": "910000000101",
                "id": "wamid.inbound-stop-sample",
                "timestamp": "1795600800",
                "type": "text",
                "text": {"body": "STOP"},
            }
        ],
    }
    response = _send_webhook(client, mock_cloud, _envelope(value))
    assert response.status_code == 200 and response.json()["processed"] == 1

    stored = conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal["id"],)).fetchone()
    inbound = conn.execute(
        "SELECT * FROM messages WHERE renewal_id = ? AND direction = 'in' AND provider_message_id = ?",
        (renewal["id"], "wamid.inbound-stop-sample"),
    ).fetchone()
    assert stored["opted_out_at"] is not None
    assert clock.parse(stored["window_expires_at"]) > clock.now()
    assert inbound["kind"] == "text" and db.from_json(inbound["body"])["text"] == "STOP"
    assert len(mock_cloud["captured"]) == 1  # the fixed opt-out confirmation used the local mock

    again = _send_webhook(client, mock_cloud, _envelope(value))
    assert again.status_code == 200 and again.json()["duplicates"] == 1
    assert conn.execute(
        "SELECT COUNT(*) FROM messages WHERE provider_message_id = ?", ("wamid.inbound-stop-sample",)
    ).fetchone()[0] == 1
    assert len(mock_cloud["captured"]) == 1


def test_delivery_and_read_callbacks_update_outgoing_message_only(client, conn, make_renewal, mock_cloud) -> None:
    renewal = make_renewal(window_expires_at=clock.iso(clock.now() + timedelta(hours=1)))
    message_id = get_channel().send(conn, renewal["id"], OutboundMessage(text="Sample status."))
    provider_id = "wamid.local-1"
    for status in ("delivered", "read", "sent"):
        response = _send_webhook(
            client,
            mock_cloud,
            _envelope(
                {
                    "metadata": {"phone_number_id": "synthetic-phone-id"},
                    "statuses": [{"id": provider_id, "status": status, "timestamp": "1795600800"}],
                    "messages": [],
                }
            ),
        )
        assert response.status_code == 200
    row = conn.execute("SELECT * FROM messages WHERE id = ?", (message_id,)).fetchone()
    assert row["status"] == "read"
    assert conn.execute("SELECT COUNT(*) FROM messages WHERE direction = 'in'").fetchone()[0] == 0


@pytest.mark.parametrize(
    ("payload", "kind", "tap_id"),
    [
        ({"type": "text", "text": {"body": "hello"}}, "text", None),
        ({"type": "interactive", "interactive": {"button_reply": {"id": "pay", "title": "Pay"}}}, "button", "pay"),
        ({"type": "interactive", "interactive": {"list_reply": {"id": "quote", "title": "Choose"}}}, "list", "quote"),
    ],
)
def test_webhook_maps_actual_typed_text_and_taps(payload, kind, tap_id) -> None:
    from app.api.whatsapp import _inbound_message

    inbound = _inbound_message(payload)
    assert isinstance(inbound, InboundMessage)
    assert inbound.kind == kind and inbound.id == tap_id
