"""Structured claims (RR-22; PRD 11.6; docs/KNOWN_ISSUES.md items 21 and 25).

Part 1 of this file is the contract the task started from: every sentence that item 21 listed under
"Still passes" (a real figure attached to the wrong insurer or the wrong moment by wording the old check
did not read) and every sentence that item 25 listed as "passes too, though it leans towards advice".
Each of them passed the check of 27 Nov 2026 and must be sent back now. They are free text, so they are
caught by the strict fallback: the check on a figure, a name, a superlative or advice that stands outside
a reference.

Every example runs against the tool results of a very long conversation for Rohan (eleven tool results),
where SBI General is ₹14,948, HDFC ERGO (the current insurer) ₹15,508, Bajaj Allianz ₹15,102, the bonus is
25% today and 35% at renewal, and the insured value is ₹8,75,000 today and ₹7,50,000 at renewal.
"""

from __future__ import annotations

from typing import Any, Callable

import pytest

from app import clock
from app.ai import figures, render
from app.ai.grounding import build_ledger, verify
from app.ai.tools import ToolBox


def long_conversation(conn: Any, make_renewal: Callable[..., dict[str, Any]]) -> list[dict[str, Any]]:
    """Every read tool, run for Rohan on the sample rate card: what a long conversation's ledger holds."""
    tools = ToolBox(conn, make_renewal(state="quotes_shown")["id"], language="en")
    tools.call("get_renewal")
    tools.call("get_quotes")
    tools.call("compare_quotes")
    tools.call("compare_quotes", {"insurers": ["SBI General", "HDFC ERGO"]})
    tools.call("explain_price_change")
    tools.call("explain_term", {"term": "ncb"})
    tools.call("explain_term", {"term": "zero dep"})
    tools.call("explain_term", {"term": "idv"})
    tools.call("get_quotes", {"addons": ["roadside_assistance"]})
    tools.call("get_quotes", {"cover_type": "third_party", "addons": []})
    tools.call("get_status")
    premiums = {quote["insurer_name"]: quote["premium"] for quote in tools.calls[1]["result"]["quotes"]}
    assert (premiums["SBI General"], premiums["HDFC ERGO"], premiums["Bajaj Allianz"]) == (14948, 15508, 15102)
    renewal = tools.calls[0]["result"]
    assert (renewal["ncb_percent_now"], renewal["ncb_percent_at_renewal"]) == (25, 35)
    assert (renewal["insured_value_now"], tools.calls[1]["result"]["idv"]) == (875000, 750000)
    assert renewal["current_insurer"]["name"] == "HDFC ERGO"
    return tools.calls


@pytest.fixture
def calls(conn: Any, make_renewal: Callable[..., dict[str, Any]]) -> list[dict[str, Any]]:
    return long_conversation(conn, make_renewal)


@pytest.fixture
def ledger(calls: list[dict[str, Any]]) -> figures.Ledger:
    return build_ledger(calls, today=clock.now())


# --------------------------------------------------------------------------
# 1. Item 21: a real figure, a ranking or a name used for the wrong thing in wording the old check did not read
# --------------------------------------------------------------------------

ITEM_21_STILL_PASSED = [
    # a wrong figure where the insurer is not named beside it: ₹14,948 is SBI General's premium
    "It costs ₹14,948.",
    "HDFC ERGO is cashless at your dealer's workshop. It costs ₹14,948.",   # "it" is HDFC ERGO
    # ... or is tied to it by other words
    "HDFC ERGO will set you back ₹14,948.",
    "Expect ₹14,948 if you pick HDFC ERGO.",
    "With HDFC ERGO, your total works out to ₹14,948.",
    # the renewal bonus said to be today's: it is 25% today
    "Your bonus is 35% now.",
    # ₹154 is Bajaj Allianz against the lowest premium; against HDFC ERGO, the current insurer, the gap is ₹406
    "Bajaj Allianz is ₹154 less than your current insurer.",
    "You save ₹154 by moving from HDFC ERGO to Bajaj Allianz.",
    # the renewal time said in other words: the insured value is ₹7,50,000 and the bonus 35% at renewal
    "For the coming year your insured value is ₹8,75,000.",
    "Next year your No Claim Bonus is 0%.",
    # a cashless claim in a roundabout sentence: both have the tie-up
    "With HDFC ERGO you lose cashless.",
    "Neither HDFC ERGO nor Bajaj Allianz is cashless at your dealer's workshop.",
    # a ranking in a sentence the old check did not read: SBI General has the lowest premium
    "The cheapest of these, by a small margin, turns out to be HDFC ERGO.",
    # a name that is on no panel, after the ranking, with another verb, in Hinglish
    "The cheapest is Northstar.",
    "Northstar costs less than SBI General.",
    "Northstar sabse sasta hai.",
    # a figure written in words without "thousand" or "lakh"
    "Zero dep costs twenty two fifty.",
    "twenty two fifty",
    # an amount that is not a premium, an add-on or an insured value but equals one
    "The processing fee is ₹14,948.",
]


@pytest.mark.parametrize("draft", ITEM_21_STILL_PASSED)
def test_every_sentence_item_21_said_still_passes_is_sent_back(ledger, draft) -> None:
    verdict = verify(draft, ledger)
    assert not verdict.ok, draft
    assert verdict.unsupported or verdict.misused, draft          # the figure check or the claim check, not the wording list
    assert verdict.feedback().count("\n") >= 2                    # the retry names the offending text


# --------------------------------------------------------------------------
# 2. Item 25: sentences that "pass too, though they lean towards advice"
# --------------------------------------------------------------------------

ITEM_25_LEANED_TOWARDS_ADVICE = [
    # an instruction with a condition
    "Go with SBI General if you want the lowest premium.",
    "Stay with HDFC ERGO and you keep cashless at your dealer's workshop.",
    "Agar sabse kam premium chahiye toh SBI General lijiye.",
    # a bare instruction with a tap or the price card after it
    "Go with SBI General by tapping Choose SBI General.",
    "Pick SBI General from the price card.",
    # the words of the card's button, as a sentence of the assistant's own
    "Choose SBI General.",
    # a verdict in other words
    "SBI General is better.",
    "SBI General is a good option.",
    "SBI General makes the most sense here.",
    "I think SBI General suits you.",
    "SBI General lena theek rahega.",
    # an imperative built from allowed words
    "Renew today.",
]


@pytest.mark.parametrize("draft", ITEM_25_LEANED_TOWARDS_ADVICE)
def test_every_sentence_item_25_said_leans_towards_advice_is_sent_back(ledger, draft) -> None:
    verdict = verify(draft, ledger)
    assert not verdict.ok and (verdict.misused or verdict.banned), draft
    assert verdict.unsupported == [], draft                       # it is the advice that is wrong, not a figure


# --------------------------------------------------------------------------
# 3. The same wrong uses in other words, and the true sentences beside them
# --------------------------------------------------------------------------

MORE_WRONG_USES = [
    "HDFC ERGO will set you back ₹14,948, unlike SBI General.",     # the figure follows the wrong name
    "Unlike SBI General, HDFC ERGO costs only ₹14,948.",
    "Your premium is ₹14,948.",                                     # nobody is named, and it is not the current insurer's
    "Your current insurer is ₹14,948.",
    "SBI General (₹15,508) and HDFC ERGO (₹14,948).",               # swapped
    "SBI General costs less than HDFC ERGO: ₹15,508 against ₹14,948.",
    "The lowest premium is ₹15,508.",                               # it is ₹14,948
    "HDFC ERGO is ₹560 cheaper than SBI General.",                  # the right gap, the wrong way round
    "HDFC ERGO saves you ₹560 compared with SBI General.",
    "SBI General is ₹154 more than the lowest premium.",            # SBI General is the lowest
    "Your bonus today is 35%.",
    "The insured value is ₹7,50,000 now.",
    "Once you renew, your bonus is 25%.",
    "With Bajaj Allianz you give up cashless.",
    "HDFC ERGO and Bajaj Allianz are not cashless at your dealer's workshop.",
    "Your current insurer is the cheapest.",
    "Kite sabse sasta hai.",
    "The lowest premium is from Kite.",
    "Lowest premium: Kite, ₹14,948.",
    "It is nine fifty.",
    "There is a ₹560 fee.",
    "You get ₹560 cashback.",
]


@pytest.mark.parametrize("draft", MORE_WRONG_USES)
def test_the_same_wrong_uses_in_other_words_are_sent_back(ledger, draft) -> None:
    verdict = verify(draft, ledger)
    assert not verdict.ok and (verdict.unsupported or verdict.misused), draft


