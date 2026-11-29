"""F25 engine bugs: taps from older cards, a mixed stop-and-renew message, the first reminder, STOP on a
closed renewal (RR-102, RR-119, RR-128; RR-124 is deferred, see below).

RR-102: while a payment link is open, a tap that would close the renewal (and cancel the link), snooze it or
re-price it counts only when it was on the last card sent. The reminder's Not my car no longer closes a
renewal at payment_pending. A confirm-card row tapped as a button is refused (finding 8).

RR-119: "dont send me reminders, I will renew now. what is the price?" says two things. Nothing is stopped
on it: the confirm card asks about the stop, and the owner's question is still answered in the same turn. A
plain STOP, and a clear stop with no wish to renew, still opt out at once.

RR-124 (the end date stated twice in the first reminder) is not changed here: the sentence is part of the
approved WhatsApp Cloud template wording (RR-18), so it moves to a change that updates the templates, the Cloud
specs and the compliance register together, with the templates submitted to Meta again.

RR-128: on a closed renewal "STOP for now, message me next week" is no longer swallowed by the closed line: the
owner gets the confirm card (no policy details), and only the tap acts. A plain STOP is still honoured.

Decisions given by the orchestrator in this task (recorded here because the tests below pin them):

* RR-103: "the code stays as it is, the PRD follows the code". The eight phrases PRD 4.8 listed as unclear
  ("stop ?", "remove my number ?", "Unsubscribe?", "Stop sending messages?", "band karo kya?", "stop messaging
  me before I report you", "don't message me unless I ask", "do not contact me until I say so") opt out at once:
  the owner has told us to stop, a confirm card is one more unwanted message, and a wrong opt-out is undone by
  START (audited). The writer was allowed to move them to outcome 1 in docs/PRD.md 4.8, to update R-6 and 20.4
  where they repeat the list, and to update the existing docs/KNOWN_ISSUES.md item that names them (item 22).
  Pinned by the EIGHT tests.
* RR-106: an opted-out owner who asks for a person (typed, or the Talk to a person tap) gets a console-only
  handoff ("owner is opted out and asked for a person"), at most one open at a time; nothing is sent to the owner
  beyond the one stopped line, word for word; the opt-out stays and START still restores the messages. Pinned by
  the rr106 tests.

Recorded for later, not changed here: the wish to renew is read clause by clause, so "dont send me reminders but
I will renew now" (no punctuation between the clauses) opts out at once, which fails safe; and only the two
confirm-card rows are checked for the kind of tap (button or list), every other row by its id alone.
"""

from __future__ import annotations

from typing import Any, Callable

import pytest

from app import audit, clock
from app.engine import consent

YES = "stop_confirm:yes"
CONFIRM_INTRO = "I have not stopped anything yet. Do you want me to stop all renewal messages to this number?"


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

    def tap(self, renewal_id: int, tap_id: str, kind: str | None = None, title: str = "") -> list[dict[str, Any]]:
        kind = kind or ("list" if ":" in tap_id else "button")
        return self._inbound(renewal_id, {"kind": kind, "id": tap_id, "text": title})

    def messages(self, renewal_id: int) -> list[dict[str, Any]]:
        return self.client.get(f"/api/sim/conversations/{renewal_id}/messages").json()

    def drive_to(self, renewal_id: int, target: str) -> None:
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
    return make_renewal()["id"]


def offer_card(renewal_id: int, *tap_ids: str, kind: str = "list") -> None:
    """Store a card the owner was sent that offers ``tap_ids`` (RR-102: a tap counts only when its id was on
    the last card). For tests that build a renewal in a later state with no messages, then tap one of its rows.
    Written straight to ``messages``, as the channel stores a sent card; the 24-hour window is not involved."""
    from app import db

    if kind == "list":
        body = {"text": "(card)", "rows": [{"id": tap_id, "title": tap_id[:24]} for tap_id in tap_ids]}
    else:
        body = {"text": "(card)", "buttons": [{"id": tap_id, "title": tap_id[:20]} for tap_id in tap_ids]}
    conn = db.connect()
    try:
        conn.execute(
            "INSERT INTO messages (renewal_id, direction, kind, category, body, answered_by, status, at)"
            " VALUES (?, 'out', ?, 'session', ?, 'system', 'sent', ?)",
            (renewal_id, "list" if kind == "list" else "buttons", db.to_json(body), clock.iso()),
        )
    finally:
        conn.close()


