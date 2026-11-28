"""RR-20: the three v2.0 clients over HTTP against the local contract stub (127.0.0.1, ports 4650-4699).

No real system is called. The stub prices with the sample rate card and is labelled as a stub.
"""

from __future__ import annotations

import secrets
import socket
from datetime import timedelta

import pytest

from app import audit, clock
from app.payments.service import apply_event, create_payment, get_payment
from app.policy.issue import PolicyRefused
from app.v2.issuance_client import V2IssuanceClient
from app.v2.payment_link_client import V2PaymentLinkClient
from app.v2.pricing_client import (
    SOURCE_SAMPLE,
    SOURCE_V2,
    V2Config,
    V2PricingClient,
    V2ResponseRefused,
    transport_for,
)
from app.v2.client import HttpTransport, PermanentError, TransientError
from app.v2.transport_stub import STUB_PORTS, ProposedCallsServer, ProposedCallsStub, sign_v2_event, store_quote_set


def _free_port_in_range() -> int:
    for port in STUB_PORTS:
        with socket.socket() as probe:
            try:
                probe.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    pytest.skip("No free port in 4650-4699 on this machine.")


@pytest.fixture
def callback_secret(monkeypatch) -> str:
    value = secrets.token_hex(16)
    monkeypatch.setenv("RENEWALS_V2_WEBHOOK_SECRET", value)
    return value


@pytest.fixture
def served(renewal_record):
    stub = ProposedCallsStub(records=[renewal_record()])
    server = ProposedCallsServer(stub)
    server.start()
    try:
        yield stub, V2Config(base_url=server.base_url, timeout_seconds=2.0, link_max_minutes=30)
    finally:
        server.stop()


def test_the_stub_binds_only_loopback_and_only_its_port_range(renewal_record):
    with pytest.raises(ValueError, match="4650-4699"):
        ProposedCallsServer(ProposedCallsStub(records=[]), port=4300)  # never the founder's demo
    with pytest.raises(ValueError, match="4650-4699"):
        ProposedCallsServer(ProposedCallsStub(records=[]), port=8080)
    server = ProposedCallsServer(ProposedCallsStub(records=[renewal_record()]))
    server.start()
    try:
        host, port = server.address
        assert host == "127.0.0.1" and port in STUB_PORTS
    finally:
        server.stop()


def test_the_whole_journey_over_http(conn, make_renewal, renewal_record, served, callback_secret):
    stub, config = served
    transport = transport_for(config)
    renewal = make_renewal(state="insurer_chosen")

    # 1. Prices, with a source and an as-of time.
    priced = V2PricingClient(transport=transport, config=config).price_renewal(renewal_record(), conn=conn)
    assert priced.price_source == SOURCE_V2 and priced.price_as_of == clock.iso(clock.now().replace(microsecond=0))
    assert priced.quotes and all(q.v2_quote_ref for q in priced.quotes)
    again = V2PricingClient(transport=transport, config=config).price_renewal(renewal_record(), conn=conn)
    assert [q.v2_quote_ref for q in again.quotes] == [q.v2_quote_ref for q in priced.quotes]  # a read; repeatable

    # 2. The owner confirms one; v2.0 gives its payment link, with the amount and a short expiry.
    stored = store_quote_set(conn, renewal["id"], priced)
    quote = stored.quotes[0]
    payment = create_payment(conn, renewal["id"], quote, clock.now() + timedelta(hours=12))
    links = V2PaymentLinkClient(transport=transport, config=config)
    url = links.create_link(payment["id"], conn=conn)
    assert url.startswith(config.base_url + "/v2-stub/pay/")
    assert links.create_link(payment["id"], conn=conn) == url  # the same key gives the same link
    assert len(stub.issuances) == 1
    detail = links.link_details(conn, payment["id"])
    assert detail["amount"] == payment["amount"] == quote.premium.total

    # 3. Before the owner pays, nothing is issued.
    issuer = V2IssuanceClient(transport=transport, config=config)
    with pytest.raises(PolicyRefused, match="only for a payment that is paid"):
        issuer.issue_policy(conn, payment["id"])

    # 4. The owner pays on v2.0's page; v2.0's signed result says paid, but no policy yet: nothing is recorded.
    paid_only = stub.complete(detail["payment_ref"], "paid", issue=False)
    headers, raw = sign_v2_event(callback_secret, paid_only)
    assert apply_event(conn, links.verify_callback(headers, raw))["outcome"] == "applied"
    assert get_payment(conn, payment["id"])["status"] == "paid"
    with pytest.raises(PolicyRefused, match="v2.0 has not confirmed"):
        issuer.issue_policy(conn, payment["id"])
    assert conn.execute("SELECT COUNT(*) FROM policies").fetchone()[0] == 0

    # 5. v2.0 issues; polled again, its confirmation names the policy, and only then is it recorded.
    issued = stub.complete(detail["payment_ref"], "paid")
    policy = issuer.issue_policy(conn, payment["id"])
    assert policy["policy_number"] == issued["policy_number"] and policy["issued_by"] == "v2.0"
    assert policy["policy_pdf_url"].startswith(config.base_url + "/v2-stub/policies/")
    assert audit.list(conn, action="v2_response_refused") == []


