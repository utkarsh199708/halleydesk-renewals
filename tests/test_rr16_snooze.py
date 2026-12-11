"""RR-16: the three choices under "Remind me later" (PRD 4.9, FR-5): 3 days, 7 days, a day before it ends.

Each choice stores the moment the reminder gate holds sends until; the scheduler then sends the one
reminder the owner asked for. Taps never reach the assistant. No key, no network.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from app import audit, clock
from app.channel.limits import validate
from app.channel.templates import format_date
from app.engine import cards_more, handlers_more, registry, reminders
from app.engine.conversation import handle_inbound
from app.engine.reminders import send_reminder
from app.models import AssistantReply, InboundMessage
from app.scheduler import tick


def at(day: int, hour: int, minute: int = 0, month: int = 11) -> datetime:
    return datetime(2026, month, day, hour, minute, tzinfo=clock.IST)


def ends_in(days: int) -> dict:
    expiry = clock.today() + timedelta(days=days)
    return {"expiry_date": expiry.isoformat(), "start_date": (expiry - timedelta(days=364)).isoformat()}


def row(conn, renewal_id: int) -> dict:
    return dict(conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal_id,)).fetchone())


from tests.test_rr_engine_bugs_optout import offer_card  # RR-102: the list must be the last card


def tap(tap_id: str) -> InboundMessage:
    return InboundMessage(kind="button", id=tap_id, text="")


def row_ids(messages: list[dict]) -> list[str]:
    return [item["id"] for message in messages for item in message["body"].get("rows", [])]


class Stub:
    def __init__(self) -> None:
        self.calls = 0

    async def reply(self, ctx) -> AssistantReply:
        self.calls += 1
        return AssistantReply(text="Here is what I can tell you.", answered_by="simulated")


# ------------------------------------------------------------------ the list


def test_the_three_choices_are_registered() -> None:
    import app.engine  # noqa: F401

    for tap_id in ("snooze:3d", "snooze:7d", "snooze:day_before"):
        assert registry.is_registered(tap_id), tap_id
    assert [choice["id"] for choice in handlers_more.SNOOZE_CHOICES] == ["snooze:3d", "snooze:7d", "snooze:day_before"]


async def test_remind_me_later_offers_three_snooze_choices(conn, make_renewal) -> None:
    renewal_id = make_renewal()["id"]  # the policy ends on 25 Dec 2026
    send_reminder(renewal_id, "operator")
    stub = Stub()
    sent = await handle_inbound(renewal_id, tap("remind_later"), assistant=stub)
    assert len(sent) == 1 and sent[0]["kind"] == "list"
    assert [(item["id"], item["title"]) for item in sent[0]["body"]["rows"]] == [
        ("snooze:3d", "Remind me in 3 days"),
        ("snooze:7d", "Remind me in 7 days"),
        ("snooze:day_before", "A day before it ends"),
        ("renewed_elsewhere", "I already renewed"),
        ("sold", "I sold the car"),
        ("stop_reminders", "Stop reminders"),
    ]
    assert stub.calls == 0 and row(conn, renewal_id)["snooze_until"] is None  # nothing changes until a row is tapped


@pytest.mark.parametrize("days_left, snoozes", [
    (30, ["snooze:3d", "snooze:7d", "snooze:day_before"]),
    (7, ["snooze:3d", "snooze:7d", "snooze:day_before"]),   # 7 days lands on the end date itself, before midnight
    (6, ["snooze:3d", "snooze:day_before"]),                # 7 days would come the day after the policy ends
    (3, ["snooze:3d", "snooze:day_before"]),                # 3 days lands on the end date itself
    (2, ["snooze:day_before"]),                             # both would come after the end; the day before is tomorrow
    (1, []),                                                # the day before is today, and its 10:00 has passed
    (0, []),
    (-3, ["snooze:3d", "snooze:7d"]),                       # already ended: there is no end left to stay ahead of
])
async def test_a_snooze_is_offered_only_when_it_comes_before_the_policy_ends(conn, make_renewal, days_left, snoozes) -> None:
    """While the policy runs, a reminder that would come after it has ended is not on the list."""
    renewal_id = make_renewal(state="reminded", reminders_sent=1, policy=ends_in(days_left))["id"]
    offer_card(renewal_id, "remind_later", "talk_to_person", kind="buttons")  # RR-140: the reminder card was sent
    clock.set_fixed(at(25, 10, 30))
    sent = await handle_inbound(renewal_id, tap("remind_later"), assistant=Stub())
    assert len(sent) == 1 and sent[0]["kind"] == "list"
    assert sent[0]["body"]["text"] == "No problem. What would you like to do?"
    assert row_ids(sent) == [*snoozes, "renewed_elsewhere", "sold", "stop_reminders"]


@pytest.mark.parametrize("tap_id, days_left, left", [
    ("snooze:7d", 6, ["snooze:3d", "snooze:day_before"]),
    ("snooze:3d", 2, ["snooze:day_before"]),
    ("snooze:7d", 1, []),
])
async def test_a_tap_on_a_snooze_that_would_come_after_the_end_changes_nothing(conn, make_renewal, tap_id, days_left, left) -> None:
    """An older list is still on the owner's screen. The tap stores nothing; the list comes up again with what is left."""
    renewal_id = make_renewal(state="reminded", reminders_sent=1, policy=ends_in(days_left))["id"]
    ends = format_date(clock.today() + timedelta(days=days_left))
    clock.set_fixed(at(25, 10, 30))
    offer_card(renewal_id, "snooze:3d", "snooze:7d", "snooze:day_before")  # the list was sent
    sent = await handle_inbound(renewal_id, tap(tap_id), assistant=Stub())
    assert len(sent) == 1 and sent[0]["kind"] == "list"
    assert sent[0]["body"]["text"] == (
        f"That reminder would come after your policy ends on {ends}. What would you like to do?"
    )
    assert row_ids(sent) == [*left, "renewed_elsewhere", "sold", "stop_reminders"]
    assert row(conn, renewal_id)["snooze_until"] is None
    assert audit.list(conn, renewal_id, action="snoozed") == []


