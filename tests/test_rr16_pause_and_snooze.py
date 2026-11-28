"""RR-16 gate round 4: a pause that begins during a tick, and an asked-for reminder that could not be sent.

* A stop-condition pause (RR-25) that begins while a tick is running makes the rest of that tick
  wait: nothing more is sent, nothing is dropped, the queue keeps its rows and the day is not
  marked as dealt with. After a reviewed resume the next tick does the work.
* A reminder an owner asked for with "Remind me later" that could not be sent (the channel
  refused it, or it failed) is still owed: it is tried again once a day, from the schedule's
  time of day, until it goes out. It is never tried on every tick.
* The console's button in quiet hours while sending is paused says so; it does not promise 9:00.

The clock is the product's own, held by the tests. No key, no network.
"""

from __future__ import annotations

import importlib
from datetime import datetime, timedelta

import pytest

from app import audit, clock, db
from app.channel.simulator import SimulatorChannel
from app.engine import pause, reminders
from app.engine.reminders import send_reminder
from app.interfaces import ChannelRefused
from app.scheduler import tick

tick_module = importlib.import_module("app.scheduler.tick")  # the package's ``tick`` name is the function

QUIET = "21:00-09:00"
PAUSED = "Sending is paused by a stop condition"


def at(day: int, hour: int, minute: int = 0, month: int = 11) -> datetime:
    return datetime(2026, month, day, hour, minute, tzinfo=clock.IST)


def row(conn, renewal_id: int) -> dict:
    return dict(conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal_id,)).fetchone())


def queue(conn) -> list[dict]:
    return [dict(item) for item in conn.execute("SELECT * FROM reminder_queue ORDER BY id")]


def reminders_to(conn, renewal_id: int) -> list[str]:
    rows = conn.execute(
        "SELECT template_name FROM messages WHERE renewal_id = ? AND direction = 'out' AND category = 'template' ORDER BY id",
        (renewal_id,),
    )
    return [item["template_name"] for item in rows]


def actions(conn, renewal_id: int) -> list[str]:
    return [item["action"] for item in audit.list(conn, renewal_id)]


def begin_pause(conn) -> None:
    """What a data incident reported from the console leaves behind. Joins a transaction that is open."""
    pause.trigger(conn, "data_incident", detail="Test incident", by="Test Operator", actor="operator")


def resume(conn) -> None:
    with db.transaction(conn):
        pause.resume(conn, reviewer="Test Reviewer", note="Reviewed; nothing was sent that should not have been.")


def pause_before_the_second(monkeypatch, name: str) -> None:
    """The pause begins between the first renewal of a pass and the second (``name`` is the per-renewal step)."""
    real, calls = getattr(tick_module, name), []

    def wrapped(conn, *args, **kwargs):
        calls.append(1)
        if len(calls) == 2:
            begin_pause(conn)
        return real(conn, *args, **kwargs)

    monkeypatch.setattr(tick_module, name, wrapped)


def pause_inside_the_second_send(monkeypatch) -> None:
    """The pause begins after the tick's own look, inside the second renewal's send: the send path refuses it."""
    real, calls = reminders.deliver, []

    def wrapped(conn, *args, **kwargs):
        calls.append(1)
        if len(calls) == 2:
            begin_pause(conn)
        return real(conn, *args, **kwargs)

    monkeypatch.setattr(reminders, "deliver", wrapped)


snoozed = {"state": "engaged", "reminders_sent": 1}


# ------------------------------------------------------------------ a pause that begins during a tick


def test_a_pause_that_begins_mid_tick_holds_the_due_reminders_that_are_left(conn, make_renewal, monkeypatch) -> None:
    first, second = make_renewal(), make_renewal()  # both due on 25 Nov at 10:00
    with monkeypatch.context() as patch:
        pause_before_the_second(patch, "_send_one")
        result = tick()
    assert (result.sent, result.dropped, result.queued, result.errors) == ([(first["id"], 1)], [], [], 0)
    assert result.paused is True
    assert actions(conn, second["id"]) == [] and queue(conn) == []  # not sent, not dropped, not written down
    assert row(conn, second["id"])["reminders_sent"] == 0

    clock.set_fixed(at(25, 10, 30))
    held = tick()
    assert held.paused is True and (held.sent, held.dropped) == ([], [])

    clock.set_fixed(at(25, 11, 0))
    resume(conn)
    assert tick().sent == [(second["id"], 1)]  # the same day's reminder, after the resume: it was held, not lost
    assert reminders_to(conn, second["id"]) == ["renewal_first"]


