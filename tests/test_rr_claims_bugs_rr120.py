"""RR-120 (RR-25 checker C, issue 3): a false claim about the owner's current insurer passed the checks.

Vikram's current insurer is Bajaj Allianz. Asked "stop sending the HDFC one, show me the cheaper ones", the model
answered "I can't remove HDFC ERGO from the card, since it's your current insurer and the card always shows it."
The check read "your current insurer" only right beside a name, so "it's your current insurer", said of the name
before it, passed. The record here is Rohan's with Bajaj Allianz as the insurer, which is the same case.
"""

from __future__ import annotations

import pytest

from app import clock
from app.ai.grounding import build_ledger, verify
from app.ai.tools import ToolBox


@pytest.fixture
def ledger(conn, make_renewal):
    renewal = make_renewal(state="quotes_shown", policy={"insurer_code": "BAJAJ_ALLIANZ"})
    tools = ToolBox(conn, renewal["id"], language="en")
    tools.call("get_renewal")
    tools.call("compare_quotes")
    assert tools.calls[0]["result"]["current_insurer"]["name"] == "Bajaj Allianz"
    return build_ledger(tools.calls, today=clock.now())


FALSE_CURRENT = [
    "I can't remove HDFC ERGO from the card, since it's your current insurer and the card always shows it.",
    "HDFC ERGO stays on the card because it is your current insurer.",
    "HDFC ERGO, which is your current insurer, is always shown.",
    "HDFC ERGO is on the card as that's your existing insurer.",
    "The card always shows HDFC ERGO, since you're currently with HDFC ERGO.",
    "HDFC ERGO card par rahega, kyunki woh aapka current insurer hai.",
    "Right now you're with HDFC ERGO, so it stays on the card.",
    "You're still with HDFC ERGO, so it stays on the card.",
    # gate round 3: a word after the name does not undo "currently", "still" or "right now"
    "You're currently with HDFC ERGO until your renewal date, so it stays on the card.",
    "You're still with HDFC ERGO until the policy ends, so it stays.",
    "You're currently with HDFC ERGO from last year, so it stays on the card.",
    "You're currently with HDFC ERGO, so you pay nothing extra to stay.",
    "Right now you're with HDFC ERGO, and you pay ₹15,508 to stay.",
    "You're with HDFC ERGO, so it stays on the card.",
    "You're now with HDFC ERGO, so it stays on the card.",
    # gate round 4
    "Until your renewal, you're with HDFC ERGO, so it stays on the card.",
    "Your policy is currently with HDFC ERGO, so it stays on the card.",
    "You've been with HDFC ERGO for three years, so it stays on the card.",
]


@pytest.mark.parametrize("draft", FALSE_CURRENT)
def test_a_false_current_insurer_is_sent_back(ledger, draft) -> None:
    verdict = verify(draft, ledger, language="hinglish" if "kyunki" in draft else "en",
                     asked="stop sending the HDFC one, show me the cheaper ones")
    assert verdict.misused, verdict.text
    assert any("Bajaj Allianz" in note for note in verdict.notes), verdict.notes


TRUE_CURRENT = [
    "I can't remove Bajaj Allianz from the card, since it's your current insurer and the card always shows it.",
    "Bajaj Allianz, which is your current insurer, is always shown.",
    "HDFC ERGO is not your current insurer: Bajaj Allianz is.",
    "Compared with your current insurer, HDFC ERGO costs more.",
    "If you switch to HDFC ERGO, it becomes your insurer from the renewal date.",
    # the review of PR #40: after the choice or the payment, "you're with" is the new insurer
    "Once you pay, you're insured with HDFC ERGO.",
    "When the policy is issued, you're with HDFC ERGO.",
    "Thanks, your payment is received and you're with HDFC ERGO now.",
    "You're now with HDFC ERGO: the payment is received.",
]

# review of 09a5dda: after the choice or the payment, the record's insurer is no longer the one (Rohan: HDFC ERGO)
AFTER_THE_SWITCH = [
    "Once you pay SBI General, HDFC ERGO is no longer your current insurer.",
    "After the switch, you're no longer with HDFC ERGO.",
    "Once the payment is received, you are no longer insured with HDFC ERGO.",
]


@pytest.fixture
def rohan_ledger(conn, make_renewal):
    renewal = make_renewal(state="quotes_shown")
    tools = ToolBox(conn, renewal["id"], language="en")
    tools.call("get_renewal")
    tools.call("compare_quotes")
    return build_ledger(tools.calls, today=clock.now())


@pytest.mark.parametrize("draft", AFTER_THE_SWITCH)
def test_no_longer_with_the_current_insurer_after_the_switch_passes(rohan_ledger, draft) -> None:
    verdict = verify(draft, rohan_ledger, language="en")
    assert not any("current insurer on the record" in note for note in verdict.notes), verdict.notes


def test_a_bare_false_negative_is_still_sent_back(rohan_ledger) -> None:
    assert verify("HDFC ERGO is not your current insurer.", rohan_ledger, language="en").misused


@pytest.mark.parametrize("draft", TRUE_CURRENT)
def test_a_true_current_insurer_still_passes(ledger, draft) -> None:
    verdict = verify(draft, ledger, language="en")
    assert not any("current insurer on the record" in note for note in verdict.notes), verdict.notes