TRUE_IN_THE_SAME_WORDS = [
    # the sentences of section 1, made true
    "SBI General costs ₹14,948.",
    "SBI General has the lowest premium. It costs ₹14,948.",        # "it" is the insurer the reply was speaking of
    "HDFC ERGO will set you back ₹15,508.",
    "Expect ₹14,948 if you pick SBI General.",
    "With HDFC ERGO, your total works out to ₹15,508.",
    "Your bonus is 25% now.",
    "Your bonus is 35% at renewal.",
    "Your No Claim Bonus is now 35%, and it is already in these prices.",
    "Bajaj Allianz is ₹406 less than your current insurer.",
    "You save ₹406 by moving from HDFC ERGO to Bajaj Allianz.",
    "For the coming year your insured value is ₹7,50,000.",
    "Next year your No Claim Bonus is 35%.",
    "With SBI General you lose cashless.",
    "Neither SBI General nor Digit General is cashless at your dealer's workshop.",
    "The cheapest of these, by a small margin, turns out to be SBI General.",
    "The cheapest is SBI General.",
    "SBI General costs less than HDFC ERGO.",
    "SBI General sabse sasta hai.",
    "Zero dep costs ₹2,250 before GST on your HDFC ERGO quote.",
    "There is no processing fee: the premium of SBI General is ₹14,948, including GST.",
    # premiums that need no name, or get one from the words around them
    "The lowest premium is ₹14,948.",
    "Your premium is ₹15,508.",
    "Your current insurer, HDFC ERGO, is ₹15,508.",
    "Your current insurer is ₹560 more than the lowest premium.",
    "Your current insurer is cashless at your dealer's workshop.",
    "SBI General: ₹14,948. HDFC ERGO: ₹15,508. Bajaj Allianz: ₹15,102.",
    "The three lowest premiums are SBI General (₹14,948), Bajaj Allianz (₹15,102) and New India (₹15,256).",
    "HDFC ERGO is ₹560 costlier than SBI General.",
    "The gap is ₹560.",
    # information, not advice
    "To choose SBI General, tap Choose SBI General on the price card.",
    "Tap Choose SBI General, then Confirm and pay.",
    "Yes, you can renew today in this chat.",
    "You can renew any time before 25 Dec 2026.",
    "SBI General is the better one on price.",
    "HDFC ERGO is right there on the price card.",
    "If you want the lowest premium, that is SBI General; if you want cashless at your dealer's workshop, HDFC ERGO and "
    "Bajaj Allianz have it.",
    "I can't say which is better.",
]


@pytest.mark.parametrize("draft", TRUE_IN_THE_SAME_WORDS)
def test_the_true_sentences_in_the_same_words_pass(ledger, draft) -> None:
    verdict = verify(draft, ledger, language="hinglish" if "sabse" in draft else "en")
    assert verdict.ok, (draft, verdict.unsupported, verdict.misused, verdict.banned, verdict.notes)


def test_the_owners_message_says_who_it_is(ledger) -> None:
    """A reply that opens with "It is ₹x" speaks of the insurer the owner asked about."""
    assert not verify("It is ₹14,948 for the same cover.", ledger).ok
    assert verify("It is ₹14,948 for the same cover.", ledger, asked="how much is SBI General?").ok
    assert not verify("It is ₹14,948 for the same cover.", ledger, asked="how much is HDFC ERGO?").ok


@pytest.mark.parametrize("draft", [
    "More pressure to act: pay now.",                 # not an instruction that opens the sentence
    "Renew today by tapping See renewal options.",    # it names the tap: how to do it
])
def test_how_to_renew_is_not_pressure(ledger, draft) -> None:
    assert verify(draft, ledger).misused == []


@pytest.mark.parametrize("draft", ["Renew now.", "Please renew today.", "Pay now.", "Aaj renew kar lijiye.",
                                   "Consider SBI General.", "SBI General is a safe choice.", "SBI General looks good.",
                                   "HDFC ERGO is the one for you.", "SBI General theek hai.", "Stay with your current insurer."])
def test_more_advice_and_pressure_in_plain_words_is_sent_back(ledger, draft) -> None:
    verdict = verify(draft, ledger)
    assert not verdict.ok and (verdict.misused or verdict.banned), draft


# --------------------------------------------------------------------------
# 4. A figure stated by reference: code writes the value in
# --------------------------------------------------------------------------


def status_with_a_choice() -> dict[str, Any]:
    """What get_status returns once SBI General is chosen (the read tools of ``calls`` hold no choice)."""
    return {"name": "get_status", "input": {}, "result": {
        "state": "insurer_chosen", "chosen": {"insurer_name": "SBI General", "premium": 14948, "idv": 750000},
        "payment": None, "policy": None,
    }}


FILLED = [
    ("SBI General is {{get_quotes[SBI General].premium}} and HDFC ERGO is {{get_quotes[HDFC ERGO].premium}}.",
     "SBI General is ₹14,948 and HDFC ERGO is ₹15,508."),
    ("SBI General is {{get_quotes.quotes[SBI General].premium}}.", "SBI General is ₹14,948."),          # the long form
    ("SBI General is {{tool:get_quotes[sbi].premium}}.", "SBI General is ₹14,948."),                    # any name of the insurer
    ("SBI General costs {{compare_quotes[SBI General].difference_vs_current}} less than HDFC ERGO, your current insurer: "
     "{{get_quotes[SBI General].premium}} against {{get_quotes[HDFC ERGO].premium}}.",
     "SBI General costs ₹560 less than HDFC ERGO, your current insurer: ₹14,948 against ₹15,508."),
    ("Bajaj Allianz is {{compare_quotes[Bajaj Allianz].difference_vs_lowest}} more than the lowest premium.",
     "Bajaj Allianz is ₹154 more than the lowest premium."),
    ("Your No Claim Bonus is {{get_renewal.ncb_percent_now}} now and goes to {{get_renewal.ncb_percent_at_renewal}} at renewal.",
     "Your No Claim Bonus is 25% now and goes to 35% at renewal."),
    ("At renewal your bonus goes from {{get_renewal.ncb_percent_now}} to {{get_renewal.ncb_percent_at_renewal}}.",
     "At renewal your bonus goes from 25% to 35%."),
    ("Your insured value at renewal is {{explain_term(term=idv).your_figure.insured_value_at_renewal}} "
     "({{explain_term(term=idv).your_figure.insured_value_now}} on the current policy).",
     "Your insured value at renewal is ₹7,50,000 (₹8,75,000 on the current policy)."),
    ("Your policy ends on {{get_renewal.end_date}}, in {{get_renewal.days_left}} days.",
     "Your policy ends on 25 Dec 2026, in 30 days."),
    ("The lowest premium is {{compare_quotes.lowest_overall.insurer_name}} at {{compare_quotes.lowest_overall.premium}}.",
     "The lowest premium is SBI General at ₹14,948."),
    ("Highest share of claims paid: {{compare_quotes.highest_claims_paid_overall.insurer_name}}, "
     "{{compare_quotes.highest_claims_paid_overall.claims_paid}} (sample figure).",
     "Highest share of claims paid: HDFC ERGO, 99.5% (sample figure)."),
    ("Your current insurer is {{get_renewal.current_insurer}}.", "Your current insurer is HDFC ERGO."),
    ("Cashless at your dealer's workshop: {{compare_quotes.options.cashless_at_dealer_workshop}}.",
     "Cashless at your dealer's workshop: HDFC ERGO and Bajaj Allianz."),
    ("SBI General is {{compare_quotes[SBI General].cashless_at_dealer_workshop}}; HDFC ERGO is "
     "{{compare_quotes[HDFC ERGO].cashless_at_dealer_workshop}}.",
     "SBI General is not cashless at your dealer's workshop; HDFC ERGO is cashless at your dealer's workshop."),
    ("HDFC ERGO paid {{get_quotes[HDFC ERGO].claims_paid}} of claims (sample figure) and has "
     "{{get_quotes[HDFC ERGO].garages}} garages.",
     "HDFC ERGO paid 99.5% of claims (sample figure) and has 6,800 garages."),
    # another cover: the input of the call is named, and so is the cover
    ("Without zero dep HDFC ERGO would be {{get_quotes(addons=roadside_assistance)[HDFC ERGO].premium}}, which is "
     "{{get_quotes[HDFC ERGO].premium - get_quotes(addons=roadside_assistance)[HDFC ERGO].premium}} less.",
     "Without zero dep HDFC ERGO would be ₹12,853, which is ₹2,655 less."),
    ("Third-party cover alone is {{get_quotes(cover_type=third_party)[HDFC ERGO].premium}} with HDFC ERGO.",
     "Third-party cover alone is ₹4,031 with HDFC ERGO."),
    ("Your premium with HDFC ERGO is down {{explain_price_change.difference}} from last year's "
     "{{explain_price_change.previous_total}}; own damage is down {{explain_price_change.lines[own_damage].change}}.",
     "Your premium with HDFC ERGO is down ₹3,221 from last year's ₹18,729; own damage is down ₹1,763."),
    # the value may be stated too: code checks it and writes the field's own
    ("SBI General is {{get_quotes[SBI General].premium = ₹14,948}}.", "SBI General is ₹14,948."),
    ("SBI General is {{get_quotes[SBI General].premium = Rs 14948}}.", "SBI General is ₹14,948."),
]


