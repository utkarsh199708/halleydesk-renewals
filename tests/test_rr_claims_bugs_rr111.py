"""RR-111 (RR-25 checker A, finding 4): false "cashless at your dealer's workshop" claims in list and roundabout forms.

The demo's central trade-off: HDFC ERGO (the current insurer) and Bajaj Allianz are cashless at Rohan's dealer's
workshop, SBI General and New India are not. The dealer record has five insurers with the tie-up: HDFC ERGO,
Bajaj Allianz, Tata AIG, Royal Sundaram and ICICI Lombard. The price card shows HDFC ERGO, SBI General, Bajaj
Allianz and New India. Each false sentence below passed before this fix.
"""

from __future__ import annotations

import pytest

from app import clock
from app.ai.grounding import build_ledger, verify
from tests.test_structured_claims import long_conversation


@pytest.fixture
def ledger(conn, make_renewal):
    return build_ledger(long_conversation(conn, make_renewal), today=clock.now())


FALSE_CASHLESS = [
    # the colon-and-bullet form of "which one should I take?"
    "SBI General: cashless at your dealer's workshop.",
    "- SBI General (cashless at your dealer's workshop)",
    "- SBI General: ₹14,948, cashless at your dealer's workshop",
    "HDFC ERGO: not cashless at your dealer's workshop.",
    "- New India — cashless at your dealer's workshop",
    # roundabout forms
    "You keep cashless if you switch to SBI General.",
    "You keep cashless at your dealer's workshop if you pick SBI General.",
    "SBI General, which is cashless at your dealer's workshop, costs ₹14,948.",
    "SBI General is ₹560 cheaper and cashless at your dealer's workshop.",
    "SBI General is ₹560 cheaper than HDFC ERGO and also cashless at your dealer's workshop.",
    # "tie-up with your dealer" is the same claim
    "SBI General has a tie-up with your dealer.",
    "SBI General ka aapke dealer ke saath tie-up hai.",
    # said of the whole card or of a group
    "All four on the card are cashless at your dealer's workshop.",
    "All the options on the card are cashless at your dealer's workshop.",
    "All four on the card have a tie-up with your dealer.",
    "None of them is cashless at your dealer's workshop.",
    "HDFC ERGO and Bajaj Allianz are on the card. None of them is cashless at your dealer's workshop.",
    # counts
    "There are 10 insurers cashless at your dealer's workshop.",
    "3 insurers have a tie-up with your dealer.",
    "Three of the four on the card are cashless at your dealer's workshop.",
    "6 insurers are not cashless at your dealer's workshop.",
]


@pytest.mark.parametrize("draft", FALSE_CASHLESS)
def test_a_false_cashless_sentence_is_sent_back(ledger, draft) -> None:
    verdict = verify(draft, ledger, language="hinglish" if " hai." in draft else "en")
    assert verdict.misused, verdict.text
    assert any("cashless" in note for note in verdict.notes), verdict.notes


TRUE_CASHLESS = [
    "HDFC ERGO: cashless at your dealer's workshop.",
    "- HDFC ERGO (cashless at your dealer's workshop)",
    "- HDFC ERGO: ₹15,508, cashless at your dealer's workshop",
    "- SBI General: ₹14,948, not cashless at your dealer's workshop",
    "SBI General: not cashless at your dealer's workshop.",
    "- HDFC ERGO: not the lowest premium, but cashless at your dealer's workshop",
    "You keep cashless if you stay with HDFC ERGO.",
    "You lose cashless at your dealer's workshop if you switch to SBI General.",
    "You keep cashless if you switch to Bajaj Allianz.",
    "HDFC ERGO, which is cashless at your dealer's workshop, costs ₹15,508.",
    "SBI General, which is not cashless at your dealer's workshop, costs ₹14,948.",
    "Bajaj Allianz is ₹406 cheaper than HDFC ERGO and cashless at your dealer's workshop.",
    "SBI General is cheaper but not cashless at your dealer's workshop.",
    "HDFC ERGO has a tie-up with your dealer.",
    "SBI General has no tie-up with your dealer.",
    "Not all four on the card are cashless at your dealer's workshop.",
    "Two of the four on the card are cashless at your dealer's workshop.",
    "SBI General and New India are on the card. None of them is cashless at your dealer's workshop.",
    "There are 5 insurers cashless at your dealer's workshop.",
    "5 insurers are not cashless at your dealer's workshop.",
    "Cashless at your dealer's workshop means the bill is settled directly.",
]


@pytest.mark.parametrize("draft", TRUE_CASHLESS)
def test_a_true_cashless_sentence_still_passes(ledger, draft) -> None:
    verdict = verify(draft, ledger, language="en")
    assert verdict.ok, (verdict.misused, verdict.notes, verdict.text)
