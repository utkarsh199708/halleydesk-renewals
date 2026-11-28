"""The gate's seventh round on rr-bug-claims-checks: the two siblings still open on cf768ed (RR-108, RR-120)."""

from __future__ import annotations

import pytest

from app import clock
from app.ai.grounding import build_ledger, verify
from tests.test_structured_claims import long_conversation


@pytest.fixture
def calls(conn, make_renewal):
    return long_conversation(conn, make_renewal)


ASKED = "why is SBI General cheaper, what do I lose?"
S, H = "{{compare_quotes[SBI General].claims_paid}}", "{{compare_quotes[HDFC ERGO].claims_paid}}"
HEAD = "Switching to SBI General, you give up:\n- cashless repairs at your dealer's workshop\n- a share of claims paid of "


def test_as_opposed_to_is_read_as_a_run(calls) -> None:
    ledger = build_ledger([calls[0], calls[2]], today=clock.now())
    assert verify(f"{HEAD}{S} as opposed to {H}", ledger, language="en", asked=ASKED).ok
    assert verify(f"{HEAD}{H} as opposed to {S}", ledger, language="en", asked=ASKED).misused
    assert verify(f"{HEAD}97.1% as opposed to 99.5%", ledger, language="en", asked=ASKED).ok
    assert verify(f"{HEAD}99.5% as opposed to 97.1%", ledger, language="en", asked=ASKED).misused


@pytest.mark.parametrize("draft, false", [
    ("Your insurer right now isn't HDFC ERGO.", True),
    ("Your insurer today is not HDFC ERGO.", True),
    ("Your insurer right now isn't SBI General.", False),
])
def test_your_insurer_now_is_not_x_is_checked(calls, draft, false) -> None:
    verdict = verify(draft, build_ledger(calls, today=clock.now()), language="en")
    assert bool(verdict.misused) == false, (verdict.misused, verdict.notes)
