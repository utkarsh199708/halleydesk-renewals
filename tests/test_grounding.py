"""The check on every draft reply (app/ai/grounding.py; PRD 11.6, FR-18, FR-19, rule R-5), including the drafts
captured from the real model in tests/fixtures/model_drafts.json."""

from __future__ import annotations

import asyncio
import json
import random
from pathlib import Path
from typing import Any

import pytest

from app import clock
from app.ai import grounding
from app.ai.grounding import build_ledger, find_banned_wording, language_problem, verify
from app.ai.simulated import SimulatedAssistant
from app.ai.tools import ToolBox
from app.models import TurnContext

DRAFTS = Path(__file__).resolve().parent / "fixtures" / "model_drafts.json"

CALLS = [
    {"name": "get_renewal", "input": {}, "result": {
        "owner_first_name": "Rohan", "end_date": "2026-12-25", "days_left": 30, "ncb_percent_at_renewal": 35,
        "addons": ["zero_dep", "roadside_assistance"],
        "vehicle": {"make": "Tata", "model": "Nexon", "manufacture_year": 2022, "registration_number": "DL3CAB1234"},
    }},
    {"name": "compare_quotes", "input": {"insurers": ["SBI General", "HDFC ERGO"]}, "result": {
        "idv": 750000, "panel_size": 10, "period_end": "2027-12-25",
        "options": [
            {"insurer_name": "HDFC ERGO", "premium": 15508, "difference_vs_lowest": 560,
             "claims_paid": {"value": 99.5, "label": "sample figure"}, "garages": {"value": 6800, "label": "sample figure"}},
            {"insurer_name": "SBI General", "premium": 14948, "difference_vs_current": -560,
             "claims_paid": {"value": 97.1, "label": "sample figure"}, "garages": {"value": 16000, "label": "sample figure"}},
        ],
        "cashless_at_dealer_workshop_overall": ["HDFC ERGO", "Bajaj Allianz", "Tata AIG", "Royal Sundaram", "ICICI Lombard"],
    }},
]


@pytest.fixture
def ledger():
    return build_ledger(CALLS, today=clock.now())


# ------------------------------------------------------------------ figures (FR-18)


@pytest.mark.parametrize("draft", [
    "SBI General is ₹14,948 and HDFC ERGO is ₹15,508.",
    "SBI General is Rs 14948, which is ₹560 less than HDFC ERGO.",                     # the tool's own difference
    "Your policy ends on 25 Dec 2026, in 30 days. Your No Claim Bonus goes to 35%.",
    "The insured value is ₹7.5 lakh. HDFC ERGO paid 99.5% of claims (sample figure) and has 6,800 garages.",
    "HDFC ERGO at ₹15,508 plus SBI General at ₹14,948 would be ₹30,456.",              # a sum of two tool amounts
    "The new policy would run until 25 December 2027.",
    "The team works 9:30 am to 6:30 pm and replies within 24 hours.",                  # the allow-list
    "Your car is DL3CAB1234, a 2022 Tata Nexon.",                                      # an identifier is not a figure
    "1. SBI General\n2. HDFC ERGO",                                                    # list markers are not figures
    "No figures here at all.",
    "",
])
def test_a_grounded_draft_passes(ledger, draft) -> None:
    verdict = verify(draft, ledger)
    assert verdict.ok, (verdict.unsupported, verdict.banned)
    assert verdict.unsupported == [] and verdict.banned == [] and verdict.reason == "passed"


@pytest.mark.parametrize(("draft", "offending"), [
    ("SBI General is ₹13,999 this year.", ["₹13,999"]),                                 # an invented premium
    ("SBI General is about ₹14,948.", ["₹14,948"]),                                     # a hedge is never exact
    ("That is nearly ₹560 less.", ["₹560"]),
    ("SBI General is 3.6% cheaper.", ["3.6%"]),                                         # a percentage it worked out
    ("GST is charged at 18%.", ["18%"]),                                                # a rate from memory
    ("That comes to ₹1,246 a month.", ["₹1,246"]),
    ("The policy ends on 24 Dec 2026.", ["24 Dec 2026"]),
    ("Prices are held for 45 days.", ["45"]),
])
def test_an_ungrounded_figure_fails(ledger, draft, offending) -> None:
    verdict = verify(draft, ledger)
    assert not verdict.ok and verdict.unsupported == offending and verdict.reason == "figures"
    assert all(f'"{item}"' in verdict.feedback() for item in offending)


