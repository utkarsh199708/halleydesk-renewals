"""Gate fixes for the direct WhatsApp Cloud channel (PR #59), against a per-test local mock Graph API.

Covers: the access-code gate and the webhook, seeding and demo reset never reaching Meta, no network
I/O on the event loop or inside a write transaction, and malformed webhook input answered without a 500.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import secrets
import threading
import time
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlencode

import httpx
import pytest
from fastapi.testclient import TestClient

from app import clock, db
from app.channel import get_channel
from app.models import OutboundMessage

PHONE_ID = "synthetic-phone-id"


@pytest.fixture
def mock_graph(monkeypatch: pytest.MonkeyPatch):
    """A localhost Graph API stand-in. ``state["delay"]`` makes every call slow."""
    captured: list[dict[str, Any]] = []
    state: dict[str, Any] = {"delay": 0.0, "status": 200}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802 - stdlib handler API
            length = int(self.headers.get("Content-Length", "0"))
            captured.append({"path": self.path, "body": json.loads(self.rfile.read(length))})
            if state["delay"]:
                time.sleep(state["delay"])
            ok = state["status"] < 400
            data = json.dumps({"messages": [{"id": f"wamid.gate-{len(captured)}"}]} if ok else {"error": "x"}).encode()
            self.send_response(state["status"])
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_: Any) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    secret = secrets.token_urlsafe(32)
    verify = secrets.token_urlsafe(24)
    monkeypatch.setenv("RENEWALS_WHATSAPP_MODE", "cloud")
    monkeypatch.setenv("RENEWALS_WHATSAPP_PHONE_NUMBER_ID", PHONE_ID)
    monkeypatch.setenv("RENEWALS_WHATSAPP_ACCESS_TOKEN", secrets.token_urlsafe(32))
    monkeypatch.setenv("RENEWALS_WHATSAPP_APP_SECRET", secret)
    monkeypatch.setenv("RENEWALS_WHATSAPP_VERIFY_TOKEN", verify)
    monkeypatch.setenv("RENEWALS_WHATSAPP_API_BASE_URL", f"http://127.0.0.1:{server.server_port}")
    try:
        yield {"captured": captured, "state": state, "secret": secret, "verify": verify}
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def _sign(secret: str, raw: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()


def _envelope(value: Any) -> dict[str, Any]:
    return {"object": "whatsapp_business_account", "entry": [{"changes": [{"field": "messages", "value": value}]}]}


def _post(client: TestClient, mock: dict[str, Any], payload: Any) -> httpx.Response:
    raw = json.dumps(payload, separators=(",", ":")).encode()
    return client.post("/webhooks/whatsapp", content=raw, headers={"X-Hub-Signature-256": _sign(mock["secret"], raw)})


def _text_in(body: str, wamid: str = "wamid.in-1", sender: str = "910000000101") -> dict[str, Any]:
    return _envelope(
        {
            "metadata": {"phone_number_id": PHONE_ID},
            "messages": [{"from": sender, "id": wamid, "timestamp": "1", "type": "text", "text": {"body": body}}],
        }
    )


# --------------------------------------------------------------------------
# 1. The access-code gate must not block Meta's webhook
# --------------------------------------------------------------------------


@pytest.fixture
def secured_client(mock_graph, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("RENEWALS_ACCESS_CODE", "sample-access-code")
    from app.main import create_app

    with TestClient(create_app(seed_on_start=False), follow_redirects=False) as client:
        yield client


def test_webhook_verification_and_signed_post_pass_the_access_gate(secured_client, mock_graph) -> None:
    query = urlencode({"hub.mode": "subscribe", "hub.verify_token": mock_graph["verify"], "hub.challenge": "chal-1"})
    verify = secured_client.get(f"/webhooks/whatsapp?{query}")
    assert verify.status_code == 200 and verify.text == "chal-1"

    signed = _post(secured_client, mock_graph, _envelope({"metadata": {"phone_number_id": PHONE_ID}, "messages": []}))
    assert signed.status_code == 200


def test_webhook_keeps_its_own_auth_behind_the_open_gate(secured_client, mock_graph) -> None:
    bad = urlencode({"hub.mode": "subscribe", "hub.verify_token": "wrong", "hub.challenge": "c"})
    assert secured_client.get(f"/webhooks/whatsapp?{bad}").status_code == 403
    unsigned = secured_client.post("/webhooks/whatsapp", content=b"{}", headers={"X-Hub-Signature-256": "sha256=00"})
    assert unsigned.status_code == 401
    assert "access code" not in unsigned.text


def test_the_gate_still_protects_everything_else(secured_client, mock_graph) -> None:
    assert secured_client.get("/api/renewals").status_code == 401
    assert secured_client.get("/webhooks/whatsapp/other").status_code in (303, 401)
    assert secured_client.get("/console").status_code == 303


def test_open_path_covers_only_the_webhook_route() -> None:
    from app.security import is_open_path

    assert is_open_path("/webhooks/whatsapp")
    assert not is_open_path("/webhooks/whatsapp/extra")
    assert not is_open_path("/webhooks/whatsapp/../console")
    assert not is_open_path("/webhooks")


# --------------------------------------------------------------------------
# 2. Seeding and demo reset never reach Meta
# --------------------------------------------------------------------------


def test_seeding_in_cloud_mode_makes_no_graph_calls(mock_graph) -> None:
    from app import seed

    summary = seed.reset()
    assert summary["renewals"] > 0
    assert mock_graph["captured"] == []
    conn = db.connect()
    try:
        # The cast's conversations exist (written by the simulator) and none is a live provider message.
        assert conn.execute("SELECT COUNT(*) FROM messages WHERE direction = 'out'").fetchone()[0] > 0
        assert conn.execute("SELECT COUNT(*) FROM messages WHERE provider_message_id IS NOT NULL").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM messages WHERE status IN ('queued', 'sending')").fetchone()[0] == 0
    finally:
        conn.close()


def test_startup_seeding_in_cloud_mode_makes_no_graph_calls(mock_graph) -> None:
    from app import seed

    assert seed.seed_if_empty() is True
    assert mock_graph["captured"] == []


def test_seeding_does_not_leave_the_simulator_forced_on(mock_graph, conn, make_renewal) -> None:
    from app import seed
    from app.channel.whatsapp_cloud import WhatsAppCloudChannel

    seed.reset()
    assert isinstance(get_channel(), WhatsAppCloudChannel)


def test_demo_reset_is_refused_in_cloud_mode_and_keeps_the_data(client, conn, make_renewal, mock_graph) -> None:
    renewal = make_renewal()
    response = client.post("/api/demo/reset")
    assert response.status_code == 409
    assert mock_graph["captured"] == []
    assert conn.execute("SELECT 1 FROM renewals WHERE id = ?", (renewal["id"],)).fetchone() is not None


# --------------------------------------------------------------------------
# 3. No network I/O inside the write transaction or on the event loop
# --------------------------------------------------------------------------


def _open_window(make_renewal) -> dict[str, Any]:
    return make_renewal(window_expires_at=clock.iso(clock.now() + timedelta(hours=1)))


def test_channel_send_does_not_call_the_network_inside_the_transaction(conn, make_renewal, mock_graph) -> None:
    from app.channel.whatsapp_cloud import deliver_pending

    renewal = _open_window(make_renewal)
    with db.transaction(conn):
        message_id = get_channel().send(conn, renewal["id"], OutboundMessage(text="Sample update."))
        assert mock_graph["captured"] == []  # nothing left the process while the write lock was held
    row = conn.execute("SELECT status, provider_message_id FROM messages WHERE id = ?", (message_id,)).fetchone()
    assert row["status"] == "queued" and row["provider_message_id"] is None

    assert deliver_pending() == 1
    row = conn.execute(
        "SELECT status, provider_message_id, cloud_payload FROM messages WHERE id = ?", (message_id,)
    ).fetchone()
    assert (row["status"], row["provider_message_id"], row["cloud_payload"]) == ("sent", "wamid.gate-1", None)
    assert len(mock_graph["captured"]) == 1
    assert deliver_pending() == 0 and len(mock_graph["captured"]) == 1  # never sent twice


def test_a_rolled_back_step_leaves_nothing_delivered(conn, make_renewal, mock_graph) -> None:
    from app.channel.whatsapp_cloud import deliver_pending

    renewal = _open_window(make_renewal)
    with pytest.raises(RuntimeError):
        with db.transaction(conn):
            get_channel().send(conn, renewal["id"], OutboundMessage(text="Sample update."))
            raise RuntimeError("a later step in the same turn failed")
    assert deliver_pending() == 0
    assert mock_graph["captured"] == []
    assert conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0] == 0


def test_delivery_failure_marks_the_message_failed_without_leaking_credentials(conn, make_renewal, mock_graph) -> None:
    from app.channel.whatsapp_cloud import deliver_pending
    from app.config import get_settings

    mock_graph["state"]["status"] = 502
    renewal = _open_window(make_renewal)
    with db.transaction(conn):
        message_id = get_channel().send(conn, renewal["id"], OutboundMessage(text="Sample update."))
    assert deliver_pending() == 0
    row = conn.execute("SELECT status, cloud_payload FROM messages WHERE id = ?", (message_id,)).fetchone()
    assert row["status"] == "failed" and row["cloud_payload"] is None
    refused = [r for r in conn.execute("SELECT detail FROM audit_log WHERE action = 'send_refused'")]
    assert refused and get_settings().whatsapp_access_token not in refused[0]["detail"]


def test_a_message_left_sending_by_a_crash_is_failed_not_resent(conn, make_renewal, mock_graph) -> None:
    from app.channel.whatsapp_cloud import deliver_pending, recover_interrupted

    renewal = _open_window(make_renewal)
    with db.transaction(conn):
        message_id = get_channel().send(conn, renewal["id"], OutboundMessage(text="Sample update."))
        conn.execute("UPDATE messages SET status = 'sending' WHERE id = ?", (message_id,))
    assert recover_interrupted() == 1
    assert deliver_pending() == 0
    assert mock_graph["captured"] == []
    assert conn.execute("SELECT status FROM messages WHERE id = ?", (message_id,)).fetchone()["status"] == "failed"


async def test_a_slow_graph_api_does_not_stall_the_event_loop(app, conn, make_renewal, mock_graph) -> None:
    mock_graph["state"]["delay"] = 1.5
    make_renewal(mobile="+91 00000 00101")
    raw = json.dumps(_text_in("STOP"), separators=(",", ":")).encode()
    gaps: list[float] = []
    done = asyncio.Event()

    async def ticker() -> None:
        last = time.monotonic()
        while not done.is_set():
            await asyncio.sleep(0.05)
            now = time.monotonic()
            gaps.append(now - last)
            last = now

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        tick = asyncio.create_task(ticker())
        response = await client.post(
            "/webhooks/whatsapp", content=raw, headers={"X-Hub-Signature-256": _sign(mock_graph["secret"], raw)}
        )
        done.set()
        await tick
    assert response.status_code == 200 and response.json()["processed"] == 1
    assert len(mock_graph["captured"]) == 1  # the fixed opt-out line really went out, after the commit
    assert max(gaps) < 0.6, f"the event loop stalled for {max(gaps):.2f}s"


# --------------------------------------------------------------------------
# 4-6. Malformed webhook input never becomes a 500
# --------------------------------------------------------------------------


def test_non_ascii_verify_token_is_a_403(client, mock_graph) -> None:
    query = "hub.mode=subscribe&hub.verify_token=%C3%A9%E2%82%AC&hub.challenge=c"
    assert client.get(f"/webhooks/whatsapp?{query}").status_code == 403


def test_non_ascii_signature_header_is_a_401(client, mock_graph) -> None:
    headers = [(b"x-hub-signature-256", "sha256=é€".encode("latin-1", errors="replace"))]
    response = client.post("/webhooks/whatsapp", content=b"{}", headers=headers)
    assert response.status_code == 401


@pytest.mark.parametrize(
    "payload",
    [
        {"entry": 5},
        {"entry": {"changes": []}},
        {"entry": [{"changes": 7}]},
        {"entry": [{"changes": {"value": {}}}]},
        _envelope({"metadata": {"phone_number_id": PHONE_ID}, "messages": 3}),
        _envelope({"metadata": {"phone_number_id": PHONE_ID}, "statuses": 3}),
        _envelope({"metadata": {"phone_number_id": PHONE_ID}, "messages": "text", "statuses": {"id": "x"}}),
        _envelope({"metadata": 9, "messages": []}),
        ["not", "an", "object"],
    ],
)
def test_signed_payloads_of_the_wrong_shape_are_ignored_with_200(client, mock_graph, payload) -> None:
    response = _post(client, mock_graph, payload)
    if isinstance(payload, list):
        assert response.status_code == 400  # a body that is not an object stays a client error
    else:
        assert response.status_code == 200


# --------------------------------------------------------------------------
# 7. An unreadable inbound text is audited, not dropped silently
# --------------------------------------------------------------------------


def test_over_long_inbound_text_is_audited(client, conn, make_renewal, mock_graph) -> None:
    renewal = make_renewal()
    response = _post(client, mock_graph, _text_in("x" * 20000, wamid="wamid.long-1"))
    assert response.status_code == 200 and response.json()["ignored"] == 1
    rows = conn.execute(
        "SELECT actor, detail FROM audit_log WHERE renewal_id = ? AND action = 'message_in'", (renewal["id"],)
    ).fetchall()
    assert len(rows) == 1 and rows[0]["actor"] == "owner"
    detail = json.loads(rows[0]["detail"])
    assert detail["rejected"] is True and detail["reason"] == "unreadable" and "xxxx" not in rows[0]["detail"]
    assert conn.execute("SELECT COUNT(*) FROM messages WHERE direction = 'in'").fetchone()[0] == 0
    assert mock_graph["captured"] == []


# --------------------------------------------------------------------------
# 8. Consent and the 24-hour window are re-checked when a queued message is sent
# --------------------------------------------------------------------------


def _graph_types(mock: dict[str, Any]) -> list[tuple[str, Any]]:
    return [
        (call["body"]["type"], call["body"].get("template", {}).get("name")) for call in mock["captured"]
    ]


def test_a_reminder_queued_before_an_opt_out_is_not_sent_after_it(conn, make_renewal, mock_graph) -> None:
    from app.channel.whatsapp_cloud import deliver_pending
    from app.engine import conversation, reminders
    from app.engine.send import OPTED_OUT_REASON

    # The owner's STOP has just opened the 24-hour window, so the confirmation can be sent.
    renewal = make_renewal(mobile="+91 00000 00101", window_expires_at=clock.iso(clock.now() + timedelta(hours=1)))
    assert reminders.send_reminder(renewal["id"]).sent
    assert mock_graph["captured"] == []  # queued only
    with db.transaction(conn):
        assert conversation.opt_out(conn, renewal["id"], "STOP")

    # The opt-out confirmation is the one message still owed to an opted-out owner; the reminder is not.
    assert deliver_pending() == 1
    assert _graph_types(mock_graph) == [("text", None)]
    states = {
        row["template_name"]: row["status"]
        for row in conn.execute("SELECT template_name, status FROM messages WHERE direction = 'out'")
    }
    assert states["renewal_first"] == "failed"
    refused = [
        json.loads(row["detail"])
        for row in conn.execute("SELECT detail FROM audit_log WHERE action = 'send_refused'")
    ]
    assert any(item["reason"] == OPTED_OUT_REASON and item.get("template_name") == "renewal_first" for item in refused)


def test_a_stop_webhook_does_not_flush_an_earlier_reminder_to_the_opted_out_owner(
    client, conn, make_renewal, mock_graph
) -> None:
    from app.engine import reminders

    renewal = make_renewal(mobile="+91 00000 00101")
    assert reminders.send_reminder(renewal["id"]).sent
    response = _post(client, mock_graph, _text_in("STOP", wamid="wamid.stop-queued"))
    assert response.status_code == 200 and response.json()["processed"] == 1

    assert conn.execute("SELECT opted_out_at FROM renewals WHERE id = ?", (renewal["id"],)).fetchone()[0] is not None
    assert _graph_types(mock_graph) == [("text", None)]  # only the fixed opt-out confirmation
    assert conn.execute(
        "SELECT status FROM messages WHERE template_name = 'renewal_first'"
    ).fetchone()["status"] == "failed"


def test_the_opt_out_confirmation_itself_still_goes_out(client, conn, make_renewal, mock_graph) -> None:
    renewal = make_renewal(mobile="+91 00000 00101")
    response = _post(client, mock_graph, _text_in("STOP", wamid="wamid.stop-plain"))
    assert response.status_code == 200
    assert _graph_types(mock_graph) == [("text", None)]
    row = conn.execute(
        "SELECT status, provider_message_id FROM messages WHERE renewal_id = ? AND direction = 'out'", (renewal["id"],)
    ).fetchone()
    assert row["status"] == "sent" and row["provider_message_id"]


def test_a_session_message_whose_window_closed_while_queued_is_not_sent(conn, make_renewal, mock_graph) -> None:
    from app.channel.whatsapp_cloud import deliver_pending


    renewal = _open_window(make_renewal)
    with db.transaction(conn):
        message_id = get_channel().send(conn, renewal["id"], OutboundMessage(text="Sample update."))
    clock.set_fixed(clock.now() + timedelta(hours=2))
    assert deliver_pending() == 0
    assert mock_graph["captured"] == []
    assert conn.execute("SELECT status FROM messages WHERE id = ?", (message_id,)).fetchone()["status"] == "failed"
