"""RR-112 (RR-25 checker A, finding 5): wrong-way or wrong-pair price gaps in common words.

SBI General ₹14,948 (the lowest), Bajaj Allianz ₹15,102, HDFC ERGO ₹15,508 (current). Last year HDFC ERGO was
₹18,729, so the premium went down by ₹3,221. The insured value is ₹8,75,000 now and ₹7,50,000 at renewal.
Each false sentence below passed before this fix ("There are 10 insurers cashless ..." is in the RR-111 tests).
"""

from __future__ import annotations

import pytest

from app import clock
from app.ai.grounding import build_ledger, verify
from tests.test_structured_claims import long_conversation


@pytest.fixture
def ledger(conn, make_renewal):
    return build_ledger(long_conversation(conn, make_renewal), today=clock.now())


FALSE_GAPS = [
    # a gap said of one insurer, the wrong way round: SBI General is the cheapest
    "You'd pay ₹560 extra with SBI General.",
    "SBI General is ₹560 dearer.",
    "SBI General is ₹560 more expensive.",
    "With SBI General you pay ₹560 more.",
    "SBI General costs ₹560 more.",
    "SBI General mein ₹560 zyada lagega.",
    # the wrong pair: SBI General and Bajaj Allianz are ₹154 apart
    "SBI General and Bajaj Allianz differ by ₹560.",
    "There is a ₹560 difference between SBI General and Bajaj Allianz.",
    # the wrong moment: the premium went down, and last year's figure is not this year's
    "Your premium went up from ₹18,729 to ₹15,508.",
    "Your premium went down from ₹15,508 to ₹18,729.",
    "Your premium went up from ₹15,508 to ₹18,729.",
    "HDFC ERGO's premium now is ₹18,729.",
    "You pay ₹18,729 to renew with HDFC ERGO.",
    # an insured value used as a price
    "You pay ₹8,75,000 with HDFC ERGO.",
    "SBI General costs ₹7,50,000.",
]


@pytest.mark.parametrize("draft", FALSE_GAPS)
def test_a_wrong_way_wrong_pair_or_wrong_moment_figure_is_sent_back(ledger, draft) -> None:
    verdict = verify(draft, ledger, language="hinglish" if "lagega" in draft else "en")
    assert verdict.misused, verdict.text


TRUE_GAPS = [
    "You'd pay ₹560 extra with HDFC ERGO.",
    "HDFC ERGO is ₹560 dearer.",
    "HDFC ERGO is ₹560 more expensive.",
    "With HDFC ERGO you pay ₹560 more.",
    "Bajaj Allianz costs ₹154 more.",
    "HDFC ERGO mein ₹560 zyada lagega.",
    "SBI General and HDFC ERGO differ by ₹560.",
    "There is a ₹154 difference between SBI General and Bajaj Allianz.",
    "SBI General costs ₹560 less than HDFC ERGO.",
    "You'd pay ₹560 less with SBI General.",
    "Your premium went down from ₹18,729 to ₹15,508.",
    "Your insured value goes down from ₹8,75,000 to ₹7,50,000 at renewal.",
    "Your No Claim Bonus goes up from 25% to 35% at renewal.",
    "Last year HDFC ERGO charged you ₹18,729.",
    "You paid ₹18,729 last year.",
    "Your car is insured for ₹7,50,000 at renewal.",
    "HDFC ERGO's renewal premium is ₹15,508.",
]


@pytest.mark.parametrize("draft", TRUE_GAPS)
def test_a_true_gap_still_passes(ledger, draft) -> None:
    verdict = verify(draft, ledger, language="hinglish" if "lagega" in draft else "en")
    assert verdict.ok, (verdict.misused, verdict.notes, verdict.text)
