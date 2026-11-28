"""The gate's sixth round on rr-bug-claims-checks: siblings of round five (RR-108, RR-111, RR-117, RR-120)."""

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


ASKED = "why is SBI General cheaper, what do I lose?"
S, H = "{{compare_quotes[SBI General].claims_paid}}", "{{compare_quotes[HDFC ERGO].claims_paid}}"
HEAD = "Switching to SBI General, you give up:\n- cashless repairs at your dealer's workshop\n- a share of claims paid of "


@pytest.mark.parametrize("joiner", ["rather than", "instead of", "in place of"])
def test_every_joiner_of_a_trade_off_run_is_read_by_order(demo_ledger, joiner) -> None:
    assert verify(f"{HEAD}{S} {joiner} {H}", demo_ledger, language="en", asked=ASKED).ok
    assert verify(f"{HEAD}{H} {joiner} {S}", demo_ledger, language="en", asked=ASKED).misused
    assert verify(f"{HEAD}97.1% {joiner} 99.5%", demo_ledger, language="en", asked=ASKED).ok
    assert verify(f"{HEAD}99.5% {joiner} 97.1%", demo_ledger, language="en", asked=ASKED).misused


FALSE = [
    "SBI General (like HDFC ERGO) is cashless at your dealer's workshop.",
    "SBI General — like HDFC ERGO — is cashless at your dealer's workshop.",
    "SBI General, much like HDFC ERGO, is cashless at your dealer's workshop.",
    "SBI General, like HDFC ERGO, offers cashless repairs at your dealer's workshop.",
    "SBI General, like HDFC ERGO, are both cashless at your dealer's workshop.",
    "Your current insurer isn't HDFC ERGO.",
    "HDFC ERGO is not currently your insurer.",
    "You aren't with HDFC ERGO.",
    "SBI General sits at the bottom on claims paid.",
]


@pytest.mark.parametrize("draft", FALSE)
def test_a_sibling_of_round_five_is_sent_back(ledger, draft) -> None:
    assert verify(draft, ledger, language="en").misused, draft


TRUE = [
    "Bajaj Allianz (like HDFC ERGO) is cashless at your dealer's workshop.",
    "Bajaj Allianz — like HDFC ERGO — is cashless at your dealer's workshop.",
    "SBI General (unlike HDFC ERGO) is not cashless at your dealer's workshop.",
    "Bajaj Allianz, like HDFC ERGO, offers cashless repairs at your dealer's workshop.",
    "Your current insurer isn't SBI General.",
    "SBI General is not currently your insurer.",
    "You aren't with SBI General.",
    # review of 77fbb43: "the insurer ..." that starts a description is not the current-insurer role
    "HDFC ERGO isn't currently the insurer with the lowest premium.",
    "HDFC ERGO is not currently the insurer offering the lowest premium.",
    "HDFC ERGO is not currently the insurer that costs least.",
    "HDFC ERGO isn't now the insurer with the biggest network.",
    "HDFC ERGO is not now the insurer with the cheapest quote.",
]


@pytest.mark.parametrize("draft", TRUE)
def test_the_true_sibling_still_passes(ledger, draft) -> None:
    verdict = verify(draft, ledger, language="en")
    assert verdict.ok, (verdict.misused, verdict.notes)