def test_with_the_stub_down_prices_fall_back_and_nothing_false_is_said(conn, make_renewal, renewal_record):
    port = _free_port_in_range()  # nothing listens here
    config = V2Config(base_url=f"http://127.0.0.1:{port}", timeout_seconds=0.5, link_max_minutes=30)
    transport = transport_for(config)
    make_renewal()
    priced = V2PricingClient(transport=transport, config=config).price_renewal(renewal_record(), conn=conn)
    assert priced.price_source == SOURCE_SAMPLE and priced.fallback_reason == "v2_unavailable"
    assert all(q.price_source == SOURCE_SAMPLE and getattr(q, "v2_quote_ref", None) is None for q in priced.quotes)
    assert "did not answer" in audit.list(conn, action="v2_unavailable")[0]["detail"]["reason"]


def test_a_server_error_is_unavailable_and_a_non_json_body_is_refused(conn, renewal_record, served):
    stub, config = served
    transport = transport_for(config)
    stub.fail_next = (503, b'{"error": "busy"}')
    with pytest.raises(TransientError, match="503"):
        transport.call("get_renewal_quotes", {"renewal_id": "V2-RNW-000001", "cover_type": "comprehensive", "addons": []})
    stub.fail_next = (200, b"<html>not json</html>")
    with pytest.raises(V2ResponseRefused):
        transport.call("get_renewal_quotes", {"renewal_id": "V2-RNW-000001", "cover_type": "comprehensive", "addons": []})


def test_an_unknown_renewal_is_a_refusal_the_stub_explains(served):
    _, config = served
    with pytest.raises(PermanentError, match="HTTP 404"):
        transport_for(config).call("get_renewal_quotes", {"renewal_id": "V2-RNW-999999", "cover_type": "comprehensive", "addons": []})


@pytest.mark.parametrize("url", ["https://v2.example.com", "http://10.0.0.5:4650", "ftp://127.0.0.1:4650", "127.0.0.1:4650"])
def test_only_a_loopback_v2_address_is_accepted_in_this_build(url, monkeypatch):
    monkeypatch.setenv("RENEWALS_V2_BASE_URL", url)
    with pytest.raises(ValueError, match="RENEWALS_V2_BASE_URL"):
        V2Config.from_env()


def test_v2_selected_without_an_address_falls_back_to_the_sample_card(conn, make_renewal, renewal_record, monkeypatch):
    from app.v2.pricing_client import get_pricer

    monkeypatch.setenv("RENEWALS_PRICE_SOURCE", "v2")
    make_renewal()
    priced = get_pricer().price_renewal(renewal_record(), conn=conn)
    assert priced.price_source == SOURCE_SAMPLE
    assert "not configured" in audit.list(conn, action="v2_unavailable")[0]["detail"]["reason"]


def test_the_settings_come_from_variable_names_with_placeholder_defaults(monkeypatch):
    monkeypatch.setenv("RENEWALS_V2_BASE_URL", "http://127.0.0.1:4651/")
    monkeypatch.setenv("RENEWALS_V2_TIMEOUT_SECONDS", "3")
    monkeypatch.setenv("RENEWALS_V2_LINK_MAX_MINUTES", "20")
    config = V2Config.from_env()
    assert (config.base_url, config.timeout_seconds, config.link_max_minutes) == ("http://127.0.0.1:4651", 3.0, 20)
    monkeypatch.setenv("RENEWALS_V2_LINK_MAX_MINUTES", "0")
    with pytest.raises(ValueError, match="RENEWALS_V2_LINK_MAX_MINUTES"):
        V2Config.from_env()


def test_the_contract_document_names_every_setting_and_lists_the_open_items():
    from pathlib import Path

    from app.v2 import pricing_client

    text = (Path(__file__).resolve().parent.parent / "docs" / "v2-adapter-contract.md").read_text(encoding="utf-8")
    section = text.split("the two proposed calls (built, off by default)", 1)[1]
    for name in (pricing_client.PRICE_SOURCE_ENV, pricing_client.BASE_URL_ENV, pricing_client.TOKEN_ENV,
                 pricing_client.TIMEOUT_ENV, pricing_client.LINK_MAX_MINUTES_ENV, pricing_client.CALLBACK_SECRET_ENV,
                 "RENEWALS_V2_WEBHOOK_SECRET"):
        assert f"`{name}`" in section, name
    assert "### Open items for the broker's technology team" in section
    assert "get_issuance_result" in section and "Proposed, not in this demo" in section
    assert "### Wiring into the product: what is still needed" in section
    for hook in ("app/payments/__init__.py:get_provider", "app/config.py:check_startable", "app/quotes/store.py",
                 "app/engine/handlers.py:confirm_pay", "app/engine/conversation.py:_on_paid", "app/api/pay.py"):
        assert hook in section, hook
    for assumption in ("ncb_discount", "HMAC-SHA256", "30 minutes", "get_issuance_result(renewal_id, payment_ref)",
                       "same host as the calls", "<renewal_id>-payment-<n>"):
        assert assumption in section.split("### Open items for the broker's technology team", 1)[1], assumption