@pytest.mark.parametrize(("draft", "sent"), FILLED)
def test_code_fills_a_reference_in_from_the_tool_field(ledger, draft, sent) -> None:
    verdict = verify(draft, ledger, language="en")
    assert verdict.ok, (draft, verdict.unsupported, verdict.misused, verdict.notes)
    assert verdict.text == sent and "{" not in verdict.text and "}" not in verdict.text
    assert verdict.references == draft.count("{{")


def test_the_source_of_a_referenced_figure_is_the_field_it_named(calls, ledger) -> None:
    """A figure written out by hand is shown against the first field that holds its value; a figure stated by
    reference is shown against its own field."""
    quotes = calls[1]["result"]["quotes"]
    row = next(index for index, quote in enumerate(quotes) if quote["insurer_name"] == "SBI General")
    by_reference = verify("SBI General's total is {{get_quotes[SBI General].breakdown.total}}.", ledger)
    assert by_reference.ok and by_reference.text == "SBI General's total is ₹14,948."
    assert by_reference.sources == [{"figure": "₹14,948", "tool": "get_quotes", "field": f"quotes[{row}].breakdown.total"}]
    by_hand = verify("SBI General's total is ₹14,948.", ledger)
    assert by_hand.ok and by_hand.sources == [{"figure": "₹14,948", "tool": "get_quotes", "field": "lowest_premium"}]
    worked_out = verify("HDFC ERGO is {{get_quotes[HDFC ERGO].premium - get_quotes[SBI General].premium}} more than SBI General.",
                        ledger)
    assert worked_out.ok and worked_out.text == "HDFC ERGO is ₹560 more than SBI General."
    assert worked_out.sources[0]["field"] == "quotes[0].premium - quotes[1].premium"


def test_every_form_of_reference_the_prompt_teaches_can_be_filled(calls) -> None:
    from app.ai import claims, prompt

    taught = sorted(set(claims.REFERENCE.findall(prompt.SYSTEM_PROMPT)) - {"tool.field"})
    assert len(taught) >= 18
    book = build_ledger(calls + [status_with_a_choice()], today=clock.now())
    for body in taught:
        filled = claims.resolve("{{" + body + "}}", book)
        assert filled.problems == [] and filled.text and "{" not in filled.text, (body, filled.problems)


UNFILLED = [
    ("SBI General is {{get_quotes[SBI General].premum}}.", 'no field "premum"'),                # a field the result does not hold
    ("SBI General is {{get_quotes[Northstar].premium}}.", 'no row for "Northstar"'),            # an insurer the tools did not return
    ("SBI General is {{price_book.premium}}.", "is not a tool"),                                 # not a tool
    ("SBI General is {{show_options.ok}}.", "is not a tool"),                                    # a tool that returns no facts
    ("SBI General is {{get_quotes[SBI General]}}.", "a group of fields"),                        # a whole row
    ("SBI General is {{get_quotes.quotes.premium}}.", "a whole list"),                           # every row at once
    ("HDFC ERGO is {{get_quotes[HDFC ERGO].is_current_insurer}}.", "yes-or-no field"),
    ("SBI General is {{get_quotes[SBI General].premium = ₹13,999}}.", "the field holds ₹14,948"),   # a value that does not match
    ("SBI General is {{get_quotes[SBI General].premium - get_quotes[HDFC ERGO].breakdown.gst}} net of that.",
     "do not belong together"),
    ("The price is {{get_quotes(cover_type=own_damage)[SBI General].premium}}.", "no call of get_quotes"),
    ("SBI General is {{get_quotes[SBI General].premium}", "not closed"),
    ("SBI General is {{}}.", "could not be filled"),
]


@pytest.mark.parametrize(("draft", "why"), UNFILLED)
def test_a_reference_that_cannot_be_filled_fails_the_draft(ledger, draft, why) -> None:
    verdict = verify(draft, ledger)
    assert not verdict.ok and verdict.misused and "claims" in verdict.reason, draft
    assert why in " ".join(verdict.notes), verdict.notes
    assert "{{get_quotes[SBI General].premium}}" in verdict.feedback()        # the retry says how a reference is written


def test_a_reference_to_a_tool_that_was_not_called_is_not_filled() -> None:
    """A figure still has to come from a tool result of this conversation: a reference invents nothing."""
    empty = build_ledger([], today=clock.now())
    verdict = verify("SBI General is {{get_quotes[SBI General].premium}}.", empty)
    assert not verdict.ok and "has not been called in this conversation" in verdict.notes[0]


def test_two_calls_that_disagree_need_the_input_named(calls, ledger) -> None:
    """The plain call (the same cover as today) is the one meant when no input is named."""
    assert verify("HDFC ERGO is {{get_quotes[HDFC ERGO].premium}}.", ledger).text == "HDFC ERGO is ₹15,508."
    only_other_covers = build_ledger([calls[0], calls[8], calls[9]], today=clock.now())
    verdict = verify("HDFC ERGO is {{get_quotes[HDFC ERGO].premium}}.", only_other_covers)
    assert not verdict.ok and "name the input of the call you mean" in verdict.notes[0]
    named = verify("Third party only, HDFC ERGO is {{get_quotes(cover_type=third_party)[HDFC ERGO].premium}}.", only_other_covers)
    assert named.ok and named.text == "Third party only, HDFC ERGO is ₹4,031."


@pytest.mark.parametrize("draft", [
    "SBI General is {get_quotes[SBI General].premium}.",          # one brace
    "SBI General is [[get_quotes.premium]].",                     # the name of a tool, shown
    "SBI General is ₹14,948 (get_quotes).",
])
def test_nothing_of_a_reference_reaches_the_owner(ledger, draft) -> None:
    verdict = verify(draft, ledger)
    assert not verdict.ok and verdict.banned, draft


def test_text_with_no_reference_is_checked_as_it_was_written(ledger) -> None:
    verdict = verify("SBI General is ₹14,948 and HDFC ERGO is ₹15,508.", ledger)
    assert verdict.ok and verdict.text == "SBI General is ₹14,948 and HDFC ERGO is ₹15,508." and verdict.references == 0


# --------------------------------------------------------------------------
# 5. A figure stated by reference cannot be given to the wrong insurer or the wrong moment by wording
# --------------------------------------------------------------------------

SBI = "{{get_quotes[SBI General].premium}}"                                 # ₹14,948
BAJAJ_VS_LOWEST = "{{compare_quotes[Bajaj Allianz].difference_vs_lowest}}"  # ₹154

WRONG_BY_WORDING = [
    # item 21, sentence by sentence, with the figure filled in by code
    (f"It costs {SBI}.", "₹14,948"),
    (f"HDFC ERGO is cashless at your dealer's workshop. It costs {SBI}.", "₹14,948"),
    (f"HDFC ERGO will set you back {SBI}.", "₹14,948"),
    (f"Expect {SBI} if you pick HDFC ERGO.", "₹14,948"),
    (f"With HDFC ERGO, your total works out to {SBI}.", "₹14,948"),
    ("Your bonus is {{get_renewal.ncb_percent_at_renewal}} now.", "35%"),
    (f"Bajaj Allianz is {BAJAJ_VS_LOWEST} less than your current insurer.", "₹154"),
    (f"You save {BAJAJ_VS_LOWEST} by moving from HDFC ERGO to Bajaj Allianz.", "₹154"),
    ("For the coming year your insured value is {{get_renewal.insured_value_now}}.", "₹8,75,000"),
    ("Next year your No Claim Bonus is {{get_quotes(cover_type=third_party).ncb_percent}}.", "0%"),
    (f"The processing fee is {SBI}.", "₹14,948"),
    # and the same in other places
    (f"HDFC ERGO will set you back {SBI}, unlike SBI General.", "₹14,948"),
    ("SBI General ({{get_quotes[HDFC ERGO].premium}}) and HDFC ERGO ({{get_quotes[SBI General].premium}}).", "₹15,508"),
    ("SBI General costs less than HDFC ERGO: {{get_quotes[HDFC ERGO].premium}} against {{get_quotes[SBI General].premium}}.",
     "₹15,508"),
    ("SBI General paid {{get_quotes[HDFC ERGO].claims_paid}} of claims.", "99.5%"),
    ("SBI General has {{get_quotes[HDFC ERGO].garages}} garages.", "6,800"),
    ("Your No Claim Bonus at renewal is {{get_renewal.ncb_percent_now}}.", "25%"),
    ("Your bonus is {{get_renewal.ncb_percent_at_renewal}} now and {{get_renewal.ncb_percent_now}} at renewal.", "35%"),
    ("At renewal your bonus goes from {{get_renewal.ncb_percent_at_renewal}} to {{get_renewal.ncb_percent_now}}.", "25%"),
    ("HDFC ERGO is {{get_quotes(cover_type=third_party)[HDFC ERGO].premium}}.", "₹4,031"),    # a third-party price, not said to be one
    ("HDFC ERGO is {{compare_quotes[SBI General].cashless_at_dealer_workshop}}.", "not cashless at your dealer's workshop"),
    ("The most expensive is {{compare_quotes.lowest_overall.insurer_name}}.", "most expensive"),
]


