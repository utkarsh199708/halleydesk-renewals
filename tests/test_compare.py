"""Order, shortlist, comparison and price-change tests (RR-03). No key, no network."""

from __future__ import annotations

import inspect
from datetime import date

import pytest

from app.quotes import catalog, compare, pricing

TODAY = date(2026, 11, 25)
FORBIDDEN_WORDS = ("commission", "payout", "sort", "rank", "weight", "bonus_points")


@pytest.fixture
def rohan(renewal_record):
    return renewal_record()


@pytest.fixture
def rohan_set(rohan):
    return pricing.price_renewal(rohan, today=TODAY)


@pytest.fixture
def defender(renewal_record):
    return renewal_record(
        policy={"insurer_code": "ICICI_LOMBARD", "idv": 11475000, "ncb_percent": 20,
                "addons": ["zero_dep", "roadside_assistance", "engine_protect"]},
        vehicle={"make": "Land Rover", "model": "Defender", "fuel": "Diesel", "cubic_capacity": 2997,
                 "manufacture_year": 2024, "ex_showroom_price": 13500000},
        dealer={"dealer_code": "DLR-L03", "brand_tier": "luxury"},
    )


def codes(quotes):
    return [q.insurer_code for q in quotes]


def option(result, code):
    return next(o for o in result["options"] if o["insurer_code"] == code)


# ---------------------------------------------------------------- order and shortlist


def test_order_puts_the_current_insurer_first_then_lowest_premium(rohan_set):
    ordered = compare.order(rohan_set, "HDFC_ERGO")
    assert ordered[0].insurer_code == "HDFC_ERGO"
    rest = [q.premium.total for q in ordered[1:]]
    assert rest == sorted(rest) and len(ordered) == 10


def test_shortlist_is_current_plus_three_lowest(rohan_set):
    chosen = compare.shortlist(rohan_set, "HDFC_ERGO")
    assert codes(chosen) == ["HDFC_ERGO", "SBI_GENERAL", "BAJAJ_ALLIANZ", "NEW_INDIA"]


def test_shortlist_when_current_is_already_among_the_lowest(rohan_set):
    # SBI General is both the current insurer and the lowest: it is shown once, then the three lowest of the rest.
    assert codes(compare.shortlist(rohan_set, "SBI_GENERAL")) == ["SBI_GENERAL", "BAJAJ_ALLIANZ", "NEW_INDIA", "CHOLA_MS"]


def test_shortlist_also_appends_one_insurer_once(rohan_set):
    chosen = compare.shortlist(rohan_set, "HDFC_ERGO", also="TATA_AIG")
    assert codes(chosen) == ["HDFC_ERGO", "SBI_GENERAL", "BAJAJ_ALLIANZ", "NEW_INDIA", "TATA_AIG"]
    assert codes(compare.shortlist(rohan_set, "HDFC_ERGO", also="SBI_GENERAL")) == codes(compare.shortlist(rohan_set, "HDFC_ERGO"))
    assert codes(compare.shortlist(rohan_set, "HDFC_ERGO", also="tata aig")) == codes(chosen)
    assert codes(compare.shortlist(rohan_set, "HDFC_ERGO", also="nobody")) == codes(compare.shortlist(rohan_set, "HDFC_ERGO"))


def test_shortlist_leaves_out_an_insurer_that_gave_no_price(defender):
    quote_set = pricing.price_renewal(defender, today=TODAY)
    assert "DIGIT_GENERAL" in quote_set.unanswered
    assert "DIGIT_GENERAL" not in codes(compare.shortlist(quote_set, "ICICI_LOMBARD", also="DIGIT_GENERAL"))


def test_shortlist_when_the_current_insurer_is_missing(defender):
    quote_set = pricing.price_renewal(defender, today=TODAY)
    chosen = compare.shortlist(quote_set, "DIGIT_GENERAL")
    assert len(chosen) == 3 and "DIGIT_GENERAL" not in codes(chosen)


@pytest.mark.parametrize("function", [compare.shortlist, compare.order, compare.compare, compare.help_me_choose,
                                      compare.explain_price_change])