@pytest.mark.parametrize("days_left, named", [(30, True), (2, True), (1, False), (0, False), (-3, True)])
async def test_the_break_reply_names_remind_me_later_only_when_a_snooze_is_on_offer(conn, make_renewal, days_left, named) -> None:
    """"Pause the reminders" gets the fixed reply. It points to Remind me later only when that list has a snooze to give."""
    renewal_id = make_renewal(state="reminded", reminders_sent=1, policy=ends_in(days_left))["id"]
    clock.set_fixed(at(25, 10, 30))
    stub = Stub()
    sent = await handle_inbound(renewal_id, InboundMessage(kind="text", text="pause the reminders"), assistant=stub)
    assert len(sent) == 1 and stub.calls == 0
    assert "nothing has changed" in sent[0]["body"]["text"] and "reply STOP" in sent[0]["body"]["text"]
    assert ("tap Remind me later" in sent[0]["body"]["text"]) is named
    assert row(conn, renewal_id)["snooze_until"] is None


async def test_a_snooze_that_lands_on_the_end_date_is_stored(conn, make_renewal) -> None:
    renewal_id = make_renewal(state="reminded", reminders_sent=1, policy=ends_in(3))["id"]  # ends on 28 Nov
    clock.set_fixed(at(25, 14, 30))
    offer_card(renewal_id, "snooze:3d", "snooze:7d", "snooze:day_before")  # the list was sent
    sent = await handle_inbound(renewal_id, tap("snooze:3d"), assistant=Stub())
    assert sent[0]["body"]["text"] == (
        "Okay, I will remind you again on 28 Nov 2026. Your policy on DL3CAB1234 still ends on 28 Nov 2026."
    )
    assert row(conn, renewal_id)["snooze_until"] == clock.iso(at(28, 10, 0))


