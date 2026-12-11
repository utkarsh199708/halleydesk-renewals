"""RR-117 item 13: "after a loan is closed" is said only when the owner mentioned a loan or the policy has a financier."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from app import clock
from app.ai import render
from app.ai.simulated import HANDOFF_BANK, SimulatedAssistant
from app.models import AssistantReply, TurnContext

PARTNER = "Demo Motors"
NO_LOAN = "please remove the bank's name from my policy"
NO_LOAN_HINGLISH = "bank ka naam hata do"
WITH_LOAN = "My car loan is closed, please remove the bank's name from the policy."
EN_LOAN_WORDING = "after a loan is closed"
HI_LOAN_WORDING = "Loan band hone ke baad"


def ask(conn: Any, renewal: dict[str, Any], text: str, language: str = "en") -> AssistantReply:
    ctx = TurnContext(renewal_id=renewal["id"], text=text, language=language, state=renewal["state"], now=clock.now(),
                      conn=conn)
    return asyncio.run(SimulatedAssistant().reply(ctx))


@pytest.fixture
def rohan(make_renewal) -> dict[str, Any]:
    """Rohan: no financier on the policy."""
    renewal = make_renewal(state="quotes_shown")
    return renewal


@pytest.fixture
def financed(make_renewal) -> dict[str, Any]:
    return make_renewal(state="quotes_shown", policy={"financier": "Demo Finance Bank"})


def test_no_loan_is_asserted_when_the_owner_named_none_and_the_policy_has_no_financier(conn, rohan) -> None:
    reply = ask(conn, rohan, NO_LOAN)
    assert "loan is closed" not in reply.text and EN_LOAN_WORDING not in reply.text
    assert reply.text.startswith("Removing the bank's name from the policy is a change to the policy itself")
    assert reply.handoff_reason == HANDOFF_BANK


def test_no_loan_is_asserted_in_hinglish_either(conn, rohan) -> None:
    reply = ask(conn, rohan, NO_LOAN_HINGLISH, language="hinglish")
    assert HI_LOAN_WORDING not in reply.text and "loan" not in reply.text.lower()
    assert reply.handoff_reason == HANDOFF_BANK


def test_the_loan_wording_stays_when_the_owner_mentions_a_loan(conn, rohan) -> None:
    reply = ask(conn, rohan, WITH_LOAN)
    assert reply.text.startswith("Removing the bank's name after a loan is closed is a change to the policy itself")
    assert reply.handoff_reason == HANDOFF_BANK
    hinglish = ask(conn, rohan, "loan khatam ho gaya, bank ka naam hata do", language="hinglish")
    assert hinglish.text.startswith(HI_LOAN_WORDING)


def test_the_loan_wording_stays_when_the_policy_has_a_financier_on_record(conn, financed) -> None:
    assert ask(conn, financed, NO_LOAN).text.startswith("Removing the bank's name after a loan is closed")
    assert ask(conn, financed, NO_LOAN_HINGLISH, language="hinglish").text.startswith(HI_LOAN_WORDING)


def test_a_refused_change_that_is_handed_over_does_not_assert_a_loan_either(conn, rohan) -> None:
    reply = ask(conn, rohan, "Don't change my address, just remove the bank's name.")
    assert reply.handoff_reason == HANDOFF_BANK
    assert "loan is closed" not in reply.text


def test_render_policy_change_wording_follows_loan_known() -> None:
    for language, loan, neutral in (("en", EN_LOAN_WORDING, "Removing the bank's name from the policy is"),
                                    ("hinglish", HI_LOAN_WORDING, "Policy se bank ka naam hatana")):
        assert loan in render.policy_change("bank_name", PARTNER, language, loan_known=True)
        plain = render.policy_change("bank_name", PARTNER, language, loan_known=False)
        assert loan not in plain and neutral in plain
    # Other kinds do not change.
    assert render.policy_change("loan", PARTNER, "en", loan_known=False) == render.policy_change("loan", PARTNER, "en")


def test_the_neutral_reply_still_counts_as_asking_a_person() -> None:
    from app.ai import agent
    for language in ("en", "hinglish"):
        assert agent.says_person_asked(render.policy_change("bank_name", PARTNER, language, loan_known=False)) is True
