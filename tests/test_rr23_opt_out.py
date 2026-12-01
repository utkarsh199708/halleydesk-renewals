"""RR-23: the opt-out confirm card and opting back in with START (PRD 4.8, FR-32, rule R-6).

The design these tests pin, and the one before it:

* Before: "an instruction to stop that is unclear is an opt-out". A typed opt-out cannot be undone by
  accident, so the matcher was pulled both ways: questions opted owners out, then clear instructions
  stopped working.
* Now: a CLEAR instruction opts out at once. A QUESTION about stopping and a wish to KEEP the messages
  never do, and never bring the confirm card. Anything UNCLEAR gets one fixed card with two choices,
  "Yes, stop all messages" and "No, keep them", and only the tap acts. A stretch of time that ENDS is a
  break: a fixed reply built in code, nothing paused. A wish about ONE THING is neither. START restores
  the messages after an opt-out.

The phrase sets are rebuilt from docs/KNOWN_ISSUES.md items 12, 22 and 25 and from the task. The sets of
the earlier checks (tests/test_recheck_fixes.py, tests/test_verify_fixes.py) stay where they are, brought
to this design.
"""

from __future__ import annotations

import itertools
from datetime import timedelta
from pathlib import Path
from typing import Any, Callable

import pytest

from app import audit, clock, seed
from app.channel import limits
from app.engine import cards, consent, conversation
from app.engine import send as outbound
from app.engine.conversation import handle_inbound
from app.engine.reminders import send_reminder
from app.models import AssistantReply, InboundMessage, SendOutcome

ROOT = Path(__file__).resolve().parent.parent
PARTNER = "Demo Motors Insurance Broking"
DEALER = "Demo Motors Dwarka (sample dealer)"

YES = "stop_confirm:yes"
NO = "stop_confirm:no"
YES_TITLE = "Yes, stop all messages"
NO_TITLE = "No, keep them"

CONFIRMATION = (
    "Done. You will not get renewal messages from us on WhatsApp. "
    f"Your policy on DL3CAB1234 still ends on 25 Dec 2026. To start them again, reply START or contact {DEALER}."
)
BREAK_REPLY = (
    "I can't pause the messages for a set time from a typed message, so nothing has changed. "
    "For a break, tap Remind me later on the reminder message. "
    "To stop these messages for good, reply STOP: that only stops the renewal messages; "
    "your policy stays as it is and still ends on 25 Dec 2026."
)

# --------------------------------------------------------------------------
# The phrase sets
# --------------------------------------------------------------------------

# Words of immediacy and politeness. They change nothing about a clear instruction.
AROUND = ["", " now", " right now", " immediately", " at once", " today", " please", " plz", " abhi", " turant",
          " abhi ke abhi"]
CLEAR_CORES = [
    "STOP", "stop", "Stop", "unsubscribe", "Unsubscribe me", "opt out", "opt me out", "I want to opt out",
    "remove my number", "delete my number", "take me off your list", "band karo", "mera number hata do",
]
# "mat bhejo" and "message mat karo" ask us not to: with a day after them they ask for that day only (a break).
ASKS_NOT_TO_CORES = ["mat bhejo", "message mat karo"]

# Immediate opt-outs on main that must stay so (review of PR #2): a trailing "?" or trailing words do not
# soften a clear instruction.
REVIEW_STOPS = [
    "remove my number ?", "band karo kya?", "stop messaging me tomorrow", "stop messaging me before I report you",
    "Stop sending messages?", "stop ?", "STOP?", "Unsubscribe?", "Unsubscribe me?", "band karo kya", "Do not contact me?",
    "mat bhejo kya?", "don't message me unless I ask", "do not contact me until I say so",
    "stop reminders till I ask for them",
]
# Ordinary questions that must stay None (review of PR #2).
REVIEW_QUESTIONS = ["When does my cover stop?", "How do I stop these messages?", "can I stop the auto debit?",
                    "policy band ho jayegi?"]

CLEAR = (
    [core + around for core, around in itertools.product(CLEAR_CORES, AROUND)]
    + [core + around for core, around in itertools.product(ASKS_NOT_TO_CORES, AROUND) if around != " today"]
    + [
        "please stop", "Please stop", "ok stop", "STOP!", "Stop.", "  sToP  ", "Hi, STOP", "STOP. Thanks", "Stop. Stop. STOP!",
        "please unsubscribe", "Please unsubscribe me", "plz unsubscribe now", "please opt me out", "Opt-out please",
        "Can you stop messaging me?", "Could you please unsubscribe me?", "Can you stop messaging me",
        "stop messages", "stop sending me messages", "Stop messaging me now", "do not message me again", "Don't message me",
        "mujhe message mat bhejo", "ye messages band karo", "band kar do", "no more messages", "leave me alone",
        "Unsubscribe? No more messages please.", "why do you keep sending these, stop sending me messages",
        YES_TITLE,     # the row's own words, typed out, are a clear instruction too
    ]
    + REVIEW_STOPS
)

QUESTIONS = [
    # English
    "How do I stop these messages?", "Will opting out cancel my policy?", "Can I opt out?", "Why don't you stop messaging me?",
    "what happens if I opt out?", "What does STOP do?", "If I stop, will my policy lapse?", "Is there a way to unsubscribe?",
    # the same without the question mark: a question is a question
    "how do I stop these messages", "can I opt out", "will opting out cancel my policy", "should I unsubscribe",
    "is it ok to unsubscribe", "do I need to unsubscribe", "how to unsubscribe", "how to stop messages",
    # Roman-script Hindi
    "opt out kar sakta hu kya?", "unsubscribe karu kya?", "abhi unsubscribe karu kya?", "opt out karu kya?", "band karu kya?",
    "stop karu kya?", "kya main unsubscribe kar sakta hu?", "opt out karne se kya hoga?",
    "unsubscribe karu kya", "unsubscribe karu", "unsubscribe kaise karu", "opt out kaise kare", "stop kaise karu",
    "messages kaise band karu", "opt out karna hai kya", "opt out kar du?", "unsubscribe kar du kya", "band kar du kya?",
    "unsubscribe karna chahiye kya", "kya mujhe unsubscribe karna chahiye?", "opt out kar sakte hain kya?",
    "unsubscribe kar sakte hai kya", "opt out karne se policy cancel hogi kya?", "unsubscribe kaise hota hai",
    "opt out ka option hai kya?", "unsubscribe karne par kya hota hai", "STOP likhne se kya hoga?", "stop likhu kya?",
    # an instruction with a question mark that the message itself takes back
    "Unsubscribe me? Why would I?", "Unsubscribe? No, I want to keep them", "Unsubscribe? No.",
]