def row(conn: Any, renewal_id: int) -> dict[str, Any]:
    return dict(conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal_id,)).fetchone())


def actions(conn: Any, renewal_id: int, *names: str) -> list[str]:
    return [item["action"] for item in audit.list(conn, renewal_id) if not names or item["action"] in names]


def texts(messages: list[dict[str, Any]]) -> list[str]:
    return [str(item["body"].get("text", "")) for item in messages]


def is_confirm_card(message: dict[str, Any]) -> bool:
    return message["kind"] == "list" and message["body"].get("text", "").startswith(CONFIRM_INTRO)


# --------------------------------------------------------------------------
# RR-102: taps on rows that were not on the last card
# --------------------------------------------------------------------------


@pytest.mark.parametrize("tap_id", ["not_my_car", "sold", "renewed_elsewhere"])
def test_rr102_a_closure_tap_from_an_older_card_does_not_close_a_renewal_with_an_open_link(
    phone, conn, rohan, tap_id
) -> None:
    phone.drive_to(rohan, "payment_pending")
    replies = phone.tap(rohan, tap_id)                          # the reminder's Not my car; an older Remind me later row
    after = row(conn, rohan)
    assert after["state"] == "payment_pending" and after["closed_reason"] is None
    assert actions(conn, rohan, "payment_link_cancelled", "closed") == []
    (refused,) = audit.list(conn, rohan, action="unknown_tap")
    assert refused["detail"]["tap_id"] == tap_id
    assert any("is already open" in text for text in texts(replies))   # the fixed answer names the open link
    assert conn.execute("SELECT status FROM payments WHERE renewal_id = ?", (rohan,)).fetchone()[0] == "pending"


@pytest.mark.parametrize("tap_id", ["snooze:3d", "cover:no_zero_dep", "change_cover"])
def test_rr102_snooze_and_cover_taps_from_an_older_card_change_nothing_with_an_open_link(phone, conn, rohan, tap_id) -> None:
    phone.drive_to(rohan, "payment_pending")
    before = row(conn, rohan)
    phone.tap(rohan, tap_id)
    after = row(conn, rohan)
    assert after["snooze_until"] == before["snooze_until"] and after["state"] == "payment_pending"
    assert actions(conn, rohan, "snoozed") == []
    assert [item["detail"]["tap_id"] for item in audit.list(conn, rohan, action="unknown_tap")] == [tap_id]


def test_rr102_an_older_card_answers_with_the_fixed_line_while_a_link_is_open(phone, conn, rohan) -> None:
    """View policy details and Confirm and pay were on older cards: refused (unknown_tap), with the fixed line that
    names the open link, so the owner is not left without an answer and no second payment is made."""
    phone.drive_to(rohan, "payment_pending")
    (open_line,) = phone.tap(rohan, "see_options")             # only shows: it may come from any card of the chat
    assert "is already open" in open_line["body"]["text"]
    # The summary is still the owner's step (the link message offers no tap, the open line is an overlay):
    # Confirm and pay sends the same link again, and no second payment is made.
    (again,) = phone.tap(rohan, "confirm_pay")
    assert again["kind"] == "link_button"
    assert actions(conn, rohan, "unknown_tap") == []
    phone.tap(rohan, "not_my_car")                             # the reminder's: an older journey card, refused
    assert [item["detail"]["tap_id"] for item in audit.list(conn, rohan, action="unknown_tap")] == ["not_my_car"]
    assert conn.execute("SELECT COUNT(*) FROM payments WHERE renewal_id = ?", (rohan,)).fetchone()[0] == 1


@pytest.mark.parametrize("target", ["reminded", "quotes_shown", "insurer_chosen", "payment_pending"])
def test_rr102_talk_to_person_works_from_any_card(phone, conn, rohan, target) -> None:
    """PRD 4.1 rule 5 and 4.5: the owner can reach a person at any time."""
    phone.drive_to(rohan, target)
    phone.tap(rohan, "talk_to_person")
    assert row(conn, rohan)["handled_by"] == "operator" and actions(conn, rohan, "unknown_tap") == []


