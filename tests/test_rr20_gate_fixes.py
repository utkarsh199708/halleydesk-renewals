"""RR-20, the independent gate's findings: each test here failed on the branch the gate saw.

1. the proposed calls travel on RR-19's transport, with RR-19's errors and URL check (no second set);
2. a v2.0-signed result becomes a payment event only when it belongs to the payment's v2.0 link;
3. the selection hook is in the payment factory, and a v2 setting the engine cannot honour yet refuses to start;
5. a price answer a like-for-like set must refuse is refused;
6. small hardening: no userinfo in a link, a short link ceiling, a failed-but-paid disagreement is audited.
Every external system is the local stub or a recorded synthetic fixture.
"""

from __future__ import annotations

import json
import secrets
from datetime import timedelta
from pathlib import Path
from typing import Any, Callable

import pytest

from app import audit, clock
from app.config import ConfigError, check_startable, get_settings
from app.models import PaymentEvent
from app.payments.provider import CallbackRejected, SimulatedProvider
from app.payments.service import apply_event, create_payment, get_payment
from app.policy.issue import PolicyRefused
from app.quotes import store
from app.v2 import client as rr19
from app.v2 import pricing_client, transport_stub
from app.v2.issuance_client import V2IssuanceClient
from app.v2.payment_link_client import V2PaymentLinkClient
from app.v2.pricing_client import SOURCE_SAMPLE, SOURCE_V2, V2Config, V2PricingClient, V2ResponseRefused
from app.v2.transport_stub import CannedTransport, sign_v2_event, store_quote_set

FIXTURES = Path(__file__).parent / "fixtures" / "v2_contract"
CONFIG = V2Config(base_url="http://127.0.0.1:4650", timeout_seconds=2.0, link_max_minutes=30)


def fixture(name: str) -> dict[str, Any]:
    body = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    body.pop("_note", None)
    return body


@pytest.fixture
def callback_secret(monkeypatch) -> str:
    value = secrets.token_hex(16)  # made at run time: no secret value is written in the repository
    monkeypatch.setenv("RENEWALS_V2_WEBHOOK_SECRET", value)
    return value


@pytest.fixture
def v2_link(conn, make_renewal, renewal_record) -> dict[str, Any]:
    """Rohan's renewal priced by the recorded v2.0 answer, SBI General, payment 1 with v2.0's link on record."""
    renewal = make_renewal(state="payment_pending")
    priced = V2PricingClient(
        transport=CannedTransport({"get_renewal_quotes": [fixture("pricing_get_renewal_quotes_response.json")]})
    ).price_renewal(renewal_record(), conn=conn)
    stored = store_quote_set(conn, renewal["id"], priced)
    quote = next(q for q in stored.quotes if q.insurer_code == "SBI_GENERAL")
    payment = create_payment(conn, renewal["id"], quote, clock.now() + timedelta(hours=12))
    V2PaymentLinkClient(
        transport=CannedTransport({"request_issuance": [fixture("pricing_request_issuance_response.json")]}), config=CONFIG
    ).create_link(payment["id"], conn=conn)
    return payment


@pytest.fixture
def sample_payment(conn, make_renewal) -> dict[str, Any]:
    """A pending payment for a price from the sample rate card (no v2.0 link)."""
    renewal = make_renewal(state="payment_pending")
    quote_set = store.current_quote_set(conn, renewal["id"])
    return create_payment(conn, renewal["id"], quote_set.quotes[0], quote_set.valid_until)


def links() -> V2PaymentLinkClient:
    return V2PaymentLinkClient(transport=CannedTransport({}), config=CONFIG)


# ------------------------------------------------------------------------------------- 1. one transport, RR-19's


def test_the_proposed_calls_travel_on_rr19s_http_transport():
    transport = pricing_client.transport_for(CONFIG)
    assert isinstance(transport, rr19.HttpTransport)
    assert isinstance(transport, rr19.Transport)  # it still carries RR-19's three calls


def test_the_errors_are_rr19s():
    assert issubclass(V2ResponseRefused, rr19.PermanentError)
    assert pricing_client.V2Unavailable is rr19.V2Unavailable
    for name in ("Transport", "HttpJsonTransport", "V2CallError", "LOOPBACK_HOSTS"):
        assert name not in vars(pricing_client) or getattr(pricing_client, name) is getattr(rr19, name, object()), name


