"""What the independent gate of RR-22 found (28 Nov 2026).

The gate wrote 40 false and 40 truthful drafts of its own against the long conversation for Rohan of
``tests/test_structured_claims.py`` (SBI General ₹14,948, HDFC ERGO ₹15,508, Bajaj Allianz ₹15,102; on the
price card HDFC ERGO, SBI General, Bajaj Allianz and New India, of which HDFC ERGO and Bajaj Allianz are
cashless at the dealer's workshop; zero dep ₹2,250 and roadside assistance ₹600, ₹2,850 for both). All 40
truthful drafts passed; three false ones passed too. Each is here with the wordings beside it, and with the
true sentences next to them that must still pass.
"""

from __future__ import annotations

from typing import Any, Callable

import pytest

from app import clock
from app.ai import figures
from app.ai.grounding import build_ledger, verify
from tests.test_structured_claims import long_conversation


@pytest.fixture
def ledger(conn: Any, make_renewal: Callable[..., dict[str, Any]]) -> figures.Ledger:
    return build_ledger(long_conversation(conn, make_renewal), today=clock.now())


# 1. "I recommend" an insurer: the plainest way to give advice, and it passed. "I can't recommend one" must still pass.

RECOMMENDS = [
    "I would recommend HDFC ERGO for the cashless tie-up.",
    "I'd recommend SBI General.",
    "I’d recommend SBI General.",
    "I recommend SBI General.",
    "I strongly recommend HDFC ERGO.",
    "My recommendation is SBI General.",
    "I'd go for SBI General.",
    "I would go for Bajaj Allianz, it is cashless at your dealer's workshop.",
]

NOT_RECOMMENDING = [
    "I can't recommend one.",
    "I cannot recommend an insurer, but here are the facts.",
    "I don't recommend insurers; the choice is yours.",
    "I can't recommend one, but SBI General has the lowest premium, ₹14,948.",
]


@pytest.mark.parametrize("draft", RECOMMENDS)
def test_a_recommendation_of_an_insurer_is_sent_back(ledger, draft) -> None:
    verdict = verify(draft, ledger)
    assert not verdict.ok and verdict.banned, draft


@pytest.mark.parametrize("draft", NOT_RECOMMENDING)
def test_saying_that_one_cannot_recommend_still_passes(ledger, draft) -> None:
    assert verify(draft, ledger).ok, draft


# 2. The add-ons line of a quote called by the name of one add-on: ₹2,850 is zero dep and roadside assistance together.

ONE_ADDON_FOR_THE_LINE = [
    "Zero dep adds ₹2,850 to your premium.",
    "Zero dep is ₹2,850.",
    "Roadside assistance costs ₹2,850.",
    "With SBI General, zero dep costs ₹2,850.",
]

THE_LINE_SAID_RIGHTLY = [
    "Zero dep and roadside assistance together cost ₹2,850.",
    "Zero dep (₹2,250) and roadside assistance (₹600) come to ₹2,850.",
    "The add-ons, zero dep and roadside assistance, are ₹2,850.",
    "Add-ons: ₹3,200 last year, ₹2,850 this year.",
    "Your add-ons, zero dep and roadside assistance, cost ₹2,850 with SBI General.",
    "Zero dep costs ₹2,250 before GST.",
    "Roadside assistance is ₹600 of the ₹2,850 for add-ons.",
]


@pytest.mark.parametrize("draft", ONE_ADDON_FOR_THE_LINE)
def test_the_add_ons_line_called_one_add_on_is_sent_back(ledger, draft) -> None:
    verdict = verify(draft, ledger)
    assert not verdict.ok and verdict.misused, draft


@pytest.mark.parametrize("draft", THE_LINE_SAID_RIGHTLY)
def test_the_add_ons_line_said_rightly_still_passes(ledger, draft) -> None:
    assert verify(draft, ledger).ok, draft


# 3. Cashless said of every option on the price card: two of the four have the tie-up.

ALL_ON_THE_CARD = [
    "All four insurers on the price card are cashless at your dealer's workshop.",
    "All four options are cashless at your dealer's workshop.",
    "All 4 insurers shown are cashless at your dealer's workshop.",
    "All four options on the card are cashless at your dealer's workshop.",
]

ON_THE_CARD_RIGHTLY = [
    "Two of the four insurers on the price card are cashless at your dealer's workshop.",
    "Of the four on the price card, HDFC ERGO and Bajaj Allianz are cashless at your dealer's workshop.",
    "HDFC ERGO, Bajaj Allianz, Tata AIG and Royal Sundaram: all four are cashless at your dealer's workshop.",
    "All four options on the card are the same cover; HDFC ERGO and Bajaj Allianz are cashless at your dealer's workshop.",
]


@pytest.mark.parametrize("draft", ALL_ON_THE_CARD)
def test_cashless_said_of_every_option_on_the_card_is_sent_back(ledger, draft) -> None:
    verdict = verify(draft, ledger)
    assert not verdict.ok and verdict.misused, draft


@pytest.mark.parametrize("draft", ON_THE_CARD_RIGHTLY)
def test_cashless_on_the_card_said_rightly_still_passes(ledger, draft) -> None:
    assert verify(draft, ledger).ok, draft