@pytest.mark.parametrize("target", ["quotes_shown", "insurer_chosen"])
def test_rr102_remind_later_works_from_the_reminder_card(phone, conn, rohan, target) -> None:
    """PRD 4.8 outcome 4 tells the owner to tap Remind me later on the reminder message."""
    phone.drive_to(rohan, target)
    (card,) = phone.tap(rohan, "remind_later")
    assert any(item["id"] == "snooze:3d" for item in card["body"]["rows"])
    assert actions(conn, rohan, "unknown_tap") == []


OFF_CARD = ["sold", "renewed_elsewhere", "snooze:3d", "change_cover", "cover:no_zero_dep", "see_all", "compare"]


@pytest.mark.parametrize("tap_id", OFF_CARD)
def test_rr102_a_tap_that_was_never_on_the_reminder_card_is_refused(phone, conn, rohan, tap_id) -> None:
    """The ticket's repro: the first reminder offers see_options, remind_later and not_my_car only."""
    phone.drive_to(rohan, "reminded")
    before = row(conn, rohan)
    replies = phone.tap(rohan, tap_id)
    after = row(conn, rohan)
    assert after["state"] == "engaged"          # the owner replied (the T1 mark); nothing else moved
    for key in ("closed_reason", "snooze_until", "chosen_quote_id", "opted_out_at"):
        assert after[key] == before[key], key
    assert actions(conn, rohan, "closed", "snoozed", "quotes_shown") == []
    assert [item["detail"]["tap_id"] for item in audit.list(conn, rohan, action="unknown_tap")] == [tap_id]
    assert replies and "not available" in texts(replies)[0]


@pytest.mark.parametrize("target", ["quotes_shown", "insurer_chosen"])
@pytest.mark.parametrize("tap_id", ["not_my_car", "sold", "snooze:3d"])
def test_rr102_an_older_card_tap_after_the_prices_is_refused(phone, conn, rohan, target, tap_id) -> None:
    phone.drive_to(rohan, target)
    before = row(conn, rohan)
    phone.tap(rohan, tap_id)
    after = row(conn, rohan)
    assert (after["state"], after["closed_reason"], after["snooze_until"]) == (
        before["state"], before["closed_reason"], before["snooze_until"])
    assert [item["detail"]["tap_id"] for item in audit.list(conn, rohan, action="unknown_tap")] == [tap_id]


def test_rr102_the_rows_of_the_last_card_still_act(phone, conn, rohan) -> None:
    """Remind me later, then a row of that list: on the last card, so it acts."""
    phone.drive_to(rohan, "reminded")
    phone.tap(rohan, "remind_later")
    phone.tap(rohan, "sold", kind="list")
    assert row(conn, rohan)["state"] == "closed" and actions(conn, rohan, "unknown_tap") == []


def test_rr102_a_confirm_card_row_tapped_as_a_button_is_refused(phone, conn, rohan) -> None:
    phone.drive_to(rohan, "quotes_shown")
    (card,) = phone.say(rohan, "I don't want these messages anymore")
    assert is_confirm_card(card)
    phone.tap(rohan, YES, kind="button")
    assert row(conn, rohan)["opted_out_at"] is None
    assert [item["detail"]["tap_id"] for item in audit.list(conn, rohan, action="unknown_tap")] == [YES]
    phone.tap(rohan, YES, kind="list")                          # the row as it was offered still acts
    assert row(conn, rohan)["opted_out_at"] is not None


# --------------------------------------------------------------------------
# RR-119: a mixed "stop reminders, I will renew now" message
# --------------------------------------------------------------------------

MIXED = [
    "dont send me reminders, I will renew now. what is the price?",
    "stop sending reminders, I want to renew",
    "no more messages please, I'll renew today",
]


@pytest.mark.parametrize("words", MIXED)
def test_rr119_wants_to_renew_reads_the_wish(words) -> None:
    assert consent.wants_to_renew(words) is True


@pytest.mark.parametrize(
    "words",
    ["STOP", "stop messaging me", "I do not want to renew", "I won't renew, stop", "will renewing cost more?",
     "what is the price?", "stop messages until I renew"],
)
def test_rr119_no_wish_to_renew(words) -> None:
    assert consent.wants_to_renew(words) is False


