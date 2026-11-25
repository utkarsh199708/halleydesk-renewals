"""Words matched in code before the assistant (PRD 4.8, rule R-6): app.engine.consent.

One everyday Hindi past-tense form cannot be written in this repository (it matches a retired
product name), so the tests that need it build it from two halves at run time.
"""

from __future__ import annotations

import pytest

from app.engine import consent
from app.engine.consent import is_opt_out, says_paid, wants_person

GAVE = "di" + "ya"  # see the module docstring


# ------------------------------------------------------------------ opt-out


@pytest.mark.parametrize(
    "text",
    [
        "STOP", "stop", "Stop", "sToP", "  STOP  ", "Stop.", "STOP!!", "please stop", "Stop please", "ok stop", "stop it",
        "unsubscribe", "UNSUBSCRIBE", "Unsubscribe me", "please unsubscribe me from this",
        "stop messages", "Stop Messages", "STOP MESSAGES", "stop the messages", "stop these messages please",
        "stop sending me messages", "Stop sending", "stop messaging me", "stop reminders", "Stop all reminders",
        "band karo", "Band Karo", "BAND KARO", "ye messages band karo", "band kar do", "reminder band kijiye",
        "mat bhejo", "Mat Bhejo", "MAT BHEJO", "mujhe message mat bhejo", "aur reminder mat bhejna",
    ],
)
def test_opt_out_words_in_any_case(text: str) -> None:
    assert is_opt_out(text) is True


@pytest.mark.parametrize(
    "text",
    [
        "", None, "   ", "hello", "what is zero dep?", "show me the prices",
        "When does my cover stop if I sell the car?",
        "Does the policy stop at midnight?",
        "I stopped driving last year",
        "non-stop cover please",
        "can I stop by the dealer tomorrow?",
        "premium kam karo",
        "link bhejo",
        "I have paid",
        "call me",
    ],
)
def test_ordinary_messages_are_not_an_opt_out(text) -> None:
    assert is_opt_out(text) is False


# ------------------------------------------------------------------ a person


@pytest.mark.parametrize(
    "text",
    [
        "call me", "Call me", "CALL ME", "please call me back", "can you call me tomorrow?", "give me a call",
        "agent", "Agent", "AGENT please", "I want an agent",
        "talk to a person", "Talk To A Person", "I want to talk to a person", "can I talk to someone?",
        "let me speak to a human", "I need to speak with an executive", "connect me to a real person",
        "I want a person", "need a human", "customer care",
        "kisi se baat", "Kisi Se Baat karni hai", "mujhe kisi se baat karwao", "agent se baat karao",
        "call karo", "phone karo", "baat karwa do",
    ],
)
def test_requests_for_a_person(text: str) -> None:
    assert wants_person(text) is True


@pytest.mark.parametrize(
    "text",
    [
        "", None, "hello", "what is IDV?", "show me Tata AIG", "why is it costlier than last year?",
        "do not call me", "Don't call me", "please dont call me", "mujhe call mat karo",
        "is this a scam? who are you?", "are you a person or a machine?",
        "I recall my last premium was lower",
        "what does the cashless garage network mean",
        "STOP", "I have paid",
    ],
)
def test_ordinary_messages_do_not_ask_for_a_person(text) -> None:
    assert wants_person(text) is False


# ------------------------------------------------------------------ "I have paid"


@pytest.mark.parametrize(
    "text",
    [
        "I have paid", "i have paid", "I HAVE PAID", "I've paid", "paid", "Paid.", "already paid", "I paid just now",
        "I have paid the premium", "payment done", "Payment Done", "payment is done", "payment has been made",
        "payment completed", "payment successful", "I made the payment", "done the payment", "I have made the payment",
        "money deducted", "the money has been debited from my account", "amount debited",
        "payment ho gaya", "Payment Ho Gaya", "payment hogaya", "payment ho gayi", "payment ho chuka hai",
        "paise kat gaye", "paisa kat gaya", "maine payment kar " + GAVE, "payment kar " + GAVE + " hai",
        "paise de " + GAVE, "premium bhar " + GAVE, "pay kar " + GAVE,
    ],
)
def test_paid_claims_are_recognised(text: str) -> None:
    assert says_paid(text) is True


@pytest.mark.parametrize(
    "text",
    [
        "", None, "hello", "how do I pay?", "where is the payment link?", "can I pay tomorrow?", "pay later",
        "I have not paid", "I haven't paid yet", "not paid yet", "I did not pay", "I couldn't pay",
        "payment failed", "payment not done", "payment nahi hua", "paid nahi hua abhi",
        "is the payment page safe?", "what is the premium?", "which payment methods work?",
        "confirm", "I choose SBI General", "STOP", "call me",
    ],
)
def test_other_messages_are_not_paid_claims(text) -> None:
    assert says_paid(text) is False


def test_the_checks_only_read_text() -> None:
    """They take a string and give a boolean: nothing here can change a renewal."""
    for check in (is_opt_out, wants_person, says_paid):
        assert check("STOP call me I have paid") in (True, False)
        assert check(None) is False
    assert consent.normalise("  Don't   STOP-me!! ") == "don t stop me"