def test_no_function_takes_a_commission_or_payout_input(function):
    for name in inspect.signature(function).parameters:
        assert not any(word in name.lower() for word in FORBIDDEN_WORDS), (function.__name__, name)


def test_signatures_are_the_ones_in_the_design():
    assert list(inspect.signature(compare.shortlist).parameters) == ["quote_set", "current_insurer_code", "also"]
    assert list(inspect.signature(compare.order).parameters) == ["quote_set", "current_insurer_code"]
    assert list(inspect.signature(compare.compare).parameters) == ["quote_set", "record", "insurer_codes"]


def test_order_and_shortlist_ignore_everything_but_premium_and_current_insurer(rohan_set):
    shuffled = rohan_set.model_copy(update={"quotes": list(reversed(rohan_set.quotes))})
    assert codes(compare.shortlist(shuffled, "HDFC_ERGO")) == codes(compare.shortlist(rohan_set, "HDFC_ERGO"))
    assert codes(compare.order(shuffled, "HDFC_ERGO")) == codes(compare.order(rohan_set, "HDFC_ERGO"))


# ---------------------------------------------------------------- compare


def test_cashless_fact_follows_the_dealer_list(rohan, rohan_set):
    result = compare.compare(rohan_set, rohan, ["HDFC_ERGO", "SBI_GENERAL", "BAJAJ_ALLIANZ", "NEW_INDIA"])
    assert option(result, "HDFC_ERGO")["cashless_at_dealer_workshop"] is True
    assert option(result, "BAJAJ_ALLIANZ")["cashless_at_dealer_workshop"] is True
    assert option(result, "SBI_GENERAL")["cashless_at_dealer_workshop"] is False
    assert option(result, "NEW_INDIA")["cashless_at_dealer_workshop"] is False
    assert "cashless at your dealer's workshop" in option(result, "HDFC_ERGO")["labels"]
    assert "cashless at your dealer's workshop" not in option(result, "SBI_GENERAL")["labels"]
    assert [o["insurer_code"] for o in result["options"]] == ["HDFC_ERGO", "SBI_GENERAL", "BAJAJ_ALLIANZ", "NEW_INDIA"]


def test_cashless_fact_is_absent_when_the_dealer_has_no_list(renewal_record):
    record = renewal_record()
    del record["dealer"]["workshop_cashless_insurers"]
    quote_set = pricing.price_renewal(record, today=TODAY)
    result = compare.compare(quote_set, record)
    assert all("cashless_at_dealer_workshop" not in o for o in result["options"])
    assert all("cashless at your dealer's workshop" not in o["labels"] for o in result["options"])
    assert result["workshop_list_known"] is False
    assert "cashless_at_dealer_workshop" not in compare.help_me_choose(quote_set, record)


def test_labels_are_computed_facts_only(rohan, rohan_set):
    result = compare.compare(rohan_set, rohan)
    allowed = {"lowest premium", "your current insurer", "cashless at your dealer's workshop",
               "highest share of claims paid", "largest garage network"}
    for item in result["options"]:
        assert set(item["labels"]) <= allowed
    assert "lowest premium" in option(result, "SBI_GENERAL")["labels"]
    assert "your current insurer" in option(result, "HDFC_ERGO")["labels"]
    assert "highest share of claims paid" in option(result, "HDFC_ERGO")["labels"]  # 99.5 in the sample panel
    assert "largest garage network" in option(result, "SBI_GENERAL")["labels"]  # 16,000 in the sample panel
    text = repr(result).lower()
    for banned in ("best", "recommended", "top pick", "should buy"):
        assert banned not in text


def test_differences_against_the_lowest_and_the_current_insurer(rohan, rohan_set):
    result = compare.compare(rohan_set, rohan, ["HDFC_ERGO", "SBI_GENERAL"])
    hdfc, sbi = option(result, "HDFC_ERGO"), option(result, "SBI_GENERAL")
    assert (hdfc["premium"], sbi["premium"]) == (15508, 14948)
    assert (sbi["difference_vs_lowest"], hdfc["difference_vs_lowest"]) == (0, 560)
    assert (sbi["difference_vs_current"], hdfc["difference_vs_current"]) == (-560, 0)
    assert result["lowest_premium"] == 14948