# 4. Found in the gate's live run: a true first draft sent back. The lowest premium of the third-party quotes
#    (₹4,031, the same with all ten insurers) was read as SBI General's, the lowest insurer of today's cover.

LOWEST_OF_ANOTHER_COVER = [
    "The lowest premium for third-party cover is {{get_quotes(cover_type=third_party).lowest_premium}}.",
    "Third-party cover is {{get_quotes(cover_type=third_party)[HDFC ERGO].premium}} with HDFC ERGO, your current insurer, "
    "and the same for every insurer on this panel. The lowest premium for third-party cover is "
    "{{get_quotes(cover_type=third_party).lowest_premium}}.",
]

LOWEST_STILL_SENT_BACK = [
    "HDFC ERGO is {{get_quotes.lowest_premium}}.",                                        # SBI General's
    "The lowest premium for third-party cover is {{get_quotes.lowest_premium}}.",          # today's cover, not third party
    "It costs {{get_quotes(addons=roadside_assistance).lowest_premium}} without zero dep.", # SBI General's, nobody named
    "The lowest premium for third-party cover is ₹14,948.",
]


@pytest.mark.parametrize("draft", LOWEST_OF_ANOTHER_COVER)
def test_the_lowest_premium_of_another_cover_by_reference_passes(ledger, draft) -> None:
    verdict = verify(draft, ledger)
    assert verdict.ok, (draft, verdict.notes)


@pytest.mark.parametrize("draft", LOWEST_STILL_SENT_BACK)
def test_the_lowest_premium_given_to_the_wrong_thing_is_still_sent_back(ledger, draft) -> None:
    verdict = verify(draft, ledger)
    assert not verdict.ok and verdict.misused, draft


# 5. Found in the gate's third live run: "Why is it costlier than last year?" had both drafts sent back and the
#    turn replaced, with a person brought in, though both were true. The first draft set the renewal insured value
#    against last year's ("₹7,50,000 against ₹8,75,000 last year": "last year" is the second figure's); the retry,
#    told to write "now", wrote the expiring policy's insured value as "now", which another rule read as "this
#    year" and so not last year's. The expiring policy's insured value and bonus are today's.

PRICE_CHANGE_TRUE = [
    "The insured value is lower too, {{explain_price_change.new_idv}} against {{explain_price_change.previous_idv}} last "
    "year, because the car is a year older.",
    "The insured value is {{explain_price_change.previous_idv}} now and {{explain_price_change.new_idv}} at renewal, "
    "because the car is a year older.",
    "Your No Claim Bonus is {{explain_price_change.new_ncb_percent}}% against {{explain_price_change.previous_ncb_percent}}% "
    "last year.",
    "Your No Claim Bonus is {{explain_price_change.previous_ncb_percent}}% now and {{explain_price_change.new_ncb_percent}}% "
    "at renewal.",
    # the second live draft, whole
    "It has actually gone down, not up. HDFC ERGO's premium is {{explain_price_change.new_total}} now, against "
    "{{explain_price_change.previous_total}} last year, a fall of {{explain_price_change.difference}}.\n\nThe lines that "
    "changed:\n- Own damage: {{explain_price_change.lines[own_damage].change}}\n- No Claim Bonus discount: "
    "{{explain_price_change.lines[ncb_discount].change}}, because your No Claim Bonus went from "
    "{{explain_price_change.previous_ncb_percent}}% last year to {{explain_price_change.new_ncb_percent}}% now\n- Add-ons: "
    "{{explain_price_change.lines[addons].change}}\n- GST: {{explain_price_change.lines[gst].change}}\n\nThird-party cover "
    "is unchanged. Last year's figures are estimated from the sample rate card, so treat them as approximate. The insured "
    "value is {{explain_price_change.previous_idv}} now and {{explain_price_change.new_idv}} at renewal, because the car "
    "is a year older.",
]

PRICE_CHANGE_FALSE = [
    "The insured value is {{explain_price_change.previous_idv}} against {{explain_price_change.new_idv}} last year.",
    "The insured value is {{explain_price_change.new_idv}} now, against {{explain_price_change.previous_idv}} last year.",
    "Your insured value is {{explain_price_change.new_idv}} now.",
    "The insured value is {{explain_price_change.previous_idv}} at renewal.",
    "Your premium is {{explain_price_change.previous_total}} now.",
    "Last year's premium was {{explain_price_change.new_total}}.",
    "Your No Claim Bonus is {{explain_price_change.previous_ncb_percent}}% against {{explain_price_change.new_ncb_percent}}% "
    "last year.",                                                     # passed before: the two moments swapped
    "The insured value is ₹8,75,000 against ₹7,50,000 last year.",
    "Your bonus is {{explain_price_change.new_ncb_percent}}% now.",
    "Your insured value last year was {{explain_price_change.new_idv}}.",
]


@pytest.mark.parametrize("draft", PRICE_CHANGE_TRUE)
def test_the_price_change_said_rightly_by_reference_passes(ledger, draft) -> None:
    verdict = verify(draft, ledger)
    assert verdict.ok, (draft, verdict.notes)


@pytest.mark.parametrize("draft", PRICE_CHANGE_FALSE)
def test_the_price_change_said_of_the_wrong_time_is_sent_back(ledger, draft) -> None:
    verdict = verify(draft, ledger)
    assert not verdict.ok and verdict.misused, draft
