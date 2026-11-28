"""RR-16: a scheduler tick and a demo reset never run at the same time (review of PR 14).

``seed.reset()`` drives the cast through the real engine and holds the process-wide clock at past
moments while it does. A tick that ran during that would take a held moment for "now", send
reminders stamped days in the past to rows the seeder had not reached yet, and make the seeder's
own reminders fail. So a tick runs only while it holds the seeder's lock: it is skipped while the
book is being built, and a reset waits for a tick that is running. No key, no network.
"""

from __future__ import annotations

import importlib
import json
import threading

import pytest

from app import audit, clock, runtime, seed
from app.scheduler import tick


def scheduler_rows(conn) -> list[dict]:
    """Every audit row the scheduler wrote: a reminder it sent, queued or dropped."""
    return [
        item for item in audit.list(conn)
        if item["action"] in ("reminder_sent", "reminder_queued", "reminder_dropped")
        and (item["detail"].get("by") == "scheduler" or item["action"] == "reminder_dropped")
    ]


def test_a_tick_from_inside_a_demo_reset_sends_nothing_and_the_reset_succeeds(conn, monkeypatch) -> None:
    """The seeder is part-way through the cast, with the clock held in the past, when a tick comes."""
    original = seed._Cast.reminders
    during: list = []
    held_at: list = []

    def reminders_then_a_tick(self, renewal_id: int, count: int) -> None:
        original(self, renewal_id, count)
        held_at.append(clock.now())  # the seeder's moment, days before the real one
        during.append(tick())

    with monkeypatch.context() as patch:
        patch.setattr(seed._Cast, "reminders", reminders_then_a_tick)
        result = seed.reset()  # must not raise: no seeded reminder is refused because a tick got there first

    assert result["renewals"] == 60 and result["cast"] == 12
    assert during and any(moment < clock.now() for moment in held_at)  # ticks did come while the clock was held back
    for outcome in during:
        assert outcome.skipped is True
        assert (outcome.sent, outcome.queued, outcome.dropped, outcome.errors) == ([], [], [], 0)
    assert scheduler_rows(conn) == []
    assert conn.execute("SELECT COUNT(*) FROM reminder_queue").fetchone()[0] == 0
    assert runtime.get(conn, "scheduler_last_tick") is None  # a skipped tick writes nothing at all

    # The book is whole: every cast member is where the feed says, exactly as with no scheduler.
    wrong = []
    for row in conn.execute("SELECT owner_name, state, record FROM renewals"):
        wanted = (json.loads(row["record"]).get("_demo") or {}).get("state_at_reset")
        if wanted and wanted != row["state"]:
            wrong.append((row["owner_name"], row["state"], wanted))
    assert wrong == []

    # Once the reset is over the scheduler works again, at the real moment.
    after = tick()
    assert after.skipped is False
    for item in scheduler_rows(conn):
        assert item["at"] == clock.iso()


def test_a_tick_is_skipped_while_the_seeder_holds_its_lock(conn, make_renewal) -> None:
    renewal = make_renewal()
    with seed._lock:
        outcome = tick()
    assert outcome.skipped is True and outcome.sent == []
    assert conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0] == 0
    assert audit.list(conn, renewal["id"]) == [] and runtime.get(conn, "scheduler_last_tick") is None

    outcome = tick()  # the next tick picks the step up: nothing was lost
    assert outcome.skipped is False and outcome.sent == [(renewal["id"], 1)]


def test_a_reset_waits_for_a_tick_that_is_running(conn, make_renewal, monkeypatch) -> None:
    """The tick holds the seeder's lock from before it reads the clock until it has finished."""
    module = importlib.import_module("app.scheduler.tick")  # the package's ``tick`` name is the function

    make_renewal()
    seen: list[bool] = []
    real = module._send_due

    def watched(*args, **kwargs):
        seen.append(seed._lock.locked())
        return real(*args, **kwargs)

    monkeypatch.setattr(module, "_send_due", watched)
    assert len(tick().sent) == 1
    assert seen == [True]
    assert seed._lock.locked() is False  # and it lets go when it is done


def test_a_tick_that_fails_lets_go_of_the_lock(conn, make_renewal, monkeypatch) -> None:
    module = importlib.import_module("app.scheduler.tick")  # the package's ``tick`` name is the function

    make_renewal()

    def breaks(*args, **kwargs):
        raise RuntimeError("the database went away")

    with monkeypatch.context() as patch:
        patch.setattr(module, "_send_due", breaks)
        with pytest.raises(RuntimeError):
            tick()
    assert seed._lock.locked() is False
    assert len(tick().sent) == 1


def test_ticks_racing_with_resets(conn) -> None:
    """One thread ticks about every two milliseconds while the demo is reset five times. Every reset succeeds,
    and nothing the scheduler writes carries one of the seeder's past moments."""
    stop, failures = threading.Event(), []

    def keep_ticking() -> None:
        while not stop.is_set():
            try:
                tick()
            except Exception as error:  # pragma: no cover - shown by the assert below
                failures.append(error)
            stop.wait(0.002)  # let go of the processor, so the reset is not starved of the lock by this loop

    ticker = threading.Thread(target=keep_ticking)
    ticker.start()
    try:
        results = [seed.reset() for _ in range(5)]
    finally:
        stop.set()
        ticker.join(timeout=30)
    assert failures == []
    assert [item["renewals"] for item in results] == [60] * 5
    for item in scheduler_rows(conn):
        assert item["at"] == clock.iso(), item  # the test's own fixed "now", never a moment of the seeder's
