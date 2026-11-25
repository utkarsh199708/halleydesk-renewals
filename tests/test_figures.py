"""Figure extraction and the figure ledger (app/ai/figures.py; PRD 4.1 rule 1, 11.6, FR-18)."""

from __future__ import annotations

import pytest

from app.ai import figures
from app.ai.figures import Ledger, extract_figures, match
from app.ai.render import inr
from app.ai.tools import ToolBox


def _values(text: str) -> list[tuple[str, object]]:
    return [(f.kind, f.value) for f in extract_figures(text)]


@pytest.mark.parametrize("text, expected", [
    ("Rs 21,137", [("amount", 21137.0)]),
    ("₹21,137", [("amount", 21137.0)]),
    ("Rs. 21,137/-", [("amount", 21137.0)]),
    ("INR 21137", [("amount", 21137.0)]),
    ("21137", [("number", 21137.0)]),
    ("21,137 rupees", [("amount", 21137.0)]),
    ("₹7,50,000", [("amount", 750000.0)]),
    ("9.75 lakh", [("amount", 975000.0)]),
    ("Rs 9.75 lakh", [("amount", 975000.0)]),
    ("1.2 crore", [("amount", 12000000.0)]),
    ("35%", [("percent", 35.0)]),
    ("99.5 percent", [("percent", 99.5)]),
    ("25 Dec 2026", [("date", "2026-12-25")]),
    ("25th December 2026", [("date", "2026-12-25")]),
    ("Dec 25, 2026", [("date", "2026-12-25")]),
    ("2026-12-25", [("date", "2026-12-25")]),
    ("25/12/2026", [("date", "2026-12-25")]),
    ("26 Dec", [("date", "--12-26")]),
    ("March 2026", [("month", "2026-03")]),
    ("11:59 pm", [("time", "23:59")]),
])
def test_extract_reads_indian_amounts_percentages_and_dates(text, expected) -> None:
    assert _values(text) == expected


def test_identifiers_and_list_markers_are_not_figures() -> None:
    text = ("1. HDFC ERGO for DL3CAB1234\n2. Reference DEMO-PAY-7F3A21, policy DEMO-SBI_GENERAL-2026-000123\n"
            "3) SBI General: ₹14,210")
    assert _values(text) == [("amount", 14210.0)]


def test_several_figures_in_one_sentence_keep_their_order() -> None:
    found = extract_figures("SBI General costs ₹1,050 less than HDFC ERGO (₹15,260), held until 2 Dec 2026, NCB 35%.")
    assert [f.text for f in found] == ["₹1,050", "₹15,260", "2 Dec 2026", "35%"]


def test_an_approximate_figure_is_marked() -> None:
    marked = {f.text: f.approximate for f in extract_figures("about Rs 1,000, nearly ₹500, roughly 20% and exactly ₹15,260")}
    assert marked == {"Rs 1,000": True, "₹500": True, "20%": True, "₹15,260": False}


# ------------------------------------------------------------------------------------------------ the ledger


QUOTES = {
    "quotes": [
        {"insurer_name": "HDFC ERGO", "premium": 15260, "breakdown": {"own_damage": 9000, "gst": 2328}},
        {"insurer_name": "SBI General", "premium": 14210, "breakdown": {"own_damage": 8100, "gst": 2168}},
    ],
    "idv": 750000,
    "ncb_percent": 35,
    "period_start": "2026-12-26",
    "price_held_until": "2026-12-02T23:59:00+05:30",
}


def test_premiums_and_the_difference_of_two_premiums_are_supported() -> None:
    ledger = Ledger([{"name": "get_quotes", "input": {}, "result": QUOTES}])
    text = ("SBI General is ₹14,210 and HDFC ERGO ₹15,260, so SBI General costs ₹1,050 less. Insured value 7.5 lakh, "
            "bonus 35%, cover from 26 Dec 2026, price held until 11:59 pm on 2 Dec 2026.")
    result = match(text, ledger)
    assert result.unsupported == []
    by_figure = {s["figure"]: s for s in result.sources}
    assert by_figure["₹14,210"] == {"figure": "₹14,210", "tool": "get_quotes", "field": "quotes[1].premium"}
    assert by_figure["₹1,050"]["tool"] == "get_quotes"
    assert "-" in by_figure["₹1,050"]["field"] or "+" in by_figure["₹1,050"]["field"]
    assert by_figure["7.5 lakh"]["field"] == "idv"


def test_a_sum_of_two_amounts_is_supported() -> None:
    ledger = Ledger([("get_quotes", QUOTES)])
    assert match("Own damage and GST come to ₹11,328.", ledger).unsupported == []


def test_an_invented_amount_is_unsupported() -> None:
    ledger = Ledger([("get_quotes", QUOTES)])
    result = match("SBI General is ₹13,999 for the same cover.", ledger)
    assert result.unsupported == ["₹13,999"]