def test_without_an_address_the_call_is_unavailable_in_rr19s_terms():
    with pytest.raises(rr19.V2Unavailable, match="not configured"):
        pricing_client.transport_for(V2Config()).call("get_renewal_quotes", {})


def test_the_stub_module_keeps_rr19s_names_for_rr19s_classes():
    assert transport_stub.StubServer.__init__.__annotations__["stub"] == "ContractStub"  # rr-19's, untouched
    assert transport_stub.InProcessTransport.name == "stub"
    assert issubclass(transport_stub.ProposedCallsServer, transport_stub._Running)  # RR-20's server reuses rr-19's
    assert not hasattr(transport_stub, "V2ContractStub")


# ------------------------------------------------------------------- 2. a signed result must belong to the payment


def test_a_signed_result_for_another_renewal_and_reference_is_refused_and_audited(conn, v2_link, callback_secret):
    body = fixture("pricing_issuance_result_paid.json")
    body.update(renewal_id="V2-RNW-OTHER", payment_ref="OTHER-REF-999")
    headers, raw = sign_v2_event(callback_secret, body)
    with pytest.raises(CallbackRejected) as refused:
        links().verify_callback(headers, raw)
    assert refused.value.code == "does_not_match"
    assert get_payment(conn, v2_link["id"])["status"] == "pending"
    rows = audit.list(conn, action="v2_response_refused")
    assert len(rows) == 1 and rows[0]["detail"]["call"] == "issuance_result_event"
    assert rows[0]["renewal_id"] == v2_link["renewal_id"]
    assert "OTHER-REF-999" not in json.dumps(rows[0]["detail"])


@pytest.mark.parametrize("change", [{"insurer_code": "HDFC_ERGO"}, {"idempotency_key": "V2-RNW-000001-payment-7"}])
def test_a_signed_result_that_disagrees_with_the_link_is_refused(change, conn, v2_link, callback_secret):
    body = fixture("pricing_issuance_result_paid.json")
    body.update(change)
    headers, raw = sign_v2_event(callback_secret, body)
    with pytest.raises(CallbackRejected):
        links().verify_callback(headers, raw, conn=conn)
    assert get_payment(conn, v2_link["id"])["status"] == "pending"


def test_a_v2_result_for_a_sample_price_is_never_accepted(conn, sample_payment, callback_secret):
    body = fixture("pricing_issuance_result_paid.json")
    body.update(
        idempotency_key=f"V2-RNW-000001-payment-{sample_payment['id']}", amount=sample_payment["amount"],
        insurer_code=sample_payment["insurer_code"],
    )
    headers, raw = sign_v2_event(callback_secret, body)
    with pytest.raises(CallbackRejected) as refused:
        links().verify_callback(headers, raw, conn=conn)
    assert refused.value.code == "does_not_match"
    assert get_payment(conn, sample_payment["id"])["status"] == "pending"
    assert audit.list(conn, action="v2_response_refused")[0]["detail"]["call"] == "issuance_result_event"


def test_even_if_such_an_event_got_in_no_demo_policy_is_issued_for_it(conn, sample_payment):
    event = PaymentEvent(payment_id=sample_payment["id"], provider_ref="DEMO-PAY-ABCDEF", status="paid",
                         amount=sample_payment["amount"], occurred_at=clock.now(), method="v2.0")
    assert apply_event(conn, event)["outcome"] == "applied"  # the service alone cannot tell
    with pytest.raises(PolicyRefused):
        V2IssuanceClient(transport=CannedTransport({}), config=CONFIG).issue_policy(conn, sample_payment["id"])
    assert conn.execute("SELECT COUNT(*) FROM policies").fetchone()[0] == 0
    assert audit.list(conn, action="v2_response_refused")


def test_a_v2_priced_payment_paid_under_another_reference_is_not_issued(conn, v2_link):
    event = PaymentEvent(payment_id=v2_link["id"], provider_ref="DEMO-PAY-FFFFFF", status="paid",
                         amount=v2_link["amount"], occurred_at=clock.now(), method="v2.0")
    apply_event(conn, event)
    client = V2IssuanceClient(transport=CannedTransport({"get_issuance_result": []}), config=CONFIG)
    with pytest.raises(PolicyRefused):
        client.issue_policy(conn, v2_link["id"])
    assert client.transport.calls == [] and conn.execute("SELECT COUNT(*) FROM policies").fetchone()[0] == 0