def test_the_list_passes_the_channel_limits_in_both_languages() -> None:
    for lang in ("en", "hinglish"):
        (full,) = cards_more.remind_later_card(lang)
        validate(full)
        assert [item.id for item in full.rows][:3] == ["snooze:3d", "snooze:7d", "snooze:day_before"]
        for intro, params in (("remind.ask_again", {}), ("remind.ask_after_end", {"expiry": "27 Nov 2026"})):
            (short,) = cards_more.remind_later_card(lang, offered=["snooze:3d"], intro=intro, **params)
            validate(short)
            assert [item.id for item in short.rows] == ["snooze:3d", "renewed_elsewhere", "sold", "stop_reminders"]
        (none,) = cards_more.remind_later_card(lang, offered=[])
        validate(none)
        assert [item.id for item in none.rows] == ["renewed_elsewhere", "sold", "stop_reminders"]
    hinglish = cards_more.remind_later_card("hinglish")[0]
    assert [item.title for item in hinglish.rows][:3] == [
        "3 din baad yaad dilayein", "7 din baad yaad dilayein", "Khatam se 1 din pehle",
    ]


# ------------------------------------------------------------------ the three choices


@pytest.mark.parametrize("tap_id, days, until, said", [
    ("snooze:3d", 3, at(28, 10, 0), "28 Nov 2026"),             # tapped at 14:30: the day, at the schedule's 10:00
    ("snooze:7d", 7, at(2, 10, 0, month=12), "2 Dec 2026"),
])
async def test_a_number_of_days_stores_that_moment(conn, make_renewal, tap_id, days, until, said) -> None:
    renewal_id = make_renewal(state="reminded", reminders_sent=1)["id"]
    clock.set_fixed(at(25, 14, 30))
    offer_card(renewal_id, "snooze:3d", "snooze:7d", "snooze:day_before")  # the list was sent
    sent = await handle_inbound(renewal_id, tap(tap_id), assistant=Stub())
    assert len(sent) == 1
    assert sent[0]["body"]["text"] == (
        f"Okay, I will remind you again on {said}. Your policy on DL3CAB1234 still ends on 25 Dec 2026."
    )
    assert row(conn, renewal_id)["snooze_until"] == clock.iso(until)
    (snoozed,) = audit.list(conn, renewal_id, action="snoozed")
    assert snoozed["actor"] == "owner"
    assert snoozed["detail"] == {"until": clock.iso(until), "days": days, "choice": tap_id.split(":")[1]}

    ok, why = reminders.can_send(row(conn, renewal_id), clock.now())
    assert ok is False and "reminded later" in why and said in why


async def test_a_snooze_tapped_late_at_night_does_not_come_back_late_at_night(conn, make_renewal) -> None:
    """Quiet hours are off (the demo's default). "Remind me in 3 days" tapped at ten to midnight is a reminder on
    the third day at the schedule's time of day, not at ten to midnight."""
    renewal_id = make_renewal(state="reminded", reminders_sent=1, last_reminder_at=clock.iso(at(25, 10)))["id"]
    clock.set_fixed(at(25, 23, 50))
    offer_card(renewal_id, "snooze:3d", "snooze:7d", "snooze:day_before")  # the list was sent
    await handle_inbound(renewal_id, tap("snooze:3d"), assistant=Stub())
    assert row(conn, renewal_id)["snooze_until"] == clock.iso(at(28, 10, 0))

    moment, sent_at = at(26, 0, 0), []
    while moment <= at(30, 0, 0):
        clock.set_fixed(moment)
        sent_at += [moment.strftime("%d %b %H:%M") for _ in tick().sent]
        moment += timedelta(minutes=30)
    assert sent_at == ["28 Nov 10:00"]


async def test_a_day_before_it_ends_stores_the_morning_of_that_day(conn, make_renewal) -> None:
    renewal_id = make_renewal(state="reminded", reminders_sent=1)["id"]  # the policy ends on 25 Dec 2026
    clock.set_fixed(at(25, 21, 45))
    offer_card(renewal_id, "snooze:3d", "snooze:7d", "snooze:day_before")  # the list was sent
    sent = await handle_inbound(renewal_id, tap("snooze:day_before"), assistant=Stub())
    assert len(sent) == 1
    assert sent[0]["body"]["text"] == (
        "Okay, I will remind you again on 24 Dec 2026. Your policy on DL3CAB1234 still ends on 25 Dec 2026."
    )
    until = at(24, 10, 0, month=12)  # the schedule's own time of day, not a quarter to ten at night
    assert row(conn, renewal_id)["snooze_until"] == clock.iso(until)
    (snoozed,) = audit.list(conn, renewal_id, action="snoozed")
    assert snoozed["detail"] == {"until": clock.iso(until), "choice": "day_before"}


