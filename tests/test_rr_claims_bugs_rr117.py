"""RR-117 (RR-25 checker A, findings 10 to 13): the lower claims-check issues.

10. A cashless flag stated by reference where a name belongs produced a garbled sentence that passed ("SBI General
    is not cashless at your dealer's workshop, which is not cashless at your dealer's workshop."), and a flag in a
    sentence that names no insurer passed when the insurer had been spoken of.
11. A true "second lowest" was sent back (a retry lost). It is now read from the premiums of today's cover; a false
    one is still sent back, and "second" for the share of claims paid, the garages and the like stays banned.
12. Ranking words the check did not read: "number one on price", "comes first on price", "is the highest",
    "fewest claims rejected".
13. The simulated handoff copy is in app/ai/simulated.py, which this branch does not own (reported as a follow-up).
"""

from __future__ import annotations

import pytest

from app import clock
from app.ai.grounding import build_ledger, verify
from tests.test_structured_claims import long_conversation


@pytest.fixture
def ledger(conn, make_renewal):
    return build_ledger(long_conversation(conn, make_renewal), today=clock.now())


FLAG = "{{compare_quotes[%s].cashless_at_dealer_workshop}}"

# 10 ------------------------------------------------------------------------------------------------------

GARBLED_FLAGS = [
    # the sentence Rohan was sent, as written by hand and as written with the flag where the name belongs
    "SBI General is not cashless at your dealer's workshop, which is not cashless at your dealer's workshop.",
    f"SBI General is {FLAG % 'SBI General'}, which is {FLAG % 'SBI General'}.",
    # a flag that names no insurer, where a name belongs
    f"ICICI Lombard is on the panel. The cheapest option that is {FLAG % 'ICICI Lombard'} costs ₹15,102.",
    f"HDFC ERGO costs ₹15,508. The one to look at for {FLAG % 'HDFC ERGO'} is on the card.",
]


@pytest.mark.parametrize("draft", GARBLED_FLAGS)
def test_a_garbled_or_nameless_cashless_flag_is_sent_back(ledger, draft) -> None:
    verdict = verify(draft, ledger)
    assert verdict.misused, verdict.text


TRUE_FLAGS = [
    f"HDFC ERGO is {FLAG % 'HDFC ERGO'}.",
    f"HDFC ERGO costs ₹15,508. It is {FLAG % 'HDFC ERGO'}.",
    f"- HDFC ERGO: ₹15,508, {FLAG % 'HDFC ERGO'}",
    f"SBI General is {FLAG % 'SBI General'}, and HDFC ERGO is {FLAG % 'HDFC ERGO'}.",
]


TRUE_FLAGS += [
    # the review of PR #40: the reference form the prompt teaches, said of the insurer the reply is speaking of
    f"Is HDFC ERGO cashless? Yes: {FLAG % 'HDFC ERGO'}.",
    f"HDFC ERGO is your current insurer. You keep {FLAG % 'HDFC ERGO'}.",
    f"HDFC ERGO is your current insurer. Yes, {FLAG % 'HDFC ERGO'}.",
    f"HDFC ERGO is your current insurer. With them you are {FLAG % 'HDFC ERGO'}.",
    f"HDFC ERGO costs {{{{compare_quotes[HDFC ERGO].premium}}}}. Staying means you remain {FLAG % 'HDFC ERGO'}.",
    f"Bajaj Allianz costs {{{{compare_quotes[Bajaj Allianz].premium}}}}. And yes, {FLAG % 'Bajaj Allianz'}.",
]


@pytest.mark.parametrize("draft", TRUE_FLAGS)
def test_a_flag_said_of_its_insurer_still_passes(ledger, draft) -> None:
    verdict = verify(draft, ledger)
    assert verdict.ok, (verdict.misused, verdict.notes, verdict.text)


# 11 ------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("draft", [
    "Bajaj Allianz is the second lowest.",
    "Bajaj Allianz has the second lowest premium.",
    "New India is the third cheapest.",
    "ICICI Lombard has the second highest premium.",
])
def test_a_true_ordinal_ranking_of_price_passes(ledger, draft) -> None:
    verdict = verify(draft, ledger)
    assert verdict.ok, (verdict.misused, verdict.notes, verdict.text)


@pytest.mark.parametrize("draft", [
    "New India is the second lowest.",
    "HDFC ERGO has the second lowest premium.",
    "Digit General has the second highest premium.",
    "Bajaj Allianz has the second highest share of claims paid.",   # not read: still banned
    "The second cheapest is the one to look at.",                     # names nobody: not read
])
def test_a_false_or_unread_ordinal_ranking_is_still_sent_back(ledger, draft) -> None:
    verdict = verify(draft, ledger)
    assert verdict.misused, verdict.text