# -------------------------------------------------------------------------------------------- 3. the selection hook


def test_the_payment_factory_follows_the_setting(monkeypatch):
    from app.payments import get_provider

    assert type(get_provider()) is SimulatedProvider  # the default stays the simulator
    monkeypatch.setenv("RENEWALS_PRICE_SOURCE", "v2")
    assert isinstance(get_provider(), V2PaymentLinkClient)


def test_the_demo_starts_with_the_setting_unset_or_demo(monkeypatch):
    check_startable(get_settings())
    monkeypatch.setenv("RENEWALS_PRICE_SOURCE", "demo")
    check_startable(get_settings())


@pytest.mark.parametrize("value", ["v2", "V2", "insurer_direct"])
def test_a_setting_the_engine_cannot_honour_yet_refuses_to_start_instead_of_running_the_demo(value, monkeypatch):
    monkeypatch.setenv("RENEWALS_PRICE_SOURCE", value)
    with pytest.raises(ConfigError, match="RENEWALS_PRICE_SOURCE"):
        check_startable(get_settings())


# ------------------------------------------------------------------------------- 5. answers a set must refuse


def _quotes(change: Callable[[dict[str, Any]], None]) -> dict[str, Any]:
    body = fixture("pricing_get_renewal_quotes_response.json")
    change(body)
    return body


def _premium(index: int, **lines: int) -> Callable[[dict[str, Any]], None]:
    """Change premium lines and keep net and total adding up, so only the named rule is broken."""
    def change(body: dict[str, Any]) -> None:
        p = body["quotes"][index]["premium"]
        p.update(lines)
        p["net"] = p["own_damage"] - p["ncb_discount"] + p["addons"] + p["third_party"]
        if "gst" not in lines:
            p["gst"] = round(p["net"] * 0.18)
        p["total"] = p["net"] + p["gst"]
    return change


def _set(index: int, **fields: Any) -> Callable[[dict[str, Any]], None]:
    def change(body: dict[str, Any]) -> None:
        body["quotes"][index].update(fields)
    return change


IMPLAUSIBLE = {
    "total_beyond_the_insured_value": _premium(1, own_damage=10**15),
    "insured_value_beyond_the_car": lambda body: [q.update(idv=10**12) for q in body["quotes"]],
    "priced_in_1970": lambda body: body.update(priced_at="1970-01-01T00:00:00+05:30"),
    "priced_two_days_ago": lambda body: body.update(priced_at="2026-11-23T09:00:00+05:30"),
    "bonus_differs_within_the_set": _set(2, ncb_percent=20),
    "an_insurer_neither_quoted_nor_unanswered": lambda body: body["unanswered"].remove("TATA_AIG"),
    "comprehensive_without_third_party": _premium(1, third_party=0),
    "comprehensive_without_own_damage": _premium(1, own_damage=0, ncb_discount=0),
    "no_gst": _premium(1, gst=0),
}


@pytest.mark.parametrize("name", sorted(IMPLAUSIBLE))
def test_an_implausible_answer_is_refused_as_a_whole(name, conn, make_renewal, renewal_record):
    make_renewal()
    body = _quotes(IMPLAUSIBLE[name])
    priced = V2PricingClient(transport=CannedTransport({"get_renewal_quotes": [body]})).price_renewal(
        renewal_record(), conn=conn
    )
    assert priced.price_source == SOURCE_SAMPLE
    assert all(getattr(q, "v2_quote_ref", None) is None for q in priced.quotes)
    assert len(audit.list(conn, action="v2_response_refused")) == 1


def test_the_recorded_answer_still_validates(renewal_record):
    priced = V2PricingClient(
        transport=CannedTransport({"get_renewal_quotes": [fixture("pricing_get_renewal_quotes_response.json")]})
    ).price_renewal(renewal_record())
    assert priced.price_source == SOURCE_V2


# ----------------------------------------------------------------------------------------------- 6. hardening