def test_a_pause_found_by_the_send_itself_holds_the_reminder_too(conn, make_renewal, monkeypatch) -> None:
    """The tick's own look saw no pause; the send path found one and refused. That refusal is not a channel
    refusal: nothing is dropped and the day is not dealt with."""
    first, second = make_renewal(), make_renewal()
    with monkeypatch.context() as patch:
        pause_inside_the_second_send(patch)
        result = tick()
    assert (result.sent, result.dropped) == ([(first["id"], 1)], []) and result.paused is True
    assert queue(conn) == []
    assert "reminder_dropped" not in actions(conn, second["id"])
    (refused,) = audit.list(conn, second["id"], action="reminder_refused")  # the one refusal is on the trail
    assert refused["detail"]["reason"].startswith(PAUSED)

    clock.set_fixed(at(25, 11, 0))
    resume(conn)
    assert tick().sent == [(second["id"], 1)]


def test_a_pause_mid_tick_does_not_silence_an_owner_who_asked_for_a_reminder(conn, make_renewal, monkeypatch) -> None:
    first = make_renewal()
    asked = make_renewal(**snoozed, snooze_until=clock.iso(at(25, 10, 0)), last_reminder_at=clock.iso(at(20, 10)))
    with monkeypatch.context() as patch:
        pause_before_the_second(patch, "_send_one")
        result = tick()
    assert (result.sent, result.dropped) == ([(first["id"], 1)], [])
    assert row(conn, asked["id"])["snooze_until"] == clock.iso(at(25, 10, 0)) and queue(conn) == []

    clock.set_fixed(at(25, 12, 0))
    resume(conn)
    assert tick().sent == [(asked["id"], 2)]
    assert row(conn, asked["id"])["snooze_until"] is None


@pytest.mark.parametrize("where", ["before the release", "inside the send"])
def test_a_pause_that_begins_mid_release_keeps_the_queue(conn, make_renewal, monkeypatch, where) -> None:
    monkeypatch.setenv("RENEWALS_SCHEDULER", "on")
    monkeypatch.setenv("RENEWALS_QUIET_HOURS", QUIET)
    first, second = make_renewal(), make_renewal()
    clock.set_fixed(at(25, 22, 0))
    for renewal in (first, second):
        assert "queued" in send_reminder(renewal["id"], "operator").reason

    clock.set_fixed(at(26, 9, 0))
    with monkeypatch.context() as patch:
        if where == "before the release":
            pause_before_the_second(patch, "_release_one")
        else:
            pause_inside_the_second_send(patch)
        result = tick()
    assert (result.sent, result.dropped) == ([(first["id"], 1)], []) and result.paused is True
    assert [item["status"] for item in queue(conn)] == ["sent", "queued"]  # the second one waits; it is not dropped
    assert "reminder_dropped" not in actions(conn, second["id"])

    clock.set_fixed(at(26, 9, 30))
    assert tick().paused is True and [item["status"] for item in queue(conn)] == ["sent", "queued"]

    clock.set_fixed(at(26, 11, 0))
    resume(conn)
    assert tick().sent == [(second["id"], 1)]
    assert [item["status"] for item in queue(conn)] == ["sent", "sent"]


# ------------------------------------------------------------------ an asked-for reminder that could not be sent


def refuse_sends(monkeypatch, times: int) -> list[int]:
    """The channel refuses the next ``times`` messages, then works again. Returns the list of refused renewal ids."""
    real, refused = SimulatorChannel.send, []

    def send(self, connection, renewal_id, message):
        if len(refused) < times:
            refused.append(renewal_id)
            raise ChannelRefused("Channel error 503")
        return real(self, connection, renewal_id, message)

    monkeypatch.setattr(SimulatorChannel, "send", send)
    return refused


def hourly(start: datetime, end: datetime) -> list[tuple[str, int]]:
    moment, sent = start, []
    while moment <= end:
        clock.set_fixed(moment)
        sent += [(moment.strftime("%d %b %H:%M"), step) for _, step in tick().sent]
        moment += timedelta(hours=1)
    return sent


def test_an_asked_for_reminder_the_channel_refused_is_sent_the_next_day(conn, make_renewal, monkeypatch) -> None:
    """The gate's case: the reminder the owner asked for on 28 Nov is refused once. The owner is not left
    without it for good: it goes out the next day at the schedule's time."""
    renewal = make_renewal(**snoozed, snooze_until=clock.iso(at(28, 10, 0)), last_reminder_at=clock.iso(at(25, 10)))
    refused = refuse_sends(monkeypatch, 1)
    sent = hourly(at(28, 9, 0), at(24, 12, 0, month=12))
    assert refused == [renewal["id"]]
    assert sent == [("29 Nov 10:00", 2)]
    after = row(conn, renewal["id"])
    assert after["snooze_until"] is None and after["reminders_sent"] == 2
    assert actions(conn, renewal["id"]).count("reminder_dropped") == 1  # the refusal was written down once