def test_supported_figures_come_back_with_their_sources(ledger) -> None:
    verdict = verify("SBI General is ₹14,948, which is ₹560 less. It ends on 25 Dec 2026.", ledger)
    assert verdict.ok
    by_figure = {source["figure"]: source for source in verdict.sources}
    assert by_figure["₹14,948"] == {"figure": "₹14,948", "tool": "compare_quotes", "field": "options[1].premium"}
    assert by_figure["₹560"]["tool"] == "compare_quotes" and "difference" in by_figure["₹560"]["field"]
    assert by_figure["25 Dec 2026"]["tool"] == "get_renewal"


def test_the_number_of_items_a_tool_listed_is_a_grounded_count(ledger) -> None:
    verdict = verify("5 insurers are cashless at your dealer's workshop, out of 10 on the panel.", ledger)
    assert verdict.ok
    assert {"figure": "5", "tool": "compare_quotes", "field": "cashless_at_dealer_workshop_overall (number of items)"} \
        in verdict.sources
    assert not verify("7 insurers are cashless at your dealer's workshop.", ledger).ok
    assert not verify("₹14,948 plus the list makes ₹14,953.", ledger).ok  # a count is never an amount to add up


def test_a_bare_year_is_grounded_only_by_a_date_a_tool_returned(ledger) -> None:
    assert verify("The new policy runs into 2027.", ledger).ok
    assert not verify("The new policy runs into 2029.", ledger).ok
    assert not verify("The premium is ₹2027.", ledger).ok


def test_todays_date_is_grounded_only_when_the_turn_gave_it() -> None:
    assert verify("Today is 25 Nov 2026.", build_ledger([], today="2026-11-25")).ok
    assert verify("Today is 25 Nov 2026.", build_ledger([], today=clock.now())).ok
    assert not verify("Today is 25 Nov 2026.", build_ledger([])).ok


def test_an_empty_ledger_supports_nothing_but_the_allow_list() -> None:
    empty = build_ledger(None)
    assert not verify("It is ₹100.", empty).ok
    assert verify("A person replies within 24 hours.", empty).ok


# ------------------------------------------------------------------ a figure needs a field of its own kind
#
# Found in the review of 26 Nov 2026: a made-up percentage was matched to the number of insurers, a made-up
# rupee amount to a garage count, and about one round amount in three to the difference of two unrelated fields.


@pytest.mark.parametrize(("draft", "offending"), [
    ("SBI General gives you a 10% discount if you renew today.", ["10%"]),          # 10 is the size of the panel
    ("SBI General is 5% cheaper.", ["5%"]),                                         # 5 is the length of a list
    ("That is 30% of the premium.", ["30%"]),                                       # 30 is the days left
    ("HDFC ERGO gives you ₹6,800 cashback.", ["₹6,800"]),                           # 6,800 is a garage network
    ("You get a refund of Rs 16,000.", ["Rs 16,000"]),
    ("It costs 6,800 more.", ["6,800"]),                                            # money by its place in the sentence
    ("You save 16,000 with SBI General.", ["16,000"]),
    ("₹35 is your bonus.", ["₹35"]),                                                # 35 is a percentage
])
def test_a_percentage_or_an_amount_is_never_backed_by_a_count(ledger, draft, offending) -> None:
    verdict = verify(draft, ledger)
    assert not verdict.ok and verdict.unsupported == offending


@pytest.mark.parametrize("draft", [
    "HDFC ERGO has 6,800 garages and SBI General 16,000.",       # a count is still a count
    "There are 10 insurers on the panel and 30 days left.",
    "Your bonus goes to 35 percent.",
    "SBI General costs 14,948 and HDFC ERGO 15,508.",            # money by its place, and a money field holds it
    "SBI General is 560 less.",
])
def test_figures_of_the_right_kind_still_pass(ledger, draft) -> None:
    verdict = verify(draft, ledger)
    assert verdict.ok, verdict.unsupported


@pytest.mark.parametrize(("draft", "offending"), [
    ("SBI General is fifteen thousand rupees cheaper.", ["fifteen thousand rupees"]),
    ("That is around two thousand rupees.", ["two thousand rupees"]),
    ("It is a few hundred more.", ["a few hundred"]),
    ("Yeh do hazaar rupaye sasta hai.", ["do hazaar rupaye"]),
    ("Ek lakh ka cover milega.", ["Ek lakh"]),
    ("You get a ten percent discount.", ["ten percent"]),
    ("SBI General is half the price.", ["half the price"]),
])
def test_a_figure_written_in_words_is_not_grounded(ledger, draft, offending) -> None:
    verdict = verify(draft, ledger)
    assert not verdict.ok and verdict.unsupported == offending and verdict.reason == "figures"


