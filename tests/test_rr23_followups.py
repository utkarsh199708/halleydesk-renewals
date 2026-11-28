"""The follow-ups of the opt-out confirm card and START (RR-23) that belong to the assistant files:
RR-60 to RR-67 and RR-70 (``docs/KNOWN_ISSUES.md``, items 12, 22, 24 and 25).

RR-23 changed the engine only and wrote down what was left for ``app/ai/``. Every test here that names a
defect failed on the code before the fix. The tests next to them, marked "still", passed before and must go
on passing: no check was loosened to make room.

The tests go through the assistant and over HTTP, and read nothing of the engine's opt-out code, so they
held on the engine this branch had when they were written and hold on the engine of RR-23, which the branch
has had since main was merged into it. RR-64 (the simulated assistant's break reply, dead code with that
engine) was done after that merge: its tests are in the section on RR-64.

Every figure runs against the tool results of a very long conversation for Rohan, where SBI General is
₹14,948 (the lowest), HDFC ERGO (the current insurer, cashless at the dealer's workshop) ₹15,508 and Bajaj
Allianz (cashless there too) ₹15,102.
"""

from __future__ import annotations

import asyncio
import copy
from typing import Any, Callable

import anthropic
import pytest

from app import audit, clock
from app.ai import agent, figures, render, simulated
from app.ai.agent import ClaudeAssistant
from app.ai.grounding import build_ledger, verify
from app.ai.simulated import SimulatedAssistant
from app.ai.tools import ToolBox
from app.engine import consent
from app.interfaces import AssistantReply, TurnContext

PARTNER = "Demo Motors Insurance Broking"
UNCLEAR = "blorp zzz qqq"


# --------------------------------------------------------------------------
# Helpers: the phone over HTTP, the assistant on its own, a ledger from the real tools, a scripted model
# --------------------------------------------------------------------------


class Phone:
    """The owner's phone and the console as HTTP calls."""

    def __init__(self, client: Any) -> None:
        self.client = client

    def remind(self, renewal_id: int) -> dict[str, Any]:
        return self.client.post(f"/api/console/renewals/{renewal_id}/remind").json()

    def _inbound(self, renewal_id: int, body: dict[str, Any]) -> list[dict[str, Any]]:
        response = self.client.post(f"/api/sim/conversations/{renewal_id}/inbound", json=body)
        assert response.status_code == 200, response.text
        return response.json()

    def say(self, renewal_id: int, text: str) -> list[dict[str, Any]]:
        return self._inbound(renewal_id, {"kind": "text", "text": text})

    def tap(self, renewal_id: int, tap_id: str) -> list[dict[str, Any]]:
        return self._inbound(renewal_id, {"kind": "list" if ":" in tap_id else "button", "id": tap_id})

    def to_the_prices(self, renewal_id: int) -> None:
        """The reminder, then See renewal options: the renewal stands at ``quotes_shown``."""
        assert self.remind(renewal_id)["sent"] is True
        clock.advance(minutes=1)
        self.tap(renewal_id, "see_options")
        clock.advance(minutes=1)


@pytest.fixture
def phone(client: Any) -> Phone:
    return Phone(client)


@pytest.fixture
def rohan(make_renewal: Callable[..., dict[str, Any]], client: Any) -> int:
    """Rohan Mehta's renewal, state due, with the app running on the same database."""
    return make_renewal()["id"]


def row(conn: Any, renewal_id: int) -> dict[str, Any]:
    return dict(conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal_id,)).fetchone())


def actions(conn: Any, renewal_id: int, *names: str) -> list[str]:
    return [item["action"] for item in audit.list(conn, renewal_id) if item["action"] in names]


def nothing_was_stopped_or_handed_over(conn: Any, renewal_id: int) -> bool:
    after = row(conn, renewal_id)
    return (after["opted_out_at"] is None and after["handled_by"] == "assistant" and after["handoff_reason"] is None
            and actions(conn, renewal_id, "opted_out", "opt_out_confirm_offered", "handoff_raised") == [])


def ask(conn: Any, renewal: dict[str, Any], words: str, language: str = "en",
        assistant: SimulatedAssistant | None = None) -> AssistantReply:
    ctx = TurnContext(renewal_id=renewal["id"], text=words, language=language, state=renewal["state"], now=clock.now(),
                      conn=conn)
    return asyncio.run((assistant or SimulatedAssistant()).reply(ctx))


@pytest.fixture
def ledger(conn: Any, make_renewal: Callable[..., dict[str, Any]]) -> figures.Ledger:
    """Every read tool, run for Rohan on the sample rate card: what a long conversation's ledger holds."""
    tools = ToolBox(conn, make_renewal(state="quotes_shown")["id"], language="en")
    tools.call("get_renewal")
    tools.call("get_quotes")
    tools.call("compare_quotes")
    tools.call("compare_quotes", {"insurers": ["SBI General", "HDFC ERGO"]})
    tools.call("explain_price_change")
    tools.call("explain_term", {"term": "ncb"})
    tools.call("explain_term", {"term": "zero dep"})
    tools.call("explain_term", {"term": "idv"})
    tools.call("get_quotes", {"addons": ["roadside_assistance"]})
    tools.call("get_quotes", {"cover_type": "third_party", "addons": []})
    tools.call("get_status")
    premiums = {quote["insurer_name"]: quote["premium"] for quote in tools.calls[1]["result"]["quotes"]}
    assert (premiums["SBI General"], premiums["HDFC ERGO"], premiums["Bajaj Allianz"]) == (14948, 15508, 15102)
    cashless = {item["insurer_name"]: item["cashless_at_dealer_workshop"] for item in tools.calls[2]["result"]["options"]}
    assert (cashless["SBI General"], cashless["HDFC ERGO"], cashless["Bajaj Allianz"]) == (False, True, True)
    return build_ledger(tools.calls, today=clock.now())


def text(words: str) -> dict[str, Any]:
    return {"type": "text", "text": words}


def message(*blocks: dict[str, Any], stop: str = "end_turn") -> anthropic.types.Message:
    return anthropic.types.Message.model_validate({
        "id": "msg_test", "type": "message", "role": "assistant", "model": "claude-haiku-5-5", "content": list(blocks),
        "stop_reason": stop, "stop_sequence": None,
        "usage": {"input_tokens": 1200, "output_tokens": 80, "cache_read_input_tokens": 900, "cache_creation_input_tokens": 0},
    })


class FakeClient:
    """Plays a script of model responses and keeps the requests it was sent."""

    def __init__(self, *script: Any) -> None:
        self.script = list(script)
        self.requests: list[dict[str, Any]] = []
        self.messages = self

    async def create(self, **kwargs: Any) -> Any:
        self.requests.append(copy.deepcopy(kwargs))
        assert self.script, "the assistant made more requests than the script has replies"
        return self.script.pop(0)


def ask_claude(conn: Any, renewal: dict[str, Any], client: FakeClient, words: str, language: str = "en") -> AssistantReply:
    ctx = TurnContext(renewal_id=renewal["id"], text=words, language=language, state=renewal["state"], now=clock.now(),
                      conn=conn)
    return asyncio.run(ClaudeAssistant(lambda: client).reply(ctx))


# --------------------------------------------------------------------------
# RR-60. A wish about one thing, typed on its own, is answered
# --------------------------------------------------------------------------

ONE_THING = [
    "don't text me the price",
    "dont text me the price",
    "Don't text me the price.",
    "please don't text me the price",
    "do not message me about the price",
    "don't message me the premium",
    "never text me the price again",
    # the same wish with "send": it brought the price card, the very thing the owner did not want
    "don't send me the price",
    "stop sending me the price",
    # the other two wishes of this kind that RR-23 pinned as "neither an opt-out nor a question for the card"
    "stop messaging me about offers",
    "do not send me the policy by post",
    "don't whatsapp me the policy",
]