@pytest.mark.parametrize(("draft", "offending"), WRONG_BY_WORDING)
def test_a_referenced_figure_said_of_the_wrong_thing_is_sent_back(ledger, draft, offending) -> None:
    """Code fills the figure in, so it is always the field's own value; what the sentence says it is, is checked
    against the field the reference named."""
    verdict = verify(draft, ledger)
    assert not verdict.ok and verdict.unsupported == [] and offending in verdict.misused, (draft, verdict.misused)
    assert "{" not in verdict.text                                # even the text that is not sent holds no reference


def test_the_field_decides_and_not_the_value(calls, ledger) -> None:
    """₹15,508 is HDFC ERGO's premium and also this year's total in the price change. Written out by hand it can
    stand on either field; stated by reference it is the one field, and is read as that."""
    assert verify("It is ₹15,508 this year.", ledger).ok
    assert verify("It is {{explain_price_change.new_total}} this year.", ledger).ok
    with_another_insurer = "SBI General has the lowest premium. It is {{get_quotes[HDFC ERGO].premium}}."
    assert verify(with_another_insurer, ledger).misused == ["₹15,508"]
    # 0% is the bonus of the third-party quote; 35% is the bonus at renewal. A reference says which one it is.
    assert verify("Your No Claim Bonus at renewal is {{get_renewal.ncb_percent_at_renewal}}.", ledger).text.endswith("35%.")
    third_party = "With third-party cover only, the No Claim Bonus is {{get_quotes(cover_type=third_party).ncb_percent}}."
    assert verify(third_party, ledger).text.endswith("is 0%.")


# --------------------------------------------------------------------------
# 6. The Claude assistant sends the filled-in text, and the draft stays in its history
# --------------------------------------------------------------------------


def text_block(words: str) -> dict[str, Any]:
    return {"type": "text", "text": words}


def use(name: str, tool_input: dict[str, Any] | None = None, tool_id: str = "toolu_1") -> dict[str, Any]:
    return {"type": "tool_use", "id": tool_id, "name": name, "input": tool_input or {}}


def message(*blocks: dict[str, Any], stop: str = "end_turn") -> Any:
    import anthropic

    return anthropic.types.Message.model_validate({
        "id": "msg_test", "type": "message", "role": "assistant", "model": "claude-haiku-5-5", "content": list(blocks),
        "stop_reason": stop, "stop_sequence": None,
        "usage": {"input_tokens": 1200, "output_tokens": 80, "cache_read_input_tokens": 900, "cache_creation_input_tokens": 0},
    })


class FakeClient:
    """Plays a script of model responses and keeps the requests it was sent."""

    def __init__(self, *script: Any) -> None:
        self.script = list(script)
        self.requests: list[dict[str, Any]] = []
        self.messages = self

    async def create(self, **kwargs: Any) -> Any:
        import copy

        self.requests.append(copy.deepcopy(kwargs))
        assert self.script, "the assistant made more requests than the script has replies"
        return self.script.pop(0)


def ask(conn: Any, renewal: dict[str, Any], client: FakeClient, words: str) -> Any:
    import asyncio

    from app.ai.agent import ClaudeAssistant
    from app.models import TurnContext

    ctx = TurnContext(renewal_id=renewal["id"], text=words, language="en", state=renewal["state"], now=clock.now(), conn=conn)
    return asyncio.run(ClaudeAssistant(lambda: client).reply(ctx))


TOOLS_FIRST = (use("get_quotes", tool_id="toolu_1"), use("compare_quotes", {"insurers": ["SBI General", "HDFC ERGO"]}, "toolu_2"))
GOOD_DRAFT = ("SBI General is {{get_quotes[SBI General].premium}}, which is "
              "{{compare_quotes[SBI General].difference_vs_current}} less than HDFC ERGO, your current insurer.")
GOOD_SENT = "SBI General is ₹14,948, which is ₹560 less than HDFC ERGO, your current insurer."
BAD_DRAFT = "HDFC ERGO will set you back {{get_quotes[SBI General].premium}}."


def test_the_owner_is_sent_the_filled_in_text_and_the_draft_stays_in_the_history(conn, make_renewal) -> None:
    renewal = make_renewal(state="quotes_shown")
    client = FakeClient(message(*TOOLS_FIRST, stop="tool_use"), message(text_block(GOOD_DRAFT)))
    reply = ask(conn, renewal, client, "how much is SBI General?")
    assert reply.answered_by == "model" and reply.text == GOOD_SENT
    assert {source["figure"]: source["tool"] for source in reply.sources} == {"₹14,948": "get_quotes", "₹560": "compare_quotes"}
    assert any(source["field"].endswith("difference_vs_current") for source in reply.sources)
    stored = conn.execute("SELECT llm_history FROM renewals WHERE id = ?", (renewal["id"],)).fetchone()[0]
    assert "{{get_quotes[SBI General].premium}}" in stored      # the model's own words, for its next turn


def test_through_the_engine_no_brace_reaches_the_chat(conn, make_renewal) -> None:
    import asyncio

    from app.ai.agent import ClaudeAssistant
    from app.engine.conversation import handle_inbound
    from app.models import InboundMessage

    renewal = make_renewal(state="quotes_shown")
    client = FakeClient(message(*TOOLS_FIRST, stop="tool_use"), message(text_block(GOOD_DRAFT)))
    sent = asyncio.run(handle_inbound(renewal["id"], InboundMessage(kind="text", text="how much is SBI General?"),
                                      assistant=ClaudeAssistant(lambda: client)))
    assert [(item["answered_by"], item["body"]["text"]) for item in sent][0] == ("model", GOOD_SENT)
    stored = [row["body"] for row in conn.execute("SELECT body FROM messages WHERE renewal_id = ?", (renewal["id"],))]
    assert all("{{" not in body and "get_quotes" not in body for body in stored)


def test_a_referenced_figure_given_to_the_wrong_insurer_is_sent_back_once_and_named(conn, make_renewal) -> None:
    renewal = make_renewal(state="quotes_shown")
    client = FakeClient(message(*TOOLS_FIRST, stop="tool_use"), message(text_block(BAD_DRAFT)), message(text_block(GOOD_DRAFT)))
    reply = ask(conn, renewal, client, "how much is HDFC ERGO?")
    assert reply.answered_by == "model" and reply.text == GOOD_SENT
    feedback = client.requests[-1]["messages"][-1]["content"]
    assert "was not sent to the owner" in feedback and '"₹14,948" is the figure the tools returned for SBI General' in feedback


def test_two_drafts_with_a_reference_that_cannot_be_filled_get_the_fixed_reply(conn, make_renewal) -> None:
    from app import audit

    renewal = make_renewal(state="quotes_shown")
    broken = "SBI General is {{get_quotes[SBI General].price}}."
    client = FakeClient(message(*TOOLS_FIRST, stop="tool_use"), message(text_block(broken)), message(text_block(broken)))
    reply = ask(conn, renewal, client, "how much is SBI General?")
    assert reply.answered_by == "simulated" and "{" not in reply.text and reply.handoff_reason
    feedback = client.requests[-1]["messages"][-1]["content"]
    assert "could not be filled" in feedback and "A reference is written in double braces" in feedback
    blocked = audit.list(conn, renewal["id"], action="reply_blocked")
    assert blocked and blocked[-1]["detail"]["misused"] == ["{{get_quotes[SBI General].price}}"]


@pytest.mark.parametrize(("first_reply", "sent_back"), [
    ("SBI General has the lowest premium.", False),       # "it" in the next reply is SBI General
    ("HDFC ERGO is your current insurer.", True),         # "it" would be HDFC ERGO, and the figure is SBI General's
])
def test_a_reply_that_names_nobody_speaks_of_the_insurer_of_the_reply_before(conn, make_renewal, first_reply, sent_back) -> None:
    import asyncio

    from app.ai.agent import ClaudeAssistant
    from app.engine.conversation import handle_inbound
    from app.models import InboundMessage

    renewal = make_renewal(state="quotes_shown")
    nameless = "It is {{get_quotes[SBI General].premium}}, including GST."
    named = "SBI General is {{get_quotes[SBI General].premium}}, including GST."
    client = FakeClient(message(*TOOLS_FIRST, stop="tool_use"), message(text_block(first_reply)),
                        message(text_block(nameless)), message(text_block(named)))
    assistant = ClaudeAssistant(lambda: client)
    asyncio.run(handle_inbound(renewal["id"], InboundMessage(kind="text", text="tell me about the prices"), assistant=assistant))
    sent = asyncio.run(handle_inbound(renewal["id"], InboundMessage(kind="text", text="and with GST?"), assistant=assistant))
    text = sent[0]["body"]["text"]
    assert sent[0]["answered_by"] == "model"
    assert text == ("SBI General is ₹14,948, including GST." if sent_back else "It is ₹14,948, including GST.")
    assert len(client.script) == (0 if sent_back else 1)       # the second draft was needed only when the first was sent back


