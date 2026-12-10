"""RR-141 (R2-7): the simulated assistant answers a direct cashless or current-insurer question from the record.

On main of 8 Dec 2026 these questions got a stock price line ("SBI General is ₹14,948 for the same cover as today ..."), the
cashless-at-dealer question for no named insurer got the note on what a cashless garage is, and "is HDFC ERGO my current
insurer?" asked of Vikram (current insurer Bajaj Allianz) was answered "Yes, you can stay with Bajaj Allianz."

Now each is answered from the tool results (``compare_quotes``: ``cashless_at_dealer_workshop``,
``cashless_at_dealer_workshop_overall``, ``workshop_list_known``; ``get_renewal``: ``current_insurer``). Where the record does
not hold the answer, the reply says so. Every other cashless or current-insurer wording keeps the answer it had.
"""

from __future__ import annotations

import asyncio
import re
from typing import Any

import pytest

import app.ai as ai
from app import clock
from app.ai import figures, kb, render
from app.ai.simulated import SimulatedAssistant
from app.models import AssistantReply, TurnContext

DEALER = "Demo Motors Dwarka (sample dealer)"
CASHLESS_AT_ROHANS_DEALER = ["HDFC ERGO", "Bajaj Allianz", "Tata AIG", "Royal Sundaram", "ICICI Lombard"]
BANNED = re.compile(r"\b(best|recommended|top pick|should buy|guaranteed|last chance|hurry|only today)\b", re.I)
STOCK_PRICE_LINE = re.compile(r"for the same cover as today|wahi cover jo aaj hai|added it to the list", re.I)


@pytest.fixture(autouse=True)
def _fresh() -> Any:
    ai.reset_status()
    ai.forget_conversations()
    yield
    ai.forget_conversations()
    ai.reset_status()


@pytest.fixture
def rohan(make_renewal) -> dict[str, Any]:
    """Rohan: current insurer HDFC ERGO; the dealer's workshop is cashless with five insurers, not SBI General."""
    return make_renewal(state="quotes_shown")


@pytest.fixture
def vikram(make_renewal) -> dict[str, Any]:
    return make_renewal(state="quotes_shown", policy={"insurer_code": "BAJAJ_ALLIANZ"})


def ask(conn: Any, renewal: dict[str, Any], text: str, language: str = "en") -> AssistantReply:
    clock.advance(minutes=1)
    ctx = TurnContext(renewal_id=renewal["id"], text=text, language=language, state=renewal["state"], now=clock.now(),
                      conn=conn)
    return asyncio.run(SimulatedAssistant().reply(ctx))


def answered(reply: AssistantReply, language: str = "en") -> str:
    """The reply text, after checking it is the template's own answer (not the figure check's safe fallback) and that nothing
    was chosen, handed over or shown."""
    assert reply.text != render.safe_fallback(language)
    assert not STOCK_PRICE_LINE.search(reply.text), reply.text
    assert "didn't follow" not in reply.text and "samjhi nahi" not in reply.text
    assert reply.handoff_reason is None and not reply.show_options
    assert not BANNED.search(reply.text)
    assert figures.match(reply.text, figures.Ledger(reply.tool_calls)).unsupported == []
    return reply.text


# ---------------------------------------------------------------------------------------------- the four wordings of the ticket


@pytest.mark.parametrize("text", ["is SBI General cashless at my dealer?",
                                  "does SBI General have a cashless tie-up with my dealer's workshop?"])
def test_a_named_insurer_that_is_not_cashless_at_the_dealer_gets_a_no(conn, rohan, text) -> None:
    said = answered(ask(conn, rohan, text))
    assert said.startswith("No, SBI General does not have a cashless tie-up with the workshop of " + DEALER)
    assert "Yes" not in said
    assert "₹" not in said  # not a price answer


def test_which_insurers_are_cashless_at_the_dealer_lists_every_cashless_insurer(conn, rohan) -> None:
    said = answered(ask(conn, rohan, "which insurers are cashless at my dealer's workshop?"))
    assert said.startswith("Cashless at the workshop of " + DEALER + ": ")
    for name in CASHLESS_AT_ROHANS_DEALER:
        assert name in said
    assert "SBI General" not in said  # not cashless there
    assert "At a cashless garage the insurer pays" not in said  # not the note on what a cashless garage is


def test_am_i_with_sbi_general_right_now_gets_the_true_current_insurer(conn, rohan) -> None:
    said = answered(ask(conn, rohan, "Am I with SBI General right now?"))
    assert said == "No, your current insurer is HDFC ERGO, not SBI General."


