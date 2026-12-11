"""RR-334 (drill finding F-FAIL-1): a short channel outage at send time no longer drops the day's reminder.

A transient refusal (the channel raised, the Cloud API could not be reached, the Cloud API rate limit) is
not the day's answer: the reminder waits in ``reminder_queue`` for a retry, the first one due within five
minutes, the tries capped by RENEWALS_SEND_RETRY_MAX_TRIES. Past the cap it is dropped with its last
reason. A refusal by rule stays dropped, as before. A retry passes the same gate as a first send, and no
step is ever sent twice. The same holds for the quiet-hours release.

The clock is the product's own, held by the tests. The WhatsApp Cloud cases talk to the local mock server
only. No key, no network.
"""

from __future__ import annotations

import importlib
import socket
from datetime import datetime
from typing import Any, Iterator

import pytest

from app import audit, clock, db
from app.channel import refusals
from app.channel import whatsapp_cloud as wc
from app.channel.mock_cloud_server import MockCloudServer
from app.channel.simulator import WINDOW_CLOSED_REASON, SimulatorChannel
from app.config import ConfigError, get_settings
from app.engine import pause
from app.engine.conversation import handle_inbound
from app.engine.reminders import send_reminder
from app.interfaces import ChannelLimitError, ChannelRefused
from app.models import AssistantReply, InboundMessage
from app.scheduler import queue as reminder_queue
from app.scheduler import tick

tick_module = importlib.import_module("app.scheduler.tick")  # the package's ``tick`` name is the function

QUIET = "21:00-09:00"
TOKEN = "placeholder-token-for-tests-only"


def at(day: int, hour: int, minute: int = 0, month: int = 11) -> datetime:
    return datetime(2026, month, day, hour, minute, tzinfo=clock.IST)


def row(conn, renewal_id: int) -> dict:
    return dict(conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal_id,)).fetchone())


def reminders_to(conn, renewal_id: int) -> list[str]:
    rows = conn.execute(
        "SELECT template_name FROM messages WHERE renewal_id = ? AND direction = 'out' AND category = 'template'"
        " ORDER BY id", (renewal_id,),
    )
    return [item["template_name"] for item in rows]


def queue_rows(conn, renewal_id: int) -> list[dict]:
    rows = conn.execute("SELECT * FROM reminder_queue WHERE renewal_id = ? ORDER BY id", (renewal_id,))
    return [dict(item) for item in rows]


def actions(conn, renewal_id: int) -> list[str]:
    return [item["action"] for item in audit.list(conn, renewal_id)]


