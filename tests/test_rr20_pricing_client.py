"""RR-20: prices from v2.0 behind the pricing interface (proposed call ``get_renewal_quotes``).

Every external system here is the local stub or a recorded synthetic fixture. No real system is called.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Callable

import pytest

from app import audit, clock
from app.quotes import catalog, pricing
from app.v2 import pricing_client
from app.v2.pricing_client import (
    SOURCE_SAMPLE,
    SOURCE_V2,
    DemoRateCard,
    V2PricingClient,
)
from app.v2.client import TransientError
from app.v2.transport_stub import CannedTransport

FIXTURES = Path(__file__).parent / "fixtures" / "v2_contract"


def fixture(name: str) -> dict[str, Any]:
    body = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    body.pop("_note", None)
    return body


def quotes_response() -> dict[str, Any]:
    return fixture("pricing_get_renewal_quotes_response.json")


def client_for(body: Any) -> tuple[V2PricingClient, CannedTransport]:
    transport = CannedTransport({"get_renewal_quotes": [body]})  # one answer, given once
    return V2PricingClient(transport=transport), transport


def refusals(conn) -> list[dict[str, Any]]:
    return audit.list(conn, action="v2_response_refused")


# --------------------------------------------------------------------------------------------- a response that validates


def test_the_recorded_response_becomes_a_quote_set_with_source_and_as_of(renewal_record):
    client, transport = client_for(quotes_response())
    priced = client.price_renewal(renewal_record())

    assert transport.calls == [("get_renewal_quotes", fixture("pricing_get_renewal_quotes_request.json"))]
    assert [q.insurer_code for q in priced.quotes] == ["HDFC_ERGO", "SBI_GENERAL", "ICICI_LOMBARD"]
    assert priced.unanswered == ["DIGIT_GENERAL", "BAJAJ_ALLIANZ", "TATA_AIG", "ROYAL_SUNDARAM", "CHOLA_MS", "NEW_INDIA", "IFFCO_TOKIO"]
    assert priced.idv == 743750 and priced.cover_type == "comprehensive"
    assert priced.addons == ["zero_dep", "roadside_assistance"]
    assert priced.price_source == SOURCE_V2
    assert priced.price_as_of == "2026-11-25T09:59:30+05:30"
    # The set is only as good as its shortest-lived price.
    assert priced.v2_valid_until == "2026-11-25T22:00:00+05:30"

    sbi = priced.quotes[1]
    assert sbi.v2_quote_ref == "V2Q-000001-SBI_GENERAL-A"
    assert sbi.price_source == SOURCE_V2 and sbi.price_as_of == "2026-11-25T09:59:30+05:30"
    assert sbi.price_valid_until == "2026-11-26T10:00:00+05:30"
    assert sbi.insurer_name == "SBI General"
    assert sbi.ncb_percent == 35
    # The bonus is a positive amount taken off, as rr-19 settled for the whole contract.
    assert (sbi.premium.own_damage, sbi.premium.ncb_discount, sbi.premium.addons) == (10500, 3675, 2850)
    assert (sbi.premium.third_party, sbi.premium.net, sbi.premium.gst, sbi.premium.total) == (3416, 13091, 2356, 15447)
    assert sbi.premium.generated is False
    assert sbi.is_current_insurer is False and priced.quotes[0].is_current_insurer is True
    assert sbi.cashless_at_dealer_workshop is False and priced.quotes[0].cashless_at_dealer_workshop is True


def test_the_extra_fields_survive_a_json_round_trip_so_the_store_keeps_them(renewal_record):
    client, _ = client_for(quotes_response())
    dumped = client.price_renewal(renewal_record()).model_dump(mode="json")
    assert dumped["price_source"] == SOURCE_V2
    assert dumped["quotes"][0]["v2_quote_ref"] == "V2Q-000001-HDFC_ERGO-A"


def test_every_insurer_unanswered_is_an_honest_empty_set(renewal_record):
    body = quotes_response()
    body["quotes"] = []
    everyone = [row["code"] for row in catalog.insurers()]
    body["unanswered"] = everyone
    client, _ = client_for(body)
    priced = client.price_renewal(renewal_record())
    assert priced.quotes == [] and priced.unanswered == everyone
    assert priced.price_source == SOURCE_V2


def test_the_request_names_what_the_owner_asked_to_price(renewal_record):
    body = quotes_response()
    body["quotes"] = []
    body["unanswered"] = []
    client, transport = client_for(body)
    client.price_renewal(renewal_record(), cover_type="comprehensive", addons=["roadside_assistance"])
    assert transport.calls[0][1] == {
        "renewal_id": "V2-RNW-000001", "cover_type": "comprehensive", "addons": ["roadside_assistance"],
    }


# ------------------------------------------------------------------------------------- a response that does not validate


def _set(path: str, value: Any) -> Callable[[dict[str, Any]], None]:
    def change(body: dict[str, Any]) -> None:
        node: Any = body
        parts = path.split(".")
        for part in parts[:-1]:
            node = node[int(part)] if part.isdigit() else node[part]
        last = parts[-1]
        if value is KeyError:
            del node[last]
        else:
            node[int(last) if last.isdigit() else last] = value
    return change


BROKEN = {
    "total_is_not_net_plus_gst": _set("quotes.1.premium.total", 99991),
    "net_is_not_the_sum_of_the_lines": _set("quotes.1.premium.net", 13090),
    "bonus_written_as_a_negative_line": _set("quotes.1.premium.ncb_discount", -3675),  # rr-19: never negative
    "money_as_text": _set("quotes.1.premium.total", "15447"),
    "money_as_a_fraction": _set("quotes.1.premium.gst", 2356.5),
    "unknown_insurer": _set("quotes.1.insurer_code", "NOT_ON_PANEL"),
    "insurer_twice": _set("quotes.2.insurer_code", "SBI_GENERAL"),
    "quote_ref_twice": _set("quotes.2.v2_quote_ref", "V2Q-000001-SBI_GENERAL-A"),
    "quote_ref_missing": _set("quotes.1.v2_quote_ref", KeyError),
    "price_already_expired": _set("quotes.1.valid_until", "2026-11-25T09:00:00+05:30"),
    "valid_until_without_offset": _set("quotes.1.valid_until", "2026-11-26T10:00:00"),
    "other_cover_type": _set("quotes.1.cover_type", "third_party"),
    "other_addons": _set("quotes.1.addons", ["zero_dep"]),
    "unknown_addon": _set("quotes.1.addons", ["zero_dep", "roadside_assistance", "gold_plating"]),
    "insured_values_differ": _set("quotes.1.idv", 700000),
    "other_renewal": _set("renewal_id", "V2-RNW-000002"),
    "priced_at_missing": _set("priced_at", KeyError),
    "priced_at_in_the_future": _set("priced_at", "2026-11-25T11:00:00+05:30"),
    "unanswered_also_quoted": _set("unanswered.0", "SBI_GENERAL"),
    "unanswered_unknown": _set("unanswered", ["NOT_ON_PANEL"]),
    "quotes_not_a_list": _set("quotes", {"HDFC_ERGO": 1}),
    "bonus_out_of_range": _set("quotes.1.ncb_percent", 140),
}


@pytest.mark.parametrize("name", sorted(BROKEN))
def test_a_response_that_does_not_validate_is_refused_audited_and_never_partly_used(name, conn, make_renewal, renewal_record):
    renewal = make_renewal()
    body = quotes_response()
    BROKEN[name](body)
    client, _ = client_for(body)

    priced = client.price_renewal(renewal_record(), conn=conn)

    # Not one v2.0 price is used: the whole set is the labelled sample rate card, as today.
    demo = pricing.price_renewal(renewal_record(), today=clock.today())
    assert [q.premium.total for q in priced.quotes] == [q.premium.total for q in demo.quotes]
    assert all(getattr(q, "v2_quote_ref", None) is None for q in priced.quotes)
    assert all(q.price_source == SOURCE_SAMPLE for q in priced.quotes)
    assert priced.price_source == SOURCE_SAMPLE and priced.fallback_reason == "v2_response_refused"

    rows = refusals(conn)
    assert len(rows) == 1
    assert rows[0]["renewal_id"] == renewal["id"] and rows[0]["actor"] == "v2_adapter"
    assert rows[0]["detail"]["call"] == "get_renewal_quotes"
    assert rows[0]["detail"]["problems"]


def test_the_refusal_names_the_field_and_never_repeats_its_value(conn, make_renewal, renewal_record):
    make_renewal()
    body = quotes_response()
    body["quotes"][1]["premium"]["total"] = 99991
    client, _ = client_for(body)
    client.price_renewal(renewal_record(), conn=conn)
    detail = json.dumps(refusals(conn)[0]["detail"])
    assert "quotes.1.premium.total" in detail
    assert "99991" not in detail


@pytest.mark.parametrize("body", [None, [], "quotes", 42])
def test_a_body_that_is_not_an_object_is_refused(body, conn, make_renewal, renewal_record):
    make_renewal()
    client, _ = client_for(body)
    priced = client.price_renewal(renewal_record(), conn=conn)
    assert priced.price_source == SOURCE_SAMPLE
    assert len(refusals(conn)) == 1


# ----------------------------------------------------------------------------------------------- v2.0 down: fall back


def test_with_v2_down_the_sample_rate_card_is_used_and_labelled_as_such(conn, make_renewal, renewal_record):
    renewal = make_renewal()
    transport = CannedTransport({"get_renewal_quotes": TransientError("v2.0 did not answer (simulated)")})
    priced = V2PricingClient(transport=transport).price_renewal(renewal_record(), conn=conn)

    demo = pricing.price_renewal(renewal_record(), today=clock.today())
    assert [(q.insurer_code, q.premium.total) for q in priced.quotes] == [
        (q.insurer_code, q.premium.total) for q in demo.quotes
    ]
    assert priced.price_source == SOURCE_SAMPLE and priced.fallback_reason == "v2_unavailable"
    assert priced.price_as_of is None  # the sample card has no date; none is made up
    rows = audit.list(conn, action="v2_unavailable")
    assert [(r["renewal_id"], r["detail"]["call"]) for r in rows] == [(renewal["id"], "get_renewal_quotes")]


def test_without_a_connection_a_refusal_is_still_not_used(renewal_record):
    body = quotes_response()
    body["quotes"][0]["premium"]["total"] = 1
    client, _ = client_for(body)
    priced = client.price_renewal(renewal_record())
    assert priced.price_source == SOURCE_SAMPLE
    assert client.last_outcome == {"call": "get_renewal_quotes", "outcome": "v2_response_refused"}


# -------------------------------------------------------------------------------------------- the demo path is unchanged


def test_the_demo_rate_card_gives_exactly_what_the_demo_gives_today(renewal_record):
    record = renewal_record()
    ours = DemoRateCard().price_renewal(record, today=clock.today())
    today = pricing.price_renewal(record, today=clock.today())
    assert ours.model_dump(mode="json") == today.model_dump(mode="json")
    assert "price_source" not in ours.model_dump(mode="json")


def test_the_pricing_factory_defaults_to_the_demo_rate_card(monkeypatch):
    assert isinstance(pricing_client.get_pricer(), DemoRateCard)
    monkeypatch.setenv("RENEWALS_PRICE_SOURCE", "v2")
    assert isinstance(pricing_client.get_pricer(), V2PricingClient)
    monkeypatch.setenv("RENEWALS_PRICE_SOURCE", "insurer_direct")
    with pytest.raises(ValueError, match="RENEWALS_PRICE_SOURCE"):
        pricing_client.get_pricer()


def test_the_recorded_fixture_is_left_untouched_by_the_client(renewal_record):
    body = quotes_response()
    before = copy.deepcopy(body)
    client_for(body)[0].price_renewal(renewal_record())
    assert body == before