def test_rr119_a_mixed_message_stops_nothing_asks_and_still_answers(phone, conn, rohan) -> None:
    phone.drive_to(rohan, "reminded")
    replies = phone.say(rohan, MIXED[0])
    after = row(conn, rohan)
    assert after["opted_out_at"] is None and actions(conn, rohan, "opted_out") == []
    assert is_confirm_card(replies[0])
    assert actions(conn, rohan, "opt_out_confirm_offered") == ["opt_out_confirm_offered"]
    answers = replies[1:]
    assert answers, "the owner's question is answered in the same turn"
    assert all(item["answered_by"] != "system" or item["kind"] != "text" or "Messages are stopped" not in item["body"].get("text", "")
               for item in answers)
    # the journey goes on: the next tap and question are not met with the stopped line
    later = phone.tap(rohan, "see_options")
    assert not any("Messages are stopped" in text for text in texts(later))
    # and the stop is still one tap away
    phone.tap(rohan, YES, title="Yes, stop all messages")
    assert row(conn, rohan)["opted_out_at"] is not None


ELSEWHERE = [
    "stop messaging me, I will renew elsewhere",
    "unsubscribe me. I'll renew with another insurer",
    "stop texting me I am renewing with ICICI myself",
    "dont send me reminders, i will renew when i want",
    "stop sending reminders, I will renew with a different company",
    "band karo, main kahin aur se renew karunga",
    "message mat bhejo, dusri company se renew karna hai",
]


ELSEWHERE += [
    "stop messaging me, I will renew via policybazaar", "unsubscribe, I am renewing through my agent",
    "stop texting me, I'll renew from Acko", "dont send me reminders, I will renew at the bank",
    "stop messaging me, I will renew next year", "stop sending me messages, I will renew online",
    "leave me alone, I'll renew it at my local agent", "stop messaging me. I will renew it on Acko app",
    "unsubscribe me, I will renew in March", "remove my number, i will renew later",
    "stop messaging me I will renew now",            # no break between the two: read as one instruction
]


@pytest.mark.parametrize("words", ELSEWHERE)
def test_rr119_renewing_elsewhere_is_no_wish_to_renew_with_us(words) -> None:
    assert consent.wants_to_renew(words) is False


@pytest.mark.parametrize("words", ELSEWHERE + ["dont message me, I will not renew", "stop sending messages, i already renewed"])
def test_rr119_a_clear_stop_next_to_renewing_elsewhere_still_opts_out_at_once(phone, conn, rohan, words) -> None:
    phone.drive_to(rohan, "reminded")
    phone.say(rohan, words)
    assert row(conn, rohan)["opted_out_at"] is not None
    assert actions(conn, rohan, "opt_out_confirm_offered") == []


PLAIN_WISH = MIXED + [
    "stop reminders, I'll renew today. price?", "dont send me reminders. I will renew now",
    "stop sending reminders, I will renew with you",
]


@pytest.mark.parametrize("words", PLAIN_WISH)
def test_rr119_a_plain_wish_to_renew_gets_the_card_and_the_price_card_in_code(phone, conn, rohan, words) -> None:
    """The reply does not depend on how the assistant reads the stop clause: the standard price card follows
    the confirm card, built in code (R-1 allows typed text to bring up the price card)."""
    phone.drive_to(rohan, "reminded")
    replies = phone.say(rohan, words)
    assert row(conn, rohan)["opted_out_at"] is None
    assert is_confirm_card(replies[0])
    assert any(row_["id"].startswith("choose:") for item in replies[1:] for row_ in item["body"].get("rows", []))
    assert not any("I have not stopped anything" in text or "didn't follow" in text for text in texts(replies[1:]))
    assert all(item["answered_by"] == "system" for item in replies)
    assert actions(conn, rohan, "handoff_raised") == []


@pytest.mark.parametrize("words", ["STOP", "stop messaging me now", "dont send me reminders"])
def test_rr119_a_plain_stop_still_opts_out_at_once(phone, conn, rohan, words) -> None:
    phone.drive_to(rohan, "reminded")
    phone.say(rohan, words)
    assert row(conn, rohan)["opted_out_at"] is not None



# --------------------------------------------------------------------------
# RR-128: STOP for now on a closed renewal
# --------------------------------------------------------------------------


