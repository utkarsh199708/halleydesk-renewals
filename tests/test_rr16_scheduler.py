"""RR-16: the background scheduler (PRD 4.3, FR-3): app.scheduler.

The scheduler is a tick. On each tick it sends, for every renewal, the reminder step whose day has
come, through the same gate as the console's Send reminder. The clock is the product's own
(``app.clock``), held by the tests; nothing here sleeps. No key, no network.
"""

from __future__ import annotations

import asyncio
import json
import threading
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app import audit, clock
from app.config import ConfigError, get_settings
from app.engine import reminders
from app.engine.conversation import handle_inbound
from app.engine.reminders import send_reminder
from app.models import AssistantReply, InboundMessage
from app.scheduler import tick
from app.scheduler.runner import Runner


def at(day: int, hour: int, minute: int = 0, month: int = 11) -> datetime:
    return datetime(2026, month, day, hour, minute, tzinfo=clock.IST)


def row(conn, renewal_id: int) -> dict:
    return dict(conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal_id,)).fetchone())


def sent_to(conn, renewal_id: int) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM messages WHERE renewal_id = ? AND direction = 'out' ORDER BY id", (renewal_id,)
    )
    return [dict(item) for item in rows]


def templates_sent(conn, renewal_id: int) -> list[str]:
    return [item["template_name"] for item in sent_to(conn, renewal_id)]


def actions(conn, renewal_id: int) -> list[str]:
    return [item["action"] for item in audit.list(conn, renewal_id)]


def ends_in(days: int) -> dict:
    """A ``policy`` section for a policy that ends this many days from the clock's today."""
    expiry = clock.today() + timedelta(days=days)
    return {"expiry_date": expiry.isoformat(), "start_date": (expiry - timedelta(days=364)).isoformat()}


class Stub:
    async def reply(self, ctx) -> AssistantReply:
        return AssistantReply(text="Here is what I can tell you.", answered_by="simulated")


# ------------------------------------------------------------------ the switch


def test_the_scheduler_is_off_by_default(monkeypatch) -> None:
    """The demo must not wait for, or be surprised by, a scheduler: it is off unless switched on."""
    settings = get_settings()
    assert settings.scheduler is False
    assert settings.scheduler_interval_seconds == 60

    monkeypatch.setenv("RENEWALS_SCHEDULER", "on")
    monkeypatch.setenv("RENEWALS_SCHEDULER_INTERVAL_SECONDS", "15")
    settings = get_settings()
    assert settings.scheduler is True and settings.scheduler_interval_seconds == 15
    monkeypatch.setenv("RENEWALS_SCHEDULER", "off")
    assert get_settings().scheduler is False


@pytest.mark.parametrize("name, value", [
    ("RENEWALS_SCHEDULER", "sometimes"),
    ("RENEWALS_SCHEDULER_INTERVAL_SECONDS", "0"),
    ("RENEWALS_SCHEDULER_INTERVAL_SECONDS", "a minute"),
])
def test_a_bad_scheduler_setting_is_refused(monkeypatch, name, value) -> None:
    monkeypatch.setenv(name, value)
    with pytest.raises(ConfigError):
        get_settings()


# ------------------------------------------------------------------ a step goes out on its day


def test_a_tick_sends_the_step_whose_day_has_come(conn, make_renewal) -> None:
    renewal = make_renewal()  # ends on 25 Dec 2026, so step 1 (30 days before) is due on 25 Nov at 10:00
    clock.set_fixed(at(25, 9, 59))
    result = tick()
    assert result.sent == [] and sent_to(conn, renewal["id"]) == []

    clock.set_fixed(at(25, 10, 0))
    result = tick()
    assert result.sent == [(renewal["id"], 1)]
    (message,) = sent_to(conn, renewal["id"])
    assert (message["kind"], message["category"], message["template_name"]) == ("template", "template", "renewal_first")
    after = row(conn, renewal["id"])
    assert (after["state"], after["reminders_sent"], after["last_reminder_at"]) == ("reminded", 1, clock.iso(at(25, 10)))