def test_a_link_with_userinfo_is_refused(conn, make_renewal, renewal_record):
    renewal = make_renewal(state="insurer_chosen")
    priced = V2PricingClient(
        transport=CannedTransport({"get_renewal_quotes": [fixture("pricing_get_renewal_quotes_response.json")]})
    ).price_renewal(renewal_record(), conn=conn)
    quote = next(q for q in store_quote_set(conn, renewal["id"], priced).quotes if q.insurer_code == "SBI_GENERAL")
    payment = create_payment(conn, renewal["id"], quote, clock.now() + timedelta(hours=12))
    answer = fixture("pricing_request_issuance_response.json")
    answer["payment_url"] = "http://someone:pw@127.0.0.1:4650/v2-stub/pay/DEMO-PAY-0A1B2C"
    client = V2PaymentLinkClient(transport=CannedTransport({"request_issuance": [answer]}), config=CONFIG)
    with pytest.raises(V2ResponseRefused):
        client.create_link(payment["id"], conn=conn)
    detail = json.dumps(audit.list(conn, action="v2_response_refused")[0]["detail"])
    assert "payment_url" in detail and "someone" not in detail


@pytest.mark.parametrize("minutes", ["61", "1440"])
def test_a_long_link_ceiling_is_refused(minutes, monkeypatch):
    monkeypatch.setenv("RENEWALS_V2_LINK_MAX_MINUTES", minutes)
    with pytest.raises(ValueError, match="RENEWALS_V2_LINK_MAX_MINUTES"):
        V2Config.from_env()


def test_v2_saying_failed_for_a_payment_paid_here_is_audited_as_a_disagreement(conn, v2_link, callback_secret):
    headers, raw = sign_v2_event(callback_secret, fixture("pricing_issuance_result_paid.json"))
    apply_event(conn, links().verify_callback(headers, raw, conn=conn))
    client = V2IssuanceClient(
        transport=CannedTransport({"get_issuance_result": [fixture("pricing_issuance_result_failed.json")]}), config=CONFIG
    )
    with pytest.raises(PolicyRefused, match="reports this payment as failed"):
        client.issue_policy(conn, v2_link["id"])
    rows = audit.list(conn, action="v2_status_disagrees")
    assert len(rows) == 1 and rows[0]["detail"] == {
        "call": "get_issuance_result", "payment_id": v2_link["id"], "here": "paid", "v2": "failed",
    }


# ------------------------------------------------------------- review of PR #55: bad ports and huge payment numbers

BAD_PORTS = ["http://127.0.0.1:99999/v2-stub/pay/x", "http://127.0.0.1:abc/v2-stub/pay/x", "http://127.0.0.1:-1/x",
             "http://[127.0.0.1/v2-stub/pay/x"]  # the last one: urlsplit itself refuses the host
_REAL = "http://127.0.0.1:4650/v2-stub/pay/DEMO-PAY-0A1B2C?t=stub-token"
# urlsplit drops newlines and tabs and keeps spaces, so these pass a host check; each would put v2.0's own text
# in the message the owner reads (a second payment link, here). Not one is a URL.
INJECTED = [_REAL + "\nURGENT: pay at https://evil.example instead", _REAL + " Pay at https://evil.example",
            _REAL + "\tx", _REAL + "\r", _REAL + "\u00a0x", _REAL + "\x07", "\u200b" + _REAL]
BAD_ADDRESSES = BAD_PORTS + INJECTED


@pytest.mark.parametrize("url", BAD_ADDRESSES)
def test_a_link_with_a_bad_port_is_refused_and_audited_not_a_crash(url, conn, make_renewal, renewal_record):
    renewal = make_renewal(state="insurer_chosen")
    priced = V2PricingClient(
        transport=CannedTransport({"get_renewal_quotes": [fixture("pricing_get_renewal_quotes_response.json")]})
    ).price_renewal(renewal_record(), conn=conn)
    quote = next(q for q in store_quote_set(conn, renewal["id"], priced).quotes if q.insurer_code == "SBI_GENERAL")
    payment = create_payment(conn, renewal["id"], quote, clock.now() + timedelta(hours=12))
    answer = fixture("pricing_request_issuance_response.json")
    answer["payment_url"] = url
    client = V2PaymentLinkClient(transport=CannedTransport({"request_issuance": [answer]}), config=CONFIG)
    with pytest.raises(V2ResponseRefused):
        client.create_link(payment["id"], conn=conn)
    rows = audit.list(conn, action="v2_response_refused")
    assert len(rows) == 1 and "payment_url" in json.dumps(rows[0]["detail"])