KEEP = [
    "don't stop the messages", "I do not want to opt out", "Don't remove my number", "Please don't delete my number",
    "please don't take me off your list", "I never asked you to stop messaging me", "messages band mat karo",
    "Don't take me off the list", "I did not ask you to stop", "don't stop", "never stop sending reminders",
    "I don't want these messages to stop", "band mat karo", "band mat kro", "stop mat karo", "unsubscribe mat karo",
    "opt out nahi karna", "I do not want to opt out now", "don't stop the messages today",
]

UNCLEAR = [
    # what the earlier design opted out on, unasked
    "leave me alone today", "no more messages today",
    "don't message me today or ever", "don't message me today or ever again", "don't message me today at all",
    "do not contact me tomorrow or ever", "message mat karo aaj ya kabhi",
    # everyday wordings that were never matched: asked once, not ignored
    "I don't want these messages anymore", "I don't want reminders", "no messages please",
    "Stop. I sold the car", "not interested, stop", "STOP please, I'm not interested", "I said stop", "I want you to stop",
    "Can you stop?", "stop it you are annoying", "stop spamming me", "make it stop", "these messages must stop",
    "msg mat kro", "band kr do", "band kro", "bas karo", "kya aap message band kar sakte ho?",
    "message band kar sakte ho kya",
]

# Stretches of time that end, after each instruction they can follow.
STRETCH_AFTER = ["before Friday", "till Monday", "until next week", "for a few days", "this week", "for now", "until I renew"]
STRETCH_CORES = ["do not message me", "don't message me", "stop reminders", "stop messaging me", "unsubscribe me",
                 "no more messages", "please stop"]
BREAKS = (
    [f"{core} {stretch}" for core, stretch in itertools.product(STRETCH_CORES, STRETCH_AFTER)]
    + [
        "don't message me today", "not today", "Not today, thanks", "no messages today", "no messages this week",
        "pause the reminders", "pause messages for now",
        "stop for a few days", "stop for now", "stop for a while", "stop for a bit", "stop for some time",
        "Stop for a while.", "please stop it for a while", "can you stop for a while?", "I said stop for now",
        "kal tak message mat karo", "Friday tak message mat karo", "monday tak band karo", "unsubscribe me till next month",
        "aaj message mat karo", "mat bhejo today", "message mat karo today", "do not contact me today",
    ]
)

ONE_THING = ["don't text me the price", "stop messaging me about offers", "do not send me the policy by post",
             "price mat bhejo", "mat bhejo price abhi"]

ORDINARY = [
    "", None, "   ", "hello", "what is zero dep?", "show me the prices", "yes", "no", "ok", "I sold the car", "not interested",
    "When does my cover stop if I sell the car?", "Does the policy stop at midnight?", "I stopped driving last year",
    "non-stop cover please", "can I stop by the dealer tomorrow?", "I will stop by the dealer", "stop the car loan",
    "I don't want my cover to stop", "I do not want to renew", "no more add-ons please", "premium kam karo", "link bhejo",
    "I have paid", "call me", "remove the bank's name, my loan is closed", "don't call me", "message me the link",
    "start", "START",
]

STARTS = ["START", "start", "Start", "sTaRt", "  START  ", "START.", "Start!", "please start", "Start please", "ok start",
          "START again", "start messages", "Start the messages again", "please START the reminders"]
NOT_A_START = ["", None, "START?", "how do I start again?", "when does the policy start?", "start the renewal",
               "let's start", "I want to start a claim", "don't start", "restart my policy", "STOP"]


# --------------------------------------------------------------------------
# 1. The reading, in code: clear, question, keep, unclear, break, one thing
# --------------------------------------------------------------------------


@pytest.mark.parametrize("words", CLEAR)
def test_a_clear_instruction_is_an_opt_out(words) -> None:
    assert consent.opt_out_intent(words) == "stop"
    assert consent.is_opt_out(words) is True
    assert consent.needs_opt_out_confirm(words) is False and consent.wants_a_break(words) is False


@pytest.mark.parametrize("words", QUESTIONS + KEEP)
def test_a_question_and_a_wish_to_keep_are_never_an_opt_out_and_never_bring_the_card(words) -> None:
    assert consent.opt_out_intent(words) is None
    assert consent.is_opt_out(words) is False and consent.needs_opt_out_confirm(words) is False
    assert consent.wants_a_break(words) is False


@pytest.mark.parametrize("words", UNCLEAR)
def test_an_unclear_message_is_not_an_opt_out_it_needs_the_confirm_card(words) -> None:
    assert consent.opt_out_intent(words) == "confirm"
    assert consent.is_opt_out(words) is False, "is_opt_out means a clear instruction"
    assert consent.needs_opt_out_confirm(words) is True and consent.wants_a_break(words) is False


@pytest.mark.parametrize("words", BREAKS)
def test_a_stretch_of_time_that_ends_is_a_break(words) -> None:
    assert consent.opt_out_intent(words) == "break"
    assert consent.wants_a_break(words) is True
    assert consent.is_opt_out(words) is False and consent.needs_opt_out_confirm(words) is False


@pytest.mark.parametrize("words", ONE_THING + ORDINARY)
def test_a_wish_about_one_thing_and_an_ordinary_message_are_nothing_of_the_kind(words) -> None:
    assert consent.opt_out_intent(words) is None
    assert consent.is_opt_out(words) is False and consent.needs_opt_out_confirm(words) is False
    assert consent.wants_a_break(words) is False


def test_the_sizes_of_the_phrase_sets() -> None:
    """So that a set cannot shrink unseen. Every phrase is in exactly one set."""
    assert (len(CLEAR), len(QUESTIONS), len(KEEP), len(UNCLEAR), len(BREAKS), len(ONE_THING)) == (208, 47, 19, 26, 73, 5)
    everything = [str(words) for words in CLEAR + QUESTIONS + KEEP + UNCLEAR + BREAKS + ONE_THING]
    assert len(set(everything)) == len(everything)


@pytest.mark.parametrize("words", STARTS)
def test_start_is_read_in_any_case_with_or_without_please(words) -> None:
    assert consent.is_opt_in(words) is True
    assert consent.opt_out_intent(words) is None