def test_a_scheduled_reminder_leaves_the_same_audit_trail_as_the_console(conn, make_renewal) -> None:
    by_console, by_scheduler = make_renewal(), make_renewal()
    assert send_reminder(by_console["id"], "operator").sent is True
    assert tick().sent == [(by_scheduler["id"], 1)]  # the console's reminder counts: that renewal is not sent again

    assert actions(conn, by_scheduler["id"]) == actions(conn, by_console["id"])
    assert actions(conn, by_scheduler["id"]) == ["message_out", "reminder_sent", "v2_status_pushed"]
    (sent,) = audit.list(conn, by_scheduler["id"], action="reminder_sent")
    assert sent["actor"] == "system" and sent["detail"]["by"] == "scheduler"
    assert (sent["detail"]["step"], sent["detail"]["template"]) == (1, "renewal_first")
    (pushed,) = conn.execute("SELECT payload FROM v2_outbox WHERE renewal_id = ?", (by_scheduler["id"],)).fetchall()
    assert json.loads(pushed["payload"])["event"] == "reminded"


def test_a_double_tick_sends_one_reminder(conn, make_renewal) -> None:
    renewal = make_renewal()
    first, second = tick(), tick()
    assert (len(first.sent), second.sent) == (1, [])
    for moment in (at(25, 10, 1), at(25, 10, 5), at(25, 18), at(26, 10), at(30, 10)):
        clock.set_fixed(moment)
        assert tick().sent == []
    assert templates_sent(conn, renewal["id"]) == ["renewal_first"]
    assert row(conn, renewal["id"])["reminders_sent"] == 1
    assert len(audit.list(conn, renewal["id"], action="reminder_sent")) == 1


