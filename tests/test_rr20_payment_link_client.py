"""RR-20: the payment link from v2.0 behind the PaymentProvider interface (proposed call ``request_issuance``).

v2.0 takes the money: the link is theirs, carries the amount and a short expiry. The product never holds money.
Every external system here is the local stub or a recorded synthetic fixture.
"""

from __future__ import annotations

import json
import secrets
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from app import audit, clock
from app.config import get_settings
from app.interfaces import PaymentProvider
from app.payments.provider import CallbackRejected, SimulatedProvider
from app.payments.service import apply_event, create_payment, get_payment
from app.quotes import store
from app.v2 import payment_link_client
from app.v2.payment_link_client import V2PaymentLinkClient, idempotency_key_for
from app.v2.client import TransientError, V2Unavailable
from app.v2.pricing_client import V2Config, V2PricingClient, V2ResponseRefused
from app.v2.transport_stub import CannedTransport, sign_v2_event, store_quote_set

FIXTURES = Path(__file__).parent / "fixtures" / "v2_contract"
CONFIG = V2Config(base_url="http://127.0.0.1:4650", timeout_seconds=2.0, link_max_minutes=30)


def fixture(name: str) -> dict[str, Any]:
    body = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    body.pop("_note", None)
    return body


@pytest.fixture
def v2_payment(conn, make_renewal, renewal_record) -> dict[str, Any]:
    """Rohan's renewal priced by the recorded v2.0 answer, SBI General chosen, a pending payment (id 1)."""
    renewal = make_renewal(state="insurer_chosen")
    priced = V2PricingClient(
        transport=CannedTransport({"get_renewal_quotes": fixture("pricing_get_renewal_quotes_response.json")})
    ).price_renewal(renewal_record(), conn=conn)
    stored = store_quote_set(conn, renewal["id"], priced)
    quote = next(q for q in stored.quotes if q.insurer_code == "SBI_GENERAL")
    payment = create_payment(conn, renewal["id"], quote, clock.now() + timedelta(hours=12))
    assert payment["id"] == 1 and payment["amount"] == 15447
    return payment


def link_client(*answers: Any) -> tuple[V2PaymentLinkClient, CannedTransport]:
    transport = CannedTransport({"request_issuance": list(answers)})
    return V2PaymentLinkClient(transport=transport, config=CONFIG), transport


def test_the_client_is_a_payment_provider():
    assert isinstance(V2PaymentLinkClient(transport=CannedTransport({}), config=CONFIG), PaymentProvider)


# ------------------------------------------------------------------------------------------------ a link that validates


def test_the_link_is_v2s_and_carries_the_amount_and_a_short_expiry(conn, v2_payment):
    client, transport = link_client(fixture("pricing_request_issuance_response.json"))
    url = client.create_link(v2_payment["id"], conn=conn)

    assert url == "http://127.0.0.1:4650/v2-stub/pay/DEMO-PAY-0A1B2C?t=stub-token"
    assert transport.calls == [("request_issuance", fixture("pricing_request_issuance_request.json"))]
    link = client.link_details(conn, v2_payment["id"])
    assert link == {
        "payment_id": 1, "payment_ref": "DEMO-PAY-0A1B2C", "amount": 15447,
        "expires_at": "2026-11-25T10:15:00+05:30", "idempotency_key": "V2-RNW-000001-payment-1",
        "payment_host": "127.0.0.1:4650",
    }
    rows = audit.list(conn, action="v2_payment_link_received")
    assert len(rows) == 1 and rows[0]["detail"]["payment_ref"] == "DEMO-PAY-0A1B2C"
    assert "stub-token" not in json.dumps(rows[0]["detail"])  # the link's own token is never written down


def test_asking_again_for_the_same_payment_uses_the_same_key_and_records_once(conn, v2_payment):
    answer = fixture("pricing_request_issuance_response.json")
    client, transport = link_client(answer, answer)
    first = client.create_link(v2_payment["id"], conn=conn)
    second = client.create_link(v2_payment["id"], conn=conn)
    assert first == second
    assert [call[1]["idempotency_key"] for call in transport.calls] == ["V2-RNW-000001-payment-1"] * 2
    assert len(audit.list(conn, action="v2_payment_link_received")) == 1