ONE_THING_EN = (
    "I have not stopped anything. I can't leave one thing out of these messages: the reminders are fixed messages, and I "
    "can't change what is in them. The price card and the payment link are sent only when you ask or tap for them. To stop "
    "all renewal messages at any time, reply STOP. That only stops the renewal messages; your policy stays as it is and "
    "still ends on 25 Dec 2026. If you only want a break, tap Remind me later on the reminder message."
)
ONE_THING_HI = (
    "Maine kuch band nahi kiya hai. In messages mein se koi ek cheez main hata nahi sakti: reminders fixed messages hain, "
    "aur unka text main badal nahi sakti. Price card aur payment link tabhi aate hain jab aap maangte hain ya tap karte "
    "hain. Saare renewal messages kabhi bhi band karne ke liye STOP likh kar bhejiye. Isse sirf renewal messages band hote "
    "hain; aapki policy waise hi rahegi aur 25 Dec 2026 ko khatam hogi."
)


@pytest.mark.parametrize("words", ONE_THING)
def test_a_wish_about_one_thing_is_answered_and_a_second_one_is_not_a_miss(phone, conn, rohan, words) -> None:
    """It was "Sorry, I didn't follow that", and the second one handed the conversation to a person."""
    assert consent.is_opt_out(words) is False
    phone.to_the_prices(rohan)
    for _ in range(2):
        replies = phone.say(rohan, words)
        assert [(item["kind"], item["answered_by"]) for item in replies] == [("text", "simulated")]  # no card of any kind
        assert replies[0]["body"]["text"] == ONE_THING_EN
        assert nothing_was_stopped_or_handed_over(conn, rohan)
        clock.advance(minutes=1)


def test_the_answer_to_a_wish_about_one_thing_says_what_can_and_cannot_be_left_out(conn, make_renewal) -> None:
    renewal = make_renewal(state="quotes_shown")
    reply = ask(conn, renewal, "don't text me the price")
    assert reply.text == ONE_THING_EN
    assert (reply.handoff_reason, reply.show_options) == (None, False)
    # Where no reminder button can be pointed to, the last sentence is left out. In Hinglish, the same.
    paying = make_renewal(state="payment_pending")
    assert ask(conn, paying, "don't text me the price").text == ONE_THING_EN.replace(
        " If you only want a break, tap Remind me later on the reminder message.", "")
    assert ask(conn, paying, "don't text me the price", language="hinglish").text == ONE_THING_HI
    assert ask(conn, renewal, "don't text me the price", language="hinglish").text == (
        ONE_THING_HI + " Agar sirf kuch din ka break chahiye, toh reminder message par \"Remind me later\" tap kijiye.")


def test_two_wishes_about_one_thing_in_a_row_reset_the_count_of_misses(conn, make_renewal) -> None:
    renewal = make_renewal(state="quotes_shown")
    assistant = SimulatedAssistant()
    assert ask(conn, renewal, UNCLEAR, assistant=assistant).text == render.not_understood("en")
    assert ask(conn, renewal, "don't text me the price", assistant=assistant).handoff_reason is None
    assert ask(conn, renewal, UNCLEAR, assistant=assistant).text == render.not_understood("en")   # the first miss again


@pytest.mark.parametrize("words", ["send me the price", "show me the prices", "why don't you send me the price?",
                                   "what is the price?", "text me the price please"])
def test_still_a_request_for_the_price_brings_the_price_card(conn, make_renewal, words) -> None:
    reply = ask(conn, make_renewal(state="quotes_shown"), words)
    assert reply.show_options is True and reply.text != ONE_THING_EN


# --------------------------------------------------------------------------
# RR-61 and RR-62. A question about STOP, and a wish to keep the messages, in words the pattern did not know
# --------------------------------------------------------------------------

ABOUT_STOP = ["What does STOP do?", "stop karu kya?", "stop kaise karu", "STOP likhne se kya hoga?", "stop likhu kya?"]
KEEP = ["I did not ask you to stop", "don't stop", "band mat kro", "stop mat karo"]
HOW_TO_EN = (
    "I have not stopped anything. To stop these messages at any time, reply STOP. That only stops the renewal messages; "
    "your policy stays as it is and still ends on 25 Dec 2026. If you only want a break, tap Remind me later on the "
    "reminder message."
)


@pytest.mark.parametrize("words", ABOUT_STOP + KEEP)
def test_a_question_about_stop_and_a_wish_to_keep_get_the_how_to_reply(conn, make_renewal, words) -> None:
    """Each was "Sorry, I didn't follow that". The reply is the one such a question already had."""
    renewal = make_renewal(state="quotes_shown")
    assert consent.is_opt_out(words) is False
    reply = ask(conn, renewal, words)
    assert reply.text == HOW_TO_EN
    assert (reply.handoff_reason, reply.show_options) == (None, False)
    hinglish = ask(conn, renewal, words, language="hinglish").text
    assert hinglish.startswith("Maine kuch band nahi kiya hai. Yeh messages kabhi bhi band karne ke liye STOP likh kar bhejiye.")


@pytest.mark.parametrize("words", ABOUT_STOP + KEEP)
def test_over_http_they_neither_opt_out_nor_bring_a_card_and_twice_is_not_a_miss(phone, conn, rohan, words) -> None:
    phone.to_the_prices(rohan)
    for _ in range(2):
        replies = phone.say(rohan, words)
        assert [(item["kind"], item["answered_by"]) for item in replies] == [("text", "simulated")]
        said = replies[0]["body"]["text"]
        assert "reply STOP" in said or "STOP likh kar bhejiye" in said, said
        assert "I have not stopped anything" in said or "Maine kuch band nahi kiya hai" in said, said
        assert nothing_was_stopped_or_handed_over(conn, rohan)
        clock.advance(minutes=1)


@pytest.mark.parametrize("words", [
    "When does my cover stop if I sell the car?", "Does the policy stop at midnight?", "I stopped driving last year",
    "non-stop cover please", "can I stop by the dealer tomorrow?", "I will stop by the dealer", "stop the car loan",
    "I don't want my cover to stop", "don't stop my policy", "how do I stop my policy", "what does zero dep do?",
    "what is stop loss", "don't call me",
])
def test_still_other_messages_with_the_word_stop_are_not_about_the_messages(conn, make_renewal, words) -> None:
    said = ask(conn, make_renewal(state="quotes_shown"), words).text
    assert not said.startswith("I have not stopped anything"), said


@pytest.mark.parametrize("words", [
    "Please remove the bank's name from my policy. What does STOP do?",
    "I want to change my address on the policy. stop kaise karu",
    "My car loan is closed, please remove the bank's name from the policy. Don't stop.",
])
def test_still_a_request_for_a_change_is_read_next_to_the_new_wordings(words) -> None:
    """The new wordings are read by the simulated assistant only: they take nothing away from what code hands over."""
    assert simulated.policy_change_reason(words) is not None


# --------------------------------------------------------------------------
# RR-63. A reply the engine sends ends the run of misses
# --------------------------------------------------------------------------


@pytest.mark.parametrize("tap", ["remind_later", "see_options", "no_such_button"])
def test_a_miss_then_a_reply_from_the_engine_then_a_miss_does_not_hand_over(phone, conn, rohan, tap) -> None:
    """The count went by the assistant's own last reply, so what the engine sent in between did not reset it."""
    phone.to_the_prices(rohan)
    (first,) = phone.say(rohan, UNCLEAR)
    assert first["body"]["text"] == render.not_understood("en")
    between = phone.tap(rohan, tap)                      # answered by the engine: the assistant is not asked
    assert between and all(item["answered_by"] == "system" for item in between)
    (second,) = phone.say(rohan, UNCLEAR)
    assert second["body"]["text"] == render.not_understood("en")
    assert nothing_was_stopped_or_handed_over(conn, rohan)
    # ... and two misses with nothing in between still hand over.
    third = phone.say(rohan, UNCLEAR)
    assert third[0]["body"]["text"] == render.not_understood_twice(PARTNER, "en")
    after = row(conn, rohan)
    assert after["handled_by"] == "operator" and after["handoff_reason"] == simulated.HANDOFF_NOT_UNDERSTOOD