def test_a_set_with_unanswered_insurers_uses_the_longer_label(defender):
    quote_set = pricing.price_renewal(defender, today=TODAY)
    result = compare.compare(quote_set, defender)
    assert (result["answered"], result["panel_size"]) == (8, 10)
    assert result["unanswered"] == ["Digit General", "IFFCO Tokio"]
    assert result["lowest_label"] == "lowest of the insurers that answered"
    lowest = [o for o in result["options"] if result["lowest_label"] in o["labels"]]
    assert len(lowest) == 1 and lowest[0]["premium"] == result["lowest_premium"]
    assert not any("lowest premium" in o["labels"] for o in result["options"])


def test_a_full_panel_uses_the_plain_label(rohan, rohan_set):
    assert compare.compare(rohan_set, rohan)["lowest_label"] == "lowest premium"


def test_service_figure_labels(rohan, rohan_set, monkeypatch):
    sample = option(compare.compare(rohan_set, rohan), "HDFC_ERGO")
    assert sample["claims_paid"] == {"value": 99.5, "label": "sample figure"}
    assert sample["garages"] == {"value": 6800, "label": "sample figure"}

    rows = tuple({**row, "claims_paid": {"value": row["claims_paid"]["value"], "source": "IRDAI annual report",
                                         "as_of": "2025-03-31"}} for row in catalog.insurers())
    monkeypatch.setattr(catalog, "_panel", lambda: rows)
    sourced = pricing.price_renewal(rohan, today=TODAY)
    item = option(compare.compare(sourced, rohan), "HDFC_ERGO")
    assert item["claims_paid"]["label"] == "Source: IRDAI annual report, 2025"
    assert item["garages"]["label"] == "sample figure"


def test_a_source_without_a_date_is_still_a_sample_figure(rohan, monkeypatch):
    rows = tuple({**row, "claims_paid": {"value": 90.0, "source": "Someone", "as_of": None}} for row in catalog.insurers())
    monkeypatch.setattr(catalog, "_panel", lambda: rows)
    item = option(compare.compare(pricing.price_renewal(rohan, today=TODAY), rohan), "SBI_GENERAL")
    assert item["claims_paid"]["label"] == "sample figure"


def test_hiding_service_facts_keeps_the_workshop_fact(rohan, rohan_set, monkeypatch):
    monkeypatch.setenv("RENEWALS_SHOW_SERVICE_FACTS", "false")
    result = compare.compare(rohan_set, rohan)
    for item in result["options"]:
        assert "claims_paid" not in item and "garages" not in item
        assert "highest share of claims paid" not in item["labels"] and "largest garage network" not in item["labels"]
        assert isinstance(item["cashless_at_dealer_workshop"], bool)
    assert option(result, "HDFC_ERGO")["cashless_at_dealer_workshop"] is True
    card = compare.help_me_choose(rohan_set, rohan)
    assert "highest_claims_paid" not in card and "cashless_at_dealer_workshop" in card


def test_compare_names_only_insurers_that_answered(defender):
    quote_set = pricing.price_renewal(defender, today=TODAY)
    result = compare.compare(quote_set, defender, ["ICICI_LOMBARD", "DIGIT_GENERAL", "SBI_GENERAL", "ICICI_LOMBARD"])
    assert [o["insurer_code"] for o in result["options"]] == ["ICICI_LOMBARD", "SBI_GENERAL"]


# ---------------------------------------------------------------- help me choose


