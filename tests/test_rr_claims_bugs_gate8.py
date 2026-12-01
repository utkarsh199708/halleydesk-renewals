"""The gate's eighth round on rr-bug-claims-checks (RR-108, RR-111, RR-117, RR-120). Rohan's insurer is HDFC ERGO."""

from __future__ import annotations

import pytest

from app import clock
from app.ai.grounding import build_ledger, verify
from tests.test_structured_claims import long_conversation


@pytest.fixture
def calls(conn, make_renewal):
    return long_conversation(conn, make_renewal)


@pytest.fixture
def ledger(calls):
    return build_ledger(calls, today=clock.now())


FALSE = [
    # 1. a lead-in word is not a moment after the switch
    "Thanks, HDFC ERGO is not your current insurer.",
    "Thanks for asking, HDFC ERGO is not your current insurer.",
    "From what I see, HDFC ERGO is not your current insurer.",
    "From the record, you're not with HDFC ERGO.",
    "When I check your record, HDFC ERGO isn't your current insurer.",
    "Before you pay, note that HDFC ERGO is not your current insurer.",
    "Once you pay, remember HDFC ERGO is not your current insurer.",
    "Thanks, HDFC ERGO isn't your insurer any more.",          # "any more" without a real switch moment is still checked
    "Your premium was paid last year to Bajaj Allianz, HDFC ERGO is not your current insurer.",
    # 2. other word orders
    "HDFC ERGO is not your insurer.",
    "HDFC ERGO isn't your insurer right now.",
    "Currently, your insurer isn't HDFC ERGO.",
    "Your policy is not with HDFC ERGO.",
    "You've never been with HDFC ERGO.",
    # 3. cashless asides
    "SBI General, similar to HDFC ERGO, supports cashless repairs at your dealer's workshop.",
    "SBI General, just as HDFC ERGO, is cashless at your dealer's workshop.",
    "SBI General (like HDFC ERGO), is cashless at your dealer's workshop.",
    "SBI General, like HDFC ERGO, works cashless at your dealer's workshop.",
    "SBI General (like HDFC ERGO) lets you repair cashless at your dealer's workshop.",
]


@pytest.mark.parametrize("draft", FALSE)
def test_a_false_sentence_of_round_eight_is_sent_back(ledger, draft) -> None:
    assert verify(draft, ledger, language="en").misused, draft


TRUE = [
    # 1. a real moment after the choice, with a change of state
    "Once you pay SBI General, HDFC ERGO is no longer your current insurer.",
    "After the switch, you're no longer with HDFC ERGO.",
    "Once the payment is received, you are no longer insured with HDFC ERGO.",
    # review of e3bc0cf: "any more" says the same change as "no longer"
    "Once you pay SBI General, HDFC ERGO isn't your insurer any more.",
    "Once you pay SBI General, HDFC ERGO is not your current insurer any more.",
    "Once you pay SBI General, your insurer today isn't HDFC ERGO any more.",
    # 2. the true word orders
    "SBI General is not your insurer.",
    "Currently, your insurer isn't SBI General.",
    "Your policy is not with SBI General.",
    "You've never been with SBI General.",
    # 3. controls
    "Bajaj Allianz, similar to HDFC ERGO, supports cashless repairs at your dealer's workshop.",
    "SBI General (unlike HDFC ERGO) is not cashless at your dealer's workshop.",
    # 4. a true bottom place on claims paid is read, not banned
    "New India sits at the bottom on claims paid.",
    "New India is last on claims paid.",
]


@pytest.mark.parametrize("draft", TRUE)
def test_a_true_sentence_of_round_eight_passes(ledger, draft) -> None:
    verdict = verify(draft, ledger, language="en")
    assert verdict.ok, (verdict.misused, verdict.notes)


def test_a_false_bottom_place_is_still_sent_back(ledger) -> None:
    assert verify("SBI General sits at the bottom on claims paid.", ledger, language="en").misused


ASKED = "why is SBI General cheaper, what do I lose?"
S, H = "{{compare_quotes[SBI General].claims_paid}}", "{{compare_quotes[HDFC ERGO].claims_paid}}"
HEAD = "Switching to SBI General, you give up:\n- cashless repairs at your dealer's workshop\n- a share of claims paid of "


@pytest.mark.parametrize("joiner", ["and not", "over"])
def test_more_joiners_are_read_by_order(calls, joiner) -> None:
    demo = build_ledger([calls[0], calls[2]], today=clock.now())
    assert verify(f"{HEAD}{S} {joiner} {H}", demo, language="en", asked=ASKED).ok
    assert verify(f"{HEAD}99.5% {joiner} 97.1%", demo, language="en", asked=ASKED).misused