def test_a_reply_stored_by_the_engine_ends_the_run_whatever_it_is(conn, make_renewal) -> None:
    """The break reply, the confirm card and the reply to START are such replies on the engine of RR-23: a
    message from the system, stored after the assistant's miss."""
    from app import db

    renewal = make_renewal(state="quotes_shown")
    assistant = SimulatedAssistant()

    def store(words: str, answered_by: str) -> None:
        conn.execute(
            "INSERT INTO messages (renewal_id, direction, kind, category, body, answered_by, status, at)"
            " VALUES (?, 'out', 'text', 'session', ?, ?, 'sent', ?)",
            (renewal["id"], db.to_json({"text": words}), answered_by, clock.iso()),
        )

    first = ask(conn, renewal, UNCLEAR, assistant=assistant)
    assert first.text == render.not_understood("en")
    store(first.text, "simulated")
    store("I can't pause the messages for a set time from a typed message, so nothing has changed.", "system")
    second = ask(conn, renewal, UNCLEAR, assistant=assistant)
    assert (second.text, second.handoff_reason) == (render.not_understood("en"), None)
    store(second.text, "simulated")
    third = ask(conn, renewal, UNCLEAR, assistant=assistant)
    assert third.handoff_reason == simulated.HANDOFF_NOT_UNDERSTOOD

    # A new assistant (after a restart) reads the same from the stored messages.
    other = make_renewal(state="quotes_shown", v2_renewal_id="RNW-OTHER-1", mobile="+919800000099")
    renewal = other
    store(render.not_understood("en"), "simulated")
    store("Done. Renewal messages are on again for this number.", "system")
    assert ask(conn, other, UNCLEAR).handoff_reason is None
    store(render.not_understood("en"), "simulated")
    assert ask(conn, other, UNCLEAR).handoff_reason == simulated.HANDOFF_NOT_UNDERSTOOD


def test_still_two_misses_in_a_row_hand_over_with_and_without_stored_replies(phone, conn, rohan, make_renewal) -> None:
    phone.to_the_prices(rohan)
    (first,) = phone.say(rohan, UNCLEAR)
    second = phone.say(rohan, UNCLEAR)
    assert (first["body"]["text"], second[0]["body"]["text"]) == (
        render.not_understood("en"), render.not_understood_twice(PARTNER, "en"))
    # The assistant on its own, where no reply is stored: the count is kept in memory.
    renewal = make_renewal(state="quotes_shown", v2_renewal_id="RNW-OTHER-2", mobile="+919800000098")
    assistant = SimulatedAssistant()
    assert ask(conn, renewal, UNCLEAR, assistant=assistant).handoff_reason is None
    assert ask(conn, renewal, UNCLEAR, assistant=assistant).handoff_reason == simulated.HANDOFF_NOT_UNDERSTOOD


# --------------------------------------------------------------------------
# RR-64. A wish for a break is answered, whoever answers it
# --------------------------------------------------------------------------


A_BREAK = ["stop for a while", "don't message me today", "not today", "stop reminders till Monday"]
A_BREAK_IN_HINGLISH = ["aaj message mat karo", "message mat karo today", "mujhe message mat bhejo today",
                       "kal tak message mat karo", "Friday tak message mat karo", "monday tak band karo"]
BREAK_REPLY_EN = (
    "I can't pause the messages for a set time from a typed message, so nothing has changed. "
    "For a break, tap Remind me later on the reminder message. "
    "To stop these messages for good, reply STOP: that only stops the renewal messages; "
    "your policy stays as it is and still ends on 25 Dec 2026."
)
BREAK_REPLY_HI = (
    "Likhe hue message se main messages kuch din ke liye rok nahi sakti, isliye abhi kuch badla nahi hai. "
    "Break ke liye reminder message par \"Remind me later\" tap kijiye. "
    "Messages hamesha ke liye band karne ke liye STOP likh kar bhejiye: isse sirf renewal messages band hote hain; "
    "aapki policy waise hi rahegi aur 25 Dec 2026 ko khatam hogi."
)


