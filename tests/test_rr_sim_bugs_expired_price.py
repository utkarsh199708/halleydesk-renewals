"""RR-107: a price question at ``payment_pending`` after the price hold has run out must say the link has expired.

PRD 4.9: no card or page says a link is open, or shows the old prices as if they could still be paid. The fresh quote is
still given (it is today's price), but never without saying that the link cannot be paid and what to do.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any

import pytest

from app import clock
from app.ai import figures, render
from app.ai.simulated import SimulatedAssistant
from app.ai.tools import ToolBox
from app.models import TurnContext
from app.payments import service
from app.quotes import store


def _pending(conn: Any, make_renewal: Any, minutes: int = 30) -> dict[str, Any]:
    renewal = make_renewal(state="payment_pending")
    ToolBox(conn, renewal["id"]).call("get_quotes")
    quote = next(q for q in store.current_quote_set(conn, renewal["id"]).quotes if q.insurer_code == "SBI_GENERAL")
    service.create_payment(conn, renewal["id"], quote, clock.now() + timedelta(minutes=minutes))
    return renewal


def ask(conn: Any, renewal: dict[str, Any], words: str, language: str = "en") -> Any:
    ctx = TurnContext(renewal_id=renewal["id"], text=words, language=language, state="payment_pending", now=clock.now(),
                      conn=conn)
    return asyncio.run(SimulatedAssistant().reply(ctx))


EXPIRED_EN = "has expired, and that price is no longer held"
EXPIRED_HI = "expire ho gaya hai, aur woh price ab held nahi hai"
PRICE_QUESTIONS = [
    "what is the price of SBI General?",
    "how much is HDFC ERGO?",
    "SBI General vs Bajaj Allianz",
    "which is the cheapest?",
    "why is it costlier than last year?",
]


@pytest.mark.parametrize("words", PRICE_QUESTIONS)
def test_a_price_question_after_the_hold_has_run_out_says_the_link_has_expired(conn, make_renewal, words) -> None:
    renewal = _pending(conn, make_renewal)
    clock.advance(days=7)
    reply = ask(conn, renewal, words)
    assert EXPIRED_EN in reply.text and "Talk to a person" in reply.text and "Nothing was charged" in reply.text
    assert figures.match(reply.text, figures.Ledger(reply.tool_calls)).unsupported == []
    assert reply.handoff_reason is None


def test_the_price_is_still_given_next_to_the_expired_wording(conn, make_renewal) -> None:
    renewal = _pending(conn, make_renewal)
    clock.advance(days=7)
    reply = ask(conn, renewal, "what is the price of SBI General?")
    assert EXPIRED_EN in reply.text and "SBI General is ₹14,948 for the same cover as today" in reply.text
    assert reply.text.index("expired") < reply.text.index("same cover as today")


def test_it_is_the_same_wording_the_other_turns_use(conn, make_renewal) -> None:
    renewal = _pending(conn, make_renewal)
    clock.advance(days=7)
    again = ask(conn, renewal, "send me the payment link again").text
    priced = ask(conn, renewal, "what is the price of SBI General?").text
    assert again in priced


def test_in_hinglish_it_says_so_in_hinglish(conn, make_renewal) -> None:
    renewal = _pending(conn, make_renewal)
    clock.advance(days=7)
    reply = ask(conn, renewal, "SBI General ka price kya hai?", language="hinglish")
    assert EXPIRED_HI in reply.text and "expired" not in reply.text


def test_a_price_question_while_the_link_is_still_open_is_not_called_expired(conn, make_renewal) -> None:
    renewal = _pending(conn, make_renewal)
    reply = ask(conn, renewal, "what is the price of SBI General?")
    assert "expired" not in reply.text and "no longer held" not in reply.text
    assert reply.text.startswith("SBI General is ₹14,948 for the same cover as today")


def test_the_other_expired_turns_are_not_said_twice(conn, make_renewal) -> None:
    renewal = _pending(conn, make_renewal)
    clock.advance(days=7)
    for words in ("send me the payment link again", "confirm"):
        reply = ask(conn, renewal, words)
        assert reply.text.count("has expired") == 1 and reply.text.count("Talk to a person") == 1, words
    closed = ask(conn, renewal, "show me the prices")        # the card after this reply says what is open
    assert closed.text == render.list_closed("en") and closed.show_options is True