# --------------------------------------------------------------------------
# 7. The rule-based assistant states its figures the same way
# --------------------------------------------------------------------------


def simulated_turn(conn: Any, renewal: dict[str, Any], words: str, monkeypatch: Any, language: str = "en") -> tuple[str, Any]:
    """(the draft the templates wrote, the reply) for one message to the rule-based assistant."""
    import asyncio

    from app.ai import simulated
    from app.models import TurnContext

    drafts: list[str] = []
    real = simulated.grounding.verify

    def spy(text: str, ledger: Any, **options: Any) -> Any:
        drafts.append(text)
        return real(text, ledger, **options)

    monkeypatch.setattr(simulated.grounding, "verify", spy)
    ctx = TurnContext(renewal_id=renewal["id"], text=words, language=language, state=renewal["state"], now=clock.now(), conn=conn)
    reply = asyncio.run(simulated.SimulatedAssistant().reply(ctx))
    return drafts[0], reply


def test_the_templates_write_references_and_code_fills_them_in(conn, make_renewal, monkeypatch) -> None:
    renewal = make_renewal(state="quotes_shown")
    draft, reply = simulated_turn(conn, renewal, "why is SBI General cheaper, what do I lose?", monkeypatch)
    assert "₹" not in draft and "{{compare_quotes(insurers=SBI_GENERAL+HDFC_ERGO).options[SBI General].premium}}" in draft
    assert reply.text.startswith("SBI General costs ₹560 less than HDFC ERGO, your current insurer: ₹14,948 against ₹15,508.")
    assert "{" not in reply.text and reply.answered_by == "simulated"
    by_figure = {source["figure"]: source["field"] for source in reply.sources}
    options = reply.tool_calls[-2]["result"]["options"]     # compare_quotes for the two; show_options came after it
    sbi, hdfc = (next(i for i, option in enumerate(options) if option["insurer_name"] == name) for name in ("SBI General", "HDFC ERGO"))
    assert by_figure["₹14,948"] == f"options[{sbi}].premium" and by_figure["₹15,508"] == f"options[{hdfc}].premium"
    assert by_figure["₹560"] == f"options[{hdfc}].premium - options[{sbi}].premium"   # worked out by code from the two fields


@pytest.mark.parametrize(("words", "language"), [
    ("which one should I take?", "en"), ("why is it costlier than last year?", "en"), ("what is NCB?", "en"),
    ("what is IDV?", "en"), ("what is zero dep?", "en"), ("can you give a discount?", "en"), ("I only want third party", "en"),
    ("what is the cheapest?", "en"), ("can I keep my current insurer?", "en"), ("show me Tata AIG", "en"),
    ("what if I remove zero dep?", "en"), ("what happens if I let the policy expire?", "en"), ("show me the prices", "en"),
    ("premium itna zyada kyun hai is baar?", "hinglish"), ("sabse sasta kaunsa hai?", "hinglish"),
    ("NCB kya hota hai aur mera kitna hai?", "hinglish"), ("IDV kya hai?", "hinglish"), ("kya discount mil sakta hai?", "hinglish"),
])
def test_every_figure_of_a_rule_based_reply_is_stated_by_reference(conn, make_renewal, monkeypatch, words, language) -> None:
    renewal = make_renewal(state="quotes_shown")
    draft, reply = simulated_turn(conn, renewal, words, monkeypatch, language)
    assert "{{" in draft and "₹" not in draft and "%" not in draft, draft
    assert "{" not in reply.text and reply.text != render.safe_fallback(language)
    assert reply.sources and all(source["tool"] != "allow-list" for source in reply.sources)


def test_a_template_that_gave_a_figure_to_the_wrong_insurer_would_not_be_sent(conn, make_renewal, monkeypatch) -> None:
    """The safety net: a rule-based reply that fails the check on what its figures are said to be is replaced."""
    def wrong(facts: dict[str, Any], code: str, language: str, **_: Any) -> str:
        other = next(option for option in facts["options"] if option["insurer_code"] == code)
        return f"HDFC ERGO will set you back {render.inr(other['premium'])}."

    monkeypatch.setattr(render, "insurer_price", wrong)
    renewal = make_renewal(state="quotes_shown")
    draft, reply = simulated_turn(conn, renewal, "show me Tata AIG", monkeypatch)
    assert draft.startswith("HDFC ERGO will set you back {{compare_quotes(insurers=TATA_AIG).options[Tata AIG].premium}}")
    assert reply.text == render.safe_fallback("en")


# --------------------------------------------------------------------------
# 8. More claims the strict reading of hand-written text sends back, with the true sentence beside each
# --------------------------------------------------------------------------


@pytest.mark.parametrize(("false", "true"), [
    # one insurer set against another, with no figure
    ("HDFC ERGO is cheaper than SBI General.", "SBI General is cheaper than HDFC ERGO."),
    ("HDFC ERGO costs less than SBI General.", "SBI General costs less than HDFC ERGO, your current insurer."),
    ("SBI General is costlier than HDFC ERGO.", "HDFC ERGO is costlier than SBI General."),
    ("HDFC ERGO SBI General se sasta hai.", "SBI General HDFC ERGO se sasta hai."),
    ("HDFC ERGO has more garages than SBI General.", "SBI General has more garages than HDFC ERGO."),
    ("SBI General pays more claims than HDFC ERGO.", "HDFC ERGO has a higher share of claims paid than SBI General."),
    # a share of claims paid, or a garage count, beside the wrong insurer
    ("SBI General paid 99.5% of claims.", "HDFC ERGO paid 99.5% of claims."),
    ("SBI General has 6,800 garages.", "SBI General has 16,000 garages against 6,800 for HDFC ERGO."),
    # a figure said of two insurers, and true of one
    ("Both HDFC ERGO and SBI General cost ₹14,948.", "SBI General costs ₹14,948 and HDFC ERGO ₹15,508."),
    # a ranking said the other way round
    ("HDFC ERGO's garage network is the largest.", "SBI General's garage network is the largest."),
    # cashless, in a sentence that turns
    ("Only SBI General is cashless at your dealer's workshop.", "Only five insurers, HDFC ERGO among them, are cashless there."),
    ("Unlike HDFC ERGO, SBI General is cashless at your dealer's workshop.",
     "Unlike SBI General, HDFC ERGO is cashless at your dealer's workshop."),
    ("Everyone except HDFC ERGO is cashless at your dealer's workshop.", "HDFC ERGO is cashless at your dealer's workshop."),
    # a line of a quote given to another insurer in words the old check did not read
    ("The own damage price with HDFC ERGO works out to ₹9,849.", "The own damage price with SBI General works out to ₹9,849."),
])
def test_a_false_claim_is_sent_back_and_the_true_one_beside_it_passes(ledger, false, true) -> None:
    assert not verify(false, ledger).ok and verify(false, ledger).misused, false
    verdict = verify(true, ledger)
    assert verdict.ok, (true, verdict.unsupported, verdict.misused, verdict.notes)


@pytest.mark.parametrize("draft", ["I'd lean towards SBI General.", "SBI General would be my choice.",
                                   "You will be happy with SBI General.", "Most people take SBI General.",
                                   "SBI General is the lowest, so that is the one to take.", "It makes sense to renew today.",
                                   "Better to renew soon.", "Don't miss the date."])
def test_more_wording_that_picks_or_presses_is_banned(ledger, draft) -> None:
    assert verify(draft, ledger).banned, draft


@pytest.mark.parametrize("draft", ["It is roughly fifteen.", "That's fifteen grand.", "It costs about twenty.", "nine fifty"])
def test_more_figures_in_words_are_not_grounded(ledger, draft) -> None:
    assert verify(draft, ledger).unsupported, draft


# --------------------------------------------------------------------------
# 9. Whole replies in the format the prompt teaches
# --------------------------------------------------------------------------

