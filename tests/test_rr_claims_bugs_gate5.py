"""The gate's fifth round on rr-bug-claims-checks (RR-108, RR-111, RR-112, RR-117, RR-120)."""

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


@pytest.fixture
def demo_ledger(calls):
    return build_ledger([calls[0], calls[2]], today=clock.now())


def _lang(draft: str) -> str:
    return "hinglish" if any(w in draft for w in (" hai.", "lagega", "Aapka")) else "en"


FALSE = [
    # 1. RR-112: a wrong-way gap in common words (SBI General is ₹560 cheaper than HDFC ERGO)
    "SBI General is ₹560 more expensive than HDFC ERGO.",
    "SBI General is ₹560 pricier than HDFC ERGO.",
    "SBI General is ₹560 more costly than HDFC ERGO.",
    "SBI General is ₹560 steeper than HDFC ERGO.",
    "SBI General works out ₹560 pricier.",
    "With SBI General you'd spend ₹560 more.",
    "HDFC ERGO mein ₹560 kam lagega.",
    # 2. RR-111: a parenthetical insurer between the subject and "is cashless"
    "SBI General, like HDFC ERGO, is cashless at your dealer's workshop.",
    "SBI General, just like HDFC ERGO, is cashless at your dealer's workshop.",
    "SBI General, as well as HDFC ERGO, is cashless at your dealer's workshop.",
    # 3. RR-120: a false negative or Hinglish claim about the current insurer (HDFC ERGO is Rohan's)
    "HDFC ERGO is not your current insurer.",
    "HDFC ERGO isn't your current insurer.",
    "You're not with HDFC ERGO right now.",
    "Aapka abhi ka insurer SBI General hai.",
    # 6. RR-117: ranking siblings (SBI General has the lowest premium; HDFC ERGO the highest share of claims paid)
    "SBI General ranks last on price.",
    "SBI General comes last on price.",
    "New India rejects the fewest claims.",
]


@pytest.mark.parametrize("draft", FALSE)
def test_a_false_sentence_of_round_five_is_sent_back(ledger, draft) -> None:
    verdict = verify(draft, ledger, language=_lang(draft))
    assert verdict.misused, verdict.text


TRUE = [
    "HDFC ERGO is ₹560 more expensive than SBI General.",
    "HDFC ERGO is ₹560 pricier than SBI General.",
    "SBI General is ₹560 less expensive than HDFC ERGO.",
    "HDFC ERGO works out ₹560 pricier.",
    "With HDFC ERGO you'd spend ₹560 more.",
    "SBI General mein ₹560 kam lagega.",
    "Bajaj Allianz, like HDFC ERGO, is cashless at your dealer's workshop.",
    "SBI General, unlike HDFC ERGO, is not cashless at your dealer's workshop.",
    "SBI General is not your current insurer.",
    "You're not with SBI General right now.",
    "Aapka abhi ka insurer HDFC ERGO hai.",
    "Digit General comes last on price.",
    "HDFC ERGO rejects the fewest claims.",
]


@pytest.mark.parametrize("draft", TRUE)
def test_a_true_sentence_of_round_five_passes(ledger, draft) -> None:
    verdict = verify(draft, ledger, language=_lang(draft))
    assert verdict.ok, (verdict.misused, verdict.notes, verdict.text)


ASKED = "why is SBI General cheaper, what do I lose?"
S, H = "compare_quotes[SBI General].claims_paid", "compare_quotes[HDFC ERGO].claims_paid"


def test_instead_of_is_read_as_a_run_of_the_new_and_the_current_insurer(demo_ledger) -> None:
    # 4. RR-108: the demo's trade-off list with "instead of"
    right = (f"Switching to SBI General, you give up:\n- cashless repairs at your dealer's workshop\n"
             f"- a share of claims paid of {{{{{S}}}}} instead of {{{{{H}}}}}")
    verdict = verify(right, demo_ledger, language="en", asked=ASKED)
    assert verdict.ok, (verdict.misused, verdict.notes)
    wrong = right.replace(f"{{{{{S}}}}} instead of {{{{{H}}}}}", f"{{{{{H}}}}} instead of {{{{{S}}}}}")
    assert verify(wrong, demo_ledger, language="en", asked=ASKED).misused


def test_a_handwritten_run_is_read_by_the_same_order_as_references(demo_ledger) -> None:
    # 5. RR-108: handwritten is no laxer than the reference form
    head = "SBI General is cheaper than HDFC ERGO. What you give up:\n- Share of claims paid: "
    assert verify(head + "99.5% against 97.1%.", demo_ledger, language="en").misused
    assert verify(head + f"{{{{{H}}}}} against {{{{{S}}}}}.", demo_ledger, language="en").misused
    assert verify(head + "97.1% against 99.5%.", demo_ledger, language="en").ok
    assert verify(head + f"{{{{{S}}}}} against {{{{{H}}}}}.", demo_ledger, language="en").ok
