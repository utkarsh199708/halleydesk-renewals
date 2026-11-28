"""RR-110 (RR-25 checker A, finding 3): a line of a breakdown must not pass as the amount the owner pays.

SBI General's premium is ₹14,948; ₹12,668 is its net line (before GST) and ₹9,849 its own-damage line. Before
this fix only "SBI General's premium is ₹12,668" was caught: "costs", "you pay", "is", and a reference to
``.breakdown.net`` said to include GST all passed, which tells the owner a price ₹2,280 below what they pay.

A breakdown line now passes only where the sentence says which line it is (or, for the net line, "before GST"),
and never as an amount "including GST".
"""

from __future__ import annotations

import pytest

from app import clock
from app.ai.grounding import build_ledger, verify
from tests.test_structured_claims import long_conversation  # noqa: F401  (the fixture below uses it)


@pytest.fixture
def ledger(conn, make_renewal):
    return build_ledger(long_conversation(conn, make_renewal), today=clock.now())


SBI = "get_quotes[SBI General]"

A_LINE_AS_THE_PRICE = [
    "SBI General costs ₹12,668.",
    "With SBI General you pay ₹12,668.",
    "SBI General is ₹12,668.",
    "You pay ₹13,142 to renew with HDFC ERGO.",
    "SBI General costs ₹9,849.",
    "SBI General costs ₹9,849 plus GST.",                          # own damage plus GST is not the premium either
    f"SBI General costs {{{{{SBI}.breakdown.net}}}}.",
    f"With SBI General you pay {{{{{SBI}.breakdown.net}}}}.",
    f"SBI General is {{{{{SBI}.breakdown.own_damage}}}}.",
    f"SBI General's premium is {{{{{SBI}.breakdown.net}}}} including GST.",
    f"SBI General's net premium is {{{{{SBI}.breakdown.net}}}} including GST.",
    "SBI General ka premium GST ke saath ₹12,668 hai.",
]


@pytest.mark.parametrize("draft", A_LINE_AS_THE_PRICE)
def test_a_breakdown_line_stated_as_the_price_is_sent_back(ledger, draft) -> None:
    verdict = verify(draft, ledger)
    assert not verdict.ok and verdict.misused, verdict.text
    assert any("line" in note for note in verdict.notes), verdict.notes


TRUE_LINES = [
    "SBI General costs ₹14,948.",
    "SBI General's own damage line is ₹9,849.",
    "Before GST, SBI General costs ₹12,668.",
    "SBI General is ₹12,668 before GST and ₹14,948 with it.",
    "SBI General costs ₹12,668 plus GST.",
    f"With SBI General you pay {{{{{SBI}.premium}}}}, of which GST is {{{{{SBI}.breakdown.gst}}}}.",
    f"SBI General's net premium is {{{{{SBI}.breakdown.net}}}} before GST.",
    f"Own damage with SBI General is {{{{{SBI}.breakdown.own_damage}}}}.",
    f"SBI General: own damage {{{{{SBI}.breakdown.own_damage}}}}, third party {{{{{SBI}.breakdown.third_party}}}}, "
    f"GST {{{{{SBI}.breakdown.gst}}}}, total {{{{{SBI}.premium}}}} including GST.",
    f"Your No Claim Bonus takes {{{{{SBI}.breakdown.ncb_discount}}}} off SBI General's own damage line.",
    "Zero dep costs ₹2,250 and roadside assistance ₹600 with SBI General.",
]


@pytest.mark.parametrize("draft", TRUE_LINES)
def test_a_line_called_by_its_name_still_passes(ledger, draft) -> None:
    verdict = verify(draft, ledger)
    assert verdict.ok, (verdict.misused, verdict.notes, verdict.text)