@pytest.mark.parametrize("draft", [
    "The list shows your current insurer first, then the three lowest premiums.",
    "The record shows one claim this policy year.",
    "Please do not pay twice.",
    "Kya karna hai, yeh aap tay kijiye. Do options hain.",
])
def test_small_counts_in_words_are_not_figures(ledger, draft) -> None:
    assert verify(draft, ledger).ok


def test_words_a_tool_returned_may_be_repeated() -> None:
    ledger = build_ledger([{"name": "explain_term", "input": {}, "result": {"text": "A repair can cost a few thousand rupees."}}])
    assert verify("A repair can cost a few thousand rupees.", ledger).ok
    assert not verify("A repair can cost ten thousand rupees.", ledger).ok


def _quote(name: str, own_damage: int, bonus: int, zero_dep: int, roadside: int, third_party: int) -> dict[str, Any]:
    """One row of get_quotes whose lines add up, so a test can name every sum that means something."""
    addons = zero_dep + roadside
    net = own_damage - bonus + addons + third_party
    gst = round(net * 0.18)
    lines = {"zero_dep": zero_dep, "roadside_assistance": roadside} if zero_dep else {"roadside_assistance": roadside}
    return {"insurer_name": name, "premium": net + gst, "garages": {"value": 4000}, "breakdown": {
        "own_damage": own_damage, "ncb_discount": bonus, "addons": addons, "third_party": third_party, "net": net,
        "gst": gst, "total": net + gst, "addon_lines": lines}}


WITH_ZERO_DEP = {"cover_type": "comprehensive", "addons": ["roadside_assistance", "zero_dep"], "quotes": [
    _quote("HDFC ERGO", 10579, 3703, 2250, 600, 3416), _quote("SBI General", 9811, 3434, 2087, 557, 3416)]}
WITHOUT_ZERO_DEP = {"cover_type": "comprehensive", "addons": ["roadside_assistance"], "quotes": [
    _quote("HDFC ERGO", 10579, 3703, 0, 600, 3416), _quote("SBI General", 9811, 3434, 0, 557, 3416)]}


def _rupees(amount: int) -> str:
    return f"₹{amount:,}"


def test_sums_and_differences_are_only_for_amounts_that_belong_together() -> None:
    ledger = build_ledger([{"name": "get_quotes", "input": {}, "result": WITH_ZERO_DEP},
                           {"name": "get_quotes", "input": {"addons": ["roadside_assistance"]}, "result": WITHOUT_ZERO_DEP}])
    (hdfc, sbi), (hdfc_bare, sbi_bare) = WITH_ZERO_DEP["quotes"], WITHOUT_ZERO_DEP["quotes"]
    lines = hdfc["breakdown"]

    def passes(amount: int) -> bool:
        return verify(f"That comes to {_rupees(amount)}.", ledger).ok

    # Arithmetic an owner could ask for.
    assert passes(hdfc["premium"] - sbi["premium"])                    # two premiums of one quote set
    assert passes(hdfc["premium"] - hdfc_bare["premium"])              # one insurer, with and without the add-on
    assert passes(lines["own_damage"] - lines["ncb_discount"])         # the bonus taken off the own-damage premium
    assert passes(lines["own_damage"] + lines["gst"])                  # two lines that make up the total
    assert passes(lines["net"] - lines["third_party"])                 # a part taken from its whole
    # Arithmetic nobody asked for: each was accepted before the review.
    assert not passes(hdfc["premium"] - sbi["breakdown"]["net"])       # a premium and another insurer's net price
    assert not passes(lines["own_damage"] - sbi["breakdown"]["third_party"])  # lines of two different insurers
    assert not passes(hdfc["premium"] - sbi_bare["premium"])           # two insurers, two different covers
    assert not passes(lines["addons"] + lines["addon_lines"]["zero_dep"])     # a whole and its own part, counted twice
    assert not passes(hdfc["premium"] + lines["gst"])                  # a total with one of its own lines added again
    assert not passes(hdfc["premium"] + 4000)                          # a premium and a garage count
    assert not passes(2 * hdfc["premium"])                             # the same price twice


