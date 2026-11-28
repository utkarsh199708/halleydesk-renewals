"""F25 engine bugs: taps from older cards, a mixed stop-and-renew message, the first reminder, STOP on a
closed renewal (RR-102, RR-119, RR-124, RR-128).

RR-102: while a payment link is open, a tap that would close the renewal (and cancel the link), snooze it or
re-price it counts only when it was on the last card sent. The reminder's Not my car no longer closes a
renewal at payment_pending. A confirm-card row tapped as a button is refused (finding 8).

RR-119: "dont send me reminders, I will renew now. what is the price?" says two things. Nothing is stopped
on it: the confirm card asks about the stop, and the owner's question is still answered in the same turn. A
plain STOP, and a clear stop with no wish to renew, still opt out at once.

RR-124: the first reminder states the end date once, with the days left.

RR-128: on a closed renewal "STOP for now, message me next week" is no longer swallowed by the closed line: the
owner gets the confirm card (no policy details), and only the tap acts. A plain STOP is still honoured.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Callable

import pytest

from app import audit, clock
from app.channel import templates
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


def test_rr102_read_only_and_any_time_taps_still_answer_from_an_older_card(phone, conn, rohan) -> None:
    """View policy details says the link is open, Confirm and pay sends the same link again, Talk to a person
    works at any time (PRD 4.1 rule 5)."""
    phone.drive_to(rohan, "payment_pending")
    (open_line,) = phone.tap(rohan, "see_options")
    assert "is already open" in open_line["body"]["text"]
    (again,) = phone.tap(rohan, "confirm_pay")
    assert again["kind"] == "link_button"
    assert actions(conn, rohan, "unknown_tap") == []
    phone.tap(rohan, "talk_to_person")
    assert row(conn, rohan)["handled_by"] == "operator"


def test_rr102_a_closure_tap_before_the_payment_step_still_closes(phone, conn, rohan) -> None:
    """Before a link is out the older cards still act (the seeded history and PRD 4.8 outcome 4 rely on it)."""
    phone.drive_to(rohan, "reminded")
    phone.tap(rohan, "not_my_car")
    assert row(conn, rohan)["state"] == "closed"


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
# RR-124: the first reminder states the end date once
# --------------------------------------------------------------------------


def test_rr124_the_first_reminder_states_the_end_date_once(make_renewal) -> None:
    renewal = make_renewal()
    text = templates.render("renewal_first", renewal).text
    expiry = templates.format_date(date.fromisoformat(str(renewal["expiry_date"])[:10]))
    assert text.count(expiry) == 1, text
    assert "in 30 days" in text
    assert "expires on" not in text and "cover ends on that date" not in text


# --------------------------------------------------------------------------
# RR-128: STOP for now on a closed renewal
# --------------------------------------------------------------------------


def test_rr128_stop_for_now_on_a_closed_renewal_is_asked_about_not_swallowed(phone, conn, rohan) -> None:
    phone.drive_to(rohan, "reminded")
    phone.tap(rohan, "sold")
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
    phone.tap(rohan, "sold")
    (line,) = phone.say(rohan, "not today")
    assert line["body"]["text"].startswith("This renewal is closed")


def test_rr128_a_plain_stop_on_a_closed_renewal_is_still_honoured(phone, conn, rohan) -> None:
    phone.drive_to(rohan, "reminded")
    phone.tap(rohan, "sold")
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