def test_rr128_stop_for_now_on_a_closed_renewal_is_asked_about_not_swallowed(phone, conn, rohan) -> None:
    phone.drive_to(rohan, "reminded")
    phone.tap(rohan, "remind_later")
    phone.tap(rohan, "sold", kind="list")           # the row is on the Remind me later list (RR-102)
    assert row(conn, rohan)["state"] == "closed"
    (card,) = phone.say(rohan, "STOP for now, message me next week")
    assert is_confirm_card(card)
    assert "DL3C" not in card["body"]["text"] and "Dec" not in card["body"]["text"]   # no policy details
    assert row(conn, rohan)["opted_out_at"] is None
    phone.tap(rohan, YES, title="Yes, stop all messages")
    assert row(conn, rohan)["opted_out_at"] is not None


@pytest.mark.parametrize("words", ["STOP for now, message me next week", "stop for a while", "Please stop for now"])
def test_rr128_starts_with_stop(words) -> None:
    assert consent.starts_with_stop(words) is True and consent.wants_a_break(words) is True


def test_rr128_another_break_on_a_closed_renewal_keeps_the_closed_line(phone, conn, rohan) -> None:
    phone.drive_to(rohan, "reminded")
    phone.tap(rohan, "remind_later")
    phone.tap(rohan, "sold", kind="list")           # the row is on the Remind me later list (RR-102)
    (line,) = phone.say(rohan, "not today")
    assert line["body"]["text"].startswith("This renewal is closed")


def test_rr128_a_plain_stop_on_a_closed_renewal_is_still_honoured(phone, conn, rohan) -> None:
    phone.drive_to(rohan, "reminded")
    phone.tap(rohan, "remind_later")
    phone.tap(rohan, "sold", kind="list")           # the row is on the Remind me later list (RR-102)
    phone.say(rohan, "STOP")
    assert row(conn, rohan)["opted_out_at"] is not None


# --------------------------------------------------------------------------
# RR-103: the eight phrases PRD 4.8 listed as unclear are clear instructions (founder decision: the PRD follows
# the code). Each opts the owner out at once; a wrong opt-out is undone by START.
# --------------------------------------------------------------------------

EIGHT = [
    "stop ?", "remove my number ?", "Unsubscribe?", "Stop sending messages?", "band karo kya?",
    "stop messaging me before I report you", "don't message me unless I ask", "do not contact me until I say so",
]


@pytest.mark.parametrize("words", EIGHT)
def test_rr103_the_eight_phrases_are_a_clear_stop(words) -> None:
    assert consent.opt_out_intent(words) == "stop"


@pytest.mark.parametrize("words", EIGHT)
def test_rr103_the_eight_phrases_opt_out_at_once_without_the_card(phone, conn, rohan, words) -> None:
    phone.drive_to(rohan, "reminded")
    replies = phone.say(rohan, words)
    assert row(conn, rohan)["opted_out_at"] is not None
    assert actions(conn, rohan, "opted_out", "opt_out_confirm_offered") == ["opted_out"]
    assert not any(is_confirm_card(item) for item in replies)


@pytest.mark.parametrize("words", ["Unsubscribe? No, I want to keep them", "Unsubscribe me? Why would I?"])
def test_rr103_an_instruction_the_message_takes_back_is_still_no_opt_out(words) -> None:
    assert consent.opt_out_intent(words) is None


# --------------------------------------------------------------------------
# RR-106: an opted-out owner who asks for a person gets a console-only handoff and the one stopped line
# --------------------------------------------------------------------------

OPTED_OUT_REASON = "owner is opted out and asked for a person"


def opted_out(phone: Phone, conn: Any, renewal_id: int) -> None:
    phone.drive_to(renewal_id, "reminded")
    phone.say(renewal_id, "STOP")
    assert row(conn, renewal_id)["opted_out_at"] is not None


def channel_sends(conn: Any, renewal_id: int) -> int:
    return conn.execute("SELECT COUNT(*) FROM messages WHERE renewal_id = ? AND direction = 'out'", (renewal_id,)).fetchone()[0]


def test_rr106_a_request_for_a_person_raises_a_console_only_handoff(phone, conn, client, rohan) -> None:
    opted_out(phone, conn, rohan)
    stopped_before = [item for item in phone.messages(rohan) if item["direction"] == "out"]
    sent_before = channel_sends(conn, rohan)
    replies = phone.say(rohan, "talk to a person")
    assert [item["body"]["text"] for item in replies] == [
        "Messages are stopped for this number. To start them again, reply START or contact Demo Motors Dwarka (sample dealer)."
    ]
    assert channel_sends(conn, rohan) == sent_before + 1           # the stopped line and nothing else
    assert actions(conn, rohan, "send_refused") == []              # the handoff message is not even attempted
    after = row(conn, rohan)
    assert after["handled_by"] == "operator" and after["handoff_reason"] == OPTED_OUT_REASON
    assert after["opted_out_at"] is not None
    (raised,) = audit.list(conn, rohan, action="handoff_raised")
    assert raised["detail"]["reason"] == OPTED_OUT_REASON
    assert stopped_before  # the opt-out confirmation was sent earlier
    queue = client.get("/api/console/summary").json()["needs_person"]
    assert [(item["renewal_id"], item["reason"]) for item in queue] == [(rohan, OPTED_OUT_REASON)]


