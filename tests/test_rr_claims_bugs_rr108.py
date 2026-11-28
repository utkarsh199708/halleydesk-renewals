"""RR-108 (RR-25 checker A, finding 1): a true trade-off list written in the taught reference form must pass.

The demo's first scripted question, "why is SBI General cheaper, what do I lose?", is answered after Send
reminder and View policy details, so the ledger holds get_renewal and compare_quotes. A true list of what the
owner gives up was sent back twice because a bullet that names no insurer was given to the insurer the
previous bullet named: "Share of claims paid: 97.1% against 99.5%" was read as HDFC ERGO's 97.1%.

What a nameless bullet may now be read by, besides the sentence before it:

* the lead-in line of its list ("What you lose by switching to SBI General:"), when that line names insurers;
* for a run of figures set against each other ("97.1% against 99.5%"), the order in which the reply named the
  insurers: the first figure is the first-named insurer's, the second the second's.

Everything else stays as strict: a nameless figure in the wrong order, or one that belongs to an insurer the
list is not about, is still sent back.
"""

from __future__ import annotations

from typing import Any, Callable

import pytest

from app import clock
from app.ai.grounding import build_ledger, verify
from tests.test_structured_claims import long_conversation


@pytest.fixture
def demo_ledger(conn: Any, make_renewal: Callable[..., dict[str, Any]]):
    """What the ledger holds on the demo's first question: View policy details and the price card."""
    calls = long_conversation(conn, make_renewal)
    return build_ledger([calls[0], calls[2]], today=clock.now())


SBI, HDFC = "compare_quotes[SBI General]", "compare_quotes[HDFC ERGO]"

TRUE_TRADE_OFF_LISTS = [
    # the shape of the demo draft: a nameless bullet after a bullet that names the other insurer
    f"SBI General is {{{{{SBI}.difference_vs_current}}}} cheaper than HDFC ERGO, your current insurer. What you give up:\n"
    f"- HDFC ERGO is {{{{{HDFC}.cashless_at_dealer_workshop}}}}; SBI General is {{{{{SBI}.cashless_at_dealer_workshop}}}}.\n"
    f"- Share of claims paid: {{{{{SBI}.claims_paid}}}} against {{{{{HDFC}.claims_paid}}}}.\n"
    f"- Garages: {{{{{SBI}.garages}}}} against {{{{{HDFC}.garages}}}}.",
    # a lead-in line that names the insurer the list is about
    f"What you lose by switching to SBI General:\n"
    f"- HDFC ERGO is {{{{{HDFC}.cashless_at_dealer_workshop}}}}.\n"
    f"- A lower share of claims paid: {{{{{SBI}.claims_paid}}}}.",
    f"SBI General costs {{{{{SBI}.premium}}}} and HDFC ERGO {{{{{HDFC}.premium}}}}. The trade-off:\n"
    f"1. HDFC ERGO is {{{{{HDFC}.cashless_at_dealer_workshop}}}}.\n"
    f"2. Share of claims paid: {{{{{SBI}.claims_paid}}}} vs {{{{{HDFC}.claims_paid}}}}.",
]


@pytest.mark.parametrize("draft", TRUE_TRADE_OFF_LISTS)
def test_a_true_trade_off_list_in_the_reference_form_passes(demo_ledger, draft) -> None:
    verdict = verify(draft, demo_ledger, language="en", asked="why is SBI General cheaper, what do I lose?")
    assert verdict.ok, (verdict.misused, verdict.notes, verdict.text)


STILL_SENT_BACK = [
    # the run in the other order: 99.5% would be read as SBI General's
    f"SBI General is {{{{{SBI}.difference_vs_current}}}} cheaper than HDFC ERGO.\n"
    f"- HDFC ERGO is {{{{{HDFC}.cashless_at_dealer_workshop}}}}.\n"
    f"- Share of claims paid: {{{{{HDFC}.claims_paid}}}} against {{{{{SBI}.claims_paid}}}}.",
    # a single nameless figure of an insurer the list is not about
    f"What you lose by switching to SBI General:\n"
    f"- SBI General is {{{{{SBI}.cashless_at_dealer_workshop}}}}.\n"
    f"- Share of claims paid: {{{{{HDFC}.claims_paid}}}}.",
    # a lead-in line that is not a lead-in (no colon) does not govern what follows
    f"SBI General is the lowest premium\n- HDFC ERGO is {{{{{HDFC}.cashless_at_dealer_workshop}}}}\n"
    f"- It costs {{{{{SBI}.premium}}}}",
    # the review of PR #40: a lead-in that names two insurers, or a pronoun, does not let the other insurer's figure in
    f"SBI General and HDFC ERGO side by side:\n- SBI General costs {{{{{SBI}.premium}}}}.\n"
    f"- It pays {{{{{HDFC}.claims_paid}}}} of claims.",
    f"Here is SBI General against HDFC ERGO:\n- SBI General: {{{{{SBI}.premium}}}}, not cashless at your dealer's workshop.\n"
    f"- Claims paid: {{{{{HDFC}.claims_paid}}}}.",
    f"SBI General against HDFC ERGO:\n- SBI General costs {{{{{SBI}.premium}}}}.\n- Share of claims paid: {{{{{HDFC}.claims_paid}}}}.",
    # a run whose insurers the sentence before does not name
    f"SBI General is cheaper than HDFC ERGO. Bajaj Allianz is cashless too. Claims paid: {{{{{SBI}.claims_paid}}}} against "
    f"{{{{{HDFC}.claims_paid}}}}.",
    # review of 09a5dda: the unnamed current insurer must not complete the order of a run about other named insurers
    f"SBI General and Bajaj Allianz are cheaper. Claims paid: {{{{{SBI}.claims_paid}}}} against {{{{{HDFC}.claims_paid}}}}.",
    f"Bajaj Allianz and SBI General are cheaper. Claims paid: {{{{{SBI}.claims_paid}}}} against {{{{{HDFC}.claims_paid}}}}.",
    # item 21 is unchanged
    f"HDFC ERGO is cashless at your dealer's workshop. It costs {{{{{SBI}.premium}}}}.",
]


@pytest.mark.parametrize("draft", STILL_SENT_BACK)
def test_a_nameless_figure_that_reads_as_another_insurers_is_still_sent_back(demo_ledger, draft) -> None:
    verdict = verify(draft, demo_ledger, language="en")
    assert not verdict.ok and verdict.misused, verdict.text
