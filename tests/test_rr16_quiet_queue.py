"""RR-16: the queue for reminders held by quiet hours (PRD 4.2, FR-4): app.scheduler.

A reminder that is due inside quiet hours is not sent and not lost: it waits in ``reminder_queue`` and
goes out when quiet hours end, in the order it was queued. It is dropped, not sent, when the owner
has since replied, chosen, paid or opted out, or a person took the conversation over. The clock is
the product's own, held by the tests; nothing sleeps. No key, no network.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime

import pytest

from app import audit, clock, db
from app.config import get_settings
from app.engine import conversation, reminders
from app.engine.conversation import handle_inbound
from app.engine.reminders import send_reminder
from app.models import AssistantReply, InboundMessage, PaymentEvent
from app.scheduler import tick

QUIET = "21:00-09:00"


def at(day: int, hour: int, minute: int = 0, month: int = 11) -> datetime:
    return datetime(2026, month, day, hour, minute, tzinfo=clock.IST)


def row(conn, renewal_id: int) -> dict:
    return dict(conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal_id,)).fetchone())


def queue(conn, renewal_id: int | None = None) -> list[dict]:
    rows = [dict(item) for item in conn.execute("SELECT * FROM reminder_queue ORDER BY id")]
    return [item for item in rows if renewal_id is None or item["renewal_id"] == renewal_id]


def sent_to(conn, renewal_id: int) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM messages WHERE renewal_id = ? AND direction = 'out' ORDER BY id", (renewal_id,)
    )
    return [dict(item) for item in rows]


def reminders_to(conn, renewal_id: int) -> list[str]:
    return [item["template_name"] for item in sent_to(conn, renewal_id) if item["category"] == "template"]


def actions(conn, renewal_id: int, *names: str) -> list[str]:
    return [item["action"] for item in audit.list(conn, renewal_id) if not names or item["action"] in names]


from tests.test_rr_engine_bugs_optout import offer_card  # RR-102: a tap counts only from the last card


def tap(tap_id: str) -> InboundMessage:
    return InboundMessage(kind="list" if tap_id.startswith("choose:") else "button", id=tap_id, text="")


def say(text: str) -> InboundMessage:
    return InboundMessage(kind="text", text=text)


class Stub:
    async def reply(self, ctx) -> AssistantReply:
        return AssistantReply(text="Here is what I can tell you.", answered_by="simulated")


@pytest.fixture
def quiet_nights(monkeypatch) -> None:
    """The scheduler is on and quiet hours run from 21:00 to 09:00 India time."""
    monkeypatch.setenv("RENEWALS_SCHEDULER", "on")
    monkeypatch.setenv("RENEWALS_QUIET_HOURS", QUIET)


@pytest.fixture
def late_schedule(tmp_path, monkeypatch) -> None:
    """The real schedule, with the time of day moved to 22:30, which is inside the quiet hours."""
    schedule = json.loads(reminders.SCHEDULE_PATH.read_text(encoding="utf-8"))
    schedule["send_time"] = "22:30"
    edited = tmp_path / "late_schedule.json"
    edited.write_text(json.dumps(schedule), encoding="utf-8")
    monkeypatch.setattr(reminders, "SCHEDULE_PATH", edited)


@pytest.fixture
def waiting(conn, make_renewal, quiet_nights, late_schedule) -> dict:
    """Rohan's renewal with its first reminder queued at 22:30 on 25 Nov, to go out at 09:00 on 26 Nov."""
    renewal = make_renewal()
    clock.set_fixed(at(25, 22, 30))
    assert tick().queued == [(renewal["id"], 1)]
    return renewal


# ------------------------------------------------------------------ the table and the settings


def test_the_queue_is_one_new_table(conn) -> None:
    assert "reminder_queue" in db.TABLES
    assert len(db.TABLES) == 12  # RR-75 grievances; RR-168 addon_campaign_offers + solutionai_cases
    columns = {item["name"] for item in conn.execute("PRAGMA table_info(reminder_queue)")}
    assert {"id", "renewal_id", "step", "status", "queued_by", "queued_at", "release_at", "done_at", "outcome",
            "message_id"} <= columns
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO reminder_queue (renewal_id, step, status, held_reason, queued_by, queued_at, release_at)"
            " VALUES (999, 1, 'queued', 'x', 'scheduler', 'x', 'x')"
        )  # a queue row belongs to a renewal