def test_rr106_a_repeat_request_raises_no_second_handoff(phone, conn, rohan) -> None:
    opted_out(phone, conn, rohan)
    phone.say(rohan, "talk to a person")
    (again,) = phone.say(rohan, "call me")
    assert again["body"]["text"].startswith("Messages are stopped for this number.")
    assert actions(conn, rohan, "handoff_raised") == ["handoff_raised"]


@pytest.mark.parametrize("words", ["hello", "what is the price?", "Are you a real person?"])
def test_rr106_ordinary_text_raises_no_handoff(phone, conn, rohan, words) -> None:
    opted_out(phone, conn, rohan)
    phone.say(rohan, words)
    assert actions(conn, rohan, "handoff_raised") == [] and row(conn, rohan)["handled_by"] == "assistant"


def test_rr106_start_still_restores_the_messages(phone, conn, rohan) -> None:
    opted_out(phone, conn, rohan)
    phone.say(rohan, "talk to a person")
    (done,) = phone.say(rohan, "START")
    assert done["body"]["text"].startswith("Done. Renewal messages are on again for this number.")
    assert row(conn, rohan)["opted_out_at"] is None
    assert actions(conn, rohan, "opted_in") == ["opted_in"]


def test_rr119_on_a_closed_renewal_a_stop_with_a_wish_to_renew_still_opts_out(phone, conn, rohan) -> None:
    """A closed renewal cannot be renewed, so the wish is moot and the clear stop acts at once."""
    phone.drive_to(rohan, "reminded")
    phone.tap(rohan, "not_my_car")
    phone.say(rohan, "stop messaging me, I will renew now")
    assert row(conn, rohan)["opted_out_at"] is not None
    assert actions(conn, rohan, "opt_out_confirm_offered") == []


@pytest.mark.parametrize("target", ["payment_pending"])
def test_rr119_with_a_link_out_a_stop_with_a_wish_to_renew_still_opts_out(phone, conn, rohan, target) -> None:
    phone.drive_to(rohan, target)
    phone.say(rohan, "stop messaging me, I will renew now")
    assert row(conn, rohan)["opted_out_at"] is not None


# --------------------------------------------------------------------------
# RR-106: the Talk to a person tap of an opted-out owner
# --------------------------------------------------------------------------


def test_rr106_the_talk_to_a_person_tap_raises_the_same_console_only_handoff(phone, conn, rohan) -> None:
    opted_out(phone, conn, rohan)
    sent_before = channel_sends(conn, rohan)
    (line,) = phone.tap(rohan, "talk_to_person")
    assert line["body"]["text"].startswith("Messages are stopped for this number.")
    assert channel_sends(conn, rohan) == sent_before + 1
    after = row(conn, rohan)
    assert after["handled_by"] == "operator" and after["handoff_reason"] == OPTED_OUT_REASON
    phone.tap(rohan, "talk_to_person")
    assert actions(conn, rohan, "handoff_raised") == ["handoff_raised"]


def test_rr106_another_tap_of_an_opted_out_owner_raises_nothing(phone, conn, rohan) -> None:
    opted_out(phone, conn, rohan)
    phone.tap(rohan, "see_options")
    assert actions(conn, rohan, "handoff_raised") == []



# --------------------------------------------------------------------------
# RR-102 gate, round 4: a refusal, the confirm card and the Remind me later list do not replace the card the
# owner is on. Their own rows count, and so does the card under them.
# --------------------------------------------------------------------------

UNCLEAR = "I don't want these messages anymore"


def confirm_and_pay_works(phone: Phone, conn: Any, rohan: int) -> None:
    (link,) = phone.tap(rohan, "confirm_pay")
    assert link["kind"] == "link_button" and row(conn, rohan)["state"] == "payment_pending"