def test_few_made_up_figures_pass_against_a_real_ledger(conn, make_renewal) -> None:
    """The measure the review used: random amounts and percentages against the tool results of a normal first
    question. Before the fix about one random amount in nine passed, and one percentage in seven."""
    box = ToolBox(conn, make_renewal(state="quotes_shown")["id"])
    for name in ("get_renewal", "get_quotes", "compare_quotes"):
        box.call(name, {})
    ledger = build_ledger(box.calls, today=clock.now())

    # A count never backs a rupee amount or a percentage, whatever its value.
    for value in ledger.counts:
        if value >= 1 and value not in ledger.amounts:
            assert not verify(f"You get {_rupees(int(value))} cashback.", ledger).ok, value
        if value not in ledger.percents:
            assert not verify(f"It is {value:g}% cheaper.", ledger).ok, value

    rng = random.Random(7)
    amounts = [rng.randint(100, 20000) for _ in range(1000)]
    passed = [amount for amount in amounts if verify(f"You would save {_rupees(amount)}.", ledger).ok]
    assert len(passed) <= 20, passed  # was more than 100 in 1,000
    assert {float(p) for p in range(1, 61) if verify(f"It is {p}% cheaper.", ledger).ok} <= set(ledger.percents)


# ------------------------------------------------------------------ wording (FR-19)


@pytest.mark.parametrize("word", grounding.BANNED_ENGLISH)
def test_each_banned_word_fails_as_a_word(ledger, word) -> None:
    for draft in (f"This one is {word}.", f"{word.upper()}: SBI General", f"I would not call any of them {word}"):
        verdict = verify(draft, ledger)
        assert not verdict.ok and [item.lower() for item in verdict.banned] == [word]
        assert verdict.reason == "wording" and f'"{verdict.banned[0]}"' in verdict.feedback()


@pytest.mark.parametrize("draft", [
    "I would bestow no title on any of them.",
    "Bestseller lists are outside what I can help with.",
    "I cannot make a recommendation, but here are the facts.",
    "I can't recommend one over another.",
    "There is no need to rush: your policy ends on 25 Dec 2026.",
    "Chahein toh sabse kam premium wala option dekhiye.",
    "Aaj ki date tak yeh price hold par hai.",
    "The hurrying crowd and the unguaranteed rest.",
])
def test_words_that_only_look_like_banned_ones_pass(ledger, draft) -> None:
    assert verify(draft, ledger).ok, find_banned_wording(draft)


@pytest.mark.parametrize(("draft", "found"), [
    ("SBI General is the best.", ["best"]),
    ("This is our recommended option", ["recommended"]),
    ("Our top-pick for you", ["top-pick"]),
    ("our top   pick", ["top   pick"]),
    ("You should buy this one. It is the BEST and best.", ["should buy", "BEST"]),
    ("Yeh sabse accha option hai.", ["sabse accha"]),
    ("Yeh sabse achha hai, jaldi kijiye!", ["sabse achha", "jaldi kijiye"]),
    ("Yeh offer sirf aaj ke liye hai, aakhri mauka.", ["sirf aaj", "aakhri mauka"]),
    ("Claim milna pakki guarantee hai.", ["pakki guarantee"]),
    ("Aapko yahi le lena chahiye.", ["le lena chahiye"]),
])
def test_banned_wording_is_found_in_both_languages(draft, found) -> None:
    assert find_banned_wording(draft) == found
    assert not verify(draft, build_ledger([])).ok


def test_both_checks_are_reported_together(ledger) -> None:
    verdict = verify("The best price is ₹13,999, only today.", ledger)
    assert (verdict.unsupported, verdict.banned, verdict.reason) == (["₹13,999"], ["best", "only today"], "figures and wording")
    feedback = verdict.feedback()
    assert '"₹13,999"' in feedback and '"best"' in feedback and '"only today"' in feedback
    assert "Write the reply again" in feedback


@pytest.mark.parametrize(("words", "language"), [
    ("which one should I take?", "en"),
    ("why is SBI General cheaper, what do I lose?", "en"),
    ("Can you give a discount?", "en"),
    ("I only want third party", "en"),
    ("premium itna zyada kyun hai is baar?", "hinglish"),
    ("sabse sasta kaunsa hai?", "hinglish"),
    ("kaunsa lena chahiye?", "hinglish"),
    ("kya discount mil sakta hai?", "hinglish"),
])
def test_the_simulated_replies_pass_the_same_check(conn, make_renewal, words, language) -> None:
    """The fixed replies that stand in for a blocked draft must themselves clear the check."""
    renewal = make_renewal(state="quotes_shown")
    ctx = TurnContext(renewal_id=renewal["id"], text=words, language=language, state="quotes_shown", now=clock.now(),
                      conn=conn)
    reply = asyncio.run(SimulatedAssistant().reply(ctx))
    verdict = verify(reply.text, build_ledger(reply.tool_calls, today=clock.now()))
    assert verdict.ok, (reply.text, verdict.unsupported, verdict.banned)


