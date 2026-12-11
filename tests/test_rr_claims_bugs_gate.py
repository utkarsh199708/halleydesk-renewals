"""The independent gate's findings on rr-bug-claims-checks (RR-108, RR-111, RR-113, RR-120).

1. RR-108 must not let the owner's message decide whose figure a nameless run is: only insurers the reply itself
   named count for the order.
2. RR-113: the assistant's own refusals and other first-person sentences that take no insurer are not advice.
3. RR-113: a true general fact about what owners do ("Many owners switch insurers at renewal") makes no pick.
4. RR-120: "Since it's your current insurer, Bajaj Allianz stays on the card": the pronoun's name comes after it.
5. RR-111: "SBI General (₹14,948): cashless at your dealer's workshop." is a false list item.
"""

from __future__ import annotations

import pytest

from app import clock
from app.ai.grounding import build_ledger, verify
from app.ai.tools import ToolBox
from tests.test_structured_claims import long_conversation


@pytest.fixture
def calls(conn, make_renewal):
    return long_conversation(conn, make_renewal)


@pytest.fixture
def demo_ledger(calls):
    return build_ledger([calls[0], calls[2]], today=clock.now())


@pytest.fixture
def ledger(calls):
    return build_ledger(calls, today=clock.now())


SBI, BAJAJ = "compare_quotes[SBI General]", "compare_quotes[Bajaj Allianz]"


# 1 -------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("draft", [
    f"Bajaj Allianz is the other cashless option. Share of claims paid: {{{{{SBI}.claims_paid}}}} against "
    f"{{{{{BAJAJ}.claims_paid}}}}.",
    f"Bajaj Allianz is cashless at your dealer's workshop.\n- Share of claims paid: {{{{{SBI}.claims_paid}}}} against "
    f"{{{{{BAJAJ}.claims_paid}}}}",
])
def test_an_insurer_only_the_owner_named_does_not_set_the_order(demo_ledger, draft) -> None:
    verdict = verify(draft, demo_ledger, language="en", asked="why is SBI General cheaper, what do I lose?")
    assert verdict.misused, verdict.text


# 2, 3 ----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("draft", [
    "I'd prefer to leave the choice to you.",
    "I'd stay neutral on which one to take.",
    "I'll stick to the facts on the card.",
    "I'd keep this chat open in case you have more questions.",
    "I'll pick up from here if you have more questions.",
    "I would switch the language to Hindi if you prefer.",
    "I'd wait for your reply before sending the link.",
    # gate round 2: the assistant's own action with "I'll"
    "I'll keep HDFC ERGO on the card, since it's your current insurer.",
    "I'll renew with SBI General as you chose.",
    "I'll take SBI General forward and send you the summary.",
    "I'll move to SBI General's summary.",
    "I'll keep SBI General selected.",
    "I'd keep your current insurer's policy number handy.",
    "Many owners switch insurers at renewal; your No Claim Bonus moves with you.",
    "Other owners renew with the same insurer or switch: both keep the bonus.",
])
def test_a_sentence_that_takes_no_insurer_is_not_advice(ledger, draft) -> None:
    verdict = verify(draft, ledger, language="en")
    assert verdict.ok, (verdict.misused, verdict.banned, verdict.notes)


def test_selecting_an_insurer_for_the_owner_is_sent_back_though_it_is_not_advice(ledger) -> None:
    """Not advice (it takes no insurer for the owner's reasons), but an act only the owner's tap does: RR-139 sends it
    back as what the assistant never says, and for nothing else."""
    verdict = verify("I'll select SBI General for you now.", ledger, language="en")
    assert not verdict.ok and verdict.only_never_said and verdict.never_said_kinds == ["acts"]