def test_a_rounded_amount_is_unsupported() -> None:
    ledger = Ledger([("compare_quotes", {"options": [{"premium": 15260}, {"premium": 14210}], "difference": 1050})])
    assert match("SBI General costs about Rs 1,000 less.", ledger).unsupported == ["Rs 1,000"]
    assert match("SBI General costs Rs 1,000 less.", ledger).unsupported == ["Rs 1,000"]
    assert match("SBI General costs Rs 1,050 less.", ledger).unsupported == []
    assert match("SBI General costs about Rs 1,050 less.", ledger).unsupported == ["Rs 1,050"]


def test_a_percentage_the_tools_did_not_return_is_unsupported() -> None:
    ledger = Ledger([("get_quotes", QUOTES)])
    assert match("That is 7% cheaper.", ledger).unsupported == ["7%"]


def test_a_wrong_date_is_unsupported() -> None:
    ledger = Ledger([("get_quotes", QUOTES)])
    assert match("Cover starts on 27 Dec 2026.", ledger).unsupported == ["27 Dec 2026"]


def test_the_allow_list_covers_fixed_service_facts() -> None:
    ledger = Ledger([])
    result = match("A person replies within 24 hours, 9:30 am to 6:30 pm.", ledger)
    assert result.unsupported == []
    assert all(s["tool"] == "allow-list" for s in result.sources)
    assert match("A person replies within 48 hours.", ledger).unsupported == ["48"]


def test_numbers_inside_tool_text_count_and_identifiers_do_not() -> None:
    ledger = Ledger([("explain_term", {"text": "Renew within 90 days to keep the bonus.", "registration_number": "DL3CAB1234",
                                       "policy_number": "DEMO-HDFC_ERGO-2025-100101"})])
    assert match("You have 90 days.", ledger).unsupported == []
    assert match("Policy 100101.", ledger).unsupported == ["100101"]


def test_a_negative_difference_supports_the_plain_amount() -> None:
    ledger = Ledger([("explain_price_change", {"difference": -3221, "last_claim_month": "2026-03"})])
    assert match("It is ₹3,221 lower than last year, after the claim in March 2026.", ledger).unsupported == []


def test_a_reply_without_figures_has_no_sources() -> None:
    assert match("The choice is yours.", Ledger([("get_quotes", QUOTES)])) == figures.Match([], [])


# ------------------------------------------------------------------------------------------------ with the real tools


def test_figures_from_the_real_tools_ground_a_comparison(conn, make_renewal) -> None:
    renewal = make_renewal()
    box = ToolBox(conn, renewal["id"])
    facts = box.call("compare_quotes", {"insurers": ["SBI General", "HDFC ERGO"]})
    sbi, hdfc = facts["options"]
    ledger = Ledger(box.calls)
    text = (f"SBI General is {inr(sbi['premium'])} and HDFC ERGO is {inr(hdfc['premium'])}; the gap is "
            f"{inr(hdfc['premium'] - sbi['premium'])}. Insured value {inr(facts['idv'])}.")
    assert match(text, ledger).unsupported == []
    invented = inr(sbi["premium"] - 1)
    assert match(f"SBI General is {invented}.", ledger).unsupported == [invented]


# ------------------------------------------------------------------------------------------------ kinds of figure


def test_the_ledger_knows_money_from_percentages_from_counts() -> None:
    ledger = Ledger([("get_quotes", {
        "answered": 10, "idv": 750000, "ncb_percent": 35,
        "quotes": [{"premium": 15260, "claims_paid": {"value": 99.5}, "garages": {"value": 6800},
                    "difference_vs_lowest": 1050, "breakdown": {"addon_lines": {"key_cover": 400}}}],
        "text": "Renew within 90 days. An add-on of ₹400 and a bonus of 20%.",
    })])
    assert set(ledger.amounts) == {750000.0, 15260.0, 1050.0, 400.0}
    assert set(ledger.percents) == {35.0, 99.5, 20.0}
    assert set(ledger.counts) == {10.0, 6800.0, 90.0}


@pytest.mark.parametrize("text, expected", [
    ("fifteen thousand rupees", ["fifteen thousand rupees"]),
    ("about two and a half lakh", ["two and a half lakh"]),
    ("do hazaar", ["do hazaar"]),
    ("ten percent", ["ten percent"]),
    ("double the premium", ["double the premium"]),
    ("the three lowest premiums, one claim, pay twice", []),
    ("7.5 lakh", []),  # read as an amount, not as words
])
def test_extract_reads_figures_written_in_words(text, expected) -> None:
    assert [f.text for f in extract_figures(text) if f.kind == "words"] == expected


def test_a_plain_number_is_money_by_the_words_around_it() -> None:
    found = extract_figures("It costs 4,000 more, has 4,100 garages, 5 more insurers and 30 days less.")
    assert [(f.text, f.kind) for f in found] == [("4,000", "amount"), ("4,100", "number"), ("5", "number"), ("30", "number")]