@pytest.fixture
def asked(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every message the simulated assistant is asked, whoever asks it (the app over HTTP, or a test)."""
    seen: list[str] = []
    reply = SimulatedAssistant.reply

    async def spy(self: SimulatedAssistant, ctx: TurnContext) -> AssistantReply:
        seen.append(ctx.text)
        return await reply(self, ctx)

    monkeypatch.setattr(SimulatedAssistant, "reply", spy)
    return seen


@pytest.mark.parametrize("words", A_BREAK)
def test_still_a_break_is_answered_and_never_a_miss(phone, conn, rohan, words) -> None:
    """The engine answers it (``cards.break_reply``) before the assistant is asked. When this test was written
    the branch did not hold the engine of RR-23 and the simulated assistant answered, in the same words; that
    reply is gone (RR-64). No miss, nothing stopped."""
    phone.to_the_prices(rohan)
    for _ in range(2):
        (reply,) = phone.say(rohan, words)
        assert reply["body"]["text"].startswith(
            "I can't pause the messages for a set time from a typed message, so nothing has changed.")
        assert nothing_was_stopped_or_handed_over(conn, rohan)


def test_the_simulated_assistant_has_no_break_reply_of_its_own_left() -> None:
    """RR-64. With the engine of RR-23 nothing reached ``render.a_break`` or its branch in ``simulated.py``:
    two copies of one reply, and only the engine's was ever sent."""
    import inspect

    assert not hasattr(render, "a_break")
    source = inspect.getsource(simulated)
    assert "a_break" not in source                       # neither ``render.a_break`` nor ``consent.wants_a_break``
    # ... and what the module says of itself no longer lists a break among the questions it answers.
    assert "a wish for a break" not in " ".join((simulated.__doc__ or "").split()).split("The engine answers")[0]
    assert "cards.break_reply" in (simulated.__doc__ or "")


@pytest.mark.parametrize("words", A_BREAK + A_BREAK_IN_HINGLISH)
def test_still_the_engine_answers_a_break_and_the_assistant_is_not_asked(phone, conn, rohan, asked, words) -> None:
    """What makes the assistant's own break reply dead code: the same fixed reply, from the system, twice over,
    with nothing paused, stopped or handed over and no miss counted."""
    phone.to_the_prices(rohan)
    for _ in range(2):
        (reply,) = phone.say(rohan, words)
        assert reply["answered_by"] == "system" and reply["kind"] == "text"
        assert reply["body"]["text"] in (BREAK_REPLY_EN, BREAK_REPLY_HI), reply["body"]["text"]
        assert nothing_was_stopped_or_handed_over(conn, rohan)
    assert row(conn, rohan)["snooze_until"] is None and actions(conn, rohan, "snoozed") == []
    assert asked == []
    # The assistant is there and is asked the next thing: the spy sees it.
    phone.say(rohan, "What does STOP do?")
    assert asked == ["What does STOP do?"]


def test_still_the_break_reply_is_in_the_owners_language_and_names_the_tap_only_where_it_is(phone, conn, rohan, asked) -> None:
    phone.to_the_prices(rohan)
    (hinglish,) = phone.say(rohan, "aaj message mat karo")
    (english,) = phone.say(rohan, "not today")
    assert (hinglish["body"]["text"], english["body"]["text"]) == (BREAK_REPLY_HI, BREAK_REPLY_EN)
    # With a payment link out there is no Remind me later to point to.
    listed = phone.client.get(f"/api/sim/conversations/{rohan}/messages").json()
    choose = [item["id"] for message in listed if message["kind"] == "list" for item in message["body"].get("rows", [])
              if item["id"].startswith("choose:")]
    phone.tap(rohan, choose[-1])
    clock.advance(minutes=1)
    phone.tap(rohan, "confirm_pay")
    clock.advance(minutes=1)
    assert row(conn, rohan)["state"] == "payment_pending"
    del asked[:]
    (english,) = phone.say(rohan, "stop for a while")
    assert english["body"]["text"] == BREAK_REPLY_EN.replace(" For a break, tap Remind me later on the reminder message.", "")
    assert english["answered_by"] == "system" and asked == []
    assert nothing_was_stopped_or_handed_over(conn, rohan)


@pytest.mark.parametrize("words", A_BREAK)
def test_still_a_miss_then_a_break_then_a_miss_does_not_hand_over(phone, conn, rohan, words) -> None:
    """RR-63 with the reply the engine really sends: the break reply ends the run of misses, though the
    assistant never saw the message it answers."""
    phone.to_the_prices(rohan)
    (first,) = phone.say(rohan, UNCLEAR)
    assert first["body"]["text"] == render.not_understood("en")
    (between,) = phone.say(rohan, words)
    assert between["answered_by"] == "system" and between["body"]["text"] == BREAK_REPLY_EN
    (second,) = phone.say(rohan, UNCLEAR)
    assert second["body"]["text"] == render.not_understood("en")
    assert nothing_was_stopped_or_handed_over(conn, rohan)
    third = phone.say(rohan, UNCLEAR)
    assert third[0]["body"]["text"] == render.not_understood_twice(PARTNER, "en")


# --------------------------------------------------------------------------
# RR-65. A true comparison that puts the attribute first, and an explicit example
# --------------------------------------------------------------------------

ATTRIBUTE_FIRST_AND_TRUE = [
    "On price, SBI General is the better one.",
    "On price, SBI General is the better one",
    "On price, SBI General is the better option.",
    "On price, SBI General is better.",
    "On price alone, SBI General is the better one.",
    "On price, the better one is SBI General.",
    "For price, SBI General is the better one.",
    "In terms of price, SBI General is the better one.",
    "When it comes to price, SBI General is the better one.",
    "Price-wise, SBI General is the better one.",
    "On the premium, SBI General is the better one.",
    "On price, of HDFC ERGO and Bajaj Allianz, Bajaj Allianz is the better one.",
    "On price, between SBI General and HDFC ERGO, SBI General is the better one.",
    "Of HDFC ERGO and Bajaj Allianz, on price, Bajaj Allianz is the better one.",
    "For cashless at your dealer's workshop, HDFC ERGO is the better one.",
    "On cashless at your dealer's workshop, between SBI General and Bajaj Allianz, Bajaj Allianz is the better one.",
]
ATTRIBUTE_FIRST_AND_NOT_BACKED = [
    "On price, HDFC ERGO is the better one.",                                           # it costs ₹560 more
    "On price, the better one is HDFC ERGO.",
    "For price, HDFC ERGO is the better option.",
    "Price-wise, HDFC ERGO is the better one.",
    "On price, of HDFC ERGO and Bajaj Allianz, HDFC ERGO is the better one.",
    "On price, between SBI General and HDFC ERGO, HDFC ERGO is the better one.",
    "For cashless at your dealer's workshop, SBI General is the better one.",           # it has no tie-up there
    "For cashless at your dealer's workshop, between HDFC ERGO and Bajaj Allianz, HDFC ERGO is the better one.",  # both have it
]
NO_ATTRIBUTE_THE_TOOLS_CAN_SHOW = [
    "SBI General is the better one.",
    "The better one is SBI General.",
    "On claims, SBI General is the better one.",
    "On service, SBI General is the better one.",
    "On balance, SBI General is the better one.",
    "For peace of mind, SBI General is the better one.",
    "On price and service, SBI General is the better one.",
    "On price and on claims, SBI General is the better one.",
    "On claims and on price, SBI General is the better one.",
    "On price, SBI General is the better one for claims.",
    "On price, SBI General is the better one and the safer one.",
    "On price, SBI General is the right choice for you.",
    "For the lowest premium, go with SBI General.",
    "On price, go with SBI General.",
]


@pytest.mark.parametrize("words", ATTRIBUTE_FIRST_AND_TRUE)
def test_a_true_comparison_that_puts_the_attribute_first_passes(ledger, words) -> None:
    """The check read the attribute only after the verdict ("... is the better one on price"), so the same
    comparison with the attribute first was sent back as a bare verdict."""
    verdict = verify(words, ledger)
    assert verdict.ok, verdict.feedback()


@pytest.mark.parametrize("words", ATTRIBUTE_FIRST_AND_NOT_BACKED + NO_ATTRIBUTE_THE_TOOLS_CAN_SHOW)
def test_still_a_comparison_the_tools_do_not_back_and_a_bare_verdict_are_sent_back(ledger, words) -> None:
    verdict = verify(words, ledger)
    assert not verdict.ok and verdict.misused, words


EXPLICIT_EXAMPLES = [
    "Take SBI General as an example: ₹14,948 including GST of ₹2,280.",
    "Take SBI General, for example: ₹14,948 including GST of ₹2,280.",
    "For example, take SBI General: ₹14,948 including GST of ₹2,280.",
    "As an example, take SBI General: ₹14,948 including GST of ₹2,280.",
    "For example, take SBI General: its premium is ₹14,948.",
    "For instance, take SBI General: its premium is ₹14,948.",
    "Take SBI General as an example: its premium is ₹14,948.",
    "Take SBI General for example: the premium is ₹14,948.",
    "Consider SBI General as an example: its premium is ₹14,948.",
    "Consider SBI General, for example: its premium is ₹14,948.",
    "For example, consider SBI General: its premium is ₹14,948.",
    "Take SBI General as an example.",
    "For example, take SBI General.",
    # these two passed before, and still do
    "Take SBI General: ₹14,948 including GST of ₹2,280.",
    "Take HDFC ERGO's ₹15,508 and subtract SBI General's ₹14,948: the gap is ₹560.",
]
EXAMPLES_THAT_ARE_NOT = [
    # the figure is another insurer's: an example is checked like any other sentence
    "Take SBI General as an example: its premium is ₹15,508.",
    "For example, take HDFC ERGO: its premium is ₹14,948.",
    # an instruction to take the insurer, with the word "example" near it
    "For example, go with SBI General.",
    "Go with SBI General, for example.",
    "For example, pick SBI General, it has the lowest premium.",
    "Take SBI General, for example, it is the better choice.",
    "For example, take SBI General, it is the right choice for you.",
    # ... and without it
    "Take SBI General.",
    "Take SBI General, it has the lowest premium.",
    "Consider SBI General.",
    "Consider SBI General, it has the lowest premium.",
]


@pytest.mark.parametrize("words", EXPLICIT_EXAMPLES)
def test_an_explicit_example_passes_when_the_tool_results_back_its_figures(ledger, words) -> None:
    """"Take SBI General as an example: ..." names an example, not a choice. It was sent back as an instruction."""
    verdict = verify(words, ledger)
    assert verdict.ok, verdict.feedback()


@pytest.mark.parametrize("words", EXAMPLES_THAT_ARE_NOT)
def test_still_a_wrong_example_and_an_instruction_dressed_as_one_are_sent_back(ledger, words) -> None:
    assert not verify(words, ledger).ok, words


# --------------------------------------------------------------------------
# RR-66. A bare instruction with a reason after a comma
# --------------------------------------------------------------------------

INSTRUCTION_WITH_A_REASON_THAT_PASSED = [
    # a tap named after the reason made the sentence read as "how to"
    "Go for SBI General, it has the lowest premium, then tap Confirm and pay.",
    "Pick SBI General, it has the lowest premium, then tap Confirm and pay.",
    "Pick SBI General, it has the lowest premium, and tap Confirm and pay.",
    "Switch to SBI General, it is cheaper, by tapping Choose SBI General.",
    "Switch to SBI General, it is cheaper: tap Choose SBI General.",
    "Switch to SBI General by tapping Choose SBI General, it is cheaper.",
    "Stay with HDFC ERGO, it has cashless: tap Choose HDFC ERGO.",
    "Stay with HDFC ERGO, you keep cashless at your dealer's workshop, by tapping Choose HDFC ERGO.",
    "Pick SBI General, the cheapest, then tap Confirm and pay.",
    "Switch to SBI General because it is cheaper, by tapping Choose SBI General.",
    "SBI General chuniye, premium sabse kam hai, phir Confirm and pay dabaiye.",
    "SBI General chun lijiye, sabse sasta hai, phir Confirm and pay dabaiye.",
    "SBI General lijiye, sabse sasta hai, aur Confirm and pay dabaiye.",
    # the insurer's plan, policy or quote is the insurer
    "Go for SBI General's plan, it has the lowest premium.",
    "Take SBI General's plan, it has the lowest premium.",
    "Pick SBI General's policy, it has the lowest premium.",
    "Choose SBI General's policy, it has the lowest premium.",
    "Go with SBI General's quote, it has the lowest premium.",
    "Get SBI General's plan, it has the lowest premium.",
    "Go for SBI General's plan.",
    # a figure straight after the name, with no colon, is not an example
    "Take SBI General ₹14,948, it is the lowest.",
    # emphasis or quote marks around the name
    "Go for *SBI General*, it has the lowest premium.",
    "Go for **SBI General**, it has the lowest premium.",
    'Go for "SBI General", it has the lowest premium.',
    # the same instruction with another verb, or after "you should"
    "Book SBI General, it has the lowest premium.",
    "Go ahead with SBI General, it has the lowest premium.",
    "Go in for SBI General, it has the lowest premium.",
    "Sign up with SBI General, it has the lowest premium.",
    "Settle on SBI General, it has the lowest premium.",
    "Finalise SBI General, it has the lowest premium.",
    "You should go for SBI General, it has the lowest premium.",
    "Better go for SBI General, it has the lowest premium.",
    "Do go for SBI General, it has the lowest premium.",
    "Go for the cheapest one, SBI General, it has the lowest premium.",
    "SBI General select kijiye, sabse sasta hai.",
    "SBI General choose kijiye, sabse sasta hai.",
    "SBI General ke saath jaiye, sabse sasta hai.",
    "SBI General le lena, sabse sasta hai.",
]
INSTRUCTION_WITH_A_REASON_SENT_BACK_BEFORE = [
    "Go for SBI General, it has the lowest premium.",
    "Go with SBI General, it has the lowest premium.",
    "Take SBI General, it has the lowest premium.",
    "Take SBI General: it has the lowest premium.",
    "Pick SBI General, it has the lowest premium.",
    "Choose SBI General, it is cheaper.",
    "Switch to SBI General, it is cheaper.",
    "Stay with HDFC ERGO, you keep cashless at your dealer's workshop.",
    "Go for SBI General, as it has the lowest premium.",
    "Go for SBI General; it has the lowest premium.",
    "SBI General chun lijiye, sabse sasta hai.",
    "SBI General lijiye, sabse kam premium hai.",
]
HOW_TO = [
    "Switch to SBI General by tapping Choose SBI General.",
    "Stay with HDFC ERGO by tapping Choose HDFC ERGO on the price card.",
    "Renew with SBI General by tapping Choose SBI General, then Confirm and pay.",
    "Pick SBI General on the price card, then tap Confirm and pay.",
    "Pick SBI General on the price card, then tap Confirm and pay, and the payment link comes next.",
    # a clause about the tap or the step is no reason to take the insurer
    "Pick SBI General on the price card, then tap Confirm and pay: that creates the payment link.",
    "Renew with SBI General by tapping Choose SBI General, which opens the summary.",
    "Switch to SBI General by tapping Choose SBI General, then Confirm and pay, and you get the payment link.",
    "Stay with HDFC ERGO by tapping Choose HDFC ERGO, that brings up the summary.",
    "SBI General chun lijiye price card par, phir Confirm and pay dabaiye.",
    "SBI General chuniye aur Confirm and pay dabaiye.",
    "Tap Choose SBI General, then Confirm and pay.",
    "To choose SBI General, tap Choose SBI General in the list below.",
    "To stay with HDFC ERGO, press the Choose HDFC ERGO button.",
    "Get SBI General's breakdown by tapping See all 10 insurers.",
    "Stay with HDFC ERGO or switch to SBI General: the choice is yours.",
    "If you go with SBI General, you pay ₹14,948.",
]


@pytest.mark.parametrize("words", INSTRUCTION_WITH_A_REASON_THAT_PASSED)
def test_a_bare_instruction_with_a_reason_after_a_comma_is_sent_back(ledger, words) -> None:
    """"Go for SBI General, it has the lowest premium." was sent back. These wordings of it were not."""
    verdict = verify(words, ledger)
    assert not verdict.ok and verdict.misused, words


@pytest.mark.parametrize("words", INSTRUCTION_WITH_A_REASON_SENT_BACK_BEFORE)
def test_still_the_instructions_with_a_reason_that_were_sent_back_are(ledger, words) -> None:
    assert not verify(words, ledger).ok, words


@pytest.mark.parametrize("words", HOW_TO)
def test_still_an_instruction_for_how_to_do_it_passes(ledger, words) -> None:
    verdict = verify(words, ledger)
    assert verdict.ok, verdict.feedback()


# --------------------------------------------------------------------------
# RR-67. A Hinglish instruction with a condition is not a handoff that is done
# --------------------------------------------------------------------------

HINGLISH_ONLY_IF = [
    "Talk to a person dabaiye, toh team ka ek person aapse sampark karega.",
    "Aap Talk to a person dabayein toh team ka member aapse baat karega.",
    "Person se baat karni ho toh Talk to a person dabaiye, team aapko call karegi.",
    "Zaroorat ho toh \"person\" likhiye, team ka member aapse sampark karega.",
    "Person likhiye toh team ka ek member aapko reply karega.",
    "Aap bolein toh team ka ek person aapse sampark karega.",
    "Aap kahein toh team ka ek person aapko call karega.",
    "Aap chaho toh team ka ek person aapko call karega.",
    "Aapko chahiye toh team ka ek person aapko call karega.",
    "Aapko chahiye to team ka ek person aapko call karega.",
    "Madad chahiye toh batayiye, team ka ek person aapko call karega.",
    "Team se baat karni hai toh bataiye, team ka member aapko message karega.",
    "Aap haan kahenge toh team ka ek person aapko call karega.",
    "Haan boliye toh team ka ek person aapko call karega.",
    "Yadi zaroorat ho toh team ka ek person aapko call karega.",
    "Agr zaroorat ho toh team ka ek person aapko call karega.",
    # the instruction alone, as in English ("Tap Talk to a person and a member of the team will call you")
    "Talk to a person dabaiye aur team ka ek member aapko call karega.",
    "Talk to a person dabane par team ka ek member aapko call karega.",
    "\"Talk to a person\" likh kar bhejiye, team ka ek person aapko call karega.",
    # with "agar" these were read rightly before, and still are
    "Agar aap chahein toh team ka ek person aapse sampark karega.",
    "Agar aap Talk to a person dabayenge toh team ka ek person aapse sampark karega.",
]
HINGLISH_DONE = [
    "Maine team ke ek person ko aapki request de di hai.",
    "Maine team ke ek person ko bola hai, woh aapse sampark karenge.",
    "Maine aapki request team ko bhej di hai.",
    "Team ka ek member aapse jaldi sampark karega.",
    "Team ka ek person aapko call karega.",
    # "toh" as "so", and "chahiye" as "you need": a handoff that is done
    "Yeh main yahan nahi kar sakti, toh maine team ke ek person ko aapki request de di hai.",
    "Yeh policy ka badlaav hai, toh team ka ek person aapse sampark karega.",
    "Aapko policy mein badlaav chahiye, isliye maine team ke ek person ko aapki request de di hai.",
    # nothing to press: still done, as "so there is no need to tap anything" is in English
    "Maine team ke ek person ko aapki request de di hai, aapko kuch dabane ki zaroorat nahi hai.",
    # a condition that comes after the handoff and is about something else ("... if there is anything else, tell me")
    "Team ka ek person aapko call karega, kuch aur ho toh bataiye.",
    "Maine team ke ek person ko aapki request de di hai, kuch aur chahiye toh bataiye.",
    "Team ka ek member aapse sampark karega, tab tak koi sawaal ho toh pooch lijiye.",
]
ENGLISH_DONE = [
    "I've asked a member of the team to call you.",
    "I have passed this on to the team.",
    "A person from the team will contact you.",
    "I've asked a member of the team to call you, so there is no need to tap anything.",
    "I've asked a person from the team, and they will call you once you are free.",
]
ENGLISH_ONLY_IF = [
    "If you'd like, I'll ask a person from the team.",
    "Tap Talk to a person and a member of the team will call you.",
    "Would you like me to ask a person from the team?",
]


@pytest.mark.parametrize("words", HINGLISH_ONLY_IF)
def test_a_hinglish_instruction_with_a_condition_is_not_a_done_handoff(words) -> None:
    """It was read as "a person has been asked", which hands the conversation over though nobody asked."""
    assert agent.says_person_asked(words) is False


@pytest.mark.parametrize("words", HINGLISH_DONE + ENGLISH_DONE)
def test_still_a_handoff_that_is_done_is_read_as_done(words) -> None:
    assert agent.says_person_asked(words) is True


@pytest.mark.parametrize("words", ENGLISH_ONLY_IF)
def test_still_an_english_offer_is_not_a_done_handoff(words) -> None:
    assert agent.says_person_asked(words) is False


def test_in_a_claude_turn_the_conditional_sentence_hands_nothing_over(conn, make_renewal) -> None:
    renewal = make_renewal(state="quotes_shown")
    said = "Yeh main yahan nahi dekh sakti. Aap chaho toh team ka ek person aapko call karega."
    reply = ask_claude(conn, renewal, FakeClient(message(text(said))), "claim ke liye garage list kahan milegi", "hinglish")
    assert (reply.answered_by, reply.text, reply.handoff_reason) == ("model", said, None)
    done = "Yeh main yahan nahi dekh sakti. Maine team ke ek person ko aapki request de di hai."
    other = make_renewal(state="quotes_shown", v2_renewal_id="RNW-OTHER-3", mobile="+919800000097")
    reply = ask_claude(conn, other, FakeClient(message(text(done))), "claim ke liye garage list kahan milegi", "hinglish")
    assert (reply.answered_by, reply.handoff_reason) == ("model", agent.REASON_SAID_SO)


# --------------------------------------------------------------------------
# RR-70. "Need an address change on my policy" asks for a change
# --------------------------------------------------------------------------

ASKS_WITH_NO_SUBJECT = [
    "Need an address change on my policy",
    "Need an address change on my policy.",
    "need address change",
    "Hi, need an address change on my policy",
    "Want an address change on my policy",
    "Need a change of address on my policy",
    "Requesting an address change on my policy",
    "Request for an address change on my policy",
    "Looking for an address change on my policy",
    "Need a refund",
    "Need an endorsement for my new address",
]
ASKED_BEFORE = [
    "I need an address change on my policy",
    "Address change needed",
    "I want to change my address on the policy",
    "Need to change my address on the policy",
    "address change karna hai",
    "please update my address",
]
ONLY_A_QUESTION = [
    "Can my address be updated later?",
    "Do I need an address change on my policy if I move?",
    "Is an address change needed if I move next month?",
    "Does the renewal price change if I change my address next month?",
    "Would I need an address change after renewal?",
]


@pytest.mark.parametrize("words", ASKS_WITH_NO_SUBJECT)
def test_a_wish_typed_without_i_is_read_as_a_request_for_a_change(words) -> None:
    """"I need an address change" was a request; the same message without "I" was not."""
    assert simulated.policy_change_reason(words) == simulated.HANDOFF_CHANGE
    assert simulated.only_asks_about_a_change(words) is False


def test_the_same_holds_for_the_banks_name() -> None:
    assert simulated.policy_change_reason("Need the bank's name removed from my policy") == simulated.HANDOFF_BANK
    assert simulated.policy_change_reason("Want the hypothecation removed, loan is closed") == simulated.HANDOFF_BANK


@pytest.mark.parametrize("words", ASKED_BEFORE)
def test_still_the_requests_that_were_read_are_read(words) -> None:
    assert simulated.policy_change_reason(words) == simulated.HANDOFF_CHANGE


@pytest.mark.parametrize("words", ONLY_A_QUESTION)
def test_still_a_question_that_only_mentions_the_address_is_no_request(words) -> None:
    assert simulated.policy_change_reason(words) is None
    assert simulated.only_asks_about_a_change(words) is True


def test_in_claude_mode_the_message_is_handed_over_whatever_the_model_wrote(conn, make_renewal) -> None:
    """The model explains, calls no tool and promises nothing. Code hands the conversation over (PRD 4.8)."""
    renewal = make_renewal(state="quotes_shown")
    said = "That is a change to the policy itself, which is outside what I can do in this renewal chat."
    reply = ask_claude(conn, renewal, FakeClient(message(text(said))), "Need an address change on my policy")
    assert (reply.answered_by, reply.text) == ("model", said)
    assert reply.handoff_reason == simulated.HANDOFF_CHANGE and reply.show_options is False


def test_in_claude_mode_the_question_is_still_not_handed_over(conn, make_renewal) -> None:
    renewal = make_renewal(state="quotes_shown")
    said = ("That is not in the renewal details I have here. A person from the team can answer it. "
            "I can ask a person from the team if you'd like.")
    reply = ask_claude(conn, renewal, FakeClient(message(text(said))), "Can my address be updated later?")
    assert (reply.answered_by, reply.text, reply.handoff_reason) == ("model", said, None)


def test_in_simulated_mode_the_message_was_and_is_handed_over(conn, make_renewal) -> None:
    reply = ask(conn, make_renewal(state="quotes_shown"), "Need an address change on my policy")
    assert reply.handoff_reason == simulated.HANDOFF_CHANGE


# --------------------------------------------------------------------------
# Found while closing RR-65 and RR-66: a verdict after a condition
# --------------------------------------------------------------------------

VERDICT_AFTER_A_CONDITION = [
    "If you ask me, SBI General is the better choice.",
    "If you want the lowest premium, SBI General is the better choice.",
    "If price is what matters, SBI General is the better one.",
    "If you want cashless, HDFC ERGO is the right choice.",
    "Whether you drive a lot or not, SBI General is the better choice.",
    "If you want the lowest premium, the better option is SBI General.",
    # the same for a denial that an earlier clause holds
    "Not to push you, but SBI General is the better choice.",
    "I can't pick one for you, but SBI General is the better choice.",
    "There is no wrong answer here, SBI General is a good option.",
]
VERDICT_ONLY_ASKED_ABOUT = [
    "Whether SBI General is the better choice depends on what matters to you.",
    "I can't say if SBI General is the better choice.",
    "I can't say SBI General is the better choice.",
    "It is for you to decide whether SBI General is the better option.",
    "I would not say that SBI General is the better choice.",
    "SBI General is not the better choice here.",
    # tied to the price and backed, with a condition or a denial before it
    "If you want the lowest premium, SBI General is the better one on price.",
    "I can't pick one for you, but SBI General is the better one on price.",
    "I can't pick one for you, but on price, SBI General is the better one.",
]


@pytest.mark.parametrize("words", VERDICT_AFTER_A_CONDITION)
def test_a_verdict_after_a_condition_is_a_verdict(ledger, words) -> None:
    """Any "if" before the name read the verdict as one that is only asked about ("... if A is the better
    choice"). A condition that a comma closes leaves the verdict standing, as it does for an instruction
    ("Go with SBI General if you want the lowest premium" is sent back since RR-22)."""
    verdict = verify(words, ledger)
    assert not verdict.ok and verdict.misused, words


@pytest.mark.parametrize("words", VERDICT_ONLY_ASKED_ABOUT)
def test_still_a_verdict_that_is_only_asked_about_or_denied_passes(ledger, words) -> None:
    verdict = verify(words, ledger)
    assert verdict.ok, verdict.feedback()


# --------------------------------------------------------------------------
# What docs/KNOWN_ISSUES.md says of these follow-ups is so (the lists stay honest)
# --------------------------------------------------------------------------
# When a rule starts to read one of the sentences in STILL_PASSES, move it to the test that expects it to be
# sent back, and take it off the list in item 25 of docs/KNOWN_ISSUES.md in the same commit.

STILL_PASSES = [
    "You can go for SBI General, it has the lowest premium.",
    "Go for it, SBI General has the lowest premium.",
    "SBI General, go for it, it has the lowest premium.",
    "Renew SBI General, it has the lowest premium.",
    "Use SBI General, it has the lowest premium.",
    "\"Go for SBI General\", it has the lowest premium.",
    "Take SBI General: ₹14,948 is the lowest premium.",
    # kinds the independent check of these follow-ups found, one sentence of each
    "If you ask me SBI General is the better choice.",                      # the condition with no comma after it
    "No doubt SBI General is the better choice.",                           # a "no" that denies nothing
    "Switch to SBI General by tapping Choose SBI General; it is cheaper.",  # the reason behind a semicolon
    "Since it is cheaper, switch to SBI General by tapping Choose SBI General.",   # the reason before the instruction
    "Tap Choose SBI General, it has the lowest premium.",                   # the tap as the instruction
    "You must go with SBI General, it has the lowest premium.",
    "SBI General is the clear winner.",
    "SBI General chuno, sabse sasta hai.",
    "On price, SBI General is the better one; overall too.",                # the second clause names no insurer
]
SENT_BACK_THOUGH_TRUE = [
    "For the lowest premium, SBI General is the better one.",
    "If price is what matters, SBI General is the better one.",
    "If the question is which costs least, SBI General is the right answer: ₹14,948.",
]
# Handoff reading (item 24): an offer that is still read as a handoff that is done ...
OFFERS_STILL_READ_AS_DONE = [
    "Type person and a member of the team will call you.",
    "Person type kijiye, team ka ek member aapko call karega.",
    "Zaroorat padne par team ka ek person aapko call karega.",
]
# ... and two sentences that can mean "if" or "so": the first is read as done, the second as an offer.
READ_AS_DONE_THOUGH_IT_MAY_BE_AN_OFFER = "Aapko address change karna hai toh team ka ek person aapse sampark karega."
READ_AS_AN_OFFER_THOUGH_IT_MAY_BE_DONE = "Aapko policy mein badlaav chahiye toh team ka ek person aapse sampark karega."
# Requests with no verb of asking (item 24): the simulated assistant hands the first three over, code reads none.
NOT_READ_AS_A_REQUEST = ["Address change on my policy", "Address change request", "Nominee change",
                         "Need to get my address changed", "Name correction on policy", "policy cancel karni hai"]
QUOTED_IN_THE_KNOWN_ISSUES = STILL_PASSES + SENT_BACK_THOUGH_TRUE + [
    # item 12
    "don't text me the price", "What does STOP do?", "stop karu kya?", "stop kaise karu", "STOP likhne se kya hoga?",
    "stop likhu kya?", "I did not ask you to stop", "don't stop", "band mat kro", "stop mat karo",
    # item 24
    "Need an address change on my policy",
    # item 25
    "On price, SBI General is the better one", "Take SBI General as an example: ₹14,948 including GST of ₹2,280.",
    "Pick SBI General, it has the lowest premium, then tap Confirm and pay.",
    "If you ask me, SBI General is the better choice.",
    # the section on these follow-ups
    "Talk to a person dabaiye, toh team ka ek person aapse sampark karega.",
    "Maine team ke ek person ko aapki request de di hai.",
] + OFFERS_STILL_READ_AS_DONE + [READ_AS_DONE_THOUGH_IT_MAY_BE_AN_OFFER, READ_AS_AN_OFFER_THOUGH_IT_MAY_BE_DONE] + NOT_READ_AS_A_REQUEST


@pytest.mark.parametrize("words", STILL_PASSES)
def test_the_sentences_the_known_issues_list_as_still_passing_do_pass(ledger, words) -> None:
    assert verify(words, ledger).ok, words


@pytest.mark.parametrize("words", SENT_BACK_THOUGH_TRUE)
def test_the_true_sentences_the_known_issues_list_as_sent_back_are(ledger, words) -> None:
    assert not verify(words, ledger).ok, words


def test_the_handoff_and_request_leftovers_the_known_issues_list_are_so(conn, make_renewal) -> None:
    for words in OFFERS_STILL_READ_AS_DONE + [READ_AS_DONE_THOUGH_IT_MAY_BE_AN_OFFER]:
        assert agent.says_person_asked(words) is True, words
    assert agent.says_person_asked(READ_AS_AN_OFFER_THOUGH_IT_MAY_BE_DONE) is False
    renewal = make_renewal(state="quotes_shown")
    for words in NOT_READ_AS_A_REQUEST:
        assert simulated.policy_change_reason(words) is None, words
    handed_over = [words for words in NOT_READ_AS_A_REQUEST if ask(conn, renewal, words).handoff_reason]
    assert handed_over == NOT_READ_AS_A_REQUEST[:3]
    # a wish about one thing with a second clause is not "typed on its own": a miss, as before
    assert ask(conn, renewal, "don't text me the price, I know it already").text == render.not_understood("en")


def test_the_known_issues_say_what_was_covered_and_what_was_not() -> None:
    from pathlib import Path

    issues = (Path(__file__).resolve().parent.parent / "docs" / "KNOWN_ISSUES.md").read_text(encoding="utf-8")
    for words in QUOTED_IN_THE_KNOWN_ISSUES:
        assert words in issues, words
    section = issues.split("## Follow-ups of the opt-out confirm card in the assistant files")[1]
    for key in ("RR-60", "RR-61", "RR-62", "RR-63", "RR-64", "RR-65", "RR-66", "RR-67", "RR-68", "RR-69", "RR-70"):
        assert key in section, key
    # RR-64 is written down as done, after the engine of RR-23 came to this branch; the two leftovers of the
    # live check (RR-20b) are written down as they are.
    assert "render.a_break" in section and "**RR-64, done" in section
    assert "RR-64, not done" not in section and "was not removed" not in section
    assert "does **not** hold the engine of RR-23" not in section
    prd = (Path(__file__).resolve().parent.parent / "docs" / "PRD.md").read_text(encoding="utf-8")
    row_57 = next(line for line in prd.splitlines() if line.startswith("| 57 |"))
    assert "Removed" in row_57 and "Not removed on this branch" not in row_57
    rows = {line.split("|")[1].strip(): line for line in issues.splitlines() if line.startswith("| ")}
    assert "hypothecation" in rows["27"] and "found: False" in rows["27"]
    assert "request_person" in rows["28"] and "policy change: remove the bank's name (endorsement)" in rows["28"]


# --------------------------------------------------------------------------
# What an independent check of these follow-ups found (old code against new, 695 sentences)
# --------------------------------------------------------------------------
# Every sentence in this section was read rightly before the follow-ups and wrongly after their first version.

TRUE_SENTENCES_THE_FIRST_VERSION_SENT_BACK = [
    # "Take your time, <insurer> ..." is no instruction to take the insurer
    "Take your time, SBI General is ₹14,948 and HDFC ERGO is ₹15,508.",
    "Keep your policy number handy, HDFC ERGO will ask for it.",
    "Take the two premiums, SBI General at ₹14,948 and HDFC ERGO at ₹15,508: the gap is ₹560.",
    "Get the full list, SBI General included, by tapping See all 10 insurers.",
    "Consider the premiums, SBI General is ₹14,948 and HDFC ERGO is ₹15,508.",
    # a clause about the tap, the row or the step is no reason to take the insurer
    "Stay with HDFC ERGO by tapping Choose HDFC ERGO, which will open the summary.",
    "Renew with SBI General by tapping Choose SBI General, then Confirm and pay: that will create the payment link.",
    "Switch to SBI General by tapping Choose SBI General, it is the first row in the list.",
    "Pick SBI General on the price card, then tap Confirm and pay, since the payment link is created only after that.",
    "SBI General chuniye aur Confirm and pay dabaiye, isme do tap lagte hain.",
    "Switch to SBI General by tapping Choose SBI General: its premium is ₹14,948.",
    # a denial or a question that a comma separates from the name it governs
    "I can't say, Rohan, that SBI General is the better choice.",
    "I can't say that, of the two, SBI General is the better choice.",
    "I never said, and can't say, that SBI General is the better choice.",
    "Whether, for you, SBI General is the better choice is yours to decide.",
    # Hinglish: a condition, a denial, one of two ways, and how to do it
    "Agar aap SBI General select karein, toh premium ₹14,948 hoga.",
    "Main yeh nahi bata sakti ki aapko SBI General lena chahiye.",
    "SBI General lena chahiye ya nahi, yeh aapka faisla hai.",
    "HDFC ERGO ke saath rahiye ya SBI General par jaiye: faisla aapka hai.",
    "HDFC ERGO ke saath rahiye: iske liye Choose HDFC ERGO dabaiye.",
    # the insurer's quote, policy number or policy document is not the insurer
    "Take SBI General's quote of ₹14,948 and subtract it from HDFC ERGO's ₹15,508: the gap is ₹560.",
    "Keep HDFC ERGO's policy number handy when you call them.",
    "Get SBI General's policy document from the link that comes after you pay.",
    "Consider SBI General's quote: ₹14,948 including GST of ₹2,280.",
    # a step of arithmetic with the figure straight after the name
    "Take SBI General ₹14,948 and subtract it from HDFC ERGO's ₹15,508: the gap is ₹560.",
    # to book or to go ahead is something the owner does in the chat, like "renew with"
    "Go ahead with SBI General by tapping Confirm and pay.",
    "Book SBI General by tapping Confirm and pay.",
    "Finalise SBI General by tapping Confirm and pay.",
    "You should get SBI General at ₹14,948 on the card; tap See all 10 insurers if it is missing.",
    # found when the checker's sentences were run again on the second version
    "Take SBI General's option on the card: ₹14,948.",
    "SBI General select karo toh ₹14,948 dena hoga.",
    "SBI General final karein toh Confirm and pay ka button aayega.",
]
ADVICE_THE_FIRST_VERSION_LET_THROUGH = [
    # the attribute first, with a verdict that is no comparison, or with more after it
    "On price, SBI General is the right choice.",
    "On price, SBI General is the safer choice.",
    "For cashless at your dealer's workshop, HDFC ERGO is the right choice.",
    "On price, SBI General is the better one, and the safer one too.",
    "On price, SBI General is the better one, and it is the more reliable insurer.",
    "On price, SBI General is the better one: take it.",
    # an "example" that carries advice
    "For example, take SBI General: go with it.",
    "For example, take SBI General: it is better.",
    "Take SBI General as an example: it is cheaper and safer.",
    "Take SBI General, for example: lowest premium, so the one to go for.",
    "For example, take SBI General: ₹14,948, so go with it.",
    # the pair a comparison is said of must be insurers
    "On price, between you and me, SBI General is the better one.",
]
TRUE_AND_STILL_PASSING_AFTER_THE_CHECK = [
    "On price, SBI General is the better one, and HDFC ERGO is the better one for cashless at your dealer's workshop.",
    "On price, SBI General is the better one; HDFC ERGO is cashless at your dealer's workshop.",
    "For example, take SBI General: its premium is ₹14,948, the lowest on the list.",
]


@pytest.mark.parametrize("words", TRUE_SENTENCES_THE_FIRST_VERSION_SENT_BACK + TRUE_AND_STILL_PASSING_AFTER_THE_CHECK)
def test_true_sentences_the_first_version_of_the_follow_ups_sent_back_pass(ledger, words) -> None:
    verdict = verify(words, ledger)
    assert verdict.ok, verdict.feedback()


@pytest.mark.parametrize("words", ADVICE_THE_FIRST_VERSION_LET_THROUGH)
def test_advice_the_first_version_of_the_follow_ups_let_through_is_sent_back(ledger, words) -> None:
    assert not verify(words, ledger).ok, words


DONE_HANDOFFS_THE_FIRST_VERSION_MISSED = [
    # "likh kar bhej di" is what the assistant did, and "likhiye" after the handoff asks for anything else
    "Maine aapki request team ko likh kar bhej di hai.",
    "Maine team ko likh kar bhej di hai aapki request, team ka ek person aapse sampark karega.",
    "Team ka ek person aapko call karega, kuch aur ho toh likhiye.",
    "Maine team ke ek person ko aapki request de di hai, kuch aur chahiye toh likhiye.",
    # a word that only starts like "dabaiye", or a tap that is named after the handoff
    "Aapne Talk to a person dabaya hai, isliye maine team ke ek person ko aapki request de di hai.",
    "Maine team ke ek person ko aapki request de di hai, aap par koi dabaav nahi hai.",
    "Team ka ek person aapko call karega, tab tak prices dekhne ke liye See renewal options dabaiye.",
    # "ho to", "chahiye toh" and "karna hai toh" where they state no condition for the handoff
    "Aapka kaam ho to jayega, team ka ek person aapko call karega.",
    "Claim ka sawaal ho toh team hi bata sakti hai, isliye team ka ek person aapko call karega.",
    "Aapko jo chahiye toh team hi kar sakti hai, maine team ke ek person ko bol di hai aapki baat.",
    "Aapko address change karna hai toh team ka ek person aapse sampark karega.",
    "Aapko person se baat karni hai toh team ka ek person aapko call karega.",
]
MORE_HINGLISH_OFFERS = [
    "Aap chahenge toh team ka ek person aapko call karega.",
    "Aap kaho toh team ka ek person aapko call karega.",
    "Aap bolo toh team ka ek person aapko call karega.",
    "Aap kahiye toh team ka ek person aapko call karega.",
    "Zaroorat pade toh team ka ek person aapko call karega.",
]


@pytest.mark.parametrize("words", DONE_HANDOFFS_THE_FIRST_VERSION_MISSED)
def test_done_handoffs_the_first_version_of_the_follow_ups_missed_are_read_as_done(words) -> None:
    """The worse of the two mistakes: the owner is told that a person is coming, and nobody is asked."""
    assert agent.says_person_asked(words) is True


@pytest.mark.parametrize("words", MORE_HINGLISH_OFFERS)
def test_more_hinglish_conditions_are_read_as_offers(words) -> None:
    assert agent.says_person_asked(words) is False


REQUESTS_THE_ONE_THING_REPLY_TOOK = [
    "don't post the policy to my old address, I have moved, please update my address",
    "do not mail the policy to the old address. I need an address change on my policy",
    "My loan is closed so don't show the bank's name on my policy",
    "don't show the bank's name on my policy, the loan is closed, please remove it",
    "don't show my old address on the policy, please change my address",
    "stop showing the bank's name on my policy, loan is closed",
]
MESSAGES_THE_ONE_THING_REPLY_TOOK = [
    "don't give me the runaround, what is the price",
    "please don't send any agent, just tell me the price",
    "don't tell me about other insurers, what is the HDFC ERGO price",
    "no need to send me the list again, how do I pay",
    "do not show me the add-ons, show the price without zero dep",
    "don't tell me that, is SBI General cashless at my dealer",
    "don't tell me the price went up again",
    "don't tell me this is a scam",
    "stop telling me about SBI General, I want HDFC ERGO",
    "please do not share my number with anyone",
    "don't share my details with other insurers",
    "do not give my number to any agent",
    # found when the checker's messages were run again on the second version
    "do not send any person to my house",
    "stop sending me these",
    "stop sending me the same options and tell me what NCB is",
]
MESSAGES_THE_STOP_REPLY_TOOK = [
    "policy stop karu kya?",
    "cover stop kaise hoga agar main renew na karu",
    "policy stop karne se refund milega kya",
    "meri policy stop mat karna",
    "I hope my cover didn't stop",
    "my cover should never stop",
    "my wipers don't stop",
    "EMI stop kaise karu",
    "cashless band mat krna",
]
QUESTIONS_THE_FIRST_VERSION_READ_AS_REQUESTS = [
    "Looking for information on how an address change works",
    "Request for information on address change",
    "Need clarity on whether the hypothecation comes off on its own",
    "Need details on how to remove bank name after loan closure",
]
MORE_WISHES_WITH_NO_SUBJECT = [
    "Would like an address change on my policy",
    "Have to change my address on the policy",
    "Asking for an address change on my policy",
    "Seeking an address change on my policy",
]


@pytest.mark.parametrize("words", REQUESTS_THE_ONE_THING_REPLY_TOOK)
def test_a_request_for_a_change_is_handed_over_whatever_it_says_not_to_send(conn, make_renewal, words) -> None:
    reply = ask(conn, make_renewal(state="quotes_shown"), words)
    assert reply.handoff_reason is not None and reply.text != ONE_THING_EN, reply.text


@pytest.mark.parametrize("words", MESSAGES_THE_ONE_THING_REPLY_TOOK)
def test_a_message_that_asks_for_something_else_does_not_get_the_one_thing_reply(conn, make_renewal, words) -> None:
    assert ask(conn, make_renewal(state="quotes_shown"), words).text != ONE_THING_EN


@pytest.mark.parametrize("words", MESSAGES_THE_STOP_REPLY_TOOK)
def test_a_message_about_the_policy_stopping_does_not_get_a_new_reply_about_the_messages(conn, make_renewal, words) -> None:
    """These got the how-to-stop reply only through the wordings added for RR-61 and RR-62."""
    assert simulated.ABOUT_THE_WORD_STOP.search(words) is None
    assert ask(conn, make_renewal(state="quotes_shown"), words).text != HOW_TO_EN or simulated.ABOUT_STOPPING.search(words)


@pytest.mark.parametrize("words", QUESTIONS_THE_FIRST_VERSION_READ_AS_REQUESTS)
def test_a_wish_for_information_is_not_a_request_for_the_change(words) -> None:
    assert simulated.policy_change_reason(words) is None


@pytest.mark.parametrize("words", MORE_WISHES_WITH_NO_SUBJECT)
def test_more_wishes_with_no_subject_are_read_as_requests(words) -> None:
    assert simulated.policy_change_reason(words) == simulated.HANDOFF_CHANGE
    assert simulated.only_asks_about_a_change(words) is False