def test_a_database_made_before_the_queue_gets_the_table_on_connect(tmp_path) -> None:
    """The founder's own database file has the eight earlier tables. Opening it adds the missing table (the ninth, and since RR-75 the tenth); nothing else changes."""
    path = tmp_path / "older" / "renewals.db"
    first = db.connect(path)
    first.execute("INSERT INTO settings (key, value, updated_at) VALUES ('baseline_tat', '2 days', 'x')")
    first.execute("DROP TABLE reminder_queue")
    first.close()

    again = db.connect(path)
    try:
        tables = {item["name"] for item in again.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        assert tables == set(db.TABLES)
        assert again.execute("SELECT value FROM settings WHERE key = 'baseline_tat'").fetchone()["value"] == "2 days"
    finally:
        again.close()


@pytest.mark.parametrize("window, moment, ends", [
    ("21:00-09:00", at(25, 22, 0), at(26, 9, 0)),    # before midnight: the window ends the next morning
    ("21:00-09:00", at(26, 0, 0), at(26, 9, 0)),     # at midnight
    ("21:00-09:00", at(26, 7, 30), at(26, 9, 0)),    # after midnight: it ends the same morning
    ("21:00-09:00", at(25, 21, 0), at(26, 9, 0)),    # the first minute
    ("13:00-15:00", at(25, 14, 0), at(25, 15, 0)),   # a window inside one day
    ("21:00-09:00", at(25, 12, 0), None),            # outside quiet hours
    ("21:00-09:00", at(26, 9, 0), None),             # the end itself is outside
    ("off", at(25, 23, 0), None),
])
def test_when_the_quiet_hours_end(monkeypatch, window, moment, ends) -> None:
    monkeypatch.setenv("RENEWALS_QUIET_HOURS", window)
    assert get_settings().quiet_hours_end(moment) == ends


# ------------------------------------------------------------------ held, then released


def test_a_reminder_due_in_quiet_hours_is_queued_and_goes_out_when_they_end(conn, make_renewal, quiet_nights, late_schedule) -> None:
    renewal = make_renewal()
    clock.set_fixed(at(25, 22, 29))
    assert tick().queued == [] and queue(conn) == []

    clock.set_fixed(at(25, 22, 30))
    result = tick()
    assert (result.sent, result.queued) == ([], [(renewal["id"], 1)])
    assert sent_to(conn, renewal["id"]) == []
    (held,) = queue(conn)
    assert (held["renewal_id"], held["step"], held["status"], held["queued_by"]) == (renewal["id"], 1, "queued", "scheduler")
    assert (held["queued_at"], held["release_at"]) == (clock.iso(at(25, 22, 30)), clock.iso(at(26, 9, 0)))
    assert "RENEWALS_QUIET_HOURS" in held["held_reason"]
    (queued,) = audit.list(conn, renewal["id"])  # one row says why nothing went out; it is not a refusal
    assert (queued["action"], queued["actor"]) == ("reminder_queued", "system")
    assert queued["detail"]["step"] == 1 and queued["detail"]["release_at"] == clock.iso(at(26, 9, 0))
    assert row(conn, renewal["id"])["reminders_sent"] == 0 and row(conn, renewal["id"])["state"] == "due"

    for moment in (at(25, 22, 31), at(25, 23, 59), at(26, 0, 0), at(26, 3, 0), at(26, 8, 59)):
        clock.set_fixed(moment)
        result = tick()
        assert (result.sent, result.queued, result.dropped) == ([], [], [])
    assert len(queue(conn)) == 1 and sent_to(conn, renewal["id"]) == []

    clock.set_fixed(at(26, 9, 0))
    assert tick().sent == [(renewal["id"], 1)]
    (message,) = sent_to(conn, renewal["id"])
    assert message["template_name"] == "renewal_first" and message["at"] == clock.iso(at(26, 9, 0))
    (done,) = queue(conn)
    assert (done["status"], done["message_id"], done["done_at"]) == ("sent", message["id"], clock.iso(at(26, 9, 0)))
    after = row(conn, renewal["id"])
    assert (after["state"], after["reminders_sent"]) == ("reminded", 1)
    # The same trail as any reminder, and the reminder_sent row says where it came from.
    assert actions(conn, renewal["id"]) == ["reminder_queued", "message_out", "reminder_sent", "v2_status_pushed"]
    (sent,) = audit.list(conn, renewal["id"], action="reminder_sent")
    assert sent["detail"]["by"] == "scheduler" and sent["detail"]["queue_id"] == done["id"]

    for moment in (at(26, 9, 1), at(26, 12, 0), at(26, 22, 30), at(27, 9, 0)):
        clock.set_fixed(moment)
        result = tick()
        assert (result.sent, result.queued) == ([], [])
    assert len(sent_to(conn, renewal["id"])) == 1 and len(queue(conn)) == 1


def test_the_message_is_written_when_it_goes_out_not_when_it_was_queued(conn, waiting) -> None:
    """A reminder says how many days are left. Held overnight, it must say the number that is true in the morning."""
    clock.set_fixed(at(26, 9, 0))
    tick()
    (message,) = sent_to(conn, waiting["id"])
    assert "in 29 days" in json.loads(message["body"])["text"]  # 25 Dec is 29 days after 26 Nov


def test_quiet_hours_that_span_midnight(conn, make_renewal, quiet_nights, late_schedule) -> None:
    """One reminder is queued before midnight and one after it. Both wait for the same 09:00, and go in order."""
    before = make_renewal()
    after = make_renewal(state="engaged", reminders_sent=1, last_reminder_at=clock.iso(at(20, 10)),
                         snooze_until=clock.iso(at(26, 1, 0)))  # asked to be reminded at 01:00 on 26 Nov

    clock.set_fixed(at(25, 22, 30))
    assert tick().queued == [(before["id"], 1)]
    clock.set_fixed(at(26, 1, 0))
    assert tick().queued == [(after["id"], 2)]
    held = queue(conn)
    assert [item["renewal_id"] for item in held] == [before["id"], after["id"]]
    assert [item["release_at"] for item in held] == [clock.iso(at(26, 9, 0))] * 2

    clock.set_fixed(at(26, 8, 59))
    assert tick().sent == []
    clock.set_fixed(at(26, 9, 0))
    assert tick().sent == [(before["id"], 1), (after["id"], 2)]
    first, second = sent_to(conn, before["id"])[0], sent_to(conn, after["id"])[0]
    assert first["id"] < second["id"]
    assert row(conn, after["id"])["snooze_until"] is None  # the reminder the owner asked for used the request up


def test_the_queue_is_released_in_the_order_it_was_filled(conn, make_renewal, quiet_nights) -> None:
    asked = {"c": at(25, 21, 30), "a": at(25, 22, 0), "b": at(25, 23, 0)}
    ids = {}
    for name in ("a", "b", "c"):  # made in one order, queued in another
        ids[name] = make_renewal(state="engaged", reminders_sent=1, last_reminder_at=clock.iso(at(20, 10)),
                                 snooze_until=clock.iso(asked[name]))["id"]
    for name in ("c", "a", "b"):
        clock.set_fixed(asked[name])
        assert tick().queued == [(ids[name], 2)]

    clock.set_fixed(at(26, 9, 0))
    assert tick().sent == [(ids["c"], 2), (ids["a"], 2), (ids["b"], 2)]
    order = [item["renewal_id"] for item in conn.execute("SELECT renewal_id FROM messages ORDER BY id")]
    assert order == [ids["c"], ids["a"], ids["b"]]


def test_a_restart_in_the_middle_of_the_queue(conn, make_renewal, quiet_nights, monkeypatch) -> None:
    """The process dies after the first of three queued reminders has gone out. The next process sends the
    other two, in order, and the first one is not sent again."""
    from app.channel.simulator import SimulatorChannel

    ids = []
    for minute in (0, 10, 20):
        asked = at(25, 22, minute)
        ids.append(make_renewal(state="engaged", reminders_sent=1, last_reminder_at=clock.iso(at(20, 10)),
                                snooze_until=clock.iso(asked))["id"])
        clock.set_fixed(asked)
        tick()
    assert [item["status"] for item in queue(conn)] == ["queued"] * 3

    real_send, calls = SimulatorChannel.send, []

    def dies_on_the_second(self, connection, renewal_id, message):
        calls.append(renewal_id)
        if len(calls) == 2:
            raise SystemExit("the machine was switched off")
        return real_send(self, connection, renewal_id, message)

    clock.set_fixed(at(26, 9, 0))
    with monkeypatch.context() as patch:
        patch.setattr(SimulatorChannel, "send", dies_on_the_second)
        with pytest.raises(SystemExit):
            tick()
    assert [item["status"] for item in queue(conn)] == ["sent", "queued", "queued"]
    assert [len(sent_to(conn, item)) for item in ids] == [1, 0, 0]
    assert row(conn, ids[1])["reminders_sent"] == 1  # the half-done send left nothing behind

    clock.set_fixed(at(26, 9, 2))  # the process is back
    assert tick().sent == [(ids[1], 2), (ids[2], 2)]
    assert [item["status"] for item in queue(conn)] == ["sent"] * 3
    assert [len(sent_to(conn, item)) for item in ids] == [1, 1, 1]
    assert [row(conn, item)["reminders_sent"] for item in ids] == [2, 2, 2]
    assert tick().sent == []


def test_a_queue_that_was_not_released_in_the_morning_waits_for_the_next_one(conn, waiting) -> None:
    """The scheduler was down all day and comes back inside the next quiet hours: nothing goes out at night."""
    clock.set_fixed(at(26, 23, 0))
    result = tick()
    assert (result.sent, result.dropped) == ([], []) and sent_to(conn, waiting["id"]) == []
    (held,) = queue(conn)
    assert held["status"] == "queued" and held["release_at"] == clock.iso(at(27, 9, 0))
    clock.set_fixed(at(27, 9, 0))
    assert tick().sent == [(waiting["id"], 1)]


def test_quiet_hours_switched_off_release_the_queue(conn, waiting, monkeypatch) -> None:
    monkeypatch.setenv("RENEWALS_QUIET_HOURS", "off")
    clock.set_fixed(at(25, 23, 0))
    assert tick().sent == [(waiting["id"], 1)]


def test_a_queued_reminder_that_fails_in_the_morning_is_dropped_and_the_rest_go_out(conn, make_renewal, quiet_nights) -> None:
    ids = []
    for minute in (0, 10):
        asked = at(25, 22, minute)
        ids.append(make_renewal(state="engaged", reminders_sent=1, last_reminder_at=clock.iso(at(20, 10)),
                                snooze_until=clock.iso(asked))["id"])
        clock.set_fixed(asked)
        tick()
    conn.execute("UPDATE renewals SET record = '{not json' WHERE id = ?", (ids[0],))

    clock.set_fixed(at(26, 9, 0))
    result = tick()
    assert (result.sent, result.errors) == ([(ids[1], 2)], 1)
    first, second = queue(conn)
    assert (first["status"], second["status"]) == ("dropped", "sent") and "could not be sent" in first["outcome"]
    clock.advance(minutes=1)
    result = tick()
    assert (result.sent, result.dropped, result.errors) == ([], [], 0)


# ------------------------------------------------------------------ one reminder on a day of the schedule


def test_a_queued_reminder_released_on_a_steps_day_is_not_followed_by_the_next_step(conn, make_renewal, quiet_nights) -> None:
    """The pilot's settings: quiet hours 21:00 to 09:00, steps due at 10:00. The console queues step 1 the evening
    before step 2's day. It goes out at 09:00; the scheduler must not send step 2 an hour later."""
    renewal = make_renewal()  # ends on 25 Dec: the days of the schedule are 25 Nov, 10 Dec, 18 Dec, 24 Dec, 28 Dec
    clock.set_fixed(at(9, 22, 0, month=12))
    assert "queued" in send_reminder(renewal["id"], "operator").reason

    clock.set_fixed(at(10, 9, 0, month=12))
    assert tick().sent == [(renewal["id"], 1)]
    for moment in (at(10, 10, 0, month=12), at(10, 10, 1, month=12), at(10, 15, 0, month=12), at(10, 20, 59, month=12),
                   at(11, 10, 0, month=12), at(17, 10, 0, month=12)):
        clock.set_fixed(moment)
        result = tick()
        assert (result.sent, result.queued) == ([], []), moment
    assert reminders_to(conn, renewal["id"]) == ["renewal_first"]

    clock.set_fixed(at(18, 10, 0, month=12))  # the next day of the schedule: the next step, eight days later
    assert tick().sent == [(renewal["id"], 2)]
    assert reminders_to(conn, renewal["id"]) == ["renewal_first", "renewal_followup"]


def test_a_queue_released_after_days_of_downtime_is_not_followed_by_the_next_step(conn, make_renewal, quiet_nights) -> None:
    """Queued on 25 Nov; the process is down until the morning of 10 Dec, the day of step 2."""
    renewal = make_renewal()
    clock.set_fixed(at(25, 22, 0))
    assert "queued" in send_reminder(renewal["id"], "operator").reason

    clock.set_fixed(at(10, 9, 0, month=12))
    assert tick().sent == [(renewal["id"], 1)]
    for moment in (at(10, 10, 0, month=12), at(10, 18, 0, month=12), at(11, 10, 0, month=12)):
        clock.set_fixed(moment)
        assert tick().sent == [], moment
    assert reminders_to(conn, renewal["id"]) == ["renewal_first"]


def test_a_console_reminder_earlier_on_a_steps_day_deals_with_that_day(conn, make_renewal) -> None:
    """No queue here: a person presses Send reminder at 09:30 on the day of step 2. One reminder that day."""
    renewal = make_renewal()
    clock.set_fixed(at(10, 9, 30, month=12))
    assert send_reminder(renewal["id"], "operator").step == 1
    for moment in (at(10, 10, 0, month=12), at(10, 16, 0, month=12), at(11, 10, 0, month=12)):
        clock.set_fixed(moment)
        assert tick().sent == [], moment
    clock.set_fixed(at(18, 10, 0, month=12))
    assert tick().sent == [(renewal["id"], 2)]


def test_a_queued_reminder_dropped_on_a_steps_day_deals_with_that_day(conn, make_renewal, quiet_nights) -> None:
    """Queued the evening before; a person took over and handed back overnight, so it is dropped at 09:00.
    The scheduler does not then send the same step at 10:00: the drop is the answer for that day."""
    renewal = make_renewal()
    clock.set_fixed(at(9, 22, 0, month=12))
    send_reminder(renewal["id"], "operator")
    clock.set_fixed(at(9, 23, 0, month=12))
    conversation.takeover(renewal["id"])
    clock.set_fixed(at(10, 8, 0, month=12))
    conversation.release(renewal["id"])

    clock.set_fixed(at(10, 9, 0, month=12))
    assert tick().dropped == [(renewal["id"], 1)]
    for moment in (at(10, 10, 0, month=12), at(10, 18, 0, month=12), at(11, 10, 0, month=12)):
        clock.set_fixed(moment)
        result = tick()
        assert (result.sent, result.queued) == ([], []), moment
    assert sent_to(conn, renewal["id"]) == []
    clock.set_fixed(at(18, 10, 0, month=12))
    assert tick().sent == [(renewal["id"], 1)]


# ------------------------------------------------------------------ dropped, not sent


async def test_an_opt_out_that_arrives_while_the_reminder_is_queued(conn, waiting) -> None:
    clock.set_fixed(at(25, 23, 15))
    replies = await handle_inbound(waiting["id"], say("STOP"), assistant=Stub())
    assert len(replies) == 1 and row(conn, waiting["id"])["opted_out_at"]

    clock.set_fixed(at(26, 9, 0))
    result = tick()
    assert (result.sent, result.dropped) == ([], [(waiting["id"], 1)])
    assert reminders_to(conn, waiting["id"]) == []
    assert len(sent_to(conn, waiting["id"])) == 1  # the one confirmation of the opt-out, and nothing after it
    (gone,) = queue(conn)
    assert gone["status"] == "dropped" and gone["message_id"] is None and gone["done_at"] == clock.iso(at(26, 9, 0))
    assert "opted out" in gone["outcome"]
    (dropped,) = audit.list(conn, waiting["id"], action="reminder_dropped")
    assert dropped["actor"] == "system" and dropped["detail"] == {"step": 1, "queue_id": gone["id"], "reason": gone["outcome"]}
    assert actions(conn, waiting["id"], "reminder_sent", "reminder_refused", "send_refused") == []

    for moment in (at(26, 9, 1), at(26, 22, 30), at(27, 9, 0), at(10, 22, 30, month=12), at(11, 9, 0, month=12)):
        clock.set_fixed(moment)
        result = tick()
        assert (result.sent, result.queued) == ([], [])
    assert reminders_to(conn, waiting["id"]) == []


async def test_an_owner_who_opted_out_and_came_back_overnight_is_still_not_reminded(conn, waiting) -> None:
    clock.set_fixed(at(25, 23, 15))
    await handle_inbound(waiting["id"], say("STOP"), assistant=Stub())
    clock.set_fixed(at(26, 6, 0))
    await handle_inbound(waiting["id"], say("START"), assistant=Stub())
    assert row(conn, waiting["id"])["opted_out_at"] is None

    clock.set_fixed(at(26, 9, 0))
    assert tick().dropped == [(waiting["id"], 1)]
    assert "opted out" in queue(conn)[0]["outcome"] and reminders_to(conn, waiting["id"]) == []


async def test_a_reply_that_arrives_while_the_reminder_is_queued(conn, waiting) -> None:
    clock.set_fixed(at(25, 23, 15))
    await handle_inbound(waiting["id"], say("when does my policy end?"), assistant=Stub())
    clock.set_fixed(at(26, 9, 0))
    assert tick().dropped == [(waiting["id"], 1)]
    assert "replied" in queue(conn)[0]["outcome"] and reminders_to(conn, waiting["id"]) == []


async def test_a_choice_made_while_the_reminder_is_queued(conn, waiting) -> None:
    clock.set_fixed(at(25, 23, 15))
    offer_card(waiting["id"], "see_options", "remind_later", "not_my_car", kind="buttons")  # an earlier reminder
    shown = await handle_inbound(waiting["id"], tap("see_options"), assistant=Stub())
    choose = next(item["id"] for message in shown for item in message["body"].get("rows", [])
                  if item["id"].startswith("choose:"))
    await handle_inbound(waiting["id"], tap(choose), assistant=Stub())
    assert row(conn, waiting["id"])["state"] == "insurer_chosen"

    clock.set_fixed(at(26, 9, 0))
    assert tick().dropped == [(waiting["id"], 1)]
    assert "chosen" in queue(conn)[0]["outcome"] and reminders_to(conn, waiting["id"]) == []


async def test_a_payment_made_while_the_reminder_is_queued(conn, waiting) -> None:
    clock.set_fixed(at(25, 23, 15))
    offer_card(waiting["id"], "see_options", "remind_later", "not_my_car", kind="buttons")  # an earlier reminder
    shown = await handle_inbound(waiting["id"], tap("see_options"), assistant=Stub())
    choose = next(item["id"] for message in shown for item in message["body"].get("rows", [])
                  if item["id"].startswith("choose:"))
    await handle_inbound(waiting["id"], tap(choose), assistant=Stub())
    await handle_inbound(waiting["id"], tap("confirm_pay"), assistant=Stub())
    payment = dict(conn.execute("SELECT * FROM payments WHERE renewal_id = ?", (waiting["id"],)).fetchone())
    event = PaymentEvent(payment_id=payment["id"], provider_ref="DEMO-PAY-00A1B2", status="paid",
                         amount=payment["amount"], occurred_at=clock.now())
    assert (await conversation.handle_payment_event(event))["outcome"] == "issued"

    clock.set_fixed(at(26, 9, 0))
    assert tick().dropped == [(waiting["id"], 1)]
    assert "paid" in queue(conn)[0]["outcome"]
    # no reminder among them: the receipt and the policy went as one message (RR-96)
    assert reminders_to(conn, waiting["id"]) == ["payment_received_policy_issued"]


def test_a_person_who_took_over_while_the_reminder_is_queued(conn, waiting) -> None:
    clock.set_fixed(at(25, 23, 15))
    assert conversation.takeover(waiting["id"])["ok"] is True
    clock.set_fixed(at(26, 9, 0))
    assert tick().dropped == [(waiting["id"], 1)]
    assert "person" in queue(conn)[0]["outcome"] and sent_to(conn, waiting["id"]) == []


def test_a_person_who_took_over_and_handed_back_before_the_morning(conn, waiting) -> None:
    """The reminder that waited is still dropped: a person has dealt with this owner since it was queued.
    The schedule itself goes on, so the next step goes out on its own day."""
    clock.set_fixed(at(25, 23, 15))
    conversation.takeover(waiting["id"])
    clock.set_fixed(at(26, 8, 0))
    conversation.release(waiting["id"])
    assert reminders.can_send(row(conn, waiting["id"]), at(26, 9, 0)) == (True, None)

    clock.set_fixed(at(26, 9, 0))
    result = tick()
    assert (result.sent, result.dropped) == ([], [(waiting["id"], 1)])
    for moment in (at(26, 9, 1), at(26, 22, 30), at(27, 9, 0)):
        clock.set_fixed(moment)
        result = tick()
        assert (result.sent, result.queued) == ([], [])  # the dropped step is not picked up again
    assert sent_to(conn, waiting["id"]) == []

    clock.set_fixed(at(10, 22, 30, month=12))  # the day of step 2: the same step number is next, and is queued
    assert tick().queued == [(waiting["id"], 1)]
    clock.set_fixed(at(11, 9, 0, month=12))
    assert tick().sent == [(waiting["id"], 1)]
    assert [item["status"] for item in queue(conn)] == ["dropped", "sent"]


def test_a_renewal_closed_by_the_team_while_the_reminder_is_queued(conn, waiting) -> None:
    clock.set_fixed(at(25, 23, 15))
    with db.transaction(conn):
        assert conversation.close_renewal(conn, waiting["id"], "sold", actor="operator") is True
    clock.set_fixed(at(26, 9, 0))
    assert tick().dropped == [(waiting["id"], 1)]
    assert "Closed" in queue(conn)[0]["outcome"] and sent_to(conn, waiting["id"]) == []


def test_a_step_the_console_sent_first_is_not_sent_again_from_the_queue(conn, waiting) -> None:
    clock.set_fixed(at(26, 9, 0))
    assert send_reminder(waiting["id"], "operator").sent is True  # pressed before the tick of 09:00
    clock.set_fixed(at(26, 9, 5))
    assert tick().dropped == [(waiting["id"], 1)]
    assert reminders_to(conn, waiting["id"]) == ["renewal_first"]


async def test_a_snooze_tapped_while_the_asked_for_reminder_is_queued(conn, make_renewal, quiet_nights) -> None:
    """The owner asked for a reminder, it is held overnight, and at night they ask for three more days. The held
    one is dropped and the new request stands."""
    renewal = make_renewal(state="engaged", reminders_sent=1, last_reminder_at=clock.iso(at(20, 10)),
                           snooze_until=clock.iso(at(25, 22, 0)))
    clock.set_fixed(at(25, 22, 0))
    assert tick().queued == [(renewal["id"], 2)]
    clock.set_fixed(at(25, 23, 0))
    offer_card(renewal["id"], "snooze:3d", "snooze:7d", "snooze:day_before")  # the Remind me later list
    await handle_inbound(renewal["id"], tap("snooze:3d"), assistant=Stub())

    clock.set_fixed(at(26, 9, 0))
    assert tick().dropped == [(renewal["id"], 2)]
    assert row(conn, renewal["id"])["snooze_until"] == clock.iso(at(28, 10, 0))  # three days on, at the schedule's time
    clock.set_fixed(at(28, 9, 59))
    assert tick().sent == []
    clock.set_fixed(at(28, 10, 0))
    assert tick().sent == [(renewal["id"], 2)]
    assert reminders_to(conn, renewal["id"]) == ["renewal_followup"]


async def test_a_reply_drops_the_asked_for_reminder_and_uses_the_request_up(conn, make_renewal, quiet_nights) -> None:
    renewal = make_renewal(state="engaged", reminders_sent=1, last_reminder_at=clock.iso(at(20, 10)),
                           snooze_until=clock.iso(at(25, 22, 0)))
    clock.set_fixed(at(25, 22, 0))
    tick()
    clock.set_fixed(at(25, 23, 0))
    await handle_inbound(renewal["id"], say("ok show me the prices"), assistant=Stub())
    clock.set_fixed(at(26, 9, 0))
    assert tick().dropped == [(renewal["id"], 2)]
    after = row(conn, renewal["id"])
    assert after["snooze_until"] is None  # the owner came back by themselves, so nothing is owed any more
    assert reminders.can_send(after, clock.now()) == (False, reminders.OWNER_REPLIED)
    clock.set_fixed(at(26, 9, 1))
    assert tick().sent == [] and reminders_to(conn, renewal["id"]) == []


# ------------------------------------------------------------------ the console's button in quiet hours


def test_the_console_button_in_quiet_hours_queues_when_the_scheduler_is_on(conn, make_renewal, quiet_nights) -> None:
    renewal = make_renewal()
    clock.set_fixed(at(25, 22, 0))
    result = send_reminder(renewal["id"], "operator")
    assert result.sent is False and result.message_id is None and result.step == 1
    assert "RENEWALS_QUIET_HOURS" in result.reason and "21:00-09:00" in result.reason
    assert "queued" in result.reason and "9:00 am on 26 Nov 2026" in result.reason
    assert sent_to(conn, renewal["id"]) == []
    (held,) = queue(conn)
    assert (held["status"], held["queued_by"], held["step"]) == ("queued", "operator", 1)
    (queued,) = audit.list(conn, renewal["id"])
    assert (queued["action"], queued["actor"]) == ("reminder_queued", "operator")

    clock.advance(minutes=10)
    again = send_reminder(renewal["id"], "operator")  # a second press adds nothing
    assert again.sent is False and "already queued" in again.reason
    assert len(queue(conn)) == 1 and len(audit.list(conn, renewal["id"], action="reminder_queued")) == 1
    assert tick().queued == [] and len(queue(conn)) == 1  # nor does the scheduler queue it a second time

    clock.set_fixed(at(26, 9, 0))
    assert tick().sent == [(renewal["id"], 1)]
    (sent,) = audit.list(conn, renewal["id"], action="reminder_sent")
    assert sent["actor"] == "operator" and sent["detail"]["queued_by"] == "operator"


def test_the_console_route_reports_a_queued_reminder_as_a_normal_answer(conn, make_renewal, quiet_nights) -> None:
    """Over HTTP, as the console calls it. The app under test has no runner of its own: this test ticks."""
    from fastapi.testclient import TestClient

    from app.main import create_app

    renewal = make_renewal()
    clock.set_fixed(at(25, 22, 0))
    web = TestClient(create_app(seed_on_start=False))  # no start-up, so no runner: the route alone is under test
    answer = web.post(f"/api/console/renewals/{renewal['id']}/remind")
    assert answer.status_code == 200
    body = answer.json()
    assert body["sent"] is False and body["message"] is None and body["step"] == 1
    assert "queued" in body["reason"] and "RENEWALS_QUIET_HOURS" in body["reason"]
    assert sent_to(conn, renewal["id"]) == [] and len(queue(conn)) == 1

    clock.set_fixed(at(26, 9, 0))
    assert tick().sent == [(renewal["id"], 1)]


def test_sample_history_rows_and_the_queue(conn, make_renewal, quiet_nights, late_schedule) -> None:
    """The scheduler does not queue a sample row on its own. One that a person queued from the console still
    goes out in the morning: the console said it would."""
    left_alone, pressed = make_renewal(is_sample_history=1), make_renewal(is_sample_history=1)
    clock.set_fixed(at(25, 22, 30))
    assert tick().queued == [] and queue(conn) == []
    assert "queued" in send_reminder(pressed["id"], "operator").reason
    assert tick().queued == [] and [item["renewal_id"] for item in queue(conn)] == [pressed["id"]]

    clock.set_fixed(at(26, 9, 0))
    assert tick().sent == [(pressed["id"], 1)]
    assert sent_to(conn, left_alone["id"]) == [] and actions(conn, left_alone["id"]) == []


def test_the_console_button_in_quiet_hours_refuses_when_the_scheduler_is_off(conn, make_renewal, monkeypatch) -> None:
    """With no scheduler nothing would ever release a queue, so the reminder is refused, as before."""
    monkeypatch.setenv("RENEWALS_QUIET_HOURS", QUIET)
    renewal = make_renewal()
    clock.set_fixed(at(25, 22, 0))
    result = send_reminder(renewal["id"], "operator")
    assert result.sent is False and result.reason == "Quiet hours (21:00-09:00 India time) are on: RENEWALS_QUIET_HOURS"
    assert queue(conn) == []
    assert actions(conn, renewal["id"]) == ["reminder_refused"]


def test_only_quiet_hours_queue_a_reminder(conn, make_renewal, quiet_nights) -> None:
    """Anything else the gate says is a refusal, in quiet hours too: an opted-out owner is never queued."""
    renewal = make_renewal(opted_out_at="2026-11-20T10:00:00+05:30")
    clock.set_fixed(at(25, 22, 0))
    result = send_reminder(renewal["id"], "operator")
    assert result.sent is False and result.reason == reminders.OPTED_OUT
    assert queue(conn) == [] and tick().queued == []

