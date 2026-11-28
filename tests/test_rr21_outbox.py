"""RR-21: the durable outbox and its worker (``app.runtime``).

Reminders and v2.0 write-backs can be written to the ``outbox`` table and sent by a worker: at least once, with an
idempotency key per row, retried with exponential backoff on an injectable clock, and a lease so that two workers
never send the same row. Nothing here changes what is sent: the reminder handler asks the same gate as the console.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from app import audit, clock, db, runtime
from app.config import ROOT, get_settings
from app.models import StatusUpdate


class Clock:
    """An injectable clock for the dispatcher."""

    def __init__(self, start: datetime) -> None:
        self.at = start

    def __call__(self) -> datetime:
        return self.at

    def advance(self, **delta: float) -> None:
        self.at = self.at + timedelta(**delta)


@pytest.fixture
def tick(fixed_now) -> Clock:
    return Clock(fixed_now)


def _row(conn, key: str) -> dict:
    return dict(conn.execute("SELECT * FROM outbox WHERE idempotency_key = ?", (key,)).fetchone())


def _recording(calls: list, outcome=None):
    def handler(conn, job, now):
        calls.append((job.key, job.attempts, now))
        if isinstance(outcome, BaseException):
            raise outcome
        if callable(outcome):
            return outcome(job)
        return {"ok": True}

    return runtime.Handler(handler)


# ---------------------------------------------------------------- enqueue


def test_enqueue_is_idempotent_by_key(conn, tick) -> None:
    first = runtime.enqueue(conn, "reminder", {"renewal_id": 1, "step": 1}, "reminder:1:1", now=tick())
    again = runtime.enqueue(conn, "reminder", {"renewal_id": 1, "step": 1}, "reminder:1:1", now=tick())
    assert first == again
    assert conn.execute("SELECT COUNT(*) FROM outbox").fetchone()[0] == 1
    row = _row(conn, "reminder:1:1")
    assert row["status"] == "pending" and row["attempts"] == 0 and row["available_at"] == clock.iso(tick())
    assert json.loads(row["payload"]) == {"renewal_id": 1, "step": 1}


def test_the_same_key_with_another_payload_is_refused(conn, tick) -> None:
    runtime.enqueue(conn, "reminder", {"renewal_id": 1, "step": 1}, "k1", now=tick())
    with pytest.raises(runtime.OutboxConflict):
        runtime.enqueue(conn, "reminder", {"renewal_id": 1, "step": 2}, "k1", now=tick())


def test_unknown_topics_and_empty_keys_are_refused(conn, tick) -> None:
    with pytest.raises(ValueError):
        runtime.enqueue(conn, "email", {}, "k", now=tick())
    with pytest.raises(ValueError):
        runtime.enqueue(conn, "reminder", {}, " ", now=tick())


def test_enqueue_never_commits(conn, tick, db_path) -> None:
    runtime.ensure_outbox(conn)
    with pytest.raises(RuntimeError):
        with db.transaction(conn):
            runtime.enqueue(conn, "reminder", {"renewal_id": 1, "step": 1}, "kept-only-if-committed", now=tick())
            raise RuntimeError("the caller's step failed")
    assert conn.execute("SELECT COUNT(*) FROM outbox").fetchone()[0] == 0


# ---------------------------------------------------------------- dispatch, backoff, dead letters


def test_a_delivered_row_is_not_sent_again(conn, tick) -> None:
    runtime.enqueue(conn, "reminder", {"x": 1}, "k1", now=tick())
    calls: list = []
    dispatcher = runtime.Dispatcher({"reminder": _recording(calls)}, now=tick, worker_id="w1")
    first = dispatcher.run_once()
    assert first.delivered == ["k1"] and calls == [("k1", 1, tick())]
    row = _row(conn, "k1")
    assert row["status"] == "delivered" and row["delivered_at"] == clock.iso(tick()) and row["locked_by"] is None
    assert json.loads(row["result"]) == {"ok": True}
    tick.advance(days=30)
    assert dispatcher.run_once().delivered == [] and len(calls) == 1


def test_not_yet_due_rows_wait(conn, tick) -> None:
    runtime.enqueue(conn, "reminder", {}, "later", now=tick(), delay_seconds=600)
    calls: list = []
    dispatcher = runtime.Dispatcher({"reminder": _recording(calls)}, now=tick)
    assert dispatcher.run_once().delivered == []
    tick.advance(seconds=600)
    assert dispatcher.run_once().delivered == ["later"]


def test_transient_failures_back_off_exponentially_then_go_dead(conn, tick) -> None:
    runtime.enqueue(conn, "reminder", {}, "flaky", now=tick(), max_attempts=4)
    calls: list = []
    backoff = runtime.Backoff(base_seconds=10, factor=2, cap_seconds=25)
    dispatcher = runtime.Dispatcher({"reminder": _recording(calls, RuntimeError("v2.0 timed out"))},
                                    now=tick, backoff=backoff)
    waits = []
    for attempt in range(1, 5):
        result = dispatcher.run_once()
        row = _row(conn, "flaky")
        assert row["attempts"] == attempt and "timed out" in row["last_error"]
        if attempt < 4:
            assert result.retried == ["flaky"] and row["status"] == "pending"
            wait = (clock.parse(row["available_at"]) - tick()).total_seconds()
            waits.append(wait)
            assert dispatcher.run_once().retried == []  # nothing is sent before the wait is over
            tick.advance(seconds=wait)
        else:
            assert result.dead == ["flaky"] and row["status"] == "dead"
    assert waits == [10, 20, 25]  # 10, 20, then capped
    assert [c[1] for c in calls] == [1, 2, 3, 4]
    tick.advance(days=1)
    assert dispatcher.run_once().retried == [] and len(calls) == 4  # a dead row is never picked up again


def test_backoff_numbers() -> None:
    backoff = runtime.Backoff(base_seconds=30, factor=2, cap_seconds=3600)
    assert [backoff.delay(n) for n in (1, 2, 3, 4)] == [30, 60, 120, 240]
    assert backoff.delay(50) == 3600


def test_retry_later_uses_the_given_wait(conn, tick) -> None:
    runtime.enqueue(conn, "reminder", {}, "quiet", now=tick())
    dispatcher = runtime.Dispatcher({"reminder": _recording([], runtime.RetryLater("quiet hours", after_seconds=3600))},
                                    now=tick)
    assert dispatcher.run_once().retried == ["quiet"]
    row = _row(conn, "quiet")
    assert row["available_at"] == clock.iso(tick() + timedelta(hours=1)) and row["last_error"] == "quiet hours"


def test_permanent_failure_goes_dead_at_once_and_rolls_back(conn, tick, make_renewal) -> None:
    renewal = make_renewal()
    runtime.enqueue(conn, "reminder", {}, "bad", now=tick())

    def handler(c, job, now):
        audit.record(c, renewal["id"], "system", "reminder_refused", {"reason": "written, then undone"})
        raise runtime.PermanentFailure("the payload breaks the contract")

    dispatcher = runtime.Dispatcher({"reminder": runtime.Handler(handler)}, now=tick)
    assert dispatcher.run_once().dead == ["bad"]
    assert _row(conn, "bad")["status"] == "dead" and _row(conn, "bad")["attempts"] == 1
    assert audit.list(conn, renewal["id"]) == []  # the handler's writes were undone


def test_refused_goes_dead_and_keeps_the_handlers_writes(conn, tick, make_renewal) -> None:
    renewal = make_renewal()
    runtime.enqueue(conn, "reminder", {}, "refused", now=tick())

    def handler(c, job, now):
        audit.record(c, renewal["id"], "system", "reminder_refused", {"reason": "opted out"})
        raise runtime.Refused("opted out")

    dispatcher = runtime.Dispatcher({"reminder": runtime.Handler(handler)}, now=tick)
    assert dispatcher.run_once().dead == ["refused"]
    assert _row(conn, "refused")["last_error"] == "opted out"
    assert [a["action"] for a in audit.list(conn, renewal["id"])] == ["reminder_refused"]


def test_a_failing_handler_undoes_its_writes(conn, tick, make_renewal) -> None:
    renewal = make_renewal()
    runtime.enqueue(conn, "reminder", {}, "boom", now=tick())

    def handler(c, job, now):
        c.execute("UPDATE renewals SET reminders_sent = 5 WHERE id = ?", (renewal["id"],))
        raise RuntimeError("crash after a write")

    runtime.Dispatcher({"reminder": runtime.Handler(handler)}, now=tick).run_once()
    assert conn.execute("SELECT reminders_sent FROM renewals WHERE id = ?", (renewal["id"],)).fetchone()[0] == 0


def test_a_topic_with_no_handler_is_left_alone(conn, tick) -> None:
    runtime.enqueue(conn, "v2_status", {}, "nobody", now=tick())
    result = runtime.Dispatcher({"reminder": _recording([])}, now=tick).run_once()
    assert result.delivered == result.retried == result.dead == []
    assert _row(conn, "nobody")["status"] == "pending" and _row(conn, "nobody")["attempts"] == 0


# ---------------------------------------------------------------- the lease: two workers never send the same row


def test_a_claimed_row_is_not_claimed_by_another_worker(conn, tick) -> None:
    runtime.enqueue(conn, "reminder", {}, "one", now=tick())
    a = runtime.Dispatcher({"reminder": _recording([])}, now=tick, worker_id="A", lease_seconds=60)
    b = runtime.Dispatcher({"reminder": _recording([])}, now=tick, worker_id="B", lease_seconds=60)
    claimed = a.claim(conn)
    assert [job.key for job in claimed] == ["one"]
    assert _row(conn, "one")["locked_by"] == "A" and _row(conn, "one")["status"] == "sending"
    assert b.claim(conn) == []


def test_an_expired_lease_is_taken_over_and_the_late_worker_is_fenced(conn, tick) -> None:
    runtime.enqueue(conn, "reminder", {}, "stuck", now=tick())
    a = runtime.Dispatcher({"reminder": _recording([])}, now=tick, worker_id="A", lease_seconds=60)
    calls: list = []
    b = runtime.Dispatcher({"reminder": _recording(calls)}, now=tick, worker_id="B", lease_seconds=60)
    (job,) = a.claim(conn)  # A "crashes" here, holding the lease
    tick.advance(seconds=59)
    assert b.run_once().delivered == []
    tick.advance(seconds=1)
    assert b.run_once().delivered == ["stuck"]  # at least once: B takes it over
    assert _row(conn, "stuck")["attempts"] == 2 and calls[0][1] == 2
    assert a.complete(conn, job, {"late": True}) is False  # A's late answer is ignored
    assert json.loads(_row(conn, "stuck")["result"]) == {"ok": True}


def test_an_expired_lease_on_the_last_attempt_goes_dead(conn, tick) -> None:
    runtime.enqueue(conn, "reminder", {}, "crashy", now=tick(), max_attempts=1)
    a = runtime.Dispatcher({"reminder": _recording([])}, now=tick, worker_id="A", lease_seconds=60)
    a.claim(conn)
    tick.advance(seconds=61)
    result = runtime.Dispatcher({"reminder": _recording([])}, now=tick, worker_id="B").run_once()
    assert result.dead == ["crashy"] and _row(conn, "crashy")["status"] == "dead"
    assert "lease" in _row(conn, "crashy")["last_error"]


def test_two_threads_never_send_the_same_row(conn, tick) -> None:
    keys = [f"k{n:03d}" for n in range(60)]
    with db.transaction(conn):
        for key in keys:
            runtime.enqueue(conn, "reminder", {"key": key}, key, now=tick())
    seen: list[str] = []
    lock = threading.Lock()

    def handler(c, job, now):
        with lock:
            seen.append(job.key)
        return None

    workers = [runtime.Dispatcher({"reminder": runtime.Handler(handler)}, now=tick, worker_id=f"T{n}", batch=3)
               for n in range(4)]

    def drain(worker):
        for _ in range(40):
            worker.run_once()

    threads = [threading.Thread(target=drain, args=(w,)) for w in workers]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert sorted(seen) == keys  # each exactly once
    rows = conn.execute("SELECT status, attempts FROM outbox").fetchall()
    assert {(r["status"], r["attempts"]) for r in rows} == {("delivered", 1)}


def test_two_worker_processes_never_send_the_same_row(conn, db_path: Path, make_renewal) -> None:
    """Two real processes on one SQLite file: every row is claimed exactly once (attempts stays 1)."""
    renewal = make_renewal()
    with db.transaction(conn):
        for n in range(40):
            update = StatusUpdate(renewal_id=renewal["v2_renewal_id"], event="reminded",
                                  occurred_at=clock.now(), idempotency_key=f"{renewal['v2_renewal_id']}-reminded-{n + 1}")
            runtime.enqueue_v2_status(conn, update)
    env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
    env["RENEWALS_DB_PATH"] = str(db_path)
    command = [sys.executable, "-m", "app.runtime", "worker", "--once", "--batch", "2", "--loops", "40"]
    procs = [subprocess.Popen(command, cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
             for _ in range(2)]
    outputs = [proc.communicate(timeout=120) for proc in procs]
    assert all(proc.returncode == 0 for proc in procs), outputs
    rows = conn.execute("SELECT status, attempts, locked_by FROM outbox").fetchall()
    assert len(rows) == 40 and {(r["status"], r["attempts"]) for r in rows} == {("delivered", 1)}
    assert conn.execute("SELECT COUNT(*) FROM v2_outbox").fetchone()[0] == 40
    assert len(audit.list(conn, renewal["id"], action="v2_status_pushed")) == 40


# ---------------------------------------------------------------- the built-in handlers


def test_v2_status_goes_through_the_adapter_once(conn, tick, make_renewal) -> None:
    renewal = make_renewal()
    update = StatusUpdate(renewal_id=renewal["v2_renewal_id"], event="reminded", occurred_at=clock.now(),
                          idempotency_key=f"{renewal['v2_renewal_id']}-reminded-1")
    runtime.enqueue_v2_status(conn, update)
    runtime.enqueue_v2_status(conn, update)  # the same key again: still one row
    dispatcher = runtime.Dispatcher(now=tick)
    assert dispatcher.run_once().delivered == [f"v2_status:{update.idempotency_key}"]
    (pushed,) = conn.execute("SELECT idempotency_key, ack FROM v2_outbox").fetchall()
    assert pushed["idempotency_key"] == update.idempotency_key and json.loads(pushed["ack"])["accepted"] is True


def test_v2_duplicate_counts_as_delivered(conn, tick, make_renewal) -> None:
    """At least once: if v2.0 already has the key (an earlier attempt got through), the row is done."""
    from app.v2 import get_adapter

    renewal = make_renewal()
    update = StatusUpdate(renewal_id=renewal["v2_renewal_id"], event="reminded", occurred_at=clock.now(),
                          idempotency_key=f"{renewal['v2_renewal_id']}-reminded-1")
    get_adapter().push_status(conn, update)
    runtime.enqueue_v2_status(conn, update)
    result = runtime.Dispatcher(now=tick).run_once()
    assert len(result.delivered) == 1
    assert json.loads(_row(conn, f"v2_status:{update.idempotency_key}")["result"])["code"] == "DUPLICATE"
    assert conn.execute("SELECT COUNT(*) FROM v2_outbox").fetchone()[0] == 1


def test_v2_refusal_for_an_unknown_renewal_goes_dead(conn, tick) -> None:
    update = StatusUpdate(renewal_id="V2-RNW-999999", event="reminded", occurred_at=clock.now(),
                          idempotency_key="V2-RNW-999999-reminded-1")
    runtime.enqueue_v2_status(conn, update)
    assert len(runtime.Dispatcher(now=tick).run_once().dead) == 1
    assert "UNKNOWN_RENEWAL" in _row(conn, "v2_status:V2-RNW-999999-reminded-1")["last_error"]


def test_reminder_goes_out_once_through_the_same_gate(conn, tick, make_renewal) -> None:
    renewal = make_renewal()
    key = runtime.enqueue_reminder(conn, renewal["id"], step=1)
    assert key == f"reminder:{renewal['id']}:1"
    result = runtime.Dispatcher(now=tick).run_once()
    assert result.delivered == [key]
    row = conn.execute("SELECT state, reminders_sent FROM renewals WHERE id = ?", (renewal["id"],)).fetchone()
    assert (row["state"], row["reminders_sent"]) == ("reminded", 1)
    (sent,) = audit.list(conn, renewal["id"], action="reminder_sent")
    assert sent["actor"] == "system" and sent["detail"]["via"] == "outbox" and sent["detail"]["step"] == 1
    assert len(audit.list(conn, renewal["id"], action="v2_status_pushed")) == 1
    messages = conn.execute("SELECT COUNT(*) FROM messages WHERE renewal_id = ?", (renewal["id"],)).fetchone()[0]
    assert messages == 1


def test_a_reminder_already_sent_is_not_sent_again(conn, tick, make_renewal) -> None:
    renewal = make_renewal(state="reminded", reminders_sent=1, last_reminder_at=clock.iso())
    key = runtime.enqueue_reminder(conn, renewal["id"], step=1)
    result = runtime.Dispatcher(now=tick).run_once()
    assert result.delivered == [key]
    assert json.loads(_row(conn, key)["result"])["duplicate"] is True
    assert conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0] == 0


def test_a_reminder_the_gate_refuses_is_not_forced(conn, tick, make_renewal) -> None:
    renewal = make_renewal(opted_out_at=clock.iso())
    key = runtime.enqueue_reminder(conn, renewal["id"], step=1)
    result = runtime.Dispatcher(now=tick).run_once()
    assert result.dead == [key]
    assert conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0] == 0
    (refused,) = audit.list(conn, renewal["id"], action="reminder_refused")
    assert refused["actor"] == "system"


def test_a_reminder_in_quiet_hours_waits(conn, make_renewal, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RENEWALS_QUIET_HOURS", "21:00-09:00")
    night = Clock(datetime(2026, 11, 25, 22, 0, tzinfo=clock.IST))
    clock.set_fixed(night())
    renewal = make_renewal()
    key = runtime.enqueue_reminder(conn, renewal["id"], step=1)
    assert runtime.Dispatcher(now=night).run_once().retried == [key]
    assert conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0] == 0
    assert audit.list(conn, renewal["id"], action="reminder_refused") == []
    assert clock.parse(_row(conn, key)["available_at"]) > night()


def test_a_reminder_while_paused_waits(conn, tick, make_renewal) -> None:
    from app.engine import pause

    renewal = make_renewal()
    key = runtime.enqueue_reminder(conn, renewal["id"], step=1)
    monkey_state = {"conditions": ["test"], "at": clock.iso()}
    original = pause.current
    pause.current = lambda c: monkey_state  # type: ignore[assignment]
    try:
        assert runtime.Dispatcher(now=tick).run_once().retried == [key]
    finally:
        pause.current = original  # type: ignore[assignment]
    assert conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0] == 0


# ---------------------------------------------------------------- the worker loop and process


def test_worker_loop_runs_until_stopped() -> None:
    passes: list[int] = []

    class FakeDispatcher:
        def run_once(self):
            passes.append(1)
            return runtime.DispatchResult()

    waits: list[float] = []
    worker = runtime.Worker(FakeDispatcher(), interval=7, sleep=lambda s: (waits.append(s), worker.request_stop() if len(waits) == 3 else None))
    worker.run()
    assert len(passes) == 3 and waits == [7, 7, 7]


def test_worker_loop_survives_a_failing_pass() -> None:
    calls = {"n": 0}

    class Flaky:
        def run_once(self):
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("database locked")
            return runtime.DispatchResult()

    worker = runtime.Worker(Flaky(), interval=0, sleep=lambda s: None)
    worker.run(max_loops=3)
    assert calls["n"] == 3 and worker.failures == 1


def test_worker_can_also_run_the_scheduler_tick() -> None:
    ticks: list[int] = []

    class Quiet:
        def run_once(self):
            return runtime.DispatchResult()

    runtime.Worker(Quiet(), interval=0, sleep=lambda s: None, scheduler_tick=lambda: ticks.append(1)).run(max_loops=2)
    assert ticks == [1, 1]


def test_worker_process_status_command(conn, db_path: Path, tick) -> None:
    runtime.enqueue(conn, "reminder", {}, "s1", now=tick())
    env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
    env["RENEWALS_DB_PATH"] = str(db_path)
    done = subprocess.run([sys.executable, "-m", "app.runtime", "status"], cwd=ROOT, env=env,
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["outbox"] == {"pending": 1}


def test_default_settings_still_work(conn) -> None:
    """The key-value helpers that were here before RR-21 are unchanged."""
    runtime.set(conn, "note", "kept")
    assert runtime.get(conn, "note") == "kept"
    runtime.set(conn, "note", None)
    assert runtime.get(conn, "note", "gone") == "gone"
    assert get_settings().db_path.exists()


# ---------------------------------------------------------------- gate round 1: clear refusals


@pytest.mark.parametrize("attempts", [0, -1])
def test_max_attempts_below_one_is_refused(conn, tick, attempts: int) -> None:
    with pytest.raises(ValueError, match="at least 1"):
        runtime.enqueue(conn, "reminder", {}, f"k{attempts}", now=tick(), max_attempts=attempts)


def test_max_attempts_none_means_the_default(conn, tick) -> None:
    runtime.enqueue(conn, "reminder", {}, "kd", now=tick(), max_attempts=None)
    assert _row(conn, "kd")["max_attempts"] == runtime.DEFAULT_MAX_ATTEMPTS


@pytest.mark.parametrize("delay", [float("inf"), float("-inf"), float("nan"), 1e30])
def test_a_non_finite_or_huge_delay_is_refused_clearly(conn, tick, delay: float) -> None:
    with pytest.raises(ValueError, match="delay_seconds"):
        runtime.enqueue(conn, "reminder", {}, "kinf", now=tick(), delay_seconds=delay)


def test_a_negative_delay_is_refused(conn, tick) -> None:
    with pytest.raises(ValueError, match="delay_seconds"):
        runtime.enqueue(conn, "reminder", {}, "kneg", now=tick(), delay_seconds=-5)


# ---------------------------------------------------------------- gate round 3


@pytest.mark.parametrize("attempts", [2.7, True, False, "x", "3", 3.0])
def test_max_attempts_must_be_a_whole_number(conn, tick, attempts) -> None:
    with pytest.raises(ValueError, match="max_attempts must be a whole number"):
        runtime.enqueue(conn, "reminder", {}, "kt", now=tick(), max_attempts=attempts)


@pytest.mark.parametrize("command", [["status"], ["worker", "--once"]])
def test_an_unreachable_database_is_one_error_line_and_exit_2(command: list[str]) -> None:
    env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
    env["RENEWALS_DATABASE_URL"] = "postgresql://gate:pa/ss@localhost:1/nope"
    done = subprocess.run([sys.executable, "-m", "app.runtime", *command], cwd=ROOT, env=env,
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 2, done.stderr
    assert "Traceback" not in done.stderr and "pa/ss" not in done.stdout + done.stderr
    assert [line for line in done.stderr.splitlines() if line.startswith("error: ")]