def test_the_idempotency_key_names_the_renewal_and_the_payment():
    assert idempotency_key_for("V2-RNW-000001", 12) == "V2-RNW-000001-payment-12"
    assert payment_link_client.payment_id_from_key("V2-RNW-000001-payment-12") == 12
    assert payment_link_client.payment_id_from_key("V2-RNW-000001-payment-x") is None


# ------------------------------------------------------------------------------------------ a link that does not validate


def _changed(**changes: Any) -> dict[str, Any]:
    body = fixture("pricing_request_issuance_response.json")
    for key, value in changes.items():
        if value is KeyError:
            body.pop(key)
        else:
            body[key] = value
    return body


BROKEN_LINKS = {
    "amount_differs": _changed(amount=15448),
    "amount_missing": _changed(amount=KeyError),
    "amount_as_text": _changed(amount="15447"),
    "already_expired": _changed(expires_at="2026-11-25T09:59:00+05:30"),
    "expiry_too_long": _changed(expires_at="2026-11-25T11:00:00+05:30"),
    "expiry_without_offset": _changed(expires_at="2026-11-25T10:15:00"),
    "other_host": _changed(payment_url="http://127.0.0.2:4650/v2-stub/pay/DEMO-PAY-0A1B2C"),
    "script_link": _changed(payment_url="javascript:alert(1)"),
    "no_url": _changed(payment_url=KeyError),
    "other_renewal": _changed(renewal_id="V2-RNW-000002"),
    "other_key": _changed(idempotency_key="V2-RNW-000001-payment-2"),
    "empty_ref": _changed(payment_ref=""),
}


@pytest.mark.parametrize("name", sorted(BROKEN_LINKS))
def test_a_link_that_does_not_validate_is_refused_and_audited(name, conn, v2_payment):
    client, _ = link_client(BROKEN_LINKS[name])
    with pytest.raises(V2ResponseRefused):
        client.create_link(v2_payment["id"], conn=conn)
    rows = audit.list(conn, action="v2_response_refused")
    assert len(rows) == 1 and rows[0]["detail"]["call"] == "request_issuance"
    assert rows[0]["renewal_id"] == v2_payment["renewal_id"]
    assert client.link_details(conn, v2_payment["id"]) is None
    assert audit.list(conn, action="v2_payment_link_received") == []


def test_a_second_answer_with_another_reference_breaks_idempotency_and_is_refused(conn, v2_payment):
    first = fixture("pricing_request_issuance_response.json")
    second = _changed(payment_ref="DEMO-PAY-FFFFFF")
    client, _ = link_client(first, second)
    client.create_link(v2_payment["id"], conn=conn)
    with pytest.raises(V2ResponseRefused, match="idempotency"):
        client.create_link(v2_payment["id"], conn=conn)
    assert client.link_details(conn, v2_payment["id"])["payment_ref"] == "DEMO-PAY-0A1B2C"


# -------------------------------------------------------------------------------- v2.0 down; a sample price; the demo


def test_with_v2_down_a_v2_price_never_gets_a_simulated_link(conn, v2_payment):
    client, _ = link_client(TransientError("v2.0 did not answer (simulated)"))
    with pytest.raises(V2Unavailable):
        client.create_link(v2_payment["id"], conn=conn)
    assert [r["detail"]["call"] for r in audit.list(conn, action="v2_unavailable")] == ["request_issuance"]


def test_a_price_from_the_sample_rate_card_is_paid_on_the_simulated_page_as_today(conn, make_renewal):
    renewal = make_renewal(state="insurer_chosen")
    quote_set = store.current_quote_set(conn, renewal["id"])  # the demo path, untouched
    payment = create_payment(conn, renewal["id"], quote_set.quotes[0], quote_set.valid_until)
    client, transport = link_client()
    url = client.create_link(payment["id"], conn=conn)
    assert url.startswith(f"{get_settings().base_url}/pay/")
    assert transport.calls == []