def test_rr102_after_a_stray_tap_the_summary_still_confirms(phone, conn, rohan) -> None:
    phone.drive_to(rohan, "insurer_chosen")
    phone.tap(rohan, "sold")                                    # refused, as it should be
    assert actions(conn, rohan, "unknown_tap") == ["unknown_tap"]
    confirm_and_pay_works(phone, conn, rohan)


def test_rr102_after_remind_me_later_the_summary_still_confirms(phone, conn, rohan) -> None:
    phone.drive_to(rohan, "insurer_chosen")
    phone.tap(rohan, "remind_later")
    confirm_and_pay_works(phone, conn, rohan)


@pytest.mark.parametrize("words", [UNCLEAR, "dont send me reminders, I will renew now. what is the price?"])
def test_rr102_after_the_confirm_card_and_no_the_summary_still_confirms(phone, conn, rohan, words) -> None:
    phone.drive_to(rohan, "insurer_chosen")
    replies = phone.say(rohan, words)
    assert is_confirm_card(replies[0])
    (kept,) = phone.tap(rohan, "stop_confirm:no", title="No, keep them")
    assert "You will keep getting renewal messages" in kept["body"]["text"]
    confirm_and_pay_works(phone, conn, rohan)


@pytest.mark.parametrize("first", ["sold", "confirm"])
def test_rr102_after_a_stray_tap_or_the_confirm_card_not_my_car_still_closes(phone, conn, rohan, first) -> None:
    phone.drive_to(rohan, "reminded")
    if first == "sold":
        phone.tap(rohan, "sold")
    else:
        phone.say(rohan, UNCLEAR)
        phone.tap(rohan, "stop_confirm:no", title="No, keep them")
    phone.tap(rohan, "not_my_car")
    assert row(conn, rohan)["state"] == "closed" and row(conn, rohan)["closed_reason"] == "not_my_car"


@pytest.mark.parametrize("first", ["snooze:3d", "confirm"])
def test_rr102_after_a_stray_tap_or_the_confirm_card_change_cover_still_answers(phone, conn, rohan, first) -> None:
    phone.drive_to(rohan, "quotes_shown")
    if first == "confirm":
        phone.say(rohan, UNCLEAR)
        phone.tap(rohan, "stop_confirm:no", title="No, keep them")
    else:
        phone.tap(rohan, first)
    before = len(actions(conn, rohan, "unknown_tap"))
    replies = phone.tap(rohan, "change_cover")
    assert len(actions(conn, rohan, "unknown_tap")) == before
    assert any(item["id"].startswith("cover:") for message in replies for item in message["body"].get("rows", []) + message["body"].get("buttons", []))


def test_rr102_a_new_journey_card_still_replaces_the_old_one(phone, conn, rohan) -> None:
    """The overlay rule does not bring back older journey cards: after the prices card, Not my car (reminder) stays refused."""
    phone.drive_to(rohan, "quotes_shown")
    phone.tap(rohan, "remind_later")
    phone.tap(rohan, "not_my_car")
    assert row(conn, rohan)["state"] == "quotes_shown"
    assert [item["detail"]["tap_id"] for item in audit.list(conn, rohan, action="unknown_tap")] == ["not_my_car"]


# --------------------------------------------------------------------------
# RR-119 gate, round 4: every other clause must be the stop, the wish, a price question or a filler word
# --------------------------------------------------------------------------

OTHER_CLAUSE = [
    "stop messaging me. I will renew. Acko is cheaper",
    "stop messaging me. I will renew. on acko",
    "unsubscribe. I will renew now. through policybazaar",
    "stop messaging me, I will renew now, on policybazaar",
    "stop messaging me, I will renew now!! from my agent",
    "stop messaging me, I will renew. my brother will do it",
    "stop msgs, I will renew now, just not with you",
]


@pytest.mark.parametrize("words", OTHER_CLAUSE)
def test_rr119_another_clause_that_names_someone_else_keeps_the_stop(phone, conn, rohan, words) -> None:
    assert consent.wants_to_renew(words) is False
    phone.drive_to(rohan, "reminded")
    phone.say(rohan, words)
    assert row(conn, rohan)["opted_out_at"] is not None
    assert actions(conn, rohan, "opt_out_confirm_offered", "quotes_shown") == []