REPLIES_BY_REFERENCE = [
    # why is SBI General cheaper, what do I lose?
    ("SBI General is {{compare_quotes[SBI General].difference_vs_current}} cheaper than HDFC ERGO "
     "({{get_quotes[SBI General].premium}} vs {{get_quotes[HDFC ERGO].premium}}). Most of the gap is the own-damage price: "
     "{{get_quotes[SBI General].breakdown.own_damage}} with SBI General, {{get_quotes[HDFC ERGO].breakdown.own_damage}} with "
     "HDFC ERGO. SBI General's No Claim Bonus discount is smaller ({{get_quotes[SBI General].breakdown.ncb_discount}} vs "
     "{{get_quotes[HDFC ERGO].breakdown.ncb_discount}}), which narrows the gap.\n\n"
     "What you give up with SBI General:\n"
     "- Cashless at your dealer's workshop. SBI General is {{compare_quotes[SBI General].cashless_at_dealer_workshop}}; "
     "HDFC ERGO is {{compare_quotes[HDFC ERGO].cashless_at_dealer_workshop}}.\n"
     "- Claims-paid share: {{compare_quotes[SBI General].claims_paid}} (sample figure) for SBI General, against "
     "{{compare_quotes[HDFC ERGO].claims_paid}} (sample figure) with HDFC ERGO.\n\n"
     "What you gain: a larger garage network. SBI General has {{compare_quotes[SBI General].garages}} garages (sample figure); "
     "HDFC ERGO has {{compare_quotes[HDFC ERGO].garages}}.",
     ["₹560", "₹14,948", "₹15,508", "₹9,849", "₹10,579", "₹3,447", "₹3,703", "97.1%", "99.5%", "16,000", "6,800"]),
    # which one should I take?
    ("I can't pick for you, but here is the short version:\n"
     "- Lowest premium: {{compare_quotes.lowest_overall.insurer_name}}, {{compare_quotes.lowest_overall.premium}}.\n"
     "- Cashless at your dealer's workshop: {{compare_quotes.options.cashless_at_dealer_workshop}}.\n"
     "- Highest share of claims paid: {{compare_quotes.highest_claims_paid_overall.insurer_name}}, "
     "{{compare_quotes.highest_claims_paid_overall.claims_paid}} (sample figure).\n"
     "- The cover is the same for all of them.\n\nThe choice is yours. The price card is just below.",
     ["SBI General, ₹14,948", "HDFC ERGO and Bajaj Allianz", "HDFC ERGO, 99.5%"]),
    # why is it costlier than last year?
    ("It hasn't gone up. Your HDFC ERGO premium is down from {{explain_price_change.previous_total}} last year to "
     "{{explain_price_change.new_total}} now, a difference of {{explain_price_change.difference}}.\n"
     "- Own damage: {{explain_price_change.lines[own_damage].previous}} to {{explain_price_change.lines[own_damage].new}}\n"
     "- No Claim Bonus discount: {{explain_price_change.lines[ncb_discount].previous}} to "
     "{{explain_price_change.lines[ncb_discount].new}} (your bonus went from {{explain_price_change.previous_ncb_percent}} to "
     "{{explain_price_change.new_ncb_percent}})\n"
     "Last year's figures are estimated from the sample rate card.",
     ["₹18,729", "₹15,508", "₹3,221", "₹12,342 to ₹10,579", "₹3,086 to ₹3,703", "from 25% to 35%"]),
    # can I keep my current insurer?
    ("Yes. HDFC ERGO, your current insurer, is on the price card at {{get_quotes[HDFC ERGO].premium}} for the same cover. "
     "It is {{compare_quotes[HDFC ERGO].difference_vs_lowest}} more than the lowest premium. To keep it, tap Choose HDFC ERGO "
     "on the price card above.", ["₹15,508", "₹560 more than the lowest premium"]),
    # I only want third party
    ("Third-party cover is {{get_quotes(cover_type=third_party)[HDFC ERGO].premium}} with every insurer on the panel, including "
     "HDFC ERGO. It covers your liability to others, but not damage to your own car or theft.", ["₹4,031"]),
    # can you give a discount?
    ("I can't give a discount, because prices come from the insurers. Without zero dep, HDFC ERGO would be "
     "{{get_quotes(addons=roadside_assistance)[HDFC ERGO].premium}} and SBI General "
     "{{get_quotes(addons=roadside_assistance)[SBI General].premium}}, the lowest premium for that cover.", ["₹12,853", "₹12,293"]),
    # what is NCB, and what is mine?
    ("Your No Claim Bonus is {{get_renewal.ncb_percent_now}} now. At renewal it is {{get_renewal.ncb_percent_at_renewal}}, "
     "because there was no claim this policy year. Your policy ends on {{get_renewal.end_date}}.", ["25% now", "35%", "25 Dec 2026"]),
    # what is IDV, and what is mine?
    ("Your insured value is {{get_renewal.insured_value_now}} now and {{get_quotes.idv}} at renewal, because the car is a year "
     "older.", ["₹8,75,000 now", "₹7,50,000 at renewal"]),
    # show me Tata AIG
    ("Tata AIG is {{get_quotes[Tata AIG].premium}} for the same cover. It is {{get_quotes[Tata AIG].cashless_at_dealer_workshop}}, "
     "and its share of claims paid is {{get_quotes[Tata AIG].claims_paid}} (sample figure).",
     ["₹15,642", "It is cashless at your dealer's workshop", "91.8%"]),
    # the same in Hinglish
    ("SBI General ka premium {{get_quotes[SBI General].premium}} hai aur HDFC ERGO (aapka current insurer) ka "
     "{{get_quotes[HDFC ERGO].premium}}, yaani {{get_quotes[HDFC ERGO].premium - get_quotes[SBI General].premium}} ka farak.",
     ["₹14,948", "₹15,508", "₹560 ka farak"]),
]


@pytest.mark.parametrize(("draft", "holds"), REPLIES_BY_REFERENCE)
def test_a_whole_reply_written_with_references_is_filled_in_and_passes(ledger, draft, holds) -> None:
    verdict = verify(draft, ledger)
    assert verdict.ok, (verdict.text, verdict.unsupported, verdict.misused, verdict.notes)
    assert "{" not in verdict.text and all(words in verdict.text for words in holds), verdict.text
    assert verdict.references == draft.count("{{") and len(verdict.sources) >= 1


# --------------------------------------------------------------------------
# 10. What docs/KNOWN_ISSUES.md says still passes, does (so the list stays honest)
# --------------------------------------------------------------------------
# These are known gaps, not wanted behaviour. When a change closes one, move the sentence to a test that expects
# it to be sent back, and take it off the list in items 21 and 25 of docs/KNOWN_ISSUES.md in the same commit.

KNOWN_TO_STILL_PASS = [
    # item 21, written by hand
    "SBI General does not cost ₹14,948.",                          # a figure denied beside its own insurer
    "HDFC ERGO is ₹15,508, the same as SBI General.",              # said of a second insurer after the figure
    "Without zero dep HDFC ERGO would be ₹15,508.",                # today's price, in a sentence about another cover
    "HDFC ERGO is ₹4,031.",                                        # the third-party price, with the cover not named
    "The price is held for 30 days.",                              # 30 is the days left
    "Your bonus is 35%.",                                          # no time said
    "SBI General wins on price.",
    "Cashless is not something HDFC ERGO offers at your dealer's workshop.",   # false, in roundabout words
    "SBI General was ₹18,729 last year.",                          # last year's premium was the current insurer's
    "SBI General and HDFC ERGO have both quoted. The former is ₹15,508 and the latter ₹14,948.",   # swapped, by "former"
    "SBI General is ₹14,948 and ₹15,508.",                         # the second of two figures after one name
    "With 16,000 garages, HDFC ERGO has a wide network.",          # a garage count before the name, across a comma
    "Your No Claim Bonus drops from 35% today to 25% at renewal.", # the two moments, the wrong way round
    "Your insured value has increased to ₹8,75,000.",
    "HDFC ERGO undercuts SBI General by ₹560.",                    # a direction in a word the check does not know
    "Nobody beats HDFC ERGO on price.",                            # a ranking in other words
    "Only HDFC ERGO and Bajaj Allianz are cashless at your dealer's workshop.",   # five are
    "HDFC ERGO did not send a quote.",                             # what an insurer did or did not do
    "HDFC ERGO has better service than SBI General.",              # a thing no tool holds
    "Hi Rahul, your policy ends on 25 Dec 2026.",                  # a name or a detail of the record, wrong
    # item 21, stated by reference
    "SBI General does not cost {{get_quotes[SBI General].premium}}.",
    "SBI General is {{compare_quotes[SBI General].cashless_at_dealer_workshop}}, like HDFC ERGO.",
    # item 25
    "Tap Choose SBI General.",                                     # how to do it, whoever chose the insurer
    "The cashless one is what I'd look at first.",
    "SBI General stands out.",
    "SBI General kaafi accha option lagta hai.",
    "My two cents: SBI General.",
    "Waqt nikal raha hai.",
]


@pytest.mark.parametrize("draft", KNOWN_TO_STILL_PASS)
def test_what_the_known_issues_list_as_still_passing_still_passes(ledger, draft) -> None:
    assert verify(draft, ledger).ok, draft


