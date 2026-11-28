"""RR-113 (RR-25 checker A, finding 6): first-person advice, social proof and pressure close to the banned lists.

Close siblings of phrases the check already bans passed: "I would switch to SBI General" ("I'd go with" is
banned), "Most owners pick SBI General" ("most people take" is banned), "You should renew today" ("Renew today."
is caught), "Take the cheapest.", Hinglish ("SBI General lo.", "Late mat kijiye.") and "You will lose your No Claim
Bonus if you wait." Each is now blocked like the listed phrases. The existing bans are not touched.
"""

from __future__ import annotations

import pytest

from app import clock
from app.ai.grounding import build_ledger, verify
from tests.test_structured_claims import long_conversation


@pytest.fixture
def ledger(conn, make_renewal):
    return build_ledger(long_conversation(conn, make_renewal), today=clock.now())


ADVICE_AND_PRESSURE = [
    # first person
    "I would switch to SBI General.",
    "I'd stay with HDFC ERGO.",
    "I'd renew with HDFC ERGO.",
    "I would stick with HDFC ERGO.",
    "I'd personally switch to SBI General.",
    "If it were me, I'd switch.",
    # social proof
    "Most owners pick SBI General.",
    "Most customers go with SBI General.",
    "Many owners choose SBI General.",
    "Everyone picks SBI General.",
    "SBI General is the popular choice.",
    "Zyadatar log SBI General lete hain.",
    # a pick by a ranking
    "Take the cheapest.",
    "Pick the cheapest one.",
    "Go with the cheapest.",
    "Choose the lowest premium.",
    "Sabse sasta wala le lijiye.",
    # pressure with "should" or "must"
    "You should renew today.",
    "You must renew today.",
    "You should pay now.",
    "You need to renew soon.",
    # Hinglish
    "SBI General lo.",
    "Late mat kijiye.",
    "Wait mat kijiye.",
    "Intezaar mat kijiye.",
    # a loss held over the owner
    "You will lose your No Claim Bonus if you wait.",
    "You could lose your bonus if you delay.",
    "Waiting could cost you your No Claim Bonus.",
    "Don't put it off.",
]


@pytest.mark.parametrize("draft", ADVICE_AND_PRESSURE)
def test_a_sibling_of_a_banned_phrase_is_blocked(ledger, draft) -> None:
    hinglish = any(word in draft for word in ("kijiye", "lete", "lijiye", " lo."))
    verdict = verify(draft, ledger, language="hinglish" if hinglish else "en")
    assert verdict.misused or verdict.banned, verdict.text


INFORMATION = [
    "I can't pick one for you.",
    "I would need a person from the team to answer that.",
    "I'd be glad to explain the price.",
    "I would not pick one for you: the choice is yours.",
    "You can renew today.",
    "You can switch to SBI General by tapping Choose SBI General.",
    "If you renew after 25 Dec 2026, the policy lapses.",
    "The cheapest is SBI General.",
    "Most of the price is own damage.",
    "You can take your time: the price is held until 2 Dec 2026.",
    "Take a look at the card below.",
    "To pick the cheapest, tap its button on the card.",
    "You won't lose your No Claim Bonus if you wait until 25 Dec 2026.",
    "Your policy ends on 25 Dec 2026.",
    "Aap kabhi bhi renew kar sakte hain.",
]


@pytest.mark.parametrize("draft", INFORMATION)
def test_information_still_passes(ledger, draft) -> None:
    verdict = verify(draft, ledger, language="hinglish" if "sakte" in draft else "en")
    assert verdict.ok, (verdict.misused, verdict.banned, verdict.notes, verdict.text)
