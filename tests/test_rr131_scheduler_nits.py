"""RR-131: the non-blocking nits from the independent review of PR #14.

Each nit is small: the queue actions join the documentary catalogue, stale snooze wording is gone
from the docs, queued reminders are visible in the console while the scheduler is off, a release
days after ``release_at`` is re-gated rather than dropped as stale, the queue is pruned and read
bounded, ``_offered`` reads the schedule once, and a queued reminder released by the scheduler keeps
the actor who queued it. No key, no network.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from app import audit, clock
from app.engine import conversation, handlers_more, reminders
from app.engine.reminders import send_reminder
from app.scheduler import queue as reminder_queue
from app.scheduler import tick

ROOT = Path(__file__).resolve().parents[1]

QUIET = "21:00-09:00"


def at(day: int, hour: int, minute: int = 0, month: int = 11) -> datetime:
    return datetime(2026, month, day, hour, minute, tzinfo=clock.IST)


def row(conn, renewal_id: int) -> dict:
    return dict(conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal_id,)).fetchone())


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


# ------------------------------------------------------------------ nit 1: the catalogue


def test_the_audit_catalogue_lists_the_queue_actions() -> None:
    assert "reminder_queued" in audit.ACTIONS
    assert "reminder_dropped" in audit.ACTIONS


# ------------------------------------------------------------------ nit 2: the stale snooze wording


def test_the_docs_describe_the_three_snooze_choices() -> None:
    """The README and the PRD once said there was one snooze and no scheduler; the docs say what is built."""
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    prd = (ROOT / "docs" / "PRD.md").read_text(encoding="utf-8")

    assert "More than one snooze choice (there is one: 3 days)" not in readme
    assert "3 days, 7 days, a day before it ends" in readme

    assert "There is no background scheduler" not in prd
    assert "The demo has no background scheduler" not in prd
    assert "offers one snooze (3 days)" not in prd
    assert '"Remind me later" offers three snoozes (3 days, 7 days, a day before it ends)' in prd
    assert "Remind me in 3 days · Remind me in 7 days · A day before it ends" in prd
    assert "Built: 3 days, 7 days, a day before it ends." in prd
    # RR-16 built the queue as well; the docs no longer list it as never built.
    assert "A queue for messages blocked by quiet hours (they are refused with the reason)" not in readme
    assert "A retry worker for a reminder the channel refuses" in readme
    assert "A queue for messages blocked by quiet hours | Never built | Refused with the reason. |" not in prd
    assert "Built (section 4.3): with the scheduler on" in prd
    assert "A background scheduler, message queue, or retry worker" not in prd
    assert "sent from the console; no scheduler" not in prd
    assert "not queued" not in next(line for line in prd.splitlines() if line.startswith("| D-11 |"))
    # Section 4.3, which the "what is not in the first build" table points to, describes the queue.
    assert "quiet hours (section 4.2, FR-4) queue a reminder" in prd
    assert "nothing is dropped just because its release time has passed" in prd
    assert "even while the scheduler is off" in prd


# ------------------------------------------------------------------ nit 3: queued reminders in the console, and a late release


def test_queued_reminders_show_in_the_console_while_the_scheduler_is_off(conn, make_renewal, client, monkeypatch) -> None:
    """A reminder queued while the scheduler was on is still shown on the console once it is off."""
    monkeypatch.setenv("RENEWALS_SCHEDULER", "on")
    monkeypatch.setenv("RENEWALS_QUIET_HOURS", QUIET)
    renewal = make_renewal()
    clock.set_fixed(at(25, 22, 0))
    assert send_reminder(renewal["id"], "operator").sent is False  # queued by the console's button

    monkeypatch.setenv("RENEWALS_SCHEDULER", "off")  # no tick will ever release it now
    body = client.get(f"/api/console/renewals/{renewal['id']}").json()
    assert body["queued"] is not None
    assert body["queued"]["step"] == 1
    assert body["queued"]["release_at"] == clock.iso(at(26, 9, 0))
    assert body["queued"]["by"] == "operator"
    assert conn.execute("SELECT COUNT(*) FROM reminder_queue WHERE status = 'queued'").fetchone()[0] == 1


def test_a_release_days_after_release_at_is_re_gated_not_dropped_as_stale(conn, make_renewal, quiet_nights, late_schedule) -> None:
    """The process was down for days and the step was sent from the console meanwhile. When the scheduler
    returns, the queued reminder is released through the normal re-gate (STEP_SENT_SINCE), not dropped as stale."""
    renewal = make_renewal()
    clock.set_fixed(at(25, 22, 30))
    assert tick().queued == [(renewal["id"], 1)]

    clock.set_fixed(at(27, 12, 0))  # days later, the console sent the same step
    assert send_reminder(renewal["id"], "operator").sent is True

    clock.set_fixed(at(30, 9, 0))  # the scheduler is back, long after release_at
    assert tick().dropped == [(renewal["id"], 1)]
    (dropped,) = audit.list(conn, renewal["id"], action="reminder_dropped")
    assert dropped["detail"]["reason"] == reminder_queue.STEP_SENT_SINCE
    assert row(conn, renewal["id"])["reminders_sent"] == 1


def test_a_release_days_after_release_at_still_goes_out_through_the_gate(
    conn, make_renewal, quiet_nights, late_schedule
) -> None:
    """The process was down for days and nothing else happened. On return, the queued reminder is
    released through the normal gate rather than dropped as stale."""
    renewal = make_renewal()
    clock.set_fixed(at(25, 22, 30))
    assert tick().queued == [(renewal["id"], 1)]

    clock.set_fixed(at(30, 9, 0))  # the scheduler is back, long after release_at
    result = tick()
    assert result.sent == [(renewal["id"], 1)] and result.dropped == []
    (sent,) = audit.list(conn, renewal["id"], action="reminder_sent")
    assert sent["detail"]["queued_by"] == "scheduler"
    assert row(conn, renewal["id"])["reminders_sent"] == 1


def test_the_console_timeline_shows_the_operator_who_queued_the_reminder(
    conn, make_renewal, client, quiet_nights
) -> None:
    """The release is audited as the operator, so the console timeline names them, not 'system'."""
    renewal = make_renewal()
    clock.set_fixed(at(25, 22, 0))
    assert send_reminder(renewal["id"], "operator").sent is False

    clock.set_fixed(at(26, 9, 0))
    assert tick().sent == [(renewal["id"], 1)]
    body = client.get(f"/api/console/renewals/{renewal['id']}").json()
    timeline = [item for item in body["audit"] if item["action"] == "reminder_sent"]
    assert timeline and timeline[-1]["actor"] == "operator"


# ------------------------------------------------------------------ nit 4: prune, bound, read once


def test_prune_removes_only_sent_rows_older_than_a_few_days(conn, make_renewal, quiet_nights) -> None:
    sent = make_renewal()
    clock.set_fixed(at(25, 10, 0))
    held = reminder_queue.hold(conn, sent, 1, by="scheduler", reason="Quiet hours", now=at(25, 10, 0))
    reminder_queue.mark_sent(conn, held["id"], None, now=at(26, 9, 0))  # done on 26 Nov

    dropped = make_renewal(state="engaged", reminders_sent=1)
    clock.set_fixed(at(26, 10, 0))
    held = reminder_queue.hold(conn, dropped, 2, by="scheduler", reason="Quiet hours", now=at(26, 10, 0))
    dropped_id = held["id"]
    reminder_queue.drop(conn, held, "The owner replied after this reminder was queued", now=at(26, 11, 0))

    queued = make_renewal(state="engaged", reminders_sent=1)
    clock.set_fixed(at(27, 10, 0))
    still = reminder_queue.hold(conn, queued, 2, by="operator", reason="Quiet hours", now=at(27, 10, 0))

    assert reminder_queue.prune(conn, now=at(30, 12, 0)) == 1  # only the sent row from 26 Nov is old
    left = [dict(item) for item in conn.execute("SELECT id, status FROM reminder_queue ORDER BY id")]
    assert [(item["id"], item["status"]) for item in left] == [(dropped_id, "dropped"), (still["id"], "queued")]


def test_prune_leaves_recent_sent_rows_alone(conn, make_renewal, quiet_nights) -> None:
    renewal = make_renewal()
    clock.set_fixed(at(25, 10, 0))
    held = reminder_queue.hold(conn, renewal, 1, by="scheduler", reason="Quiet hours", now=at(25, 10, 0))
    reminder_queue.mark_sent(conn, held["id"], None, now=at(27, 9, 0))  # done only a day ago
    assert reminder_queue.prune(conn, now=at(28, 12, 0)) == 0


def test_last_queued_returns_the_latest_moment_per_renewal(conn, make_renewal, quiet_nights) -> None:
    a, b = make_renewal(), make_renewal()
    clock.set_fixed(at(25, 10, 0))
    first = reminder_queue.hold(conn, a, 1, by="scheduler", reason="Quiet hours", now=at(25, 10, 0))
    reminder_queue.mark_sent(conn, first["id"], None, now=at(25, 11, 0))
    clock.set_fixed(at(26, 10, 0))
    reminder_queue.hold(conn, b, 1, by="scheduler", reason="Quiet hours", now=at(26, 10, 0))
    clock.set_fixed(at(27, 10, 0))
    reminder_queue.hold(conn, a, 2, by="scheduler", reason="Quiet hours", now=at(27, 10, 0))

    assert reminder_queue.last_queued(conn) == {a["id"]: at(27, 10, 0), b["id"]: at(26, 10, 0)}


def test_last_queued_reads_only_the_newest_rows(conn, make_renewal, quiet_nights, monkeypatch) -> None:
    """The table is pruned, and this first look is bounded too; a renewal it misses is re-read exactly
    by ``last_queued_for`` inside the send transaction."""
    renewals = [make_renewal() for _ in range(3)]
    monkeypatch.setattr(reminder_queue, "LAST_QUEUED_LIMIT", 2)
    for index, renewal in enumerate(renewals):
        when = at(25 + index, 10, 0)
        reminder_queue.hold(conn, renewal, 1, by="scheduler", reason="Quiet hours", now=when)

    assert set(reminder_queue.last_queued(conn)) == {renewals[1]["id"], renewals[2]["id"]}


def test_the_bounded_first_look_is_corrected_inside_the_send_transaction(
    conn, make_renewal, quiet_nights, monkeypatch
) -> None:
    """A renewal the bounded first look misses is re-read exactly before anything is sent, so it is not sent twice."""
    renewal = make_renewal()
    clock.set_fixed(at(25, 10, 0))
    held = reminder_queue.hold(conn, renewal, 1, by="scheduler", reason="Quiet hours", now=at(25, 10, 0))
    reminder_queue.mark_sent(conn, held["id"], None, now=at(25, 10, 0))  # dealt with today, outside the bound
    closed = make_renewal(state="closed")
    reminder_queue.record_dropped(conn, closed["id"], 1, "refused", now=at(25, 10, 0))  # a newer row

    monkeypatch.setattr(reminder_queue, "LAST_QUEUED_LIMIT", 1)
    result = tick()
    assert (renewal["id"], 1) not in result.sent and (renewal["id"], 1) not in result.queued


def test_the_tick_prunes_sent_rows_past_the_keep_days(conn, make_renewal) -> None:
    renewal = make_renewal(state="closed")
    clock.set_fixed(at(25, 10, 0))
    held = reminder_queue.hold(conn, renewal, 1, by="scheduler", reason="Quiet hours", now=at(25, 10, 0))
    reminder_queue.mark_sent(conn, held["id"], None, now=at(25, 11, 0))

    clock.set_fixed(at(30, 10, 0))
    tick()
    assert conn.execute("SELECT COUNT(*) FROM reminder_queue").fetchone()[0] == 0


def test_offered_reads_the_schedule_once(conn, make_renewal, monkeypatch) -> None:
    renewal = make_renewal(state="reminded", reminders_sent=1)
    expected = handlers_more._offered(renewal)  # the result to preserve

    calls: list[None] = []
    real = reminders.send_time

    def counting() -> Any:
        calls.append(None)
        return real()

    monkeypatch.setattr(reminders, "send_time", counting)
    assert handlers_more._offered(renewal) == expected
    assert len(calls) == 1


# ------------------------------------------------------------------ nit 5: the fail-open snooze check


def test_the_fail_open_snooze_check_says_why_it_fails_open(monkeypatch) -> None:
    """If working out the list raises, naming Remind me later is safe: the check only picks wording."""

    def raises(renewal: dict[str, Any]) -> bool:
        raise RuntimeError("boom")

    monkeypatch.setattr(handlers_more, "snooze_on_offer", raises)
    assert conversation._snooze_on_offer({"id": 1}) is True
    doc = " ".join((conversation._snooze_on_offer.__doc__ or "").split())
    assert "fails open on purpose" in doc
    assert "never touches consent or state" in doc


# ------------------------------------------------------------------ nit 6: the actor who queued it


def test_a_release_of_an_operator_queued_reminder_is_audited_as_the_operator(conn, make_renewal, quiet_nights) -> None:
    renewal = make_renewal()
    clock.set_fixed(at(25, 22, 0))
    assert send_reminder(renewal["id"], "operator").sent is False  # queued by the operator

    clock.set_fixed(at(26, 9, 0))
    assert tick().sent == [(renewal["id"], 1)]
    (sent,) = audit.list(conn, renewal["id"], action="reminder_sent")
    assert sent["actor"] == "operator" and sent["detail"]["queued_by"] == "operator"


def test_a_scheduler_queued_reminder_still_releases_as_system(conn, make_renewal, quiet_nights, late_schedule) -> None:
    renewal = make_renewal()
    clock.set_fixed(at(25, 22, 30))
    assert tick().queued == [(renewal["id"], 1)]

    clock.set_fixed(at(26, 9, 0))
    assert tick().sent == [(renewal["id"], 1)]
    (sent,) = audit.list(conn, renewal["id"], action="reminder_sent")
    assert sent["actor"] == "system" and sent["detail"]["queued_by"] == "scheduler"


# ------------------------------------------------------------------ review of PR #72: the queued line must state a fact


def _queue_one(conn, make_renewal, monkeypatch):
    monkeypatch.setenv("RENEWALS_SCHEDULER", "on")
    monkeypatch.setenv("RENEWALS_QUIET_HOURS", QUIET)
    renewal = make_renewal()
    clock.set_fixed(at(25, 22, 0))
    assert send_reminder(renewal["id"], "operator").sent is False
    return renewal


def _queued(client, renewal) -> dict:
    return client.get(f"/api/console/renewals/{renewal['id']}").json()["queued"]


def test_the_queued_state_is_waiting_while_the_scheduler_is_on_and_the_release_is_ahead(
    conn, make_renewal, client, monkeypatch
) -> None:
    renewal = _queue_one(conn, make_renewal, monkeypatch)
    queued = _queued(client, renewal)
    assert queued["state"] == "waiting" and queued["scheduler"] is True and queued["step_is_next"] is True


def test_the_queued_state_says_the_scheduler_is_off(conn, make_renewal, client, monkeypatch) -> None:
    renewal = _queue_one(conn, make_renewal, monkeypatch)
    monkeypatch.setenv("RENEWALS_SCHEDULER", "off")
    queued = _queued(client, renewal)
    assert queued["state"] == "scheduler_off" and queued["scheduler"] is False


def test_the_queued_state_says_it_will_be_dropped_once_the_step_was_sent_by_hand(
    conn, make_renewal, client, monkeypatch
) -> None:
    renewal = _queue_one(conn, make_renewal, monkeypatch)
    monkeypatch.setenv("RENEWALS_SCHEDULER", "off")
    monkeypatch.delenv("RENEWALS_QUIET_HOURS", raising=False)
    clock.set_fixed(at(27, 12, 0))
    assert send_reminder(renewal["id"], "operator").sent is True  # step 1 by hand
    body = client.get(f"/api/console/renewals/{renewal['id']}").json()
    assert body["queued"]["state"] == "sent_since" and body["queued"]["step_is_next"] is False
    assert body["next_reminder"]["step"] == 2


def test_the_queued_state_says_overdue_when_the_release_time_has_passed_with_the_scheduler_on(
    conn, make_renewal, client, monkeypatch
) -> None:
    renewal = _queue_one(conn, make_renewal, monkeypatch)
    clock.set_fixed(at(27, 12, 0))  # the tick has not run since
    assert _queued(client, renewal)["state"] == "overdue"


def test_the_console_script_words_each_queued_state() -> None:
    script = (Path(__file__).resolve().parent.parent / "web" / "js" / "console-detail.js").read_text(encoding="utf-8")
    for state in ("scheduler_off", "sent_since", "overdue"):
        assert state in script


# ------------------------------------------------------------------ gate findings: what the tick would really do


def test_a_reply_after_queueing_shows_will_be_dropped_with_the_reason(conn, make_renewal, client, monkeypatch) -> None:
    renewal = _queue_one(conn, make_renewal, monkeypatch)
    response = client.post(
        f"/api/sim/conversations/{renewal['id']}/inbound", json={"kind": "text", "text": "Who is this?"}
    )
    assert response.status_code == 200, response.text
    queued = _queued(client, renewal)
    assert queued["state"] == "will_be_dropped" and queued["drop_reason"]
    clock.set_fixed(at(26, 9, 30))
    assert tick().dropped  # the page said what the tick then did


@pytest.mark.parametrize("action", ["opted_out", "payment_confirmed", "insurer_chosen"])
def test_an_owner_event_after_queueing_shows_will_be_dropped(conn, make_renewal, client, monkeypatch, action) -> None:
    renewal = _queue_one(conn, make_renewal, monkeypatch)
    audit.record(conn, renewal["id"], "owner", action, {})
    conn.commit()
    queued = _queued(client, renewal)
    assert queued["state"] == "will_be_dropped" and queued["drop_reason"]


def test_a_takeover_after_queueing_shows_will_be_dropped(conn, make_renewal, client, monkeypatch) -> None:
    renewal = _queue_one(conn, make_renewal, monkeypatch)
    assert conversation.takeover(renewal["id"])["ok"] is True
    queued = _queued(client, renewal)
    assert queued["state"] == "will_be_dropped" and queued["drop_reason"]


def test_overdue_while_quiet_hours_are_on_again_waits_for_their_end(conn, make_renewal, client, monkeypatch) -> None:
    renewal = _queue_one(conn, make_renewal, monkeypatch)
    clock.set_fixed(at(26, 23, 0))  # past release_at, and in quiet hours again
    queued = _queued(client, renewal)
    assert queued["state"] == "waiting"
    assert queued["next_release_at"] == clock.iso(at(27, 9, 0))
    assert tick().sent == []


def test_a_malformed_release_time_does_not_break_the_detail_page(conn, make_renewal, client, monkeypatch) -> None:
    renewal = _queue_one(conn, make_renewal, monkeypatch)
    conn.execute("UPDATE reminder_queue SET release_at = 'not a time' WHERE renewal_id = ?", (renewal["id"],))
    conn.commit()
    response = client.get(f"/api/console/renewals/{renewal['id']}")
    assert response.status_code == 200 and response.json()["queued"] is not None


def test_the_console_script_words_will_be_dropped_and_paused() -> None:
    script = (Path(__file__).resolve().parent.parent / "web" / "js" / "console-detail.js").read_text(encoding="utf-8")
    for state in ("will_be_dropped", "paused"):
        assert state in script
    assert "The schedule goes on" in script


def test_an_opted_out_owner_is_not_told_the_reminder_goes_out(conn, make_renewal, client, monkeypatch) -> None:
    """The gate is asked, as the tick asks it: opt-out recorded on the renewal (no audit row needed)."""
    renewal = _queue_one(conn, make_renewal, monkeypatch)
    conn.execute("UPDATE renewals SET opted_out_at = ? WHERE id = ?", (clock.iso(at(25, 22, 30)), renewal["id"]))
    conn.commit()
    clock.set_fixed(at(25, 23, 0))
    queued = _queued(client, renewal)
    assert queued["state"] == "will_be_dropped" and "opt" in queued["drop_reason"].lower()
    clock.set_fixed(at(26, 9, 30))
    assert tick().dropped


# ------------------------------------------------------------------ gate round 3: a GET reads, and the gate is asked at the real release


def test_viewing_the_detail_page_never_runs_the_stop_checks(conn, make_renewal, client, monkeypatch) -> None:
    from app.engine import pause

    from tests.test_rr25_stop_conditions import plant_policy

    renewal = _queue_one(conn, make_renewal, monkeypatch)
    other = make_renewal()
    plant_policy(conn, other["id"])  # a stop condition the checks would find and act on
    assert pause.current(conn) is None
    assert client.get(f"/api/console/renewals/{renewal['id']}").status_code == 200
    assert pause.current(conn) is None
    assert not audit.list(conn, other["id"], action="stop_condition_found")
    assert not audit.list(conn, renewal["id"], action="sends_paused")


def test_a_pause_that_already_holds_shows_paused_without_running_checks(conn, make_renewal, client, monkeypatch) -> None:
    from app.engine import pause, stopguard

    renewal = _queue_one(conn, make_renewal, monkeypatch)
    monkeypatch.setattr(pause, "current", lambda c: {"paused": True})
    monkeypatch.setattr(stopguard, "check", lambda *a, **k: pytest.fail("a GET must not run the checks"))
    assert _queued(client, renewal)["state"] == "paused"


def test_the_gate_is_asked_at_the_real_release_when_quiet_hours_are_on_again(
    conn, make_renewal, client, monkeypatch
) -> None:
    renewal = _queue_one(conn, make_renewal, monkeypatch)
    conn.execute("UPDATE renewals SET snooze_until = ? WHERE id = ?", (clock.iso(at(27, 8, 0)), renewal["id"]))
    conn.commit()
    clock.set_fixed(at(26, 23, 0))  # the daytime ticks were missed; the next release is 27 Nov 09:00
    queued = _queued(client, renewal)
    assert queued["next_release_at"] == clock.iso(at(27, 9, 0))
    assert queued["state"] == "waiting"  # the snooze has ended by then