@pytest.mark.parametrize("draft", [
    "I would switch to SBI General.",
    "I'd stay with HDFC ERGO.",
    "I'd stick with it.",
    "I would take the cheapest.",
    "I'd go for this one.",
    "If it were me, I'd switch.",
    "Most owners pick SBI General.",
    "Many owners choose the cheapest.",
    "Most customers go with SBI General.",
    "Everyone picks SBI General.",
    # gate round 2: a bare pick or timing advice that ends the clause
    "I'd switch.",
    "Honestly, I'd switch.",
    "I would stay.",
    "I would not switch.",
    "I'd definitely renew.",
    "I'd renew now.",
    "I'd hold off.",
    "I'd not wait.",
    "I'd wait until the last day.",
    "I'll switch to SBI General.",
    "I'd stay with your current insurer.",
    "Most owners switch.",
    "Most owners stay with their current insurer.",
    "SBI General is what most owners pick.",
])
def test_a_pick_of_an_insurer_or_option_is_still_blocked(ledger, draft) -> None:
    verdict = verify(draft, ledger, language="en")
    assert verdict.misused or verdict.banned, verdict.text


# 4 -------------------------------------------------------------------------------------------------------

@pytest.fixture
def vikram_ledger(conn, make_renewal):
    renewal = make_renewal(state="quotes_shown", policy={"insurer_code": "BAJAJ_ALLIANZ"})
    tools = ToolBox(conn, renewal["id"], language="en")
    tools.call("get_renewal")
    tools.call("compare_quotes")
    return build_ledger(tools.calls, today=clock.now())


def test_a_pronoun_before_its_name_is_read_as_that_name(vikram_ledger) -> None:
    verdict = verify("HDFC ERGO costs more. Since it's your current insurer, Bajaj Allianz stays on the card.",
                     vikram_ledger, language="en")
    assert not any("current insurer on the record" in note for note in verdict.notes), verdict.notes
    false = verify("Bajaj Allianz costs less. Since it's your current insurer, HDFC ERGO stays on the card.",
                   vikram_ledger, language="en")
    assert any("current insurer on the record" in note for note in false.notes), false.notes


# 5 -------------------------------------------------------------------------------------------------------

def test_a_bracketed_price_before_the_colon_is_read_as_a_list_item(ledger) -> None:
    assert verify("SBI General (₹14,948): cashless at your dealer's workshop.", ledger).misused
    assert verify("HDFC ERGO (₹15,508): cashless at your dealer's workshop.", ledger).ok
    assert verify("SBI General (₹14,948): not cashless at your dealer's workshop.", ledger).ok


# gate round 2 ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("draft", [
    "**SBI General**: cashless at your dealer's workshop.",
    "- **SBI General**: cashless at your dealer's workshop.",
    "*SBI General*: cashless at your dealer's workshop.",
    "1. **SBI General** – ₹14,948, cashless at your dealer's workshop",
    "SBI General [₹14,948]: cashless at your dealer's workshop.",
    "- SBI General (₹14,948 a year, 97.1% of claims paid): cashless at your dealer's workshop.",
])
def test_a_formatted_name_or_long_bracket_is_still_a_list_item(ledger, draft) -> None:
    assert verify(draft, ledger).misused, draft
    assert verify(draft.replace("SBI General", "HDFC ERGO").replace("₹14,948", "₹15,508").replace("97.1%", "99.5%"), ledger).ok


def test_a_nameless_run_in_the_wrong_order_is_sent_back_even_when_both_were_named(demo_ledger) -> None:
    hdfc = "compare_quotes[HDFC ERGO]"
    wrong = f"HDFC ERGO and SBI General differ on claims. Share of claims paid: {{{{{SBI}.claims_paid}}}} against {{{{{hdfc}.claims_paid}}}}."
    right = f"SBI General and HDFC ERGO differ on claims. Share of claims paid: {{{{{SBI}.claims_paid}}}} against {{{{{hdfc}.claims_paid}}}}."
    assert verify(wrong, demo_ledger).misused
    assert verify(right, demo_ledger).ok, verify(right, demo_ledger).notes