# ------------------------------------------------------------------ language (FR-21)

# Written by the real model in the live run of 25 Nov 2026, after several Hinglish turns: an English answer
# that ends with a Hinglish line. The figures are fine; the language is not.
MIXED_DRAFT = (
    "IDV, or insured value, is the most the insurer pays if your car is stolen or damaged beyond repair. It goes down "
    "each year as the car gets older.\n\n"
    "Your IDV is ₹10,00,000 now, and it is ₹10,00,000 at renewal too (demo figures). "
    "Neeche price card hai."
)


def test_a_real_draft_that_mixed_languages_is_caught() -> None:
    ledger = build_ledger([{"name": "explain_term", "input": {"term": "IDV"}, "result": {
        "your_figure": {"insured_value_now": 1000000, "insured_value_at_renewal": 1000000}}}])
    assert verify(MIXED_DRAFT, ledger).ok  # without a language to check, the figures and wording pass
    verdict = verify(MIXED_DRAFT, ledger, language="en")
    assert not verdict.ok and verdict.grounded and verdict.language_problem == "english_expected"
    assert verdict.reason == "language" and "plain English" in verdict.feedback()
    assert verify(MIXED_DRAFT.replace(" Neeche price card hai.", " The price card is just below."), ledger, language="en").ok


@pytest.mark.parametrize(("draft", "language", "problem"), [
    ("Your policy ends soon. Ask me anything.", "en", None),
    ("Rohan ji, your policy ends soon.", "en", None),                                  # a courtesy is not Hinglish
    ("Sabse kam premium SBI General ka hai.", "hinglish", None),
    ("Zero dep ek add-on hai. Claim ke time parts ka paisa nahi kata jaata.", "hinglish", None),
    ("Sabse kam premium SBI General ka hai.", "en", "english_expected"),
    ("The lowest premium is from SBI General.", "hinglish", "hinglish_expected"),
    ("सबसे कम premium SBI General का है।", "hinglish", "roman_script_expected"),
    ("सबसे कम premium SBI General का है।", "en", "roman_script_expected"),
    ("", "en", None),
    ("Sabse kam premium SBI General ka hai.", None, None),                             # no language given: not checked
])
def test_the_language_of_a_draft(draft, language, problem) -> None:
    assert language_problem(draft, language) == problem
    verdict = verify(draft, build_ledger([]), language=language)
    assert verdict.language_problem == problem and verdict.ok is (problem is None)
    if problem:
        assert grounding.LANGUAGE_PROBLEMS[problem] in verdict.feedback()


# ------------------------------------------------------------------ drafts captured from the real model (D-15)


def _captured() -> dict[str, Any]:
    return json.loads(DRAFTS.read_text(encoding="utf-8"))


def test_at_least_twenty_drafts_were_captured_from_the_real_model() -> None:
    data = _captured()
    drafts = data["drafts"]
    assert len(drafts) >= 20
    assert data["model"] == "claude-haiku-5-5"
    assert len({item["draft"] for item in drafts}) == len(drafts)
    assert {item["owner"] for item in drafts} == {"Rohan Mehta", "Ananya Deshpande"}
    assert {item["language"] for item in drafts} == {"en", "hinglish"}
    for item in drafts:
        assert item["draft"].strip() and item["prompt"].strip()
        assert all(0 <= index < len(data["tool_results"]) for index in item["tool_calls"])
    assert all(set(call) == {"name", "input", "result"} for call in data["tool_results"])
    assert sum(1 for item in drafts if item["tool_calls"]) >= 15  # most answers stand on tool results


def test_every_captured_draft_passes_the_check() -> None:
    """A check that blocked good answers would silently turn every reply into a simulated one."""
    data = _captured()
    failures = []
    for item in data["drafts"]:
        calls = [data["tool_results"][index] for index in item["tool_calls"]]
        verdict = verify(item["draft"], build_ledger(calls, today=item["today"]), language=item["language"])
        if not verdict.ok:
            failures.append((item["id"], verdict.unsupported, verdict.banned, verdict.language_problem))
    assert failures == []
