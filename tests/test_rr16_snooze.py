"""RR-16: the three choices under "Remind me later" (PRD 4.9, FR-5): 3 days, 7 days, a day before it ends.

Each choice stores the moment the reminder gate holds sends until; the scheduler then sends the one
reminder the owner asked for. Taps never reach the assistant. No key, no network.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from app import audit, clock
from app.channel.limits import validate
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


@pytest.mark.parametrize("days_left, offered", [(30, True), (2, True), (1, False), (0, False), (-3, False)])
async def test_a_day_before_it_ends_is_offered_only_while_that_day_is_ahead(conn, make_renewal, days_left, offered) -> None:
    renewal_id = make_renewal(state="reminded", reminders_sent=1, policy=ends_in(days_left))["id"]
    clock.set_fixed(at(25, 10, 30))  # the day before a policy that ends tomorrow is today, and its 10:00 has passed
    sent = await handle_inbound(renewal_id, tap("remind_later"), assistant=Stub())
    ids = row_ids(sent)
    assert ("snooze:day_before" in ids) is offered
    assert ids[:2] == ["snooze:3d", "snooze:7d"] and ids[-3:] == ["renewed_elsewhere", "sold", "stop_reminders"]


def test_the_list_passes_the_channel_limits_in_both_languages() -> None:
    for lang in ("en", "hinglish"):
        (full,) = cards_more.remind_later_card(lang)
        (short,) = cards_more.remind_later_card(lang, day_before=False, date_passed=True)
        validate(full)
        validate(short)
        assert [item.id for item in full.rows][:3] == ["snooze:3d", "snooze:7d", "snooze:day_before"]
        assert [item.id for item in short.rows][:3] == ["snooze:3d", "snooze:7d", "renewed_elsewhere"]
    hinglish = cards_more.remind_later_card("hinglish")[0]
    assert [item.title for item in hinglish.rows][:3] == [
        "3 din baad yaad dilayein", "7 din baad yaad dilayein", "Khatam se 1 din pehle",
    ]


# ------------------------------------------------------------------ the three choices


@pytest.mark.parametrize("tap_id, days, until, said", [
    ("snooze:3d", 3, at(28, 14, 30), "28 Nov 2026"),
    ("snooze:7d", 7, at(2, 14, 30, month=12), "2 Dec 2026"),
])
async def test_a_number_of_days_stores_that_moment(conn, make_renewal, tap_id, days, until, said) -> None:
    renewal_id = make_renewal(state="reminded", reminders_sent=1)["id"]
    clock.set_fixed(at(25, 14, 30))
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


async def test_a_day_before_it_ends_stores_the_morning_of_that_day(conn, make_renewal) -> None:
    renewal_id = make_renewal(state="reminded", reminders_sent=1)["id"]  # the policy ends on 25 Dec 2026
    clock.set_fixed(at(25, 21, 45))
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
    sent = await handle_inbound(renewal_id, tap("snooze:day_before"), assistant=Stub())
    assert len(sent) == 1 and sent[0]["kind"] == "list"
    assert sent[0]["body"]["text"] == "That reminder date has already passed. What would you like to do?"
    assert row_ids(sent) == ["snooze:3d", "snooze:7d", "renewed_elsewhere", "sold", "stop_reminders"]
    assert row(conn, renewal_id)["snooze_until"] is None
    assert audit.list(conn, renewal_id, action="snoozed") == []


async def test_a_snooze_on_a_policy_that_has_ended_says_so(conn, make_renewal) -> None:
    renewal_id = make_renewal(state="reminded", reminders_sent=1, policy=ends_in(-3))["id"]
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