class Outage:
    """The simulator's send, broken for as long as ``down`` is true: it raises, as a channel that is down does."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, error: BaseException | None = None) -> None:
        self.down = True
        self.calls = 0
        self.error = error or ConnectionError("the channel is down (synthetic)")
        real = SimulatorChannel.send
        outage = self

        def send(channel, conn, renewal_id, message):
            outage.calls += 1
            if outage.down:
                raise outage.error
            return real(channel, conn, renewal_id, message)

        monkeypatch.setattr(SimulatorChannel, "send", send)


class Stub:
    async def reply(self, ctx) -> AssistantReply:
        return AssistantReply(text="Here is what I can tell you.", answered_by="simulated")


# ------------------------------------------------------------------ the drill's case, at tick level (C2)


def test_a_channel_exception_at_send_time_is_retried_within_five_minutes_and_sent_once(
    conn, make_renewal, monkeypatch
) -> None:
    """F-FAIL-1: the 10:00 tick meets an outage; the channel is back at 10:05; the step-1 reminder goes out then."""
    renewal = make_renewal()  # ends 25 Dec 2026: step 1 is due on 25 Nov at 10:00
    outage = Outage(monkeypatch)
    first = tick()
    assert (first.sent, first.dropped, first.errors) == ([], [], 0)
    assert first.retrying == [(renewal["id"], 1)]
    assert "reminder_dropped" not in actions(conn, renewal["id"])
    assert row(conn, renewal["id"])["reminders_sent"] == 0

    outage.down = False
    clock.set_fixed(at(25, 10, 5))
    back = tick()
    assert back.sent == [(renewal["id"], 1)]
    assert reminders_to(conn, renewal["id"]) == ["renewal_first"]
    assert row(conn, renewal["id"])["reminders_sent"] == 1

    for moment in (at(25, 10, 6), at(25, 18, 0), at(26, 10, 0), at(9, 10, 0, month=12)):
        clock.set_fixed(moment)
        later = tick()
        assert (later.sent, later.retrying, later.dropped) == ([], [], [])
    clock.set_fixed(at(10, 10, 0, month=12))  # day -15: step 2 on its own day, not step 1 late
    assert tick().sent == [(renewal["id"], 2)]
    assert reminders_to(conn, renewal["id"]) == ["renewal_first", "renewal_followup"]


def test_the_first_retry_is_due_within_five_minutes_and_not_before_its_time(conn, make_renewal, monkeypatch) -> None:
    renewal = make_renewal()
    outage = Outage(monkeypatch)
    tick()
    (held,) = queue_rows(conn, renewal["id"])
    assert held["status"] == reminder_queue.QUEUED and held["queued_by"] == "scheduler"
    retry_at = clock.parse(held["release_at"])
    assert at(25, 10, 0) < retry_at <= at(25, 10, 5)

    calls = outage.calls
    clock.set_fixed(at(25, 10, 4))
    early = tick()
    assert (early.sent, early.retrying, early.dropped) == ([], [], []) and outage.calls == calls  # not tried yet


def test_the_retry_spacing_and_the_cap_are_settings_with_conservative_defaults(monkeypatch) -> None:
    settings = get_settings()
    assert settings.send_retry_minutes == 5
    assert settings.send_retry_max_tries == 4
    monkeypatch.setenv("RENEWALS_SEND_RETRY_MINUTES", "2")
    monkeypatch.setenv("RENEWALS_SEND_RETRY_MAX_TRIES", "6")
    settings = get_settings()
    assert (settings.send_retry_minutes, settings.send_retry_max_tries) == (2, 6)


@pytest.mark.parametrize("name, value", [
    ("RENEWALS_SEND_RETRY_MINUTES", "0"),
    ("RENEWALS_SEND_RETRY_MINUTES", "soon"),
    ("RENEWALS_SEND_RETRY_MAX_TRIES", "0"),
    ("RENEWALS_SEND_RETRY_MAX_TRIES", "many"),
])
def test_a_bad_retry_setting_is_refused(monkeypatch, name, value) -> None:
    monkeypatch.setenv(name, value)
    with pytest.raises(ConfigError):
        get_settings()


# ------------------------------------------------------------------ the cap


def test_the_tries_are_capped_and_past_the_cap_the_reminder_is_dropped_with_its_last_reason(
    conn, make_renewal, monkeypatch
) -> None:
    monkeypatch.setenv("RENEWALS_SEND_RETRY_MAX_TRIES", "3")
    renewal = make_renewal()
    outage = Outage(monkeypatch)
    assert tick().retrying == [(renewal["id"], 1)]                       # try 1 at 10:00
    clock.set_fixed(at(25, 10, 5))
    assert tick().retrying == [(renewal["id"], 1)]                       # try 2 at 10:05; the next is 10 minutes on
    clock.set_fixed(at(25, 10, 14))
    assert tick().retrying == [] and outage.calls == 2                   # not before its time
    outage.error = TimeoutError()
    clock.set_fixed(at(25, 10, 15))
    last = tick()                                                        # try 3: the cap
    assert (last.retrying, last.dropped, last.errors) == ([], [(renewal["id"], 1)], 0)
    assert outage.calls == 3

    (dropped,) = audit.list(conn, renewal["id"], action="reminder_dropped")
    assert dropped["detail"]["step"] == 1
    assert dropped["detail"]["reason"] == refusals.channel_failed_reason(TimeoutError())  # its last reason
    retries = audit.list(conn, renewal["id"], action="reminder_retry")
    assert [item["detail"]["tries"] for item in retries] == [1, 2]
    assert all(item["detail"]["max_tries"] == 3 for item in retries)
    (held,) = queue_rows(conn, renewal["id"])
    assert held["status"] == reminder_queue.DROPPED and held["outcome"] == dropped["detail"]["reason"]

    for moment in (at(25, 10, 30), at(25, 16, 0), at(26, 10, 0)):     # dealt with for the day, as before
        clock.set_fixed(moment)
        assert tick().retrying == [] and outage.calls == 3
    outage.down = False
    clock.set_fixed(at(10, 10, 0, month=12))                             # the next day of the schedule
    assert tick().sent == [(renewal["id"], 1)]


def test_a_cap_of_one_try_keeps_the_old_behaviour(conn, make_renewal, monkeypatch) -> None:
    monkeypatch.setenv("RENEWALS_SEND_RETRY_MAX_TRIES", "1")
    renewal = make_renewal()
    Outage(monkeypatch)
    result = tick()
    assert (result.retrying, result.dropped) == ([], [(renewal["id"], 1)])
    assert actions(conn, renewal["id"]) == ["send_refused", "reminder_refused", "reminder_dropped"]


# ------------------------------------------------------------------ refusals by rule stay dropped


@pytest.mark.parametrize("error", [
    pytest.param(ChannelRefused(WINDOW_CLOSED_REASON), id="closed 24-hour window"),
    pytest.param(ChannelLimitError("A message can have at most 3 reply buttons; this one has 4."), id="ChannelLimitError"),
    pytest.param(ChannelRefused(wc.OPTED_OUT_REASON), id="opt-out at the channel"),
    pytest.param(ChannelRefused(wc.SUPPRESSED_REASON), id="number stopped at Meta"),
    pytest.param(ChannelRefused("There is no approved template for renewal_first, so it is not sent."), id="missing template"),
    pytest.param(ChannelRefused("The template renewal_first (en) is PAUSED at Meta, so it is not sent."), id="paused template"),
    pytest.param(ChannelRefused("The owner's mobile number is not in international form, so no message is sent."),
                 id="bad number format"),
    pytest.param(ChannelRefused(wc._refusal_reason(401, 190)), id="refused token"),
    pytest.param(ChannelRefused(wc.SYNTHETIC_REASON), id="synthetic number on the real service"),
])
def test_a_refusal_by_rule_stays_dropped(conn, make_renewal, monkeypatch, error) -> None:
    renewal = make_renewal()
    Outage(monkeypatch, error)
    result = tick()
    assert (result.sent, result.retrying, result.dropped) == ([], [], [(renewal["id"], 1)])
    assert "reminder_retry" not in actions(conn, renewal["id"])
    clock.set_fixed(at(25, 10, 5))
    assert tick().dropped == [] and len(audit.list(conn, renewal["id"], action="send_refused")) == 1


# ------------------------------------------------------------------ the WhatsApp Cloud channel


def _free_port() -> int:
    """A loopback port nothing listens on: the Cloud API cannot be reached there."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


