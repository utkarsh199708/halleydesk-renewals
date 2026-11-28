"""RR-104/RR-105 with the WhatsApp Cloud adapter (rr-18): the two no-policy receipts have approved Cloud
templates, so on the Cloud channel the late payer gets them too.

The adapter sends a template only when its text matches the approved wording word for word, and the
approved wording carries no demo-only line: a message still carrying "(Demo: ...)" is refused rather than
sent to a real owner, exactly like ``payment_received`` (``tests/test_rr18_cloud_send.py``).
"""

from __future__ import annotations

from typing import Any

import pytest

from app.channel import whatsapp_cloud as wc
from app.channel.templates import TEMPLATE_NAMES, render
from app.config import get_settings
from app.interfaces import ChannelRefused

DEMO_LINE = " (Demo: simulated payment.)"
NEW = ("payment_received_no_policy", "payment_received_hold_ended")


def _row(conn: Any, renewal_id: int) -> dict[str, Any]:
    return dict(conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal_id,)).fetchone())


@pytest.mark.parametrize("name", NEW)
def test_the_no_policy_receipts_have_approved_cloud_templates(conn, make_renewal, name) -> None:
    assert name in TEMPLATE_NAMES and name in wc.TEMPLATE_SPECS
    message = render(name, _row(conn, make_renewal()["id"]), amount=12345, provider_ref="DEMO-PAY-00A0B0")
    assert message.text.endswith(DEMO_LINE)
    real = message.model_copy(update={"text": message.text[: -len(DEMO_LINE)]})  # what a real build sends
    spec, values = wc.match_template(real)
    assert spec.name == name and spec.source == name
    assert values == ["₹12,345", "DEMO-PAY-00A0B0", get_settings().partner_name]


@pytest.mark.parametrize("name", ("payment_received",) + NEW)
def test_a_no_policy_receipt_still_carrying_the_demo_line_is_refused_like_the_plain_receipt(conn, make_renewal, name) -> None:
    message = render(name, _row(conn, make_renewal()["id"]), amount=12345, provider_ref="DEMO-PAY-00A0B0")
    with pytest.raises(ChannelRefused, match="approved template"):
        wc.match_template(message)


# ------------------------------------------------------------------ an opted-out payer on the Cloud channel (PRD 4.8)

from datetime import timedelta  # noqa: E402

from app import clock, db  # noqa: E402
from app.channel.mock_cloud_server import MockCloudServer  # noqa: E402
from app.engine import send as engine_send  # noqa: E402

_TOKEN = "placeholder-token-for-tests-only"


@pytest.fixture
def cloud(monkeypatch):
    """The Cloud channel pointed at the local mock server (as in tests/test_rr18_cloud_send.py)."""
    with MockCloudServer(expected_token=_TOKEN) as server:
        for name, value in (
            (wc.CHANNEL_ENV, "whatsapp_cloud"), (wc.TOKEN_ENV, _TOKEN),
            (wc.APP_SECRET_ENV, "placeholder-app-secret-for-tests-only"),
            (wc.PHONE_NUMBER_ID_ENV, "000000000000001"), (wc.BUSINESS_ACCOUNT_ID_ENV, "000000000000002"),
            (wc.API_BASE_ENV, server.base_url), (wc.API_VERSION_ENV, "vTEST"), (wc.TIMEOUT_ENV, "0.5"),
            ("RENEWALS_PUBLIC_BASE_URL", "https://renewals.example.com"),
        ):
            monkeypatch.setenv(name, value)
        yield server


def _opted_out_renewal(conn: Any, make_renewal, *, paid: bool) -> int:
    renewal_id = make_renewal(
        opted_out_at=clock.iso(), window_expires_at=clock.iso(clock.now() - timedelta(minutes=1))
    )["id"]
    set_id = conn.execute(
        "INSERT INTO quote_sets (renewal_id, inputs, quotes, valid_until, created_at) VALUES (?, '{}', '[]', ?, ?)",
        (renewal_id, clock.iso(clock.now() + timedelta(days=7)), clock.iso()),
    ).lastrowid
    conn.execute(
        "INSERT INTO payments (renewal_id, quote_set_id, quote_id, insurer_code, amount, status, attempts, created_at)"
        " VALUES (?, ?, ?, 'SBI_GENERAL', 12345, ?, 1, ?)",
        (renewal_id, set_id, f"q-{set_id}-SBI_GENERAL", "paid" if paid else "pending", clock.iso()),
    )
    return renewal_id


def _real_build(conn: Any, renewal_id: int, name: str):
    message = render(name, _row(conn, renewal_id), amount=12345, provider_ref="DEMO-PAY-00A0B0")
    return message.model_copy(update={"text": message.text.replace(DEMO_LINE, "")})


def _cloud_send(conn: Any, renewal_id: int, message) -> int:
    with db.transaction(conn):
        return wc.WhatsAppCloudChannel().send(conn, renewal_id, message)


def _posted_templates(server: MockCloudServer) -> list[str]:
    return [r.body["template"]["name"] for r in server.requests if r.method == "POST" and "template" in (r.body or {})]


@pytest.mark.parametrize("name", ("payment_received",) + NEW)
def test_an_opted_out_owner_who_paid_still_gets_the_receipt_on_cloud(conn, make_renewal, cloud, name) -> None:
    renewal_id = _opted_out_renewal(conn, make_renewal, paid=True)
    _cloud_send(conn, renewal_id, _real_build(conn, renewal_id, name))
    assert _posted_templates(cloud) == [name]


@pytest.mark.parametrize("name", ("payment_received",) + NEW)
def test_an_opted_out_owner_with_no_paid_payment_gets_no_receipt_on_cloud(conn, make_renewal, cloud, name) -> None:
    renewal_id = _opted_out_renewal(conn, make_renewal, paid=False)
    with pytest.raises(ChannelRefused, match="opted out"):
        _cloud_send(conn, renewal_id, _real_build(conn, renewal_id, name))
    assert _posted_templates(cloud) == []


def test_the_channel_and_the_engine_let_the_same_payment_templates_past_an_opt_out() -> None:
    assert set(wc.PAYMENT_TEMPLATES) == set(engine_send.PAYMENT_TEMPLATES)