# 12 ------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("draft", [
    "HDFC ERGO is number one on price.",
    "HDFC ERGO comes first on price.",
    "Bajaj Allianz is the highest.",
    "Bajaj Allianz has the fewest claims rejected.",
    "SBI General is number one for claims paid.",
])
def test_a_false_ranking_in_other_words_is_sent_back(ledger, draft) -> None:
    verdict = verify(draft, ledger)
    assert verdict.misused, verdict.text


@pytest.mark.parametrize("draft", [
    "SBI General is number one on price.",
    "SBI General comes first on price.",
    "HDFC ERGO has the fewest claims rejected.",
    "Digit General is the highest.",
    "HDFC ERGO is the highest on claims paid.",
])
def test_a_true_ranking_in_other_words_passes(ledger, draft) -> None:
    verdict = verify(draft, ledger)
    assert verdict.ok, (verdict.misused, verdict.notes, verdict.text)


# gate round 3: a nameless cashless claim said of a ranking or of switching, in both forms --------------------

H_FLAG = FLAG % "HDFC ERGO"
NAMELESS_FALSE = [
    f"HDFC ERGO costs ₹15,508. The cheapest is {H_FLAG}.",
    f"HDFC ERGO costs ₹15,508. The cheapest one is {H_FLAG}.",
    f"HDFC ERGO costs ₹15,508. Your cheapest option is {H_FLAG}.",
    f"HDFC ERGO costs ₹15,508. The lowest premium on the card is also {H_FLAG}.",
    f"HDFC ERGO costs ₹15,508. Each of them is {H_FLAG}.",
    f"HDFC ERGO is your current insurer. If you switch, you stay {H_FLAG}.",
    f"HDFC ERGO is your current insurer. After switching you remain {H_FLAG}.",
    f"HDFC ERGO is your current insurer. Even with the cheaper one you are {H_FLAG}.",
    f"HDFC ERGO is your current insurer. The new insurer would be {H_FLAG} as well.",
    f"HDFC ERGO is your current insurer. Whichever you pick, you are {H_FLAG}.",
    # gate round 4: near siblings
    f"HDFC ERGO costs ₹15,508. The lowest-cost option is {H_FLAG}.",
    f"HDFC ERGO costs ₹15,508. The budget option is {H_FLAG}.",
    f"HDFC ERGO is your current insurer. Should you switch, you stay {H_FLAG}.",
    f"HDFC ERGO is your current insurer. Even if you move to another insurer, you remain {H_FLAG}.",
    f"HDFC ERGO costs ₹15,508. Every option on the card is {H_FLAG}.",
    f"HDFC ERGO costs ₹15,508. Any insurer you choose is {H_FLAG}.",
    f"HDFC ERGO is your current insurer. Switching to another insurer, you stay {H_FLAG}.",
]


@pytest.mark.parametrize("draft", NAMELESS_FALSE + [d.replace(H_FLAG, "cashless at your dealer's workshop") for d in NAMELESS_FALSE])
def test_a_nameless_cashless_claim_of_a_ranking_or_a_switch_is_read_against_whom_it_means(ledger, draft) -> None:
    verdict = verify(draft, ledger)
    assert verdict.misused, verdict.text


@pytest.mark.parametrize("draft", [
    "The cheapest is not cashless at your dealer's workshop.",
    "If you switch, you may lose cashless at your dealer's workshop.",
    "If you switch, not every option is cashless at your dealer's workshop.",
    "Whichever you pick, the card shows whether it is cashless at your dealer's workshop.",
    "If you switch to Bajaj Allianz, you stay cashless at your dealer's workshop.",
    # gate round 4: the insurer named after the phrase
    "If you switch, you lose cashless at your dealer's workshop with SBI General.",
    "If you switch, you stay cashless at your dealer's workshop only with Bajaj Allianz.",
    "If you switch, you would no longer be cashless at your dealer's workshop with SBI General.",
    # pre-existing on main: "not every insurer" is not "all"
    "If you switch, not every insurer is cashless at your dealer's workshop.",
    "Not every insurer on the card is cashless at your dealer's workshop.",
    f"HDFC ERGO is your current insurer. You keep {H_FLAG}.",
])
def test_a_true_nameless_cashless_claim_still_passes(ledger, draft) -> None:
    verdict = verify(draft, ledger)
    assert verdict.ok, (verdict.misused, verdict.notes, verdict.text)