@pytest.mark.parametrize("words", NOT_A_START + CLEAR[:20] + UNCLEAR[:10] + QUESTIONS[:10])
def test_other_messages_are_not_a_start(words) -> None:
    assert consent.is_opt_in(words) is False


# --------------------------------------------------------------------------
# Helpers: the phone over HTTP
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

    def tap(self, renewal_id: int, tap_id: str, title: str = "") -> list[dict[str, Any]]:
        return self._inbound(renewal_id, {"kind": "list" if ":" in tap_id else "button", "id": tap_id, "text": title})

    def messages(self, renewal_id: int) -> list[dict[str, Any]]:
        return self.client.get(f"/api/sim/conversations/{renewal_id}/messages").json()

    def drive_to(self, renewal_id: int, target: str) -> None:
        """Move a fresh renewal to ``target`` with the console's reminder and the owner's taps only."""
        assert self.remind(renewal_id)["sent"] is True
        clock.advance(minutes=1)
        if target == "reminded":
            return
        self.tap(renewal_id, "see_options")
        clock.advance(minutes=1)
        if target == "quotes_shown":
            return
        rows = [row for item in self.messages(renewal_id) if item["kind"] == "list" for row in item["body"].get("rows", [])]
        self.tap(renewal_id, [row["id"] for row in rows if row["id"].startswith("choose:")][-1])
        clock.advance(minutes=1)
        if target == "insurer_chosen":
            return
        self.tap(renewal_id, "confirm_pay")
        clock.advance(minutes=1)
        assert target == "payment_pending", target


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
    return [item["action"] for item in audit.list(conn, renewal_id) if not names or item["action"] in names]


def statuses(conn: Any, renewal_id: int) -> list[str]:
    import json

    rows = conn.execute("SELECT payload FROM v2_outbox WHERE renewal_id = ? AND kind = 'status' ORDER BY id", (renewal_id,))
    return [json.loads(item["payload"])["event"] for item in rows]


def is_confirm_card(message: dict[str, Any]) -> bool:
    return message["kind"] == "list" and [item["id"] for item in message["body"].get("rows", [])] == [YES, NO]