def test_is_hdfc_ergo_my_current_insurer_asked_by_vikram_is_a_no_and_never_opens_with_yes(conn, vikram) -> None:
    said = answered(ask(conn, vikram, "is HDFC ERGO my current insurer?"))
    assert said == "No, your current insurer is Bajaj Allianz, not HDFC ERGO."
    assert not said.startswith("Yes")


# ---------------------------------------------------------------------------------------------- the other side of each answer


@pytest.mark.parametrize("text", ["is HDFC ERGO cashless at my dealer?", "is Tata AIG cashless?",
                                  "Does ICICI Lombard have a cashless tie-up with my dealer's workshop?"])
def test_a_named_insurer_that_is_cashless_at_the_dealer_gets_a_yes(conn, rohan, text) -> None:
    said = answered(ask(conn, rohan, text))
    assert said.startswith("Yes, ") and "has a cashless tie-up with the workshop of " + DEALER in said


def test_two_named_insurers_each_get_their_own_answer(conn, rohan) -> None:
    said = answered(ask(conn, rohan, "are HDFC ERGO and SBI General cashless at my dealer?"))
    assert "HDFC ERGO has a cashless tie-up with the workshop of " + DEALER in said
    assert "SBI General does not" in said


def test_the_current_insurer_confirmed_when_it_is_the_one_named(conn, rohan) -> None:
    assert answered(ask(conn, rohan, "is HDFC ERGO my current insurer?")) == "Yes, your current insurer is HDFC ERGO."
    assert answered(ask(conn, rohan, "Am I with HDFC ERGO right now?")) == "Yes, your current insurer is HDFC ERGO."


@pytest.mark.parametrize("text", ["who is my current insurer?", "which insurer am I with?", "What's my current insurer?"])
def test_who_is_my_current_insurer_names_it(conn, vikram, text) -> None:
    assert answered(ask(conn, vikram, text)) == "Your current insurer is Bajaj Allianz."


def test_is_my_current_insurer_cashless_is_about_the_current_insurer(conn, rohan, vikram) -> None:
    assert answered(ask(conn, rohan, "Is my current insurer cashless at my dealer?")).startswith(
        "Yes, HDFC ERGO has a cashless tie-up")
    assert answered(ask(conn, vikram, "Is my current insurer cashless at my dealer?")).startswith(
        "Yes, Bajaj Allianz has a cashless tie-up")


# ---------------------------------------------------------------------------------------------- Hinglish


def test_cashless_in_hinglish(conn, rohan) -> None:
    said = answered(ask(conn, rohan, "SBI General cashless hai kya mere dealer ke workshop par?", "hinglish"), "hinglish")
    assert said.startswith("Nahi, SBI General ka " + DEALER + " ke workshop par cashless tie-up nahi hai.")
    said = answered(ask(conn, rohan, "kaun si company mere dealer ke workshop par cashless hai?", "hinglish"), "hinglish")
    assert said.startswith(DEALER + " ke workshop par cashless: HDFC ERGO, Bajaj Allianz")
    assert "SBI General" not in said
    said = answered(ask(conn, rohan, "kya Tata AIG cashless hai mere dealer par?", "hinglish"), "hinglish")
    assert said.startswith("Haan, Tata AIG ka ")


def test_current_insurer_in_hinglish(conn, rohan, vikram) -> None:
    # "kaun hai" is also the "who are you" wording: the answer here is the insurer, not the introduction.
    assert answered(ask(conn, vikram, "mera current insurer kaun hai?", "hinglish"), "hinglish") == (
        "Aapka current insurer Bajaj Allianz hai.")
    assert answered(ask(conn, vikram, "kya HDFC ERGO mera current insurer hai?", "hinglish"), "hinglish") == (
        "Nahi, aapka current insurer Bajaj Allianz hai, HDFC ERGO nahi.")
    assert answered(ask(conn, rohan, "kya HDFC ERGO mera current insurer hai?", "hinglish"), "hinglish") == (
        "Haan, aapka current insurer HDFC ERGO hai.")
    assert answered(ask(conn, rohan, "main abhi kis insurer ke saath hoon?", "hinglish"), "hinglish") == (
        "Aapka current insurer HDFC ERGO hai.")


# ---------------------------------------------------------------------------------------------- what the record does not hold


def test_a_dealer_record_without_a_list_says_so_and_names_no_insurer(conn, make_renewal) -> None:
    renewal = make_renewal(state="quotes_shown", dealer={"workshop_cashless_insurers": None})
    for text in ("is SBI General cashless at my dealer?", "which insurers are cashless at my dealer's workshop?"):
        said = answered(ask(conn, renewal, text))
        assert "I don't have the list of cashless tie-ups" in said and "talk to a person" in said
        assert not re.search(r"\b(Yes|No),", said)
        assert "cashless at the workshop of" not in said.lower()
    said = answered(ask(conn, renewal, "SBI General cashless hai kya?", "hinglish"), "hinglish")
    assert "list nahi hai" in said


