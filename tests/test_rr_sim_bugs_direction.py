"""RR-127: a Hinglish verb that goes the wrong way ("₹3,548 se badhkar ₹0 ho gaya": the discount "rose" to zero).

The figures were right, the verb was not. ``language.direction_slips`` is the deterministic check: for "<amount> se <verb> <amount>"
the direction of the verb must be the direction of the two amounts. Wiring it into the reply check is outside this file (see the
report); here the check itself and its golden examples are pinned.
"""

from __future__ import annotations

import pytest

from app.ai import language

# The sample of the ticket, and the same slip the other way round, in the words a model writes
WRONG_WAY = [
    "No Claim Bonus discount ₹3,548 se badhkar ₹0 ho gaya.",
    "NCB discount ₹3,548 se badh kar ₹0 ho gaya hai.",
    "Aapka NCB discount ₹3,548 se badhke ₹0 ho gaya.",
    "NCB discount ₹3,548 se zyada hokar ₹0 ho gaya.",
    "Premium ₹14,948 se ghatkar ₹15,508 ho gaya.",
    "Premium ₹14,948 se kam hokar ₹15,508 ho gaya hai.",
    "Discount ₹0 se ghat kar ₹3,548 ho gaya.",
    "NCB discount Rs 3,548 se badhkar Rs 0 ho gaya.",
    "NCB discount Rs. 3,548 se badhkar Rs. 0 ho gaya.",
    "The NCB discount rose from ₹3,548 to ₹0.",
    "The premium fell from ₹14,948 to ₹15,508.",
]
RIGHT_WAY = [
    "No Claim Bonus discount ₹3,548 se ghatkar ₹0 ho gaya.",
    "NCB discount ₹3,548 se kam hokar ₹0 ho gaya hai.",
    "NCB discount ₹3,548 se ghat kar ₹0 ho gaya.",
    "Premium ₹14,948 se badhkar ₹15,508 ho gaya.",
    "Premium ₹14,948 se badh kar ₹15,508 ho gaya hai.",
    "Discount ₹0 se badhkar ₹3,548 ho gaya.",
    "The NCB discount fell from ₹3,548 to ₹0.",
    "The premium rose from ₹14,948 to ₹15,508.",
    "The premium went up from ₹14,948 to ₹15,508.",
    # no verb of direction, or no pair of amounts: nothing to check
    "NCB discount ₹3,548 se ₹0 ho gaya.",
    "SBI General ka premium ₹14,948 hai, wahi cover jo aaj hai.",
    "Aapka NCB 35% se badhkar 50% ho gaya.",
    "Yeh sabse kam premium se ₹560 zyada hai.",
    "Is saal ka premium ₹15,508 hai.",
    # "badhiya" (good) and "ghatiya" (poor) are not "rose" and "fell" (gate finding 4)
    "SBI General ₹14,948 se badhiya deal ₹13,000 mein hai.",
    "HDFC ERGO ₹15,508 se ghatiya cover ₹20,000 ka hai.",
    "",
]


@pytest.mark.parametrize("words", WRONG_WAY)
def test_a_verb_that_goes_against_the_figures_is_found(words) -> None:
    assert language.direction_slips(words), words


@pytest.mark.parametrize("words", RIGHT_WAY)
def test_a_verb_that_goes_with_the_figures_is_not(words) -> None:
    assert language.direction_slips(words) == [], words


def test_the_slip_is_reported_with_the_words_that_hold_it() -> None:
    (found,) = language.direction_slips("Aapka No Claim Bonus discount ₹3,548 se badhkar ₹0 ho gaya. Baaki sab same hai.")
    assert found == "₹3,548 se badhkar ₹0"


def test_two_slips_in_one_reply_are_both_found() -> None:
    words = "NCB discount ₹3,548 se badhkar ₹0 ho gaya aur premium ₹14,948 se ghatkar ₹15,508 ho gaya."
    assert len(language.direction_slips(words)) == 2


def test_the_hinglish_verbs_are_still_hinglish_evidence() -> None:
    assert language.detect("NCB discount ₹3,548 se badhkar ₹0 ho gaya.") == "hinglish"


def test_the_reply_check_sends_a_draft_back_that_has_the_verb_going_the_wrong_way() -> None:
    """RR-127 at run time: ``grounding.verify`` is the check every draft goes through, the model's and the rules'."""
    from app.ai import grounding

    ledger = grounding.build_ledger([])
    wrong = grounding.verify("NCB discount ₹3,548 se badhkar ₹0 ho gaya.", ledger, language="hinglish")
    assert not wrong.ok and any("badhkar" in item for item in wrong.misused)
    assert any("ghatkar" in note or "kam hokar" in note for note in wrong.notes)
    right = grounding.verify("NCB discount ₹3,548 se ghatkar ₹0 ho gaya.", ledger, language="hinglish")
    assert not any("badh" in item or "ghat" in item for item in right.misused)