def confirm_cards(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [item for item in messages if is_confirm_card(item)]


class NoAssistant:
    """An assistant that must not be asked."""

    def __init__(self) -> None:
        self.calls: list[Any] = []

    async def reply(self, ctx: Any) -> AssistantReply:
        self.calls.append(ctx)
        return AssistantReply(text="(the assistant was asked)", answered_by="simulated")


# --------------------------------------------------------------------------
# 2. Clear instructions opt out at once, over HTTP
# --------------------------------------------------------------------------


@pytest.mark.parametrize("words", CLEAR)
def test_over_http_a_clear_instruction_opts_out_at_once(phone, conn, rohan, words) -> None:
    phone.drive_to(rohan, "quotes_shown")
    (reply,) = phone.say(rohan, words)
    assert reply["body"]["text"] == CONFIRMATION and reply["answered_by"] == "system"
    after = row(conn, rohan)
    assert after["opted_out_at"] == clock.iso() and after["opt_out_text"] == " ".join(words.split())
    assert actions(conn, rohan, "opted_out", "opt_out_confirm_offered") == ["opted_out"]
    assert statuses(conn, rohan)[-1] == "opted_out"
    clock.advance(minutes=2)
    refused = phone.remind(rohan)
    assert refused["sent"] is False and refused["reason"] == "Opted out"


def test_the_stop_reminders_row_still_opts_out_at_once(phone, conn, rohan) -> None:
    phone.drive_to(rohan, "reminded")
    (later,) = phone.tap(rohan, "remind_later")
    assert "stop_reminders" in [item["id"] for item in later["body"]["rows"]]
    (reply,) = phone.tap(rohan, "stop_reminders", "Stop reminders")
    assert reply["body"]["text"] == CONFIRMATION
    assert row(conn, rohan)["opted_out_at"] is not None and actions(conn, rohan, "opted_out") == ["opted_out"]


# --------------------------------------------------------------------------
# 3. A question and a wish to keep: no opt-out, no card
# --------------------------------------------------------------------------


@pytest.mark.parametrize("words", QUESTIONS + KEEP)
def test_over_http_no_question_and_no_wish_to_keep_opts_out_or_brings_the_card(phone, conn, rohan, words) -> None:
    phone.drive_to(rohan, "quotes_shown")
    replies = phone.say(rohan, words)
    assert replies and confirm_cards(replies) == []
    assert all("You will not get renewal messages" not in item["body"].get("text", "") for item in replies)
    after = row(conn, rohan)
    assert after["opted_out_at"] is None and after["opt_out_text"] is None
    assert actions(conn, rohan, "opted_out", "opt_out_confirm_offered") == []
    assert "opted_out" not in statuses(conn, rohan)


@pytest.mark.parametrize("words", ["How do I stop these messages?", "Will opting out cancel my policy?", "Can I opt out?",
                                   "unsubscribe karu kya?", "opt out kar sakta hu kya?", "can I opt out",
                                   "don't stop the messages", "Don't remove my number", "messages band mat karo"])
def test_over_http_a_question_gets_the_how_to_reply(phone, conn, rohan, words) -> None:
    """The reply the simulated assistant already has for these (it is not changed by this task)."""
    phone.drive_to(rohan, "quotes_shown")
    (reply,) = phone.say(rohan, words)
    said = reply["body"]["text"]
    assert reply["answered_by"] == "simulated"
    assert "reply STOP" in said or "STOP likh kar bhejiye" in said, said
    assert "I have not stopped anything" in said or "Maine kuch band nahi kiya hai" in said, said


# --------------------------------------------------------------------------
# 4. An unclear message: the card, and only the tap acts
# --------------------------------------------------------------------------


def test_the_confirm_card_has_exactly_the_two_choices_and_passes_the_channel_limits() -> None:
    card = cards.opt_out_confirm_card()
    assert card.kind == "list" and card.category == "session"
    assert [(item.id, item.title) for item in card.rows] == [(YES, YES_TITLE), (NO, NO_TITLE)]
    assert (conversation.CONFIRM_YES_TAP_ID, conversation.CONFIRM_NO_TAP_ID) == (YES, NO)
    # The first title is too long for a reply button, so the card is a two-row list. It is never cut short.
    assert limits.MAX_BUTTON_TITLE < len(YES_TITLE) <= limits.MAX_ROW_TITLE
    assert card.buttons == [] and card.list_button and len(card.list_button) <= limits.MAX_BUTTON_TITLE
    limits.validate(card)
    assert card.text == (
        "I have not stopped anything yet. Do you want me to stop all renewal messages to this number? "
        "Please tap one of the two choices in the list below."
    )
    # One fixed English wording, like the opt-out confirmation (docs/KNOWN_ISSUES.md, item 11).
    assert cards.opt_out_confirm_card("hinglish") == card
    assert "DL3CAB1234" not in card.text and "Dec" not in card.text       # no policy details: it is sent on a closed renewal too


@pytest.mark.parametrize("words", UNCLEAR)
def test_over_http_an_unclear_message_gets_the_card_and_nothing_is_stopped(phone, conn, rohan, words) -> None:
    phone.drive_to(rohan, "quotes_shown")
    (reply,) = phone.say(rohan, words)
    assert is_confirm_card(reply) and reply["answered_by"] == "system"
    assert [item["title"] for item in reply["body"]["rows"]] == [YES_TITLE, NO_TITLE]
    after = row(conn, rohan)
    assert after["opted_out_at"] is None and after["opt_out_text"] is None
    assert after["handled_by"] == "assistant" and after["state"] == "quotes_shown"
    assert actions(conn, rohan, "opted_out", "opt_out_confirm_offered") == ["opt_out_confirm_offered"]
    assert "opted_out" not in statuses(conn, rohan)
    clock.advance(minutes=2)
    assert phone.remind(rohan)["reason"] != "Opted out"


@pytest.mark.parametrize("words", ["leave me alone today", "don't message me today or ever",
                                   "I don't want these messages anymore",
                                   "not interested, stop", "band kr do"])
def test_yes_on_the_card_opts_out_through_the_same_path_as_stop(phone, conn, rohan, words) -> None:
    phone.drive_to(rohan, "quotes_shown")
    phone.say(rohan, words)
    assert row(conn, rohan)["opted_out_at"] is None
    clock.advance(minutes=1)
    (reply,) = phone.tap(rohan, YES, YES_TITLE)
    assert reply["body"]["text"] == CONFIRMATION                        # the existing confirmation, word for word
    after = row(conn, rohan)
    assert after["opted_out_at"] == clock.iso() and after["opt_out_text"] == YES_TITLE
    assert after["state"] == "quotes_shown"
    assert actions(conn, rohan, "opt_out_confirm_offered", "opted_out", "opt_out_confirm_declined") == [
        "opt_out_confirm_offered", "opted_out"]
    assert audit.list(conn, rohan, action="opted_out")[0]["actor"] == "owner"
    assert statuses(conn, rohan)[-1] == "opted_out"
    # Later sends are refused, as after STOP.
    clock.advance(minutes=2)
    refused = phone.remind(rohan)
    assert refused["sent"] is False and refused["reason"] == "Opted out"
    (again,) = phone.say(rohan, "what is zero dep?")
    assert again["body"]["text"].startswith("Messages are stopped for this number.")
    (tapped,) = phone.tap(rohan, YES, YES_TITLE)                        # a second tap changes nothing
    assert tapped["body"]["text"].startswith("Messages are stopped for this number.")
    assert actions(conn, rohan, "opted_out") == ["opted_out"]


def test_no_on_the_card_keeps_the_messages_and_closes_the_question(phone, conn, rohan) -> None:
    phone.drive_to(rohan, "quotes_shown")
    phone.say(rohan, "leave me alone today")
    (reply,) = phone.tap(rohan, NO, NO_TITLE)
    assert reply["body"]["text"] == (
        "Okay, nothing has been stopped. You will keep getting renewal messages on this number. "
        "To stop them at any time, reply STOP."
    )
    after = row(conn, rohan)
    assert after["opted_out_at"] is None and after["state"] == "quotes_shown" and after["handled_by"] == "assistant"
    assert actions(conn, rohan, "opt_out_confirm_offered", "opt_out_confirm_declined", "opted_out") == [
        "opt_out_confirm_offered", "opt_out_confirm_declined"]
    assert audit.list(conn, rohan, action="opt_out_confirm_declined")[0]["actor"] == "owner"
    assert "opted_out" not in statuses(conn, rohan)

    # The card is answered: a tap on the old Yes row no longer acts.
    (stale,) = phone.tap(rohan, YES, YES_TITLE)
    assert "You will not get renewal messages" not in stale["body"]["text"]
    assert row(conn, rohan)["opted_out_at"] is None and actions(conn, rohan, "unknown_tap") == ["unknown_tap"]
    # The journey goes on, and STOP still works.
    (answer,) = phone.say(rohan, "what is zero dep?")
    assert answer["answered_by"] == "simulated"
    (done,) = phone.say(rohan, "STOP")
    assert done["body"]["text"] == CONFIRMATION and row(conn, rohan)["opted_out_at"] is not None


@pytest.mark.parametrize("tap_id", [YES, NO])
def test_a_tap_that_was_never_offered_does_nothing(phone, conn, rohan, tap_id) -> None:
    """A made-up tap id: this conversation never got the card."""
    phone.drive_to(rohan, "quotes_shown")
    (reply,) = phone.tap(rohan, tap_id, YES_TITLE)
    assert reply["body"]["text"].startswith("Sorry, that option is not available right now.")
    assert row(conn, rohan)["opted_out_at"] is None
    assert actions(conn, rohan, "opted_out", "opt_out_confirm_declined", "unknown_tap") == ["unknown_tap"]


@pytest.mark.parametrize("words", ["yes", "Yes", "YES", "no", "No", "ok", "okay", "haan", "nahi", "yes please", "No, keep them"])
def test_a_typed_yes_no_or_ok_neither_opts_out_nor_closes_the_question(phone, conn, rohan, words) -> None:
    phone.drive_to(rohan, "quotes_shown")
    phone.say(rohan, "leave me alone today")
    (reply,) = phone.say(rohan, words)
    # The card comes again and says that only a tap counts. No price card, no "I didn't follow", no person.
    assert is_confirm_card(reply) and reply["answered_by"] == "system"
    assert reply["body"]["text"].startswith("I can only act on a tap here, so nothing has changed.")
    after = row(conn, rohan)
    assert after["opted_out_at"] is None and after["handled_by"] == "assistant"
    assert actions(conn, rohan, "opted_out", "opt_out_confirm_declined") == []
    # The question is still open: the tap acts.
    (done,) = phone.tap(rohan, YES, YES_TITLE)
    assert done["body"]["text"] == CONFIRMATION


def test_a_typed_yes_after_the_talk_has_moved_on_is_an_ordinary_message(phone, conn, rohan) -> None:
    phone.drive_to(rohan, "quotes_shown")
    phone.say(rohan, "leave me alone today")
    phone.say(rohan, "what is zero dep?")                # the card is no longer the last thing the owner read
    replies = phone.say(rohan, "yes")
    assert confirm_cards(replies) == [] and replies[0]["answered_by"] == "simulated"
    assert row(conn, rohan)["opted_out_at"] is None


def test_a_clear_stop_after_the_card_still_opts_out_at_once(phone, conn, rohan) -> None:
    phone.drive_to(rohan, "quotes_shown")
    phone.say(rohan, "leave me alone today")
    (reply,) = phone.say(rohan, "STOP")
    assert reply["body"]["text"] == CONFIRMATION
    assert row(conn, rohan)["opt_out_text"] == "STOP"
    assert actions(conn, rohan, "opt_out_confirm_offered", "opted_out") == ["opt_out_confirm_offered", "opted_out"]


def test_another_unclear_message_brings_the_card_again(phone, conn, rohan) -> None:
    phone.drive_to(rohan, "quotes_shown")
    (first,) = phone.say(rohan, "leave me alone today")
    (second,) = phone.say(rohan, "I don't want these messages anymore")
    assert is_confirm_card(first) and is_confirm_card(second) and first["body"] == second["body"]
    assert actions(conn, rohan, "opt_out_confirm_offered") == ["opt_out_confirm_offered"] * 2
    phone.tap(rohan, NO, NO_TITLE)
    (third,) = phone.say(rohan, "not interested, stop")     # after a No the owner can be asked again
    assert is_confirm_card(third)
    (done,) = phone.tap(rohan, YES, YES_TITLE)
    assert done["body"]["text"] == CONFIRMATION


def test_the_card_and_its_taps_work_while_a_person_holds_the_conversation(phone, conn, rohan) -> None:
    """An owner can stop at any time (PRD 4.1), so the card is not paused with the other buttons."""
    phone.drive_to(rohan, "quotes_shown")
    phone.say(rohan, "call me")
    assert row(conn, rohan)["handled_by"] == "operator"
    (card,) = phone.say(rohan, "leave me alone today")
    assert is_confirm_card(card)
    (paused,) = phone.tap(rohan, "see_options")
    assert "so the buttons are paused" in paused["body"]["text"]
    (done,) = phone.tap(rohan, YES, YES_TITLE)
    assert done["body"]["text"] == CONFIRMATION and row(conn, rohan)["opted_out_at"] is not None


def test_the_assistant_is_never_asked_about_an_unclear_message_or_a_tap(conn, make_renewal) -> None:
    """Rule R-1: the assistant never opts out, never confirms and never sees these messages."""
    import asyncio

    renewal = make_renewal(state="quotes_shown", window_expires_at=clock.iso(clock.now() + timedelta(hours=20)))
    stub = NoAssistant()

    async def run() -> None:
        (card,) = await handle_inbound(renewal["id"], InboundMessage(kind="text", text="leave me alone today"), assistant=stub)
        assert is_confirm_card(card)
        (again,) = await handle_inbound(renewal["id"], InboundMessage(kind="text", text="yes"), assistant=stub)
        assert is_confirm_card(again)
        (done,) = await handle_inbound(renewal["id"], InboundMessage(kind="list", id=YES, text=YES_TITLE), assistant=stub)
        assert done["body"]["text"] == CONFIRMATION

    asyncio.run(run())
    assert stub.calls == [] and row(conn, renewal["id"])["opted_out_at"] is not None


# --------------------------------------------------------------------------
# 5. A stretch of time that ends: a fixed reply built in code
# --------------------------------------------------------------------------


@pytest.mark.parametrize("words", BREAKS)
def test_over_http_a_break_gets_the_fixed_reply_and_nothing_is_paused(phone, conn, rohan, words) -> None:
    phone.drive_to(rohan, "quotes_shown")
    for _ in range(2):                                   # never a miss, so never a handoff on the second one
        (reply,) = phone.say(rohan, words)
        said = reply["body"]["text"]
        assert reply["answered_by"] == "system" and reply["kind"] == "text"
        assert said == BREAK_REPLY or said.startswith(
            "Likhe hue message se main messages kuch din ke liye rok nahi sakti, isliye abhi kuch badla nahi hai."), said
        assert "didn't follow" not in said and "samjhi nahi" not in said
    after = row(conn, rohan)
    assert after["opted_out_at"] is None and after["handled_by"] == "assistant" and after["snooze_until"] is None
    assert actions(conn, rohan, "opted_out", "opt_out_confirm_offered", "handoff_raised", "snoozed") == []


def test_the_break_reply_does_not_depend_on_any_assistant(conn, make_renewal) -> None:
    import asyncio

    renewal = make_renewal(state="quotes_shown", window_expires_at=clock.iso(clock.now() + timedelta(hours=20)))
    stub = NoAssistant()
    for words in ("stop for a while", "can you stop for a while?", "not today", "stop reminders till Monday"):
        (reply,) = asyncio.run(handle_inbound(renewal["id"], InboundMessage(kind="text", text=words), assistant=stub))
        assert reply["body"]["text"] == BREAK_REPLY and reply["answered_by"] == "system"
    assert stub.calls == []


def test_the_break_reply_in_hinglish_and_with_no_reminder_button_to_point_to(phone, conn, rohan) -> None:
    phone.drive_to(rohan, "payment_pending")
    (reply,) = phone.say(rohan, "aaj message mat karo")
    assert reply["body"]["text"] == (
        "Likhe hue message se main messages kuch din ke liye rok nahi sakti, isliye abhi kuch badla nahi hai. "
        "Messages hamesha ke liye band karne ke liye STOP likh kar bhejiye: isse sirf renewal messages band hote hain; "
        "aapki policy waise hi rahegi aur 25 Dec 2026 ko khatam hogi."
    )
    (english,) = phone.say(rohan, "stop for a while")
    assert english["body"]["text"] == BREAK_REPLY.replace(" For a break, tap Remind me later on the reminder message.", "")
    assert row(conn, rohan)["opted_out_at"] is None


def test_the_tap_the_break_reply_names_is_there(phone, conn, rohan) -> None:
    phone.drive_to(rohan, "quotes_shown")
    phone.say(rohan, "stop for a while")
    (later,) = phone.tap(rohan, "remind_later")
    assert any(item["id"] == "snooze:3d" for item in later["body"]["rows"])


# --------------------------------------------------------------------------
# 6. A wish about one thing is neither an opt-out nor a question for the card
# --------------------------------------------------------------------------


@pytest.mark.parametrize("words", ONE_THING)
def test_over_http_a_wish_about_one_thing_neither_opts_out_nor_brings_the_card(phone, conn, rohan, words) -> None:
    """What the owner is told comes from the assistant. In simulated mode it is a miss today: a follow-up
    for app/ai/simulated.py (docs/rr23-followups.md), which this task does not touch."""
    phone.drive_to(rohan, "quotes_shown")
    replies = phone.say(rohan, words)
    assert replies and confirm_cards(replies) == [] and replies[0]["answered_by"] == "simulated"
    assert row(conn, rohan)["opted_out_at"] is None
    assert actions(conn, rohan, "opted_out", "opt_out_confirm_offered") == []


# --------------------------------------------------------------------------
# 7. START restores the messages
# --------------------------------------------------------------------------

RESTORED = (
    "Done. Renewal messages are on again for this number. "
    "Your policy on DL3CAB1234 still ends on 25 Dec 2026. To stop them at any time, reply STOP."
)


@pytest.mark.parametrize("words", STARTS)
def test_start_after_an_opt_out_restores_the_messages(phone, conn, rohan, words) -> None:
    phone.drive_to(rohan, "quotes_shown")
    before = row(conn, rohan)
    assert before["consent_source"] == "dealer sale form (sample)"
    phone.say(rohan, "STOP")
    assert row(conn, rohan)["opted_out_at"] is not None
    clock.advance(minutes=5)

    (reply,) = phone.say(rohan, words)
    assert reply["body"]["text"] == RESTORED and reply["answered_by"] == "system"
    after = row(conn, rohan)
    assert after["opted_out_at"] is None and after["opt_out_text"] is None
    # The consent record: the owner's own START, in this chat, now.
    assert after["consent_opted_in"] == 1 and after["consent_at"] == clock.iso()
    assert after["consent_source"] == conversation.OPT_IN_SOURCE == "owner replied START on WhatsApp"
    assert after["state"] == "quotes_shown" and after["handled_by"] == "assistant"
    # Audited, with the record it replaces, and pushed to the platform like the opt-out.
    assert actions(conn, rohan, "opted_out", "opted_in") == ["opted_out", "opted_in"]
    (restored,) = audit.list(conn, rohan, action="opted_in")
    assert restored["actor"] == "owner"
    assert restored["detail"] == {
        "source": "owner replied START on WhatsApp", "opted_out_at": row_time(conn, rohan, "opted_out"),
        "earlier_consent_at": before["consent_at"], "earlier_consent_source": "dealer sale form (sample)",
        "answered_by": "rules",
    }
    assert statuses(conn, rohan)[-2:] == ["opted_out", "opted_in"]

    # Ordinary replies are allowed again, and the reminder gate no longer says "Opted out".
    (answer,) = phone.say(rohan, "what is zero dep?")
    assert answer["answered_by"] == "simulated" and "Messages are stopped" not in answer["body"]["text"]
    clock.advance(minutes=2)
    assert phone.remind(rohan)["reason"] == "The owner has replied, so reminders have stopped"


def row_time(conn: Any, renewal_id: int, action: str) -> str:
    return audit.list(conn, renewal_id, action=action)[-1]["at"]


def test_after_start_a_reminder_that_is_due_goes_out_again(phone, conn, rohan) -> None:
    """The one reminder an owner who replied can still get: the one they asked for with Remind me in 3 days."""
    phone.drive_to(rohan, "reminded")
    phone.tap(rohan, "remind_later")
    phone.tap(rohan, "snooze:3d")
    phone.say(rohan, "STOP")
    clock.advance(days=4)
    refused = phone.remind(rohan)
    assert refused["sent"] is False and refused["reason"] == "Opted out"

    phone.say(rohan, "START")
    clock.advance(minutes=2)
    sent = phone.remind(rohan)
    assert sent["sent"] is True, sent
    assert conn.execute(
        "SELECT COUNT(*) FROM audit_log WHERE renewal_id = ? AND action = 'send_refused' AND id > "
        "(SELECT MAX(id) FROM audit_log WHERE renewal_id = ? AND action = 'opted_in')", (rohan, rohan)).fetchone()[0] == 0


def test_an_operator_can_write_again_after_start(phone, conn, rohan, client) -> None:
    phone.drive_to(rohan, "quotes_shown")
    phone.say(rohan, "STOP")
    refused = client.post(f"/api/console/conversations/{rohan}/reply", json={"text": "Hello, this is the team."}).json()
    assert refused["sent"] is False and "opted out" in refused["reason"]
    phone.say(rohan, "START")
    sent = client.post(f"/api/console/conversations/{rohan}/reply", json={"text": "Hello, this is the team."}).json()
    assert sent["sent"] is True and sent["text_sent"] is True


@pytest.mark.parametrize("words", ["what is zero dep?", "START?", "how do I start again?", "start the renewal", "hello", "yes"])
def test_only_start_restores_the_messages(phone, conn, rohan, words) -> None:
    phone.drive_to(rohan, "quotes_shown")
    phone.say(rohan, "STOP")
    (reply,) = phone.say(rohan, words)
    assert reply["body"]["text"] == f"Messages are stopped for this number. To start them again, reply START or contact {DEALER}."
    assert row(conn, rohan)["opted_out_at"] is not None and actions(conn, rohan, "opted_in") == []


def test_a_tap_never_restores_the_messages(phone, conn, rohan) -> None:
    phone.drive_to(rohan, "quotes_shown")
    phone.say(rohan, "STOP")
    for tap_id in ("see_options", "start", NO):
        (reply,) = phone.tap(rohan, tap_id, "START")
        assert reply["body"]["text"].startswith("Messages are stopped for this number.")
    assert row(conn, rohan)["opted_out_at"] is not None


@pytest.mark.parametrize("words", ["START", "start", "please start"])
def test_start_from_an_owner_who_has_not_opted_out_changes_nothing(phone, conn, rohan, words) -> None:
    phone.drive_to(rohan, "quotes_shown")
    before = row(conn, rohan)
    for _ in range(2):                                   # never a miss, so never a handoff on the second one
        (reply,) = phone.say(rohan, words)
        assert reply["answered_by"] == "system"
        assert reply["body"]["text"] == (
            "Messages are already on for this number, so there is nothing to start. To stop them at any time, reply STOP."
        )
    after = row(conn, rohan)
    assert after["opted_out_at"] is None and after["handled_by"] == "assistant" and after["state"] == "quotes_shown"
    assert (after["consent_at"], after["consent_source"]) == (before["consent_at"], before["consent_source"])
    assert actions(conn, rohan, "opted_out", "opted_in", "handoff_raised") == []
    assert "opted_in" not in statuses(conn, rohan)
    # The journey is where it was: the next tap on the prices card works (RR-102: a tap from the last card).
    (card,) = phone.tap(rohan, "see_all")
    assert card["kind"] == "list"


def test_stop_start_stop_each_stop_gets_its_confirmation(phone, conn, rohan) -> None:
    """The send gate allows one confirmation per opt-out, not one for all time."""
    phone.drive_to(rohan, "quotes_shown")
    (first,) = phone.say(rohan, "STOP")
    phone.say(rohan, "START")
    clock.advance(minutes=1)
    (second,) = phone.say(rohan, "stop")
    assert first["body"]["text"] == second["body"]["text"] == CONFIRMATION
    assert row(conn, rohan)["opted_out_at"] == clock.iso()
    assert actions(conn, rohan, "opted_out", "opted_in") == ["opted_out", "opted_in", "opted_out"]
    assert statuses(conn, rohan)[-3:] == ["opted_out", "opted_in", "opted_out"]
    # Still exactly one per opt-out: the purpose cannot be used a second time.
    again = outbound.send(conn, rohan, cards.opt_out_confirmation(row(conn, rohan)), purpose=outbound.OPT_OUT_CONFIRMATION)
    assert again.ok is False


def test_start_on_a_closed_renewal_repeats_nothing_about_the_policy(phone, conn, rohan) -> None:
    phone.drive_to(rohan, "reminded")
    phone.tap(rohan, "not_my_car")
    phone.say(rohan, "STOP")
    (stopped,) = phone.say(rohan, "hello")
    assert stopped["body"]["text"] == f"Messages are stopped for this number. To start them again, reply START or contact {PARTNER}."
    (reply,) = phone.say(rohan, "START")
    assert reply["body"]["text"] == (
        "Done. Renewal messages are on again for this number. To stop them at any time, reply STOP."
    )
    after = row(conn, rohan)
    assert after["opted_out_at"] is None and after["state"] == "closed"
    clock.advance(minutes=2)
    assert phone.remind(rohan)["sent"] is False                # a closed renewal gets no reminder, opted in or not


def test_the_messages_restored_wording_is_one_fixed_english_line() -> None:
    assert cards.STRINGS["en"]["optin.confirm"] == (
        "Done. Renewal messages are on again for this number. "
        "Your policy on {registration} still ends on {expiry}. To stop them at any time, reply STOP."
    )
    for key in ("optout.ask", "optout.ask_again", "optout.kept", "optin.confirm", "optin.confirm_lapsed",
                "optin.confirm_closed", "optin.already_on", "row.optout_yes", "row.optout_no"):
        assert key not in cards.STRINGS["hinglish"], key


def test_the_audit_trail_names_the_new_actions_and_stays_append_only() -> None:
    for action in ("opted_in", "opt_out_confirm_offered", "opt_out_confirm_declined"):
        assert action in audit.ACTIONS
    assert not any(hasattr(audit, name) for name in ("update", "delete", "remove", "edit"))


# --------------------------------------------------------------------------
# 8. What must not move: the demo script, closure, handoff, "I have paid"
# --------------------------------------------------------------------------


def test_isha_is_opted_out_on_a_fresh_reset_and_her_reminder_reads_refused_opted_out(conn, client) -> None:
    """docs/demo-script.md, 8:30: find Isha Specimen, press Send reminder, "Refused: Opted out"."""
    seed.reset()
    isha = dict(conn.execute("SELECT * FROM renewals WHERE owner_name = 'Isha Specimen'").fetchone())
    assert isha["opted_out_at"] and isha["opt_out_text"] == "STOP"
    answer = client.post(f"/api/console/renewals/{isha['id']}/remind").json()
    assert answer["sent"] is False and answer["reason"] == "Opted out"
    script = (ROOT / "docs" / "demo-script.md").read_text(encoding="utf-8")
    assert 'find Isha Specimen in the book and press **Send reminder**: under the button it reads "Refused: Opted out"' in script
    # START is something she types later; a reset puts her back.
    client.post(f"/api/sim/conversations/{isha['id']}/inbound", json={"kind": "text", "text": "START"})
    assert conn.execute("SELECT opted_out_at FROM renewals WHERE id = ?", (isha["id"],)).fetchone()[0] is None
    seed.reset()
    again = dict(conn.execute("SELECT * FROM renewals WHERE owner_name = 'Isha Specimen'").fetchone())
    assert again["opted_out_at"] and again["consent_source"] != conversation.OPT_IN_SOURCE


def test_a_closure_tap_still_closes_with_the_card_open_and_the_card_still_works_after(phone, conn, rohan) -> None:
    """"Stop. I sold the car" says two things. Typed words never closed a renewal (closure is a tap), so the
    message is asked about with the card, and the closure tap works as it always did."""
    phone.drive_to(rohan, "reminded")
    (card,) = phone.say(rohan, "Stop. I sold the car")
    assert is_confirm_card(card)
    before = row(conn, rohan)
    assert before["state"] == "engaged" and before["closed_reason"] is None and before["opted_out_at"] is None

    phone.tap(rohan, "remind_later")                   # RR-102: Sold is a row of the Remind me later list
    (closed,) = phone.tap(rohan, "sold")
    assert closed["body"]["text"] == (
        "Thank you for telling me. I have closed this renewal and won't send more reminders about this car."
    )
    after = row(conn, rohan)
    assert after["state"] == "closed" and after["closed_reason"] == "sold" and after["opted_out_at"] is None
    (done,) = phone.tap(rohan, YES, YES_TITLE)
    assert done["body"]["text"] == (
        f"Done. You will not get renewal messages from us on WhatsApp. To start them again, reply START or contact {PARTNER}."
    )
    assert row(conn, rohan)["opted_out_at"] is not None


@pytest.mark.parametrize("tap_id", ["not_my_car", "sold", "renewed_elsewhere"])
def test_the_closure_taps_close_as_before(phone, conn, rohan, tap_id) -> None:
    phone.drive_to(rohan, "reminded")
    if tap_id != "not_my_car":                         # RR-102: these two are rows of the Remind me later list
        phone.tap(rohan, "remind_later")
    phone.tap(rohan, tap_id)
    after = row(conn, rohan)
    assert after["state"] == "closed" and after["closed_reason"] == tap_id and after["opted_out_at"] is None
    (text,) = phone.say(rohan, "not today")                    # a closed renewal keeps its one fixed line
    assert text["body"]["text"].startswith("This renewal is closed")


def test_a_request_for_a_person_and_i_have_paid_are_read_as_before(phone, conn, rohan) -> None:
    phone.drive_to(rohan, "payment_pending")
    (status, ) = phone.say(rohan, "I have paid")
    assert status["body"]["text"].startswith("I checked with the payment provider")
    assert actions(conn, rohan, "typed_claim_ignored") == ["typed_claim_ignored"]
    (handoff,) = phone.say(rohan, "not today, call me")        # a person first, as before
    assert handoff["body"]["text"].startswith(f"I've asked a member of the {PARTNER} team to help.")
    assert row(conn, rohan)["handled_by"] == "operator" and row(conn, rohan)["opted_out_at"] is None
    # While the person holds the conversation, typed text waits for them: no break reply, no "already on".
    assert phone.say(rohan, "stop for a while") == [] and phone.say(rohan, "START") == []


@pytest.mark.parametrize("words", ["call me", "agent", "I want to talk to a person", "kisi se baat karni hai"])
def test_wants_person_is_untouched(words) -> None:
    assert consent.wants_person(words) is True and consent.opt_out_intent(words) is None


# --------------------------------------------------------------------------
# 9. The documents say what the code does
# --------------------------------------------------------------------------


def test_the_requirements_describe_the_confirm_card_and_start() -> None:
    prd = (ROOT / "docs" / "PRD.md").read_text(encoding="utf-8")
    assert "Opting back in by replying START is pilot work" not in prd
    assert "also when it is unclear" not in prd.split("### 4.8")[1].split("### 4.9")[0]
    assert "| Opting back in with START | Part of FR-32 | Later (pilot work). |" not in prd
    for words in (YES_TITLE, NO_TITLE, "reply START"):
        assert words in prd.split("### 4.8")[1].split("### 4.9")[0], words
    rule = next(line for line in prd.splitlines() if line.startswith("| R-6 |"))
    assert "confirm" in rule and "START" in rule and "also when it is unclear" not in rule
    requirement = next(line for line in prd.splitlines() if line.startswith("| FR-32 |"))
    assert "START" in requirement and "confirm" in requirement


def test_the_follow_ups_that_wait_for_the_assistant_files_are_written_down() -> None:
    notes = (ROOT / "docs" / "rr23-followups.md").read_text(encoding="utf-8")
    issues = (ROOT / "docs" / "KNOWN_ISSUES.md").read_text(encoding="utf-8")
    for words in ("app/ai/simulated.py", "app/ai/binding.py", "don't text me the price"):
        assert words in notes, words
    assert "rr23-followups.md" in issues and YES_TITLE in issues and "START" in issues


# --------------------------------------------------------------------------
# Review of PR #2
# --------------------------------------------------------------------------


@pytest.mark.parametrize("words", REVIEW_STOPS)
def test_review_a_clear_instruction_with_a_mark_or_trailing_words_stays_a_stop(words) -> None:
    assert consent.opt_out_intent(words) == "stop"


@pytest.mark.parametrize("words", REVIEW_QUESTIONS)
def test_review_an_ordinary_question_is_none(words) -> None:
    assert consent.opt_out_intent(words) is None


@pytest.mark.parametrize("words", ["price mat bhejo", "mat bhejo price abhi"])
def test_review_mat_bhejo_with_one_thing_is_not_a_stop(words) -> None:
    assert consent.opt_out_intent(words) is None
    assert consent.opt_out_intent("mat bhejo") == "stop"


def test_review_a_card_that_cannot_be_sent_opts_out_fail_safe(phone, conn, rohan, monkeypatch) -> None:
    phone.drive_to(rohan, "quotes_shown")
    real_send = outbound.send

    def failing_send(conn_, renewal_id, message, **kwargs):
        if message.kind == "list" and [item.id for item in (message.rows or [])] == [YES, NO]:
            return SendOutcome(ok=False, reason="channel down")
        return real_send(conn_, renewal_id, message, **kwargs)

    monkeypatch.setattr(conversation.outbound, "send", failing_send)
    phone.say(rohan, "leave me alone today")
    after = row(conn, rohan)
    assert after["opted_out_at"] is not None and after["opt_out_text"] == "leave me alone today"
    assert actions(conn, rohan, "opt_out_confirm_failed", "opted_out", "opt_out_confirm_offered") == [
        "opt_out_confirm_failed", "opted_out",
    ]


def test_review_a_confirm_card_expires(phone, conn, rohan) -> None:
    phone.drive_to(rohan, "quotes_shown")
    (card,) = phone.say(rohan, "leave me alone today")
    assert is_confirm_card(card) and conversation.opt_out_confirm_open(conn, rohan)
    clock.advance(hours=conversation.CONFIRM_CARD_TTL.total_seconds() / 3600 - 1)
    assert conversation.opt_out_confirm_open(conn, rohan)
    clock.advance(hours=2)
    assert conversation.opt_out_confirm_open(conn, rohan) is False
    assert conversation.opt_out_confirm_expired(conn, rohan) is True
    (reply,) = phone.tap(rohan, YES, YES_TITLE)
    assert "reply STOP" in reply["body"]["text"] and "expired" in reply["body"]["text"]
    assert row(conn, rohan)["opted_out_at"] is None
    assert "opt_out_confirm_expired_tap" in actions(conn, rohan)
    (done,) = phone.say(rohan, "STOP")
    assert done["body"]["text"] == CONFIRMATION