@pytest.fixture
def mock() -> Iterator[MockCloudServer]:
    with MockCloudServer(expected_token=TOKEN) as server:
        yield server


@pytest.fixture
def cloud(monkeypatch: pytest.MonkeyPatch, mock: MockCloudServer) -> MockCloudServer:
    monkeypatch.setenv(wc.CHANNEL_ENV, "whatsapp_cloud")
    monkeypatch.setenv(wc.TOKEN_ENV, TOKEN)
    monkeypatch.setenv(wc.PHONE_NUMBER_ID_ENV, "000000000000001")
    monkeypatch.setenv(wc.API_BASE_ENV, mock.base_url)
    monkeypatch.setenv(wc.API_VERSION_ENV, "vTEST")
    monkeypatch.setenv(wc.TIMEOUT_ENV, "0.5")
    return mock


def _posts(mock: MockCloudServer) -> list[Any]:
    return [item for item in mock.requests if item.method == "POST"]


def test_a_cloud_send_that_cannot_reach_the_api_is_retried_when_it_is_back(
    conn, make_renewal, cloud, monkeypatch
) -> None:
    renewal = make_renewal()
    monkeypatch.setenv(wc.API_BASE_ENV, f"http://127.0.0.1:{_free_port()}")  # nothing listens: not reached
    first = tick()
    assert (first.sent, first.retrying, first.dropped) == ([], [(renewal["id"], 1)], [])
    (refused,) = audit.list(conn, renewal["id"], action="send_refused")
    assert refused["detail"]["reason"] == wc.NOT_REACHED_REASON
    assert conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0] == 0

    monkeypatch.setenv(wc.API_BASE_ENV, cloud.base_url)  # the service is reachable again
    clock.set_fixed(at(25, 10, 5))
    assert tick().sent == [(renewal["id"], 1)]
    assert len(_posts(cloud)) == 1 and reminders_to(conn, renewal["id"]) == ["renewal_first"]
    clock.set_fixed(at(25, 10, 30))
    assert tick().sent == [] and len(_posts(cloud)) == 1