def test_help_me_choose_is_four_facts_and_one_closing_line(rohan, rohan_set):
    card = compare.help_me_choose(rohan_set, rohan)
    assert card["lowest_premium"]["insurer_code"] == "SBI_GENERAL" and card["lowest_premium"]["premium"] == 14948
    assert card["lowest_premium"]["label"] == "lowest premium"
    assert [i["insurer_code"] for i in card["cashless_at_dealer_workshop"]["insurers"]] == [
        "BAJAJ_ALLIANZ", "HDFC_ERGO", "TATA_AIG", "ROYAL_SUNDARAM", "ICICI_LOMBARD"]
    assert card["highest_claims_paid"]["insurer_code"] == "HDFC_ERGO" and card["highest_claims_paid"]["value"] == 99.5
    assert card["current_insurer"] == {"insurer_code": "HDFC_ERGO", "insurer_name": "HDFC ERGO", "answered": True, "premium": 15508}
    assert card["closing"] == "The choice is yours."


def test_help_me_choose_for_a_set_with_unanswered(defender):
    card = compare.help_me_choose(pricing.price_renewal(defender, today=TODAY), defender)
    assert card["lowest_premium"]["label"] == "lowest of the insurers that answered"
    assert (card["answered"], card["panel_size"]) == (8, 10)


# ---------------------------------------------------------------- price change


def sum_of_changes(result):
    return sum(line["change"] for line in result["lines"])


def test_price_change_without_a_stored_breakdown_is_generated(rohan, rohan_set):
    result = compare.explain_price_change(rohan, rohan_set)
    assert result["available"] is True and result["generated"] is True
    current = next(q for q in rohan_set.quotes if q.is_current_insurer)
    last_year = pricing.price_previous_term(rohan)
    assert result["new_total"] == current.premium.total and result["previous_total"] == last_year.total
    assert result["difference"] == current.premium.total - last_year.total
    assert sum_of_changes(result) == result["difference"]
    assert [line["key"] for line in result["lines"]] == ["own_damage", "ncb_discount", "addons", "third_party", "gst"]
    assert (result["previous_ncb_percent"], result["new_ncb_percent"]) == (25, 35)


def test_price_change_with_a_stored_breakdown_uses_it(renewal_record):
    stored = {"own_damage": 14000, "ncb_discount": 3500, "addons": 2800, "third_party": 3416, "gst": 3000}
    record = renewal_record(policy={"premium_breakdown": stored, "premium_total": 19716})
    quote_set = pricing.price_renewal(record, today=TODAY)
    result = compare.explain_price_change(record, quote_set)
    assert result["generated"] is False
    assert result["previous_total"] == 19716
    current = next(q for q in quote_set.quotes if q.is_current_insurer)
    assert result["difference"] == current.premium.total - 19716
    assert sum_of_changes(result) == result["difference"]


def test_price_change_for_an_older_claim_year_adds_up(renewal_record):
    record = renewal_record(policy={"claims_in_term": 1, "ncb_percent": 35})
    quote_set = pricing.price_renewal(record, today=TODAY)
    result = compare.explain_price_change(record, quote_set)
    assert sum_of_changes(result) == result["difference"]
    bonus = next(line for line in result["lines"] if line["key"] == "ncb_discount")
    assert bonus["new"] == 0 and bonus["previous"] < 0 and bonus["change"] > 0  # losing the bonus raises the price


def test_price_change_with_inconsistent_stored_figures_is_estimated_instead(renewal_record):
    stored = {"own_damage": 14000, "ncb_discount": 3500, "addons": 2800, "third_party": 3416, "gst": 3000, "total": 1, "net": 5}
    record = renewal_record(policy={"premium_breakdown": stored})
    result = compare.explain_price_change(record, pricing.price_renewal(record, today=TODAY))
    assert result["generated"] is True and sum_of_changes(result) == result["difference"]


def test_price_change_not_available(renewal_record, defender):
    record = renewal_record(policy={"insurer_code": "NOT_ON_PANEL"})
    result = compare.explain_price_change(record, pricing.price_renewal(record, today=TODAY))
    assert result["available"] is False and "lines" not in result
    # The current insurer returned no price this year.
    defender["policy"]["insurer_code"] = "DIGIT_GENERAL"
    gap = compare.explain_price_change(defender, pricing.price_renewal(defender, today=TODAY))
    assert gap["available"] is False
