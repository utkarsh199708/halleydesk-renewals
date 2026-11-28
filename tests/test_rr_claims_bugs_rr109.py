"""RR-109 (RR-25 checker A, finding 2): a fair question about last year's price must not cost two blocked drafts.

"Last year HDFC ERGO charged me ₹15,508, right? So did my premium go up?", asked after other questions, so the
conversation had called compare_quotes and explain_price_change but not get_renewal. Draft 1 used
``{{get_renewal.ncb_percent_now}}``, which cannot be filled; the retry swapped in
``{{explain_price_change.new_ncb_percent}}`` (the bonus at renewal) and kept "now", and was sent back again.

Both blocks were right, and the check stays as it is. What changes is the note the model gets for its one retry:
it now names the field of a tool already called that holds the figure the draft meant, with its moment, so the
retry can be true. A reply written as the note says passes.
"""

from __future__ import annotations

from typing import Any, Callable

import pytest

from app import clock
from app.ai.grounding import build_ledger, verify
from tests.test_structured_claims import long_conversation

ASKED = "Last year HDFC ERGO charged me ₹15,508, right? So did my premium go up?"


@pytest.fixture
def ledger(conn: Any, make_renewal: Callable[..., dict[str, Any]]):
    calls = long_conversation(conn, make_renewal)
    return build_ledger([calls[2], calls[4]], today=clock.now())   # compare_quotes and explain_price_change only


def test_an_unfilled_reference_is_pointed_to_the_called_tool_that_holds_the_same_figure(ledger) -> None:
    verdict = verify("It went down, as your bonus is now {{get_renewal.ncb_percent_now}}.", ledger, asked=ASKED)
    assert not verdict.ok                                                    # the block stays
    feedback = verdict.feedback()
    assert "{{explain_price_change.previous_ncb_percent}}" in feedback, feedback
    assert "expiring policy" in feedback


def test_a_renewal_bonus_said_to_be_now_is_pointed_to_todays_field(ledger) -> None:
    verdict = verify("It went down, as your bonus is now {{explain_price_change.new_ncb_percent}}.", ledger, asked=ASKED)
    assert not verdict.ok and verdict.misused == ["35%"]                    # the "now" rule is unchanged
    feedback = verdict.feedback()
    assert "{{explain_price_change.previous_ncb_percent}}" in feedback, feedback
    assert "at renewal" in feedback


@pytest.mark.parametrize("draft", [
    "No: last year you paid {{explain_price_change.previous_total}}, and this year HDFC ERGO's renewal premium is "
    "{{explain_price_change.new_total}}, so your premium went down by {{explain_price_change.difference}}. "
    "It went down, as your bonus is now {{explain_price_change.previous_ncb_percent}} and goes to "
    "{{explain_price_change.new_ncb_percent}} at renewal.",
    "No. {{explain_price_change.new_total}} is this year's renewal premium, not last year's. Last year it was "
    "{{explain_price_change.previous_total}}, so it went down. Your bonus at renewal is {{explain_price_change.new_ncb_percent}}.",
])
def test_the_retry_the_notes_ask_for_passes(ledger, draft) -> None:
    verdict = verify(draft, ledger, language="en", asked=ASKED)
    assert verdict.ok, (verdict.misused, verdict.notes, verdict.text)