def test_a_cloud_rate_limit_is_retried_later_not_dropped(conn, make_renewal, cloud) -> None:
    renewal = make_renewal()
    cloud.script(("error", 429, 130429, "Rate limit hit (synthetic)"))
    first = tick()
    assert first.retrying == [(renewal["id"], 1)] and len(_posts(cloud)) == 1
    (refused,) = audit.list(conn, renewal["id"], action="send_refused")
    assert refused["detail"]["reason"] == wc.RATE_LIMIT_REASON

    clock.set_fixed(at(25, 10, 5))
    assert tick().sent == [(renewal["id"], 1)] and len(_posts(cloud)) == 2
    assert row(conn, renewal["id"])["reminders_sent"] == 1


def test_a_cloud_refusal_by_rule_is_not_retried(conn, make_renewal, cloud) -> None:
    renewal = make_renewal()
    cloud.script(("error", 400, 131047, "Re-engagement message (synthetic)"))
    assert tick().dropped == [(renewal["id"], 1)]
    clock.set_fixed(at(25, 10, 5))
    assert tick().sent == [] and len(_posts(cloud)) == 1


@pytest.mark.parametrize("behaviour", ["http_500", "drop"])
def test_an_unknown_outcome_counts_as_sent_and_is_never_retried(conn, make_renewal, cloud, behaviour) -> None:
    renewal = make_renewal()
    cloud.script(behaviour)
    result = tick()
    assert (result.sent, result.retrying, result.dropped) == ([(renewal["id"], 1)], [], [])
    assert row(conn, renewal["id"])["reminders_sent"] == 1
    for moment in (at(25, 10, 5), at(25, 10, 15), at(25, 12, 0), at(26, 10, 0)):
        clock.set_fixed(moment)
        assert tick().sent == []
    assert len(_posts(cloud)) == 1
    assert conn.execute("SELECT status FROM messages WHERE renewal_id = ?", (renewal["id"],)).fetchone()[0] == "unknown"
    assert queue_rows(conn, renewal["id"]) == []


# ------------------------------------------------------------------ the quiet-hours release (_release_one)


@pytest.fixture
def quiet_nights(monkeypatch) -> None:
    monkeypatch.setenv("RENEWALS_SCHEDULER", "on")
    monkeypatch.setenv("RENEWALS_QUIET_HOURS", QUIET)