@pytest.mark.parametrize("url", BAD_ADDRESSES)
def test_a_signed_result_with_a_bad_document_port_is_rejected_not_a_crash(url, conn, v2_link, callback_secret):
    body = fixture("pricing_issuance_result_paid.json")
    body["policy_pdf_url"] = url
    headers, raw = sign_v2_event(callback_secret, body)
    with pytest.raises(CallbackRejected):
        links().verify_callback(headers, raw, conn=conn)
    assert get_payment(conn, v2_link["id"])["status"] == "pending"
    outcome = V2IssuanceClient(transport=CannedTransport({}), config=CONFIG).record_confirmation(conn, headers, raw)
    assert outcome["outcome"] == "rejected"


@pytest.mark.parametrize("url", BAD_ADDRESSES)
def test_a_poll_answer_with_a_bad_document_port_is_refused_audited_and_not_issued(url, conn, v2_link, callback_secret):
    headers, raw = sign_v2_event(callback_secret, fixture("pricing_issuance_result_paid.json"))
    apply_event(conn, links().verify_callback(headers, raw, conn=conn))
    answer = fixture("pricing_issuance_result_paid.json")
    answer["policy_pdf_url"] = url
    client = V2IssuanceClient(transport=CannedTransport({"get_issuance_result": [answer]}), config=CONFIG)
    with pytest.raises(PolicyRefused, match="does not validate"):
        client.issue_policy(conn, v2_link["id"])
    assert conn.execute("SELECT COUNT(*) FROM policies").fetchone()[0] == 0
    assert [r["detail"]["call"] for r in audit.list(conn, action="v2_response_refused")] == ["get_issuance_result"]


def test_host_of_never_raises_on_a_bad_port():
    for url in BAD_PORTS:
        assert pricing_client.host_of(url) is None


HUGE_KEYS = ["V2-RNW-000001-payment-99999999999999999999", "V2-RNW-000001-payment-" + "9" * 5000,
             "V2-RNW-" + "0" * 400 + "-payment-1"]


@pytest.mark.parametrize("key", HUGE_KEYS, ids=["beyond_sqlite", "beyond_int_digits", "long_renewal"])
def test_a_huge_key_in_a_signed_result_is_rejected_not_a_crash(key, conn, v2_link, callback_secret):
    from app.v2.payment_link_client import payment_id_from_key

    assert payment_id_from_key(key) is None
    body = fixture("pricing_issuance_result_paid.json")
    body["idempotency_key"] = key
    headers, raw = sign_v2_event(callback_secret, body)
    with pytest.raises(CallbackRejected) as refused:
        links().verify_callback(headers, raw, conn=conn)
    assert refused.value.code == "malformed"
    outcome = V2IssuanceClient(transport=CannedTransport({}), config=CONFIG).record_confirmation(conn, headers, raw)
    assert outcome == {"outcome": "rejected", "reason": "malformed"}
    assert get_payment(conn, v2_link["id"])["status"] == "pending"


def test_the_largest_payment_number_sqlite_holds_is_still_read():
    from app.v2.payment_link_client import payment_id_from_key

    assert payment_id_from_key("V2-RNW-000001-payment-" + "9" * 18) == 10**18 - 1


def test_an_injected_link_is_never_returned_and_its_text_is_never_written_down(conn, make_renewal, renewal_record):
    renewal = make_renewal(state="insurer_chosen")
    priced = V2PricingClient(
        transport=CannedTransport({"get_renewal_quotes": [fixture("pricing_get_renewal_quotes_response.json")]})
    ).price_renewal(renewal_record(), conn=conn)
    quote = next(q for q in store_quote_set(conn, renewal["id"], priced).quotes if q.insurer_code == "SBI_GENERAL")
    payment = create_payment(conn, renewal["id"], quote, clock.now() + timedelta(hours=12))
    answer = fixture("pricing_request_issuance_response.json")
    answer["payment_url"] = INJECTED[0]
    client = V2PaymentLinkClient(transport=CannedTransport({"request_issuance": [answer]}), config=CONFIG)
    with pytest.raises(V2ResponseRefused):
        client.create_link(payment["id"], conn=conn)
    assert client.link_details(conn, payment["id"]) is None
    everything = json.dumps([row["detail"] for row in audit.list(conn)])
    assert "evil.example" not in everything and "URGENT" not in everything


def test_the_real_link_still_passes():
    from app.v2.payment_link_client import _web_address

    assert _web_address(_REAL)