def test_an_asked_for_reminder_is_tried_once_a_day_not_on_every_tick(conn, make_renewal, monkeypatch) -> None:
    renewal = make_renewal(**snoozed, snooze_until=clock.iso(at(28, 10, 0)), last_reminder_at=clock.iso(at(25, 10)))
    refused = refuse_sends(monkeypatch, 3)
    sent = hourly(at(28, 0, 0), at(2, 23, 0, month=12))
    assert refused == [renewal["id"]] * 3  # 28, 29 and 30 Nov: one try on each day, however many ticks
    tries = [item["at"] for item in audit.list(conn, renewal["id"], action="reminder_dropped")]
    assert tries == [clock.iso(at(28, 10)), clock.iso(at(29, 10)), clock.iso(at(30, 10))]
    assert sent == [("01 Dec 10:00", 2)]


def test_an_asked_for_reminder_that_failed_with_an_error_is_tried_again_the_next_day(conn, make_renewal, monkeypatch) -> None:
    renewal = make_renewal(**snoozed, snooze_until=clock.iso(at(28, 10, 0)), last_reminder_at=clock.iso(at(25, 10)))
    real, calls = reminders.deliver, []

    def fails_once(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("the template could not be built")
        return real(*args, **kwargs)

    monkeypatch.setattr(reminders, "deliver", fails_once)
    sent = hourly(at(28, 9, 0), at(30, 12, 0))
    assert sent == [("29 Nov 10:00", 2)] and len(calls) == 2
    assert row(conn, renewal["id"])["snooze_until"] is None


def test_an_asked_for_reminder_refused_at_the_queue_release_is_tried_again(conn, make_renewal, monkeypatch) -> None:
    """Asked for 22:00, which is inside quiet hours: queued, refused by the channel at the 09:00 release, dropped.
    It is still owed, so it is tried again the next day."""
    monkeypatch.setenv("RENEWALS_SCHEDULER", "on")
    monkeypatch.setenv("RENEWALS_QUIET_HOURS", QUIET)
    renewal = make_renewal(**snoozed, snooze_until=clock.iso(at(27, 22, 0)), last_reminder_at=clock.iso(at(25, 10)))
    clock.set_fixed(at(27, 22, 0))
    assert tick().queued == [(renewal["id"], 2)]

    refuse_sends(monkeypatch, 1)
    sent = hourly(at(27, 23, 0), at(30, 12, 0))
    assert [item["status"] for item in queue(conn)] == ["dropped"]
    assert sent == [("29 Nov 10:00", 2)]  # dropped at 09:00 on the 28th, not tried again that day, sent on the 29th
    assert row(conn, renewal["id"])["snooze_until"] is None


def test_an_asked_for_reminder_is_not_tried_again_when_the_owner_came_back(conn, make_renewal, monkeypatch) -> None:
    """Unchanged: a reminder dropped because the owner replied uses the request up. The schedule stays stopped,
    as for any owner who has replied."""
    import asyncio

    from app.engine.conversation import handle_inbound
    from app.models import AssistantReply, InboundMessage

    class Stub:
        async def reply(self, ctx) -> AssistantReply:
            return AssistantReply(text="Here is what I can tell you.", answered_by="simulated")

    monkeypatch.setenv("RENEWALS_SCHEDULER", "on")
    monkeypatch.setenv("RENEWALS_QUIET_HOURS", QUIET)
    renewal = make_renewal(**snoozed, snooze_until=clock.iso(at(27, 22, 0)), last_reminder_at=clock.iso(at(25, 10)))
    clock.set_fixed(at(27, 22, 0))
    tick()
    clock.set_fixed(at(27, 23, 0))
    asyncio.run(handle_inbound(renewal["id"], InboundMessage(kind="text", text="show me the prices"), assistant=Stub()))
    assert hourly(at(28, 0, 0), at(5, 12, 0, month=12)) == []
    assert [item["status"] for item in queue(conn)] == ["dropped"]
    assert row(conn, renewal["id"])["snooze_until"] is None


# ------------------------------------------------------------------ the console's button while paused


def test_the_console_button_in_quiet_hours_while_paused_says_sending_is_paused(conn, make_renewal, monkeypatch) -> None:
    monkeypatch.setenv("RENEWALS_SCHEDULER", "on")
    monkeypatch.setenv("RENEWALS_QUIET_HOURS", QUIET)
    renewal = make_renewal()
    with db.transaction(conn):
        begin_pause(conn)
    clock.set_fixed(at(25, 22, 0))
    result = send_reminder(renewal["id"], "operator")
    assert result.sent is False and result.reason.startswith(PAUSED)
    assert "queued" not in result.reason and "9:00" not in result.reason  # no promise the pause would break
    assert queue(conn) == []
    assert actions(conn, renewal["id"]) == ["reminder_refused"]

    resume(conn)
    assert "queued" in send_reminder(renewal["id"], "operator").reason  # after the resume it queues as before