def test_the_quiet_hours_release_retries_a_transient_failure_too(conn, make_renewal, monkeypatch, quiet_nights) -> None:
    renewal = make_renewal()
    clock.set_fixed(at(25, 22, 0))
    assert send_reminder(renewal["id"], "operator").sent is False  # queued by the console's button until 09:00

    outage = Outage(monkeypatch)
    clock.set_fixed(at(26, 9, 0))
    released = tick()
    assert (released.sent, released.dropped, released.retrying) == ([], [], [(renewal["id"], 1)])
    (held,) = queue_rows(conn, renewal["id"])
    assert held["status"] == reminder_queue.QUEUED and held["queued_by"] == "operator"
    assert at(26, 9, 0) < clock.parse(held["release_at"]) <= at(26, 9, 5)

    outage.down = False
    clock.set_fixed(at(26, 9, 5))
    assert tick().sent == [(renewal["id"], 1)]
    (held,) = queue_rows(conn, renewal["id"])
    assert held["status"] == reminder_queue.SENT
    (sent,) = audit.list(conn, renewal["id"], action="reminder_sent")
    assert sent["actor"] == "operator" and sent["detail"]["queued_by"] == "operator"  # who queued it is kept
    clock.set_fixed(at(26, 10, 0))
    assert tick().sent == [] and reminders_to(conn, renewal["id"]) == ["renewal_first"]


def test_the_quiet_hours_release_is_capped_the_same_way(conn, make_renewal, monkeypatch, quiet_nights) -> None:
    monkeypatch.setenv("RENEWALS_SEND_RETRY_MAX_TRIES", "2")
    renewal = make_renewal()
    clock.set_fixed(at(25, 22, 0))
    send_reminder(renewal["id"], "operator")
    Outage(monkeypatch)
    clock.set_fixed(at(26, 9, 0))
    assert tick().retrying == [(renewal["id"], 1)]
    clock.set_fixed(at(26, 9, 5))
    assert tick().dropped == [(renewal["id"], 1)]
    (held,) = queue_rows(conn, renewal["id"])
    assert held["status"] == reminder_queue.DROPPED and held["outcome"].startswith(refusals.CHANNEL_FAILED_PREFIX)


def test_the_quiet_hours_release_still_drops_a_refusal_by_rule(conn, make_renewal, monkeypatch, quiet_nights) -> None:
    renewal = make_renewal()
    clock.set_fixed(at(25, 22, 0))
    send_reminder(renewal["id"], "operator")
    Outage(monkeypatch, ChannelRefused(WINDOW_CLOSED_REASON))
    clock.set_fixed(at(26, 9, 0))
    result = tick()
    assert (result.retrying, result.dropped) == ([], [(renewal["id"], 1)])


# ------------------------------------------------------------------ a retry passes the same gate as a first send


def test_a_retry_due_in_quiet_hours_waits_for_the_morning(conn, make_renewal, monkeypatch) -> None:
    monkeypatch.setenv("RENEWALS_SCHEDULER", "on")
    monkeypatch.setenv("RENEWALS_QUIET_HOURS", "10:03-11:00")  # quiet hours begin before the retry is due
    clock.set_fixed(at(25, 10, 0))
    renewal = make_renewal()
    outage = Outage(monkeypatch)
    assert tick().retrying == [(renewal["id"], 1)]
    outage.down = False
    clock.set_fixed(at(25, 10, 5))
    held = tick()
    assert (held.sent, held.dropped) == ([], []) and outage.calls == 1
    (waiting,) = queue_rows(conn, renewal["id"])
    assert waiting["status"] == reminder_queue.QUEUED and clock.parse(waiting["release_at"]) == at(25, 11, 0)
    clock.set_fixed(at(25, 11, 0))
    assert tick().sent == [(renewal["id"], 1)]