def test_the_list_is_the_dealers_own_and_invents_no_insurer(conn, make_renewal) -> None:
    renewal = make_renewal(state="quotes_shown", dealer={"workshop_cashless_insurers": ["TATA_AIG"]})
    said = answered(ask(conn, renewal, "which insurers are cashless at my dealer's workshop?"))
    assert said.endswith(": Tata AIG.")
    none = make_renewal(state="quotes_shown", dealer={"workshop_cashless_insurers": []})
    said = answered(ask(conn, none, "which insurers are cashless at my dealer's workshop?"))
    assert said.startswith("None of the insurers has a cashless tie-up with the workshop of ")
    said = answered(ask(conn, none, "is HDFC ERGO cashless at my dealer?"))
    assert said.startswith("No, HDFC ERGO does not have a cashless tie-up")
    assert "Cashless at the workshop of" not in said  # no list of cashless insurers where there is none


def test_after_the_policy_is_issued_current_insurer_is_the_status_not_the_expired_policy(conn, make_renewal) -> None:
    renewal = make_renewal(state="issued")
    said = ask(conn, renewal, "who is my current insurer?").text
    assert "current insurer" not in said  # the status of the renewal answers, as for "what is the status?"
    assert said == ask(conn, renewal, "what is the status?").text


# ---------------------------------------------------------------------------------------------- what must not change


def test_will_i_lose_cashless_if_i_switch_is_still_the_comparison(conn, rohan) -> None:
    said = ask(conn, rohan, "will I lose cashless if I switch to SBI General?").text
    assert "costs ₹560 less than HDFC ERGO" in said and "SBI General does not" in said


def test_stay_with_my_current_insurer_is_still_the_keep_answer(conn, rohan) -> None:
    for text in ("Can I stay with my current insurer?", "I want to keep my current insurer", "renew with the same insurer"):
        reply = ask(conn, rohan, text)
        assert reply.text.startswith("Yes, you can stay with HDFC ERGO."), text
        assert reply.show_options


def test_a_price_question_for_an_insurer_is_still_the_price_line(conn, rohan) -> None:
    reply = ask(conn, rohan, "How much is SBI General?")
    assert reply.text.startswith("SBI General is ₹14,948 for the same cover as today.") and reply.show_options


def test_what_is_a_cashless_garage_is_still_the_note(conn, rohan) -> None:
    note = kb.explain("cashless_garage", "en")["text"]
    for text in ("what is a cashless garage?", "What does cashless mean?", "explain cashless"):
        assert ask(conn, rohan, text).text.startswith(note), text


def test_which_one_should_i_take_is_still_help_choose(conn, rohan) -> None:
    assert ask(conn, rohan, "which one should I take, I want cashless?").text.startswith("I can't pick for you")


def test_naming_an_insurer_with_a_choice_is_still_a_tap_instruction(conn, rohan) -> None:
    said = ask(conn, rohan, "is SBI General cashless at my dealer? I'll take it").text
    assert said.startswith('To choose SBI General, tap "Choose SBI General"')


def test_cashless_garage_counts_and_networks_keep_their_answers(conn, rohan) -> None:
    for text in ("how many cashless garages does HDFC ERGO have?", "does Bajaj Allianz have cashless garages near me?"):
        said = ask(conn, rohan, text).text
        assert "tie-up with the workshop" not in said  # a count or a network is not the dealer's tie-up list


def test_a_question_about_my_insurer_that_is_not_who_it_is_is_not_taken_for_it(conn, rohan) -> None:
    said = ask(conn, rohan, "what is my current insurer's claim number?").text
    assert said != "Your current insurer is HDFC ERGO."


def test_over_the_phone_the_answer_is_one_text_and_no_price_card_follows(client, conn, make_renewal) -> None:
    from tests.test_review_fixes import Phone

    phone = Phone(client)
    renewal = make_renewal()
    phone.drive_to(renewal["id"], "quotes_shown")
    for text, start in (("is SBI General cashless at my dealer?", "No, SBI General does not have a cashless tie-up"),
                        ("Am I with SBI General right now?", "No, your current insurer is HDFC ERGO")):
        clock.advance(minutes=1)
        replies = phone.say(renewal["id"], text)
        assert [item["kind"] for item in replies] == ["text"], replies
        assert replies[0]["answered_by"] == "simulated" and replies[0]["body"]["text"].startswith(start)