def test_the_factory_defaults_to_the_simulator(monkeypatch):
    assert isinstance(payment_link_client.get_payment_link_provider(), SimulatedProvider)
    monkeypatch.setenv("RENEWALS_PRICE_SOURCE", "v2")
    assert isinstance(payment_link_client.get_payment_link_provider(), V2PaymentLinkClient)


# -------------------------------------------------------------------------------------- v2.0's signed result event


@pytest.fixture
def callback_secret(monkeypatch) -> str:
    value = secrets.token_hex(16)  # made at run time: no secret value is written in the repository
    monkeypatch.setenv("RENEWALS_V2_WEBHOOK_SECRET", value)
    return value


def test_a_signed_v2_result_becomes_a_payment_event_the_service_applies(conn, v2_payment, callback_secret):
    client, _ = link_client(fixture("pricing_request_issuance_response.json"))
    client.create_link(v2_payment["id"], conn=conn)
    headers, raw = sign_v2_event(callback_secret, fixture("pricing_issuance_result_paid.json"))

    event = client.verify_callback(headers, raw)
    assert (event.payment_id, event.provider_ref, event.status, event.amount) == (1, "DEMO-PAY-0A1B2C", "paid", 15447)
    assert event.method == "v2.0"
    assert apply_event(conn, event)["outcome"] == "applied"
    assert get_payment(conn, 1)["status"] == "paid"


def test_a_wrong_amount_in_the_result_is_refused_before_it_becomes_an_event(conn, v2_payment, callback_secret):
    client, _ = link_client(fixture("pricing_request_issuance_response.json"))
    client.create_link(v2_payment["id"], conn=conn)
    body = fixture("pricing_issuance_result_paid.json")
    body["amount"] = 1
    headers, raw = sign_v2_event(callback_secret, body)
    with pytest.raises(CallbackRejected) as refused:
        client.verify_callback(headers, raw, conn=conn)
    assert refused.value.code == "does_not_match"
    assert get_payment(conn, 1)["status"] == "pending"


def test_a_result_with_a_bad_signature_or_too_old_is_rejected(callback_secret):
    client = V2PaymentLinkClient(transport=CannedTransport({}), config=CONFIG)
    body = fixture("pricing_issuance_result_paid.json")
    headers, raw = sign_v2_event(secrets.token_hex(16), body)
    with pytest.raises(CallbackRejected) as bad:
        client.verify_callback(headers, raw)
    assert bad.value.code == "bad_signature"

    headers, raw = sign_v2_event(callback_secret, body, at=clock.now() - timedelta(minutes=10))
    with pytest.raises(CallbackRejected) as old:
        client.verify_callback(headers, raw)
    assert old.value.code == "stale_timestamp"


def test_a_signed_result_that_does_not_validate_is_rejected(callback_secret):
    client = V2PaymentLinkClient(transport=CannedTransport({}), config=CONFIG)
    for change in ({"status": "refunded"}, {"amount": "15447"}, {"idempotency_key": "someone-else"},
                   {"status": "paid", "policy_pdf_url": None}, {"status": "pending"}):
        body = fixture("pricing_issuance_result_paid.json")
        body.update(change)
        headers, raw = sign_v2_event(callback_secret, body)
        with pytest.raises(CallbackRejected) as refused:
            client.verify_callback(headers, raw)
        assert refused.value.code == "malformed", change


def test_without_the_secret_no_v2_result_is_trusted():
    client = V2PaymentLinkClient(transport=CannedTransport({}), config=CONFIG)
    headers, raw = sign_v2_event(secrets.token_hex(16), fixture("pricing_issuance_result_paid.json"))
    with pytest.raises(CallbackRejected) as refused:
        client.verify_callback(headers, raw)
    assert refused.value.code == "not_configured"


def test_the_simulators_own_events_still_verify_as_today(conn, make_renewal):
    renewal = make_renewal(state="insurer_chosen")
    quote_set = store.current_quote_set(conn, renewal["id"])
    payment = create_payment(conn, renewal["id"], quote_set.quotes[0], quote_set.valid_until)
    client = V2PaymentLinkClient(transport=CannedTransport({}), config=CONFIG)
    headers, raw = client.build_event(payment, "paid")
    assert client.verify_callback(headers, raw).payment_id == payment["id"]