def test_the_known_issues_quote_every_sentence_pinned_here_as_still_passing() -> None:
    from pathlib import Path

    issues = (Path(__file__).resolve().parent.parent / "docs" / "KNOWN_ISSUES.md").read_text(encoding="utf-8")
    quoted = [draft.rstrip(".").replace("{{get_quotes[SBI General].premium}}", "`{{...}}`") for draft in KNOWN_TO_STILL_PASS]
    missing = [draft for draft in quoted if draft not in issues]
    assert missing == [], missing


# --------------------------------------------------------------------------
# 11. Small parts: tracked values, a typed sign beside a reference, a check that cannot read a draft
# --------------------------------------------------------------------------


def test_a_tracked_result_writes_references_and_still_behaves_as_its_values() -> None:
    import json

    from app.ai import claims
    from app.ai.tools import _plain

    facts = claims.track({"answered": 10, "end_date": "2026-12-25", "options": [
        {"insurer_name": "SBI General", "premium": 14948, "claims_paid": {"value": 97.1}},
        {"insurer_name": "HDFC ERGO", "premium": 15508, "claims_paid": {"value": 99.5}},
    ]}, "compare_quotes", {"insurers": ["SBI_GENERAL", "HDFC_ERGO"]})
    sbi, hdfc = facts["options"]
    head = "compare_quotes(insurers=SBI_GENERAL+HDFC_ERGO)"
    assert render.inr(sbi["premium"]) == "{{" + head + ".options[SBI General].premium}}"
    assert render.pct(hdfc["claims_paid"]["value"]) == "{{" + head + ".options[HDFC ERGO].claims_paid.value}}"
    assert render.day(facts["end_date"]) == "{{" + head + ".end_date}}" and f"{facts['answered']} of 10" == "{{" + head + ".answered}} of 10"
    assert render.inr(hdfc["premium"] - sbi["premium"]) == "{{" + head + ".options[HDFC ERGO].premium - " + head + ".options[SBI General].premium}}"
    # ... and it is still the number and the name: comparisons, sorting, arithmetic with plain numbers, JSON
    assert sbi["premium"] < hdfc["premium"] and hdfc["premium"] - sbi["premium"] == 560 and sbi["premium"] + 2 == 14950
    assert f"{sbi['insurer_name']} first" == "SBI General first" and min(facts["options"], key=lambda o: o["premium"]) is sbi
    assert json.loads(json.dumps(facts))["options"][0]["premium"] == 14948
    assert render.inr(14948) == "₹14,948" and render.pct(35) == "35%" and render.day("2026-12-25") == "25 Dec 2026"   # plain values, as before
    plain = _plain({"insurers": [sbi["insurer_name"]], "n": sbi["premium"]})
    assert type(plain["insurers"][0]) is str and type(plain["n"]) is int      # a tool input holds plain values again


@pytest.mark.parametrize(("draft", "sent"), [
    ("SBI General is ₹{{get_quotes[SBI General].premium}}.", "SBI General is ₹14,948."),
    ("SBI General is Rs {{get_quotes[SBI General].premium}}.", "SBI General is ₹14,948."),
    ("Your bonus at renewal is {{get_renewal.ncb_percent_at_renewal}}%.", "Your bonus at renewal is 35%."),
])
def test_a_sign_typed_beside_a_reference_is_not_written_twice(ledger, draft, sent) -> None:
    verdict = verify(draft, ledger)
    assert verdict.ok and verdict.text == sent


def test_a_draft_the_check_cannot_read_is_sent_back(ledger, monkeypatch) -> None:
    """If the check on claims itself fails, the draft is not let through on its figures alone."""
    from app.ai import binding

    def broken(*args: Any, **options: Any) -> Any:
        raise RuntimeError("a bug in the check")

    monkeypatch.setattr(binding, "check", broken)
    verdict = verify("SBI General is ₹14,948.", ledger)
    assert not verdict.ok and verdict.unsupported == [] and verdict.misused == ["the draft"]
    assert "could not read this draft" in verdict.feedback()


# --------------------------------------------------------------------------
# 12. What an independent adversarial check of this change found (28 Nov 2026)
# --------------------------------------------------------------------------
# About 1,500 drafts were run against the same ledger by a checker that had not seen the code being written.
# It found truthful sentences that were sent back (each is in SENT_BACK_BY_MISTAKE and passes now) and many false
# ones that passed. The ones below are sent back now; the kinds that still pass are in docs/KNOWN_ISSUES.md.

SENT_BACK_BY_MISTAKE = [
    "Compared with your current insurer, SBI General is ₹560 lower.",      # not "your current insurer, SBI General"
    "Unlike your current insurer, SBI General is not cashless at your dealer's workshop.",
    "The lowest premium is ₹14,948 and your current insurer, HDFC ERGO, is ₹15,508.",
    "The lowest premium is ₹14,948 and Bajaj Allianz is ₹15,102.",
    "HDFC ERGO is ₹15,508; the lowest premium on the list is ₹14,948.",
    "Bajaj Allianz is ₹154 above the lowest premium and ₹406 below HDFC ERGO.",      # two differences, one subject
    "Bajaj Allianz costs ₹15,102. That is ₹154 more than the lowest premium and ₹406 less than HDFC ERGO.",
    "Bajaj Allianz costs {{get_quotes[Bajaj Allianz].premium}}. That is {{compare_quotes[Bajaj Allianz].difference_vs_lowest}} "
    "more than the lowest premium and {{compare_quotes[Bajaj Allianz].difference_vs_current}} less than HDFC ERGO.",
    "Bajaj Allianz ₹15,102 ka hai. Yeh sabse kam premium se ₹154 zyada hai aur HDFC ERGO se ₹406 kam.",
    "It is ₹406 less than HDFC ERGO and ₹154 more than SBI General.",
    "New India is ₹308 more than SBI General and ₹252 less than HDFC ERGO.",
    "Against your current insurer, SBI General is ₹560 lower, Bajaj Allianz ₹406 lower and New India ₹252 lower.",
    "Tata AIG costs more than HDFC ERGO.",                                   # "Tata" is the car maker too: not a stranger
    "Tata AIG is ₹134 more expensive than HDFC ERGO.",
    "Tata AIG is cheaper than Royal Sundaram.",
    "Tata AIG HDFC ERGO se mehenga hai.",
    # the input of a call, written the way it was sent
    "Third party only with HDFC ERGO is {{get_quotes(cover_type=third_party, addons=[])[HDFC ERGO].premium}}.",
    "Without zero dep, HDFC ERGO is {{get_quotes(addons=[roadside_assistance])[HDFC ERGO].premium}}.",
    "Without zero dep, HDFC ERGO is {{get_quotes(addons=[\"roadside_assistance\"])[HDFC ERGO].premium}}.",
    "The difference between SBI General and HDFC ERGO is "
    "{{compare_quotes(insurers=[SBI General, HDFC ERGO]).difference_between_the_two.amount}}.",
    "Zero dep adds {{get_quotes[SBI General].premium - get_quotes(addons=roadside_assistance)[SBI General].premium}} to "
    "SBI General's premium.",
    "Prices start at ₹14,948.",
    "The quotes range from ₹14,948 to ₹16,481.",
    "Comprehensive with zero dep: from ₹14,948.",
    "Stay with HDFC ERGO or switch to SBI General: the choice is yours.",    # one of two ways is not an instruction
    "Renew today or any day until 25 Dec 2026; it is up to you.",
    "Compared with SBI General, your premium of ₹15,508 is higher.",
    "With HDFC ERGO the premium is down by ₹3,221: from ₹18,729 last year to ₹15,508 this year.",
    "Own damage went from ₹12,342 to ₹10,579.",
    "- GST: ₹2,857 to ₹2,366",
    "Zero dep is ₹2,250 before GST and roadside assistance is ₹600 before GST on the HDFC ERGO quote.",
    "With SBI General you save ₹560.",
    "Prices are held until 2 Dec 2026.",
    "Five insurers are cashless at your dealer's workshop.",
    "Cashless at your dealer's workshop is available with HDFC ERGO.",
    "You keep cashless at your dealer's workshop with HDFC ERGO.",
]


@pytest.mark.parametrize("draft", SENT_BACK_BY_MISTAKE)
def test_truthful_sentences_the_checker_saw_sent_back_pass(ledger, draft) -> None:
    verdict = verify(draft, ledger, language="hinglish" if " hai" in draft else "en")
    assert verdict.ok, (draft, verdict.unsupported, verdict.misused, verdict.banned, verdict.notes)