@pytest.mark.parametrize("words", [
    "stop sending messages, I want to renew", "unsubscribe, I'll renew with you", "band karo, renew karna hai",
    "dont send me reminders, I will renew now. what is the price?", "stop reminders, I'll renew today. price?",
    "stop messaging me, I am renewing",
])
def test_rr119_a_plain_wish_with_the_stop_and_a_price_question_still_asks(words) -> None:
    assert consent.wants_to_renew(words) is True


# --------------------------------------------------------------------------
# RR-119 gate, round 5: the stop clause must be the stop and nothing else
# --------------------------------------------------------------------------

STOP_CLAUSE_NAMES_MORE = [
    "stop messaging me cuz acko is cheaper, i will renew",
    "stop messaging me because policybazaar is cheaper, I will renew now",
    "stop messaging me and use acko, I will renew",
    "stop messaging me my brother will renew it, I will renew now",
    "stop messaging me. i will renew now. what is the price. stop messaging me via acko",
    "stop sending messages to my agent, I will renew now",
    "stop messaging me i will ask my agent, i will renew now",
]


@pytest.mark.parametrize("words", STOP_CLAUSE_NAMES_MORE)
def test_rr119_a_stop_clause_that_says_more_keeps_the_stop(phone, conn, rohan, words) -> None:
    assert consent.wants_to_renew(words) is False
    phone.drive_to(rohan, "reminded")
    phone.say(rohan, words)
    assert row(conn, rohan)["opted_out_at"] is not None
    assert actions(conn, rohan, "opt_out_confirm_offered", "quotes_shown") == []


@pytest.mark.parametrize("words", [
    "stop sending messages, I want to renew", "please stop messaging me now, I will renew",
    "dont send me reminders, I will renew now", "no more messages please, I'll renew today", "stop msgs, I will renew",
    "band karo, renew karna hai", "message mat bhejo, renew karna hai", "unsubscribe me, I'll renew with you",
])
def test_rr119_a_plain_stop_clause_with_a_plain_wish_still_asks(words) -> None:
    assert consent.wants_to_renew(words) is True


# --------------------------------------------------------------------------
# RR-119 review: the reminder part of a mixed stop is honoured in code, also when the owner had a snooze set
# --------------------------------------------------------------------------

MIXED_STOPS = ["dont send me reminders, I will renew now. what is the price?", "stop sending me reminders. I will renew now"]


def reminders_sent_after(conn: Any, renewal_id: int, days: int = 40) -> list[str]:
    from datetime import timedelta

    from app.scheduler import tick

    before = conn.execute("SELECT COUNT(*) FROM messages WHERE renewal_id = ? AND template_name LIKE 'renewal_%'",
                          (renewal_id,)).fetchone()[0]
    moment = clock.now()
    for _ in range(days * 4):
        moment += timedelta(hours=6)
        clock.set_fixed(moment)
        tick()
    rows = conn.execute("SELECT template_name FROM messages WHERE renewal_id = ? AND template_name LIKE 'renewal_%'"
                        " ORDER BY id", (renewal_id,)).fetchall()
    return [row[0] for row in rows][before:]


@pytest.mark.parametrize("target", ["reminded", "quotes_shown"])
@pytest.mark.parametrize("words", MIXED_STOPS)
def test_rr119_a_mixed_stop_after_a_snooze_sends_no_more_reminders(phone, conn, rohan, target, words) -> None:
    phone.drive_to(rohan, target)
    phone.tap(rohan, "remind_later")
    phone.tap(rohan, "snooze:3d", kind="list")
    assert row(conn, rohan)["snooze_until"] is not None
    replies = phone.say(rohan, words)
    assert is_confirm_card(replies[0]) and row(conn, rohan)["opted_out_at"] is None
    after = row(conn, rohan)
    assert after["snooze_until"] is None                         # the asked-for reminder is cancelled
    (cleared,) = audit.list(conn, rohan, action="snooze_cleared")
    assert cleared["actor"] == "owner"
    assert reminders_sent_after(conn, rohan) == []


@pytest.mark.parametrize("words", MIXED_STOPS)
def test_rr119_a_mixed_stop_without_a_snooze_sends_no_more_reminders(phone, conn, rohan, words) -> None:
    phone.drive_to(rohan, "reminded")
    phone.say(rohan, words)
    assert row(conn, rohan)["opted_out_at"] is None
    assert reminders_sent_after(conn, rohan) == []