def test_a_retry_set_for_after_quiet_hours_keeps_its_own_time(conn, make_renewal, monkeypatch) -> None:
    """Quiet hours that end before the retry is due do not bring it forward: the spacing holds."""
    monkeypatch.setenv("RENEWALS_SCHEDULER", "on")
    monkeypatch.setenv("RENEWALS_QUIET_HOURS", "10:01-10:02")
    renewal = make_renewal()
    outage = Outage(monkeypatch)
    tick()
    (held,) = queue_rows(conn, renewal["id"])
    clock.set_fixed(datetime(2026, 11, 25, 10, 1, 30, tzinfo=clock.IST))
    assert tick().quiet is True
    (still,) = queue_rows(conn, renewal["id"])
    assert still["release_at"] == held["release_at"] and clock.parse(still["release_at"]) > at(25, 10, 2)
    outage.down = False
    clock.set_fixed(at(25, 10, 3))
    assert tick().sent == [] and outage.calls == 1
    clock.set_fixed(clock.parse(held["release_at"]))
    assert tick().sent == [(renewal["id"], 1)]


def test_a_retry_is_dropped_when_the_owner_replied_meanwhile(conn, make_renewal, monkeypatch) -> None:
    import asyncio

    renewal = make_renewal()
    outage = Outage(monkeypatch)
    tick()
    outage.down = False
    clock.set_fixed(at(25, 10, 2))
    asyncio.run(handle_inbound(renewal["id"], InboundMessage(kind="text", text="Is my car covered?"), assistant=Stub()))
    clock.set_fixed(at(25, 10, 5))
    result = tick()
    assert (result.sent, result.dropped) == ([], [(renewal["id"], 1)])
    (dropped,) = audit.list(conn, renewal["id"], action="reminder_dropped")
    assert dropped["detail"]["reason"] == reminder_queue.REPLIED_SINCE
    assert reminders_to(conn, renewal["id"]) == []


def test_a_retry_is_dropped_when_the_owner_has_no_consent_any_more(conn, make_renewal, monkeypatch) -> None:
    renewal = make_renewal()
    outage = Outage(monkeypatch)
    tick()
    outage.down = False
    conn.execute("UPDATE renewals SET consent_opted_in = 0 WHERE id = ?", (renewal["id"],))
    clock.set_fixed(at(25, 10, 5))
    assert tick().dropped == [(renewal["id"], 1)] and reminders_to(conn, renewal["id"]) == []


def test_a_retry_waits_while_a_stop_condition_pauses_sending(conn, make_renewal, monkeypatch) -> None:
    renewal = make_renewal()
    outage = Outage(monkeypatch)
    tick()
    outage.down = False
    with db.transaction(conn):
        pause.trigger(conn, "data_incident", detail="Test incident", by="Test Operator", actor="operator")
    clock.set_fixed(at(25, 10, 5))
    held = tick()
    assert held.paused is True and (held.sent, held.dropped) == ([], [])
    assert queue_rows(conn, renewal["id"])[0]["status"] == reminder_queue.QUEUED
    with db.transaction(conn):
        pause.resume(conn, reviewer="Test Reviewer", note="Reviewed; nothing went out that should not have.")
    clock.set_fixed(at(25, 10, 30))
    assert tick().sent == [(renewal["id"], 1)]


def test_a_retry_respects_the_reminder_cap(conn, make_renewal, monkeypatch) -> None:
    monkeypatch.setenv("RENEWALS_REMINDER_CAP", "1")
    renewal = make_renewal()
    outage = Outage(monkeypatch)
    tick()
    outage.down = False
    conn.execute("UPDATE renewals SET reminders_sent = 1 WHERE id = ?", (renewal["id"],))  # the cap is reached meanwhile
    clock.set_fixed(at(25, 10, 5))
    result = tick()
    assert result.sent == [] and result.dropped == [(renewal["id"], 1)]


