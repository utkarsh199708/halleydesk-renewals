"""RR-104/RR-105 on the WhatsApp Cloud channel: an owner who opted out and then paid still gets the receipt.

PRD 4.8 lets a payment message reach an opted-out owner once a payment is ``paid``. The engine checks this
with ``app.engine.send.PAYMENT_TEMPLATES`` and the Cloud adapter checks it again with its own
``whatsapp_cloud.PAYMENT_TEMPLATES``. Round 6 of the gate found the adapter's copy did not know the two
no-policy receipts, so on the Cloud channel the late or closed payer who had typed STOP got nothing.

The receipts are sent as a real build sends them: without the "(Demo: ...)" line, which the Cloud adapter
refuses by design (``tests/test_rr_pay_bugs_cloud_templates.py``). Every call goes to the local mock server.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any, Iterator

import pytest

from app import clock, db
from app.channel import whatsapp_cloud as wc
from app.channel.mock_cloud_server import MockCloudServer
from app.channel.templates import render
from app.engine import send as outbound
from app.interfaces import ChannelRefused
from app.models import OutboundMessage

TOKEN = "placeholder-token-for-tests-only"
DEMO_LINE = " (Demo: simulated payment.)"
RECEIPTS = ("payment_received", "payment_received_no_policy", "payment_received_hold_ended")
NEW = ("payment_received_no_policy", "payment_received_hold_ended")


@pytest.fixture
def cloud(monkeypatch: pytest.MonkeyPatch) -> Iterator[MockCloudServer]:
    with MockCloudServer(expected_token=TOKEN) as server:
        monkeypatch.setenv(wc.CHANNEL_ENV, "whatsapp_cloud")
        monkeypatch.setenv(wc.TOKEN_ENV, TOKEN)
        monkeypatch.setenv(wc.APP_SECRET_ENV, "placeholder-app-secret-for-tests-only")
        monkeypatch.setenv(wc.PHONE_NUMBER_ID_ENV, "000000000000001")
        monkeypatch.setenv(wc.BUSINESS_ACCOUNT_ID_ENV, "000000000000002")
        monkeypatch.setenv(wc.API_BASE_ENV, server.base_url)
        monkeypatch.setenv(wc.API_VERSION_ENV, "vTEST")
        monkeypatch.setenv(wc.TIMEOUT_ENV, "0.5")
        monkeypatch.setenv("RENEWALS_PUBLIC_BASE_URL", "https://renewals.example.com")
        yield server


def _posts(server: MockCloudServer) -> list[Any]:
    return [r for r in server.requests if r.method == "POST"]


def _row(conn: Any, renewal_id: int) -> dict[str, Any]:
    return dict(conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal_id,)).fetchone())


def _opted_out(make_renewal: Any, *, state: str) -> dict[str, Any]:
    # The window is closed, as it is nine days after the owner's STOP.
    return make_renewal(
        state=state,
        opted_out_at=clock.iso(clock.now() - timedelta(days=9)),
        window_expires_at=clock.iso(clock.now() - timedelta(days=8)),
    )


def _payment(conn: Any, renewal_id: int, status: str) -> None:
    quote_set = conn.execute(
        "INSERT INTO quote_sets (renewal_id, inputs, quotes, valid_until, created_at) VALUES (?, '{}', '[]', ?, ?)",
        (renewal_id, clock.iso(clock.now() - timedelta(days=7)), clock.iso(clock.now() - timedelta(days=9))),
    ).lastrowid
    conn.execute(
        "INSERT INTO payments (renewal_id, quote_set_id, quote_id, insurer_code, amount, status, provider_ref,"
        " created_at, paid_at) VALUES (?, ?, ?, 'HDFC_ERGO', 12345, ?, 'DEMO-PAY-00A0B0', ?, ?)",
        (renewal_id, quote_set, f"q-{quote_set}-HDFC_ERGO", status, clock.iso(),
         clock.iso() if status == "paid" else None),
    )


def _receipt(conn: Any, renewal_id: int, name: str) -> OutboundMessage:
    """The receipt as a real build sends it: the approved wording, with no demo-only line."""
    message = render(name, _row(conn, renewal_id), amount=12345, provider_ref="DEMO-PAY-00A0B0")
    assert message.text.endswith(DEMO_LINE)
    return message.model_copy(update={"text": message.text[: -len(DEMO_LINE)]})


def test_the_adapter_and_the_engine_let_the_same_templates_through_an_opt_out() -> None:
    assert set(wc.PAYMENT_TEMPLATES) == set(outbound.PAYMENT_TEMPLATES)


@pytest.mark.parametrize("name", RECEIPTS)
@pytest.mark.parametrize("state", ["payment_pending", "closed"])
def test_an_opted_out_owner_who_paid_gets_the_receipt_from_the_cloud_adapter(conn, make_renewal, cloud, name, state) -> None:
    renewal = _opted_out(make_renewal, state=state)
    _payment(conn, renewal["id"], "paid")
    with db.transaction(conn):
        message_id = wc.WhatsAppCloudChannel().send(conn, renewal["id"], _receipt(conn, renewal["id"], name))
    [request] = _posts(cloud)
    assert request.body["type"] == "template" and request.body["template"]["name"] == name
    assert conn.execute("SELECT template_name FROM messages WHERE id = ?", (message_id,)).fetchone()[0] == name


@pytest.mark.parametrize("name", RECEIPTS)
def test_through_the_engine_on_the_cloud_channel_the_opted_out_payer_gets_the_receipt(conn, make_renewal, cloud, name) -> None:
    renewal = _opted_out(make_renewal, state="payment_pending")
    _payment(conn, renewal["id"], "paid")
    with db.transaction(conn):
        outcome = outbound.send(conn, renewal["id"], _receipt(conn, renewal["id"], name))
    assert outcome.ok, outcome.reason
    [request] = _posts(cloud)
    assert request.body["template"]["name"] == name


@pytest.mark.parametrize("name", NEW)
@pytest.mark.parametrize("status", ["pending", "failed", None])
def test_with_no_paid_payment_the_opted_out_owner_still_gets_nothing(conn, make_renewal, cloud, name, status) -> None:
    renewal = _opted_out(make_renewal, state="payment_pending")
    if status is not None:
        _payment(conn, renewal["id"], status)
    message = _receipt(conn, renewal["id"], name)
    with pytest.raises(ChannelRefused, match="opted out"):
        with db.transaction(conn):
            wc.WhatsAppCloudChannel().send(conn, renewal["id"], message)
    with db.transaction(conn):
        outcome = outbound.send(conn, renewal["id"], message)
    assert not outcome.ok and "opted out" in outcome.reason
    assert _posts(cloud) == []
    assert conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0] == 0