def test_two_ticks_at_the_same_moment_send_one_reminder(conn, make_renewal, monkeypatch) -> None:
    """Two processes on one database (a deploy overlap, say) must not both send the step.

    Inside one process the seeder's lock already keeps two ticks apart. Two processes share no lock, only
    the database, so the lock is taken away here and the database alone has to keep the step single."""
    import importlib

    monkeypatch.setattr(importlib.import_module("app.scheduler.tick"), "_seeder_lock", lambda: None)
    renewals = [make_renewal() for _ in range(3)]
    gate, results, errors = threading.Barrier(2), [], []

    def run() -> None:
        try:
            gate.wait(timeout=10)
            results.append(tick())
        except Exception as error:  # pragma: no cover - shown by the assert below
            errors.append(error)

    threads = [threading.Thread(target=run) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert errors == []
    assert sorted(item for result in results for item in result.sent) == [(item["id"], 1) for item in renewals]
    for item in renewals:
        assert templates_sent(conn, item["id"]) == ["renewal_first"]


def test_every_step_goes_out_on_its_own_day_and_only_then(conn, make_renewal) -> None:
    """An owner who never replies gets the five steps of the schedule, each on its day, and nothing between."""
    renewal = make_renewal()  # the policy ends on 25 Dec 2026
    moment, end = at(25, 9), at(31, 12, month=12)
    sent_at: list[tuple[str, int]] = []
    while moment <= end:
        clock.set_fixed(moment)
        sent_at += [(moment.strftime("%d %b %H:%M"), step) for _, step in tick().sent]
        moment += timedelta(hours=1)
    assert sent_at == [
        ("25 Nov 10:00", 1), ("10 Dec 10:00", 2), ("18 Dec 10:00", 3), ("24 Dec 10:00", 4), ("28 Dec 10:00", 5),
    ]
    assert templates_sent(conn, renewal["id"]) == [
        "renewal_first", "renewal_followup", "renewal_last_week", "renewal_last_week", "renewal_lapsed",
    ]
    assert row(conn, renewal["id"])["reminders_sent"] == 5


def test_a_renewal_that_arrives_late_gets_one_reminder_not_a_burst(conn, make_renewal) -> None:
    """Three steps are already overdue for a policy that ends in 5 days. One reminder goes out now, in step
    order; the next one waits for the next day of the schedule."""
    renewal = make_renewal(policy=ends_in(5))  # ends on 30 Nov: the days are 31 Oct, 15 Nov, 23 Nov, 29 Nov, 3 Dec
    moment, end = at(25, 10), at(6, 10, month=12)
    sent_at: list[tuple[str, int]] = []
    while moment <= end:
        clock.set_fixed(moment)
        sent_at += [(moment.strftime("%d %b %H:%M"), step) for _, step in tick().sent]
        moment += timedelta(hours=2)
    assert sent_at == [("25 Nov 10:00", 1), ("29 Nov 10:00", 2), ("03 Dec 10:00", 3)]
    # Each message is true on the day it goes out: the third is sent after the policy has ended.
    assert templates_sent(conn, renewal["id"]) == ["renewal_first", "renewal_followup", "renewal_lapsed"]
    assert row(conn, renewal["id"])["reminders_sent"] == 3  # the count is what was really sent


def test_an_overdue_step_still_waits_for_the_time_of_day(conn, make_renewal) -> None:
    """A renewal arrives at three in the night with steps overdue. Quiet hours are off, and still nothing goes
    out before the schedule's time of day."""
    clock.set_fixed(at(25, 3, 0))
    renewal = make_renewal(policy=ends_in(5))
    for moment in (at(25, 3, 0), at(25, 6, 30), at(25, 9, 59)):
        clock.set_fixed(moment)
        assert tick().sent == []
    clock.set_fixed(at(25, 10, 0))
    assert tick().sent == [(renewal["id"], 1)]


def test_a_step_missed_while_the_process_was_down_goes_out_on_the_next_tick(conn, make_renewal) -> None:
    renewal = make_renewal()
    clock.set_fixed(at(25, 17, 45))  # the process was down from before 10:00 until now
    assert tick().sent == [(renewal["id"], 1)]
    clock.set_fixed(at(11, 0, 30, month=12))  # step 2 was due on 10 Dec at 10:00; the process is back after midnight
    assert tick().sent == []
    clock.set_fixed(at(11, 10, 0, month=12))
    assert tick().sent == [(renewal["id"], 2)]


def test_a_reminder_the_channel_refuses_is_written_down_and_not_tried_on_every_tick(conn, make_renewal, monkeypatch) -> None:
    """A refusal by rule (RR-334: not a passing one) is audited once, and the step is tried again on the next day of the schedule."""
    from app.channel.simulator import SimulatorChannel
    from app.interfaces import ChannelRefused

    renewal = make_renewal()

    def refuses(self, connection, renewal_id, message):
        raise ChannelRefused("The channel is not taking messages.")

    with monkeypatch.context() as patch:
        patch.setattr(SimulatorChannel, "send", refuses)
        result = tick()
        assert (result.sent, result.dropped) == ([], [(renewal["id"], 1)])
        assert actions(conn, renewal["id"]) == ["send_refused", "reminder_refused", "reminder_dropped"]
        (dropped,) = audit.list(conn, renewal["id"], action="reminder_dropped")
        assert dropped["detail"]["step"] == 1 and dropped["detail"]["reason"] == "The channel is not taking messages."
        for moment in (at(25, 10, 1), at(25, 15), at(26, 10), at(9, 10, month=12)):
            clock.set_fixed(moment)
            result = tick()
            assert (result.sent, result.dropped, result.errors) == ([], [], 0)
        assert len(actions(conn, renewal["id"])) == 3 and sent_to(conn, renewal["id"]) == []
    assert row(conn, renewal["id"])["reminders_sent"] == 0

    clock.set_fixed(at(10, 10, month=12))  # the next day of the schedule, and the channel is back
    assert tick().sent == [(renewal["id"], 1)]


def test_a_renewal_that_cannot_be_read_is_written_down_once(conn, make_renewal) -> None:
    broken = make_renewal()
    conn.execute("UPDATE renewals SET record = '{not json' WHERE id = ?", (broken["id"],))
    assert tick().errors == 1
    (dropped,) = audit.list(conn, broken["id"], action="reminder_dropped")
    assert "could not be sent" in dropped["detail"]["reason"]
    clock.advance(minutes=1)
    assert tick().errors == 0 and len(audit.list(conn, broken["id"])) == 1


def test_the_time_of_day_is_data(conn, make_renewal, tmp_path, monkeypatch) -> None:
    schedule = json.loads(reminders.SCHEDULE_PATH.read_text(encoding="utf-8"))
    assert schedule["send_time"] == "10:00"
    schedule["send_time"] = "15:30"
    edited = tmp_path / "schedule.json"
    edited.write_text(json.dumps(schedule), encoding="utf-8")
    monkeypatch.setattr(reminders, "SCHEDULE_PATH", edited)

    renewal = make_renewal()
    clock.set_fixed(at(25, 15, 29))
    assert tick().sent == []
    clock.set_fixed(at(25, 15, 30))
    assert tick().sent == [(renewal["id"], 1)]


# ------------------------------------------------------------------ the gate decides


@pytest.mark.parametrize("changes", [
    {"opted_out_at": "2026-11-20T10:00:00+05:30"},
    {"consent_opted_in": 0},
    {"handled_by": "operator", "handoff_reason": "asked for a person"},
    {"state": "engaged"},
    {"state": "quotes_shown"},
    {"state": "payment_pending"},
    {"state": "issued"},
    {"state": "closed", "closed_reason": "sold"},
    {"snooze_until": "2026-12-01T10:00:00+05:30"},
])
def test_the_gate_decides_and_a_blocked_renewal_is_not_audited_on_every_tick(conn, make_renewal, changes) -> None:
    renewal = make_renewal(**changes)
    assert reminders.can_send(renewal, clock.now())[0] is False
    for _ in range(3):
        assert tick().sent == []
        clock.advance(minutes=1)
    assert sent_to(conn, renewal["id"]) == []
    assert actions(conn, renewal["id"]) == []  # nothing is written for a renewal the gate holds back
    assert row(conn, renewal["id"]) == renewal


def test_the_scheduler_skips_sample_history_rows(conn, make_renewal) -> None:
    """The background rows of the demo book are sample history: the scheduler never sends to one on its own.
    The console's button still does, because there a person pressed it."""
    sample, real = make_renewal(is_sample_history=1), make_renewal()
    moment, sent = at(25, 10), []
    while moment <= at(31, 10, month=12):
        clock.set_fixed(moment)
        sent += tick().sent
        moment += timedelta(hours=12)
    assert [renewal_id for renewal_id, _ in sent] == [real["id"]] * 5
    assert sent_to(conn, sample["id"]) == [] and actions(conn, sample["id"]) == []
    assert row(conn, sample["id"]) == sample
    assert conn.execute("SELECT COUNT(*) FROM reminder_queue").fetchone()[0] == 0

    assert send_reminder(sample["id"], "operator").sent is True


def test_the_scheduler_does_not_send_a_sample_rows_asked_for_reminder(conn, make_renewal) -> None:
    sample = make_renewal(is_sample_history=1, state="engaged", reminders_sent=1, snooze_until=clock.iso(at(25, 9)))
    assert reminders.can_send(sample, clock.now()) == (True, None)
    assert tick().sent == [] and sent_to(conn, sample["id"]) == []


def test_the_reminder_cap_holds_for_the_scheduler(conn, make_renewal, monkeypatch) -> None:
    monkeypatch.setenv("RENEWALS_REMINDER_CAP", "1")
    renewal = make_renewal()
    assert len(tick().sent) == 1
    clock.set_fixed(at(10, 10, month=12))  # the day of step 2
    assert tick().sent == []
    assert templates_sent(conn, renewal["id"]) == ["renewal_first"]


def test_a_reply_stops_the_schedule(conn, make_renewal) -> None:
    renewal = make_renewal()
    tick()
    clock.advance(hours=2)
    asyncio.run(handle_inbound(renewal["id"], InboundMessage(kind="text", text="what is covered?"), assistant=Stub()))
    for moment in (at(10, 10, month=12), at(18, 10, month=12), at(24, 10, month=12), at(28, 10, month=12)):
        clock.set_fixed(moment)
        assert tick().sent == []
    assert [name for name in templates_sent(conn, renewal["id"]) if name] == ["renewal_first"]


def test_a_reminder_sent_from_the_console_counts(conn, make_renewal) -> None:
    """The console sent step 1 the evening before its day. The scheduler does not send it again, and step 2
    still waits for its own day."""
    renewal = make_renewal()
    clock.set_fixed(at(24, 18))
    assert send_reminder(renewal["id"], "operator").step == 1
    for moment in (at(25, 10), at(26, 10), at(9, 10, month=12)):
        clock.set_fixed(moment)
        assert tick().sent == []
    clock.set_fixed(at(10, 10, month=12))
    assert tick().sent == [(renewal["id"], 2)]
    assert templates_sent(conn, renewal["id"]) == ["renewal_first", "renewal_followup"]


def test_the_reminder_an_owner_asked_for_goes_out_once(conn, make_renewal) -> None:
    """"Remind me later": the one reminder goes out when the date has passed, and the schedule stays stopped."""
    asked = at(28, 16, 20)
    renewal = make_renewal(state="quotes_shown", reminders_sent=1, snooze_until=clock.iso(asked),
                           last_reminder_at=clock.iso(at(25, 10)))
    clock.set_fixed(asked - timedelta(minutes=1))
    assert tick().sent == []
    clock.set_fixed(asked)
    assert tick().sent == [(renewal["id"], 2)]
    after = row(conn, renewal["id"])
    assert after["snooze_until"] is None and after["state"] == "quotes_shown"
    for moment in (asked + timedelta(minutes=5), at(10, 10, month=12), at(24, 10, month=12)):
        clock.set_fixed(moment)
        assert tick().sent == []
    assert len(sent_to(conn, renewal["id"])) == 1


def test_one_broken_renewal_does_not_stop_the_others(conn, make_renewal) -> None:
    broken, fine = make_renewal(), make_renewal()
    conn.execute("UPDATE renewals SET record = '{not json' WHERE id = ?", (broken["id"],))
    result = tick()
    assert result.sent == [(fine["id"], 1)] and result.errors == 1
    assert sent_to(conn, broken["id"]) == [] and row(conn, broken["id"])["reminders_sent"] == 0


def test_a_tick_leaves_its_mark(conn, make_renewal) -> None:
    from app import runtime

    make_renewal()
    assert runtime.get(conn, "scheduler_last_tick") is None
    result = tick()
    mark = json.loads(runtime.get(conn, "scheduler_last_tick"))
    assert mark == {"at": clock.iso(), "sent": 1, "queued": 0, "dropped": 0, "errors": 0}
    assert result.as_dict()["sent"] == 1


# ------------------------------------------------------------------ the loop in the web app


async def test_the_runner_ticks_then_waits_and_survives_a_failing_tick() -> None:
    calls: list[int] = []
    waits: list[float] = []

    def one_tick() -> None:
        calls.append(len(calls) + 1)
        if len(calls) == 2:
            raise RuntimeError("the database was busy")

    async def no_sleep(seconds: float) -> None:
        waits.append(seconds)
        if len(waits) == 3:
            runner.request_stop()

    runner = Runner(interval=45, sleep=no_sleep, tick=one_tick)
    await asyncio.wait_for(runner.run(), timeout=10)
    assert calls == [1, 2, 3] and waits == [45, 45, 45]  # a tick first, then the wait; the failure went no further


async def test_the_runner_takes_its_interval_from_the_settings(monkeypatch) -> None:
    monkeypatch.setenv("RENEWALS_SCHEDULER_INTERVAL_SECONDS", "7")
    waits: list[float] = []

    async def no_sleep(seconds: float) -> None:
        waits.append(seconds)
        runner.request_stop()

    runner = Runner(sleep=no_sleep, tick=lambda: None)
    await asyncio.wait_for(runner.run(), timeout=10)
    assert waits == [7]


async def test_the_runner_starts_and_stops() -> None:
    ticked = asyncio.Event()
    loop = asyncio.get_running_loop()
    runner = Runner(interval=3600, tick=lambda: loop.call_soon_threadsafe(ticked.set))
    assert runner.running is False
    runner.start()
    await asyncio.wait_for(ticked.wait(), timeout=10)
    assert runner.running is True
    await asyncio.wait_for(runner.stop(), timeout=10)  # the hour-long wait is cut short, not slept
    assert runner.running is False


def test_the_web_app_starts_no_scheduler_by_default(app, client, conn, make_renewal) -> None:
    make_renewal()
    assert app.state.scheduler is None
    assert client.get("/healthz").status_code == 200


def test_the_web_app_starts_and_stops_the_scheduler_when_it_is_switched_on(monkeypatch, conn, make_renewal) -> None:
    from app.main import create_app

    monkeypatch.setenv("RENEWALS_SCHEDULER", "on")
    renewal = make_renewal()
    web_app = create_app(seed_on_start=False)
    with TestClient(web_app) as web:
        runner = web_app.state.scheduler
        assert runner is not None and runner.running is True
        assert web.get("/healthz").status_code == 200
    assert runner.running is False  # stopping waits for the tick that was running, so its work is whole
    assert templates_sent(conn, renewal["id"]) == ["renewal_first"]
