"""RR-127: the reply check sends back a verb that goes against the two amounts it joins ("₹3,548 se badhkar ₹0").

``language.direction_slips`` was written and tested alone; here the real check (``grounding.verify``, which runs
``binding.check``) is given the draft of the ticket, and the correct wordings must still pass.
"""

from __future__ import annotations

import pytest

from app import clock
from app.ai import binding, figures
from app.ai.grounding import build_ledger, verify

CALLS = [{"name": "get_renewal", "input": {}, "result": {
    "owner_first_name": "Rohan", "end_date": "2026-12-25", "days_left": 30, "ncb_percent_at_renewal": 0,
    "last_year_ncb_discount": 3548, "this_year_ncb_discount": 0,
}}]


@pytest.fixture
def ledger():
    return build_ledger(CALLS, today=clock.now())


@pytest.mark.parametrize("draft", [
    "No Claim Bonus discount ₹3,548 se badhkar ₹0 ho gaya.",
    "Aapka NCB discount ₹3,548 se badh kar ₹0 ho gaya hai. Baaki sab same hai.",
    "The NCB discount rose from ₹3,548 to ₹0.",
])
def test_a_discount_that_fell_to_zero_said_as_a_rise_is_sent_back(ledger, draft) -> None:
    verdict = verify(draft, ledger)
    assert not verdict.ok
    assert any("se bad" in item or "rose from" in item for item in verdict.misused), verdict.misused


@pytest.mark.parametrize("draft", [
    "No Claim Bonus discount ₹3,548 se ghatkar ₹0 ho gaya.",
    "No Claim Bonus discount ₹3,548 se kam hokar ₹0 ho gaya hai.",
    "The NCB discount fell from ₹3,548 to ₹0.",
])
def test_the_same_sentence_with_a_fall_verb_is_not_flagged(ledger, draft) -> None:
    assert verify(draft, ledger).misused == []


def test_the_binding_check_names_the_snippet_and_the_fix() -> None:
    (problem,) = binding.check("NCB discount ₹3,548 se badhkar ₹0 ho gaya.", figures.Ledger([])).problems
    assert problem.text == "₹3,548 se badhkar ₹0"
    assert "ghatkar" in problem.note


@pytest.mark.parametrize("draft", [
    "Aapka No Claim Bonus 20% se badhkar 25% ho jaata hai.",   # app/engine/cards_more.py "ncb.up": a real rise
    "Premium ₹30,314 se badhkar ₹34,501 ho gaya hai.",         # the captured draft where the premium rose
])
def test_a_rise_said_as_a_rise_still_passes(draft) -> None:
    assert binding.check(draft, figures.Ledger([])).problems == []