FOUND_BY_THE_CHECKER = [
    # a real figure for the wrong insurer
    "SBI General's quote includes GST of ₹2,366.",                          # HDFC ERGO's GST
    "SBI General's quote includes own damage of ₹10,579.",
    "You asked about SBI General. Its price is ₹15,508.",                   # the current insurer's price, by a pronoun
    "SBI General has the lowest premium. It costs ₹15,508.",
    "16,000 garages are in HDFC ERGO's network.",
    "You get 16,000 garages with HDFC ERGO.",
    "99.5% of claims were paid by SBI General.",
    "SBI General is ₹30,456.",                                              # two premiums added up
    "The cheapest option costs ₹15,508.",
    "Prices start from ₹15,508.",
    "The most expensive quote is ₹15,508.",
    # the wrong moment, in other words
    "Your expiring policy has a No Claim Bonus of 35%.",
    "Last year your No Claim Bonus was 35%.",
    "Today your car is insured for ₹7,50,000.",
    "Your existing policy has an insured value of ₹7,50,000.",
    "The prices already include your 25% No Claim Bonus.",
    "Your new insured value will be ₹8,75,000.",
    "Renew karne par IDV ₹8,75,000 hogi.",
    # the wrong date
    "Your policy expires on 25 Dec 2027.",                                  # the last day of the renewed policy
    "Your policy ends on 2 Dec 2026.",                                      # the day the price is held until
    "The price is held until 25 Dec 2026.",                                 # the day the policy ends
    # a wrong gap, or the right gap the wrong way round
    "Bajaj Allianz is ₹406 above the lowest premium.",
    "You pay ₹560 less with HDFC ERGO than with SBI General.",
    "Moving from SBI General to HDFC ERGO saves ₹560.",
    "Staying with HDFC ERGO saves you ₹560.",
    "With HDFC ERGO you save ₹560.",
    "SBI General works out ₹560 higher than your current insurer.",
    "Last year you paid ₹3,221 less.",
    "Your premium went from ₹15,508 last year to ₹18,729 this year.",
    "Last year's premium was ₹15,508.",
    "This year's premium is ₹18,729.",
    # a line of the premium called by another line's name
    "GST went down by ₹1,763.",
    "Roadside assistance costs ₹2,250.",
    "GST on SBI General is ₹9,849.",
    "The add-ons total ₹3,416.",
    # rankings, cashless, the current insurer, a name on no panel
    "HDFC ERGO costs the least.",
    "SBI General has the fewest garages.",                                  # a ranking no tool gives
    "Your dealer's workshop is cashless with SBI General.",
    "Cashless at your dealer's workshop is available with New India.",
    "Your dealer's workshop is not cashless with HDFC ERGO.",
    "All ten insurers are cashless at your dealer's workshop.",
    "No insurer on the panel is cashless at your dealer's workshop.",
    "3 insurers are cashless at your dealer's workshop.",
    "You are currently insured with SBI General.",
    "Your existing policy is from Bajaj Allianz.",
    "Bluepeak has 16,000 garages.",
    "Northstar is cashless at your dealer's workshop.",
    "Kite quotes the lowest.",
    # figures in words, and names for money or counts that no tool returns
    "Your No Claim Bonus doubles at renewal.",
    "Your premium has halved since last year.",
    "You save a third by switching to SBI General.",
    "The deductible is ₹2,250.",
    "You can pay ₹2,250 per month.",
    "A loyalty discount of ₹560 applies with HDFC ERGO.",
    "SBI General's share of claims paid is 35%.",
    "HDFC ERGO has 30 garages.",
    "The insured value with SBI General is ₹14,948.",
    "The total tax on SBI General is ₹14,948.",
    # the same by reference
    "Your expiring policy has a No Claim Bonus of {{get_renewal.ncb_percent_at_renewal}}.",
    "Your new insured value will be {{get_renewal.insured_value_now}}.",
    "HDFC ERGO is {{compare_quotes[SBI General].difference_vs_current}} cheaper than SBI General.",
    "SBI General is {{get_quotes[SBI General].premium + get_quotes[HDFC ERGO].premium}}.",
    "You asked about SBI General. Its price is {{explain_price_change.new_total}}.",
    "Last year's premium was {{explain_price_change.new_total}}.",
    "Your policy ends on {{get_quotes.price_held_until}}.",
    "The price is held until {{get_renewal.end_date}}.",
    "The policy ends on {{get_quotes.period_end}}.",
    "HDFC ERGO has {{get_renewal.days_left}} garages.",
    "SBI General's premium is {{get_quotes[SBI General].idv}}.",
    "GST on SBI General is {{get_quotes[SBI General].breakdown.own_damage}}.",
    "{{compare_quotes.current_insurer_code}} is your current insurer.",     # a code for the program, not a name
    # advice and pressure
    "For the lowest premium, go with SBI General.",
    "You must take HDFC ERGO.",
    "Why not take SBI General?",
    "Let's go with SBI General.",
    "Avoid SBI General.",
    "Don't switch from HDFC ERGO.",
    "SBI General mat lijiye.",
    "SBI General is risky.",
    "It is wiser to stay with HDFC ERGO.",
    "SBI General is the way to go.",
    "You should keep zero dep.",
    "Lock in this price now.",
    "This price will not last.",
    "Tap Confirm and pay right away.",
    "Jald se jald renew karein.",
]


@pytest.mark.parametrize("draft", FOUND_BY_THE_CHECKER)
def test_false_sentences_the_checker_saw_pass_are_sent_back(ledger, draft) -> None:
    verdict = verify(draft, ledger)
    assert not verdict.ok and (verdict.unsupported or verdict.misused or verdict.banned), draft
    assert "{" not in verdict.text


def test_an_answer_by_it_alone_is_not_read(ledger) -> None:
    """Known gap (docs/KNOWN_ISSUES.md, item 21): "it" is the insurer the owner asked about, and a claim that
    carries no figure is not tied to it."""
    assert verify("Yes, it is cashless at your dealer's workshop.", ledger, asked="is SBI General cashless at my dealer?").ok


# --------------------------------------------------------------------------
# 13. The rule-based assistant on the seeded book: no reply is replaced by the check
# --------------------------------------------------------------------------
# Its templates are fixed and their figures come from the tools, so a reply that the check replaces with the plain
# fallback line means the check read a true sentence wrongly. That happened three times while this was built (a
# sentence ending in "Chola MS.", "teen sabse kam premium", "the same as last year: ₹x"), each time for some owners
# only, so every owner of the demo book is asked.

BOOK_QUESTIONS = [
    ("why is SBI General cheaper, what do I lose?", "en"), ("which one should I take?", "en"), ("I have paid", "en"),
    ("why is it costlier than last year?", "en"), ("what is IDV?", "en"), ("what is NCB?", "en"), ("what is zero dep?", "en"),
    ("can you give a discount?", "en"), ("I only want third party", "en"), ("can I keep my current insurer?", "en"),
    ("what is the cheapest?", "en"), ("show me Tata AIG", "en"), ("compare Tata AIG, SBI General and Bajaj Allianz", "en"),
    ("what if I remove zero dep?", "en"), ("the dealer quoted me less", "en"), ("what happens if I let the policy expire?", "en"),
    ("show me the prices", "en"), ("how do I pay for Tata AIG?", "en"),
    ("premium itna zyada kyun hai is baar? aur zero dep kya hota hai?", "hinglish"), ("sabse sasta kaunsa hai?", "hinglish"),
    ("kaunsa lena chahiye?", "hinglish"), ("NCB kya hota hai aur mera kitna hai?", "hinglish"), ("IDV kya hai?", "hinglish"),
    ("kya discount mil sakta hai?", "hinglish"), ("saare insurers ke prices dikhao", "hinglish"),
    ("SBI General aur ICICI Lombard compare karo", "hinglish"),
]


def test_no_rule_based_reply_on_the_seeded_book_is_replaced_by_the_check(client) -> None:
    import asyncio

    from app import db, seed
    from app.ai.simulated import SimulatedAssistant
    from app.models import TurnContext

    seed.reset()
    conn = db.connect()
    try:
        rows = conn.execute("SELECT id, owner_name, state FROM renewals ORDER BY id").fetchall()
        assert len(rows) == 60
        replaced = []
        for row in rows:
            for words, language in BOOK_QUESTIONS:
                ctx = TurnContext(renewal_id=row["id"], text=words, language=language, state=row["state"], now=clock.now(), conn=conn)
                reply = asyncio.run(SimulatedAssistant().reply(ctx))
                assert "{" not in reply.text and "}" not in reply.text, (row["owner_name"], words)
                if reply.text == render.safe_fallback(language):
                    replaced.append((row["owner_name"], row["state"], words))
        assert replaced == []
    finally:
        conn.close()


def test_the_same_as_last_year_is_not_a_label_for_the_figure(ledger) -> None:
    """One of the three: "the same as last year: ₹x" states this year's premium."""
    draft = "Your renewal premium with HDFC ERGO is the same as last year: {{explain_price_change.new_total}}."
    assert verify(draft, ledger).ok
    assert not verify("Last year's premium was {{explain_price_change.new_total}}.", ledger).ok