async def test_a_tap_on_a_day_before_that_has_passed_changes_nothing(conn, make_renewal) -> None:
    """An old list is still on the owner's screen. The tap stores nothing and brings the list up again
    without that row."""
    renewal_id = make_renewal(state="reminded", reminders_sent=1, policy=ends_in(1))["id"]
    clock.set_fixed(at(25, 10, 30))
    offer_card(renewal_id, "snooze:3d", "snooze:7d", "snooze:day_before")  # the list was sent
    sent = await handle_inbound(renewal_id, tap("snooze:day_before"), assistant=Stub())
    assert len(sent) == 1 and sent[0]["kind"] == "list"
    assert sent[0]["body"]["text"] == "That reminder date has already passed. What would you like to do?"
    assert row_ids(sent) == ["renewed_elsewhere", "sold", "stop_reminders"]  # the policy ends tomorrow: no snooze is left
    assert row(conn, renewal_id)["snooze_until"] is None
    assert audit.list(conn, renewal_id, action="snoozed") == []


async def test_a_snooze_on_a_policy_that_has_ended_says_so(conn, make_renewal) -> None:
    renewal_id = make_renewal(state="reminded", reminders_sent=1, policy=ends_in(-3))["id"]
    offer_card(renewal_id, "snooze:3d", "snooze:7d", "snooze:day_before")  # the list was sent
    sent = await handle_inbound(renewal_id, tap("snooze:7d"), assistant=Stub())
    assert sent[0]["body"]["text"] == (
        "Okay, I will remind you again on 2 Dec 2026. Your policy on DL3CAB1234 ended on 22 Nov 2026."
    )


@pytest.mark.parametrize("tap_id", ["snooze:3d", "snooze:7d", "snooze:day_before"])
@pytest.mark.parametrize("state", ["payment_pending", "issued", "closed"])
async def test_no_snooze_once_the_owner_is_paying_or_done(conn, make_renewal, tap_id, state) -> None:
    renewal_id = make_renewal(state=state, reminders_sent=1)["id"]
    await handle_inbound(renewal_id, tap(tap_id), assistant=Stub())
    assert row(conn, renewal_id)["snooze_until"] is None
    assert audit.list(conn, renewal_id, action="snoozed") == []


async def test_the_choices_follow_the_owners_language(conn, make_renewal) -> None:
    renewal_id = make_renewal(state="reminded", reminders_sent=1, language="hinglish")["id"]
    offer_card(renewal_id, "remind_later", "talk_to_person", kind="buttons")  # RR-140: the reminder card was sent
    listed = await handle_inbound(renewal_id, tap("remind_later"), assistant=Stub())
    assert [item["title"] for item in listed[0]["body"]["rows"]][:3] == [
        "3 din baad yaad dilayein", "7 din baad yaad dilayein", "Khatam se 1 din pehle",
    ]
    done = await handle_inbound(renewal_id, tap("snooze:day_before"), assistant=Stub())
    assert "24 Dec 2026 ko dobara yaad dilaungi" in done[0]["body"]["text"]


# ------------------------------------------------------------------ with the scheduler


async def test_the_scheduler_sends_the_reminder_the_owner_asked_for(conn, make_renewal) -> None:
    """The owner asks for a reminder a day before the end. The steps in between are not sent; the one reminder
    goes out on 24 Dec at 10:00; after it the schedule stays stopped, because the owner has replied."""
    renewal_id = make_renewal()["id"]
    assert tick().sent == [(renewal_id, 1)]
    clock.set_fixed(at(25, 12, 0))
    await handle_inbound(renewal_id, tap("remind_later"), assistant=Stub())
    await handle_inbound(renewal_id, tap("snooze:day_before"), assistant=Stub())

    moment, sent_at = at(26, 10), []
    while moment <= at(31, 10, month=12):
        clock.set_fixed(moment)
        sent_at += [(moment.strftime("%d %b %H:%M"), step) for _, step in tick().sent]
        moment += timedelta(hours=6)
    assert sent_at == [("24 Dec 10:00", 2)]
    after = row(conn, renewal_id)
    assert after["snooze_until"] is None and after["reminders_sent"] == 2 and after["state"] == "engaged"
