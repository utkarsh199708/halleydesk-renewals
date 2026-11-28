"""RR-20: issuance from v2.0 behind the issue_policy interface.

v2.0 issues. The product records a policy only on v2.0's confirmation (the signed result event, or the
same result read back by polling) and never makes up a policy number. Every external system is a stub.
"""

from __future__ import annotations

import json
import secrets
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from app import audit, clock
from app.payments.service import apply_event, create_payment, get_payment
from app.policy.issue import PolicyRefused, issue_policy
from app.quotes import store
from app.v2 import issuance_client
from app.v2.issuance_client import DemoIssuer, V2IssuanceClient
from app.v2.payment_link_client import V2PaymentLinkClient
from app.v2.client import TransientError
from app.v2.pricing_client import V2Config, V2PricingClient
from app.v2.transport_stub import CannedTransport, sign_v2_event, store_quote_set

FIXTURES = Path(__file__).parent / "fixtures" / "v2_contract"
CONFIG = V2Config(base_url="http://127.0.0.1:4650", timeout_seconds=2.0, link_max_minutes=30)


def fixture(name: str) -> dict[str, Any]:
    body = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    body.pop("_note", None)
    return body


def policies(conn) -> list[dict[str, Any]]:
    return [dict(row) for row in conn.execute("SELECT * FROM policies")]


@pytest.fixture
def callback_secret(monkeypatch) -> str:
    value = secrets.token_hex(16)
    monkeypatch.setenv("RENEWALS_V2_WEBHOOK_SECRET", value)
    return value


@pytest.fixture
def paid_v2(conn, make_renewal, renewal_record, callback_secret) -> dict[str, Any]:
    """A v2.0-priced payment (id 1) with v2.0's link, paid according to v2.0's signed result."""
    renewal = make_renewal(state="paid")
    priced = V2PricingClient(
        transport=CannedTransport({"get_renewal_quotes": fixture("pricing_get_renewal_quotes_response.json")})
    ).price_renewal(renewal_record(), conn=conn)
    stored = store_quote_set(conn, renewal["id"], priced)
    quote = next(q for q in stored.quotes if q.insurer_code == "SBI_GENERAL")
    payment = create_payment(conn, renewal["id"], quote, clock.now() + timedelta(hours=12))
    links = V2PaymentLinkClient(
        transport=CannedTransport({"request_issuance": fixture("pricing_request_issuance_response.json")}), config=CONFIG
    )
    links.create_link(payment["id"], conn=conn)
    headers, raw = sign_v2_event(callback_secret, fixture("pricing_issuance_result_paid.json"))
    assert apply_event(conn, links.verify_callback(headers, raw))["outcome"] == "applied"
    return get_payment(conn, payment["id"])


def issuer(*answers: Any) -> tuple[V2IssuanceClient, CannedTransport]:
    transport = CannedTransport({"get_issuance_result": list(answers)})
    return V2IssuanceClient(transport=transport, config=CONFIG), transport


# ---------------------------------------------------------------------------------------- confirmed by v2.0: recorded


def test_the_policy_is_recorded_from_v2s_confirmation_read_back_by_polling(conn, paid_v2):
    client, transport = issuer(fixture("pricing_issuance_result_paid.json"))
    policy = client.issue_policy(conn, paid_v2["id"])

    assert transport.calls == [("get_issuance_result", {"renewal_id": "V2-RNW-000001", "payment_ref": "DEMO-PAY-0A1B2C"})]
    assert policy["policy_number"] == "DEMO-SBI_GENERAL-2026-000101"  # v2.0's number, never one of ours
    assert policy["issued_by"] == "v2.0"
    assert policy["policy_pdf_url"] == "http://127.0.0.1:4650/v2-stub/policies/DEMO-SBI_GENERAL-2026-000101.pdf"
    assert policy["insurer_code"] == "SBI_GENERAL" and policy["premium"]["total"] == 15447
    assert policy["previous_policy_number"] == "DEMO-HDFC_ERGO-2025-100101"
    assert policy["payment_id"] == paid_v2["id"]
    issued = audit.list(conn, action="policy_issued")
    assert len(issued) == 1 and issued[0]["detail"]["issued_by"] == "v2.0"
    assert len(audit.list(conn, action="v2_issuance_confirmed")) == 1


def test_asking_again_returns_the_same_policy_without_asking_v2_again(conn, paid_v2):
    client, transport = issuer(fixture("pricing_issuance_result_paid.json"))
    first = client.issue_policy(conn, paid_v2["id"])
    second = client.issue_policy(conn, paid_v2["id"])
    assert first == second and len(policies(conn)) == 1 and len(transport.calls) == 1
    assert len(audit.list(conn, action="policy_issued")) == 1