def test_a_step_sent_by_hand_while_a_retry_waits_is_not_sent_again(conn, make_renewal, monkeypatch) -> None:
    renewal = make_renewal()
    outage = Outage(monkeypatch)
    tick()
    outage.down = False
    clock.set_fixed(at(25, 10, 2))
    assert send_reminder(renewal["id"], "operator").sent is True  # a person presses Send reminder meanwhile
    clock.set_fixed(at(25, 10, 5))
    result = tick()
    assert result.sent == [] and result.dropped == [(renewal["id"], 1)]
    (dropped,) = audit.list(conn, renewal["id"], action="reminder_dropped")
    assert dropped["detail"]["reason"] == reminder_queue.STEP_SENT_SINCE
    assert reminders_to(conn, renewal["id"]) == ["renewal_first"] and row(conn, renewal["id"])["reminders_sent"] == 1


def test_two_ticks_at_the_retry_moment_send_the_step_once(conn, make_renewal, monkeypatch) -> None:
    renewal = make_renewal()
    outage = Outage(monkeypatch)
    tick()
    outage.down = False
    clock.set_fixed(at(25, 10, 5))
    first, second = tick(), tick()
    assert (first.sent, second.sent) == ([(renewal["id"], 1)], [])
    assert reminders_to(conn, renewal["id"]) == ["renewal_first"]


def test_a_waiting_retry_keeps_the_renewal_out_of_the_due_pass(conn, make_renewal, monkeypatch) -> None:
    """While a retry waits, the due pass does not send the step a second way (nor the next step)."""
    renewal = make_renewal()
    outage = Outage(monkeypatch)
    tick()
    calls = outage.calls
    outage.down = False
    clock.set_fixed(at(25, 10, 3))
    result = tick()
    assert (result.sent, result.retrying, result.dropped) == ([], [], []) and outage.calls == calls


# ------------------------------------------------------------------ what a tick writes down, and the console


def test_a_tick_mark_counts_the_reminders_waiting_for_a_retry(conn, make_renewal, monkeypatch) -> None:
    import json

    from app import runtime

    make_renewal()
    Outage(monkeypatch)
    result = tick()
    mark = json.loads(runtime.get(conn, tick_module.LAST_TICK_KEY))
    assert mark["retrying"] == 1 and mark["dropped"] == 0 and mark["sent"] == 0
    assert result.as_dict()["retrying"] == 1


def test_the_console_shows_a_reminder_waiting_for_a_retry(conn, make_renewal, client, monkeypatch) -> None:
    monkeypatch.setenv("RENEWALS_SCHEDULER", "on")
    renewal = make_renewal()
    Outage(monkeypatch)
    tick()
    body = client.get(f"/api/console/renewals/{renewal['id']}").json()
    queued = body["queued"]
    assert queued is not None and queued["state"] == "retrying" and queued["step"] == 1
    retry = queued["retry"]
    assert retry["tries"] == 1 and retry["max_tries"] == 4
    assert retry["last_reason"] == refusals.channel_failed_reason(ConnectionError())
    assert retry["retry_at"] == queued["release_at"] and clock.parse(retry["retry_at"]) <= at(25, 10, 5)

    clock.set_fixed(at(25, 10, 6))  # its time has passed: the next tick tries it
    assert client.get(f"/api/console/renewals/{renewal['id']}").json()["queued"]["state"] == "overdue"


def test_a_quiet_hours_reminder_is_not_shown_as_a_retry(conn, make_renewal, client, monkeypatch, quiet_nights) -> None:
    renewal = make_renewal()
    clock.set_fixed(at(25, 22, 0))
    send_reminder(renewal["id"], "operator")
    queued = client.get(f"/api/console/renewals/{renewal['id']}").json()["queued"]
    assert queued["state"] == "waiting" and queued["retry"] is None


def test_the_console_page_has_words_for_a_reminder_waiting_for_a_retry() -> None:
    from pathlib import Path

    script = (Path(__file__).resolve().parents[1] / "web" / "js" / "console-detail.js").read_text(encoding="utf-8")
    assert "retrying:" in script and "queued.retry" in script


def test_the_audit_catalogue_lists_the_retry_action() -> None:
    assert "reminder_retry" in audit.ACTIONS
