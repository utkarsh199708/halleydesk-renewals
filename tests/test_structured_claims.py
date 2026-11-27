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
from app.ai import figures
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