def test_a_signed_confirmation_is_recorded_once_and_then_needs_no_call(conn, paid_v2, callback_secret):
    client, transport = issuer()  # any call would fail the test: CannedTransport has no answer left
    headers, raw = sign_v2_event(callback_secret, fixture("pricing_issuance_result_paid.json"))
    assert client.record_confirmation(conn, headers, raw)["outcome"] == "recorded"
    assert client.record_confirmation(conn, headers, raw)["outcome"] == "duplicate"
    policy = client.issue_policy(conn, paid_v2["id"])
    assert policy["policy_number"] == "DEMO-SBI_GENERAL-2026-000101" and transport.calls == []
    assert len(audit.list(conn, action="v2_issuance_confirmed")) == 1


# ------------------------------------------------------------------------------------- not confirmed: nothing recorded


@pytest.mark.parametrize("answer, said", [
    ("pricing_issuance_result_pending.json", "v2.0 has not confirmed"),
    ("pricing_issuance_result_failed.json", "reports this payment as failed"),  # paid here: a disagreement
])
def test_without_a_confirmation_no_policy_is_recorded(answer, said, conn, paid_v2):
    client, _ = issuer(fixture(answer))
    with pytest.raises(PolicyRefused, match=said):
        client.issue_policy(conn, paid_v2["id"])
    assert policies(conn) == [] and audit.list(conn, action="policy_issued") == []


def test_paid_but_not_yet_issued_records_nothing(conn, paid_v2):
    body = fixture("pricing_issuance_result_paid.json")
    del body["policy_number"], body["policy_pdf_url"]
    client, _ = issuer(body)
    with pytest.raises(PolicyRefused, match="v2.0 has not confirmed"):
        client.issue_policy(conn, paid_v2["id"])
    assert policies(conn) == []


BROKEN_RESULTS = {
    "amount_differs": {"amount": 15448},
    "insurer_differs": {"insurer_code": "HDFC_ERGO"},
    "payment_ref_differs": {"payment_ref": "DEMO-PAY-FFFFFF"},
    "renewal_differs": {"renewal_id": "V2-RNW-000002"},
    "key_differs": {"idempotency_key": "V2-RNW-000001-payment-2"},
    "policy_number_with_markup": {"policy_number": "<b>DEMO</b>"},
    "pdf_on_another_host": {"policy_pdf_url": "http://127.0.0.9:4650/policy.pdf"},
    "pdf_missing": {"policy_pdf_url": None},
    "status_unknown": {"status": "refunded"},
}


@pytest.mark.parametrize("name", sorted(BROKEN_RESULTS))
def test_a_result_that_does_not_validate_is_refused_audited_and_records_nothing(name, conn, paid_v2):
    body = fixture("pricing_issuance_result_paid.json")
    body.update(BROKEN_RESULTS[name])
    client, _ = issuer(body)
    with pytest.raises(PolicyRefused):
        client.issue_policy(conn, paid_v2["id"])
    assert policies(conn) == []
    rows = audit.list(conn, action="v2_response_refused")
    assert len(rows) == 1 and rows[0]["detail"]["call"] == "get_issuance_result"
    assert audit.list(conn, action="v2_issuance_confirmed") == []


def test_with_v2_down_no_policy_is_recorded_and_the_reason_is_true(conn, paid_v2):
    client, _ = issuer(TransientError("v2.0 did not answer (simulated)"))
    with pytest.raises(PolicyRefused, match="v2.0 could not be reached"):
        client.issue_policy(conn, paid_v2["id"])
    assert policies(conn) == []
    assert [r["detail"]["call"] for r in audit.list(conn, action="v2_unavailable")] == ["get_issuance_result"]


def test_a_payment_that_is_not_paid_is_refused_before_v2_is_asked(conn, make_renewal):
    renewal = make_renewal(state="insurer_chosen")
    quote_set = store.current_quote_set(conn, renewal["id"])
    payment = create_payment(conn, renewal["id"], quote_set.quotes[0], quote_set.valid_until)
    client, transport = issuer()
    with pytest.raises(PolicyRefused):
        client.issue_policy(conn, payment["id"])
    assert transport.calls == []


# ---------------------------------------------------------------------------------- a sample price and the demo path


def test_a_payment_for_a_sample_price_is_issued_by_the_simulator_as_today(conn, make_renewal):
    from app.payments import get_provider

    renewal = make_renewal(state="paid")
    quote_set = store.current_quote_set(conn, renewal["id"])
    payment = create_payment(conn, renewal["id"], quote_set.quotes[0], quote_set.valid_until)
    provider = get_provider()
    headers, raw = provider.build_event(payment, "paid")
    apply_event(conn, provider.verify_callback(headers, raw))

    client, transport = issuer()
    policy = client.issue_policy(conn, payment["id"])
    assert policy["policy_number"].startswith("DEMO-") and "issued_by" not in policy
    assert transport.calls == []
    assert policy == issue_policy(conn, payment["id"])


def test_the_issuance_factory_defaults_to_the_demo_issuer(monkeypatch):
    assert isinstance(issuance_client.get_issuer(), DemoIssuer)
    monkeypatch.setenv("RENEWALS_PRICE_SOURCE", "v2")
    assert isinstance(issuance_client.get_issuer(), V2IssuanceClient)
