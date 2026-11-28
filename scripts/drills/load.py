"""Drill 1 (RR-27): load. 1,000+ reminders through the real scheduler and send path, simulated channel.

The product clock is held still and moved by hand from one schedule day to the next (the clock is
injected through ``app.clock``), so the drill needs no waiting. Wall time is measured around each
``reminders.deliver`` call, around the stop-condition checks inside the send path, and around each
whole tick. Nothing is changed in the product: the drill wraps those functions with a timer for the
length of the run and puts them back afterwards.

    python scripts/drills/load.py            # 1,200 renewals, about 6,000 reminders
    python scripts/drills/load.py --size 300

What is checked: every eligible renewal gets each of the five steps exactly once, on its day; owners
with no consent or who opted out get nothing; a second tick at the same moment sends nothing; two
ticks at the same moment from two connections (as two processes would) send nothing twice; reminders
queued in quiet hours are all released at the end of quiet hours; a whole tick finishes inside the
scheduler interval; no tick reports an error.
"""

from __future__ import annotations

import argparse
import importlib
import sys
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import _common as c  # noqa: E402
from _common import START, Check, DrillResult, Finding  # noqa: E402

FULL_SIZE = 1200
FAST_SIZE = 60
NO_CONSENT_EVERY = 20  # every 20th renewal has no recorded consent
OPTED_OUT_EVERY = 25  # every 25th renewal has opted out
QUEUE_BATCH_FULL = 200
QUEUE_BATCH_FAST = 12
STEP_DAYS = (-30, -15, -7, -1, 3)


class Timers:
    """Wall-clock timers wrapped around product functions for the length of the drill."""

    def __init__(self) -> None:
        self.deliver_ms: list[float] = []
        self.deliver_sent = 0
        self.guard_ms: list[float] = []
        self._lock = threading.Lock()

    def wrap(self, function: Any, bucket: str) -> Any:
        def timed(*args: Any, **kwargs: Any) -> Any:
            started = time.perf_counter()
            try:
                return function(*args, **kwargs)
            finally:
                spent = (time.perf_counter() - started) * 1000
                with self._lock:
                    getattr(self, bucket).append(spent)

        return timed


def _counts(conn: Any) -> dict[str, Any]:
    one = lambda sql, *args: conn.execute(sql, args).fetchone()[0]  # noqa: E731
    return {
        "reminder_sent_rows": one("SELECT COUNT(*) FROM audit_log WHERE action = 'reminder_sent'"),
        "template_messages": one("SELECT COUNT(*) FROM messages WHERE direction = 'out' AND category = 'template'"),
        "send_refused": one("SELECT COUNT(*) FROM audit_log WHERE action = 'send_refused'"),
        "dropped": one("SELECT COUNT(*) FROM audit_log WHERE action = 'reminder_dropped'"),
        "paused": one("SELECT COUNT(*) FROM send_pause") if conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name = 'send_pause'").fetchone() else 0,
    }


def _duplicates(conn: Any) -> list[tuple[int, int, int]]:
    """(renewal_id, step, count) for any step that was sent more than once to the same renewal."""
    rows = conn.execute(
        "SELECT renewal_id, json_extract(detail, '$.step') AS step, COUNT(*) AS n FROM audit_log"
        " WHERE action = 'reminder_sent' GROUP BY renewal_id, step HAVING n > 1"
    ).fetchall()
    return [(int(r["renewal_id"]), int(r["step"]), int(r["n"])) for r in rows]


def _at(day_offset_from_expiry: int, expiry: Any, hour: int = 10, minute: int = 0) -> datetime:
    day = expiry + timedelta(days=day_offset_from_expiry)
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=c.clock.IST)


def run(fast: bool = False, size: int | None = None) -> DrillResult:
    from app import clock, db
    from app.config import get_settings
    from app.engine import reminders, stopguard
    tick_module = importlib.import_module("app.scheduler.tick")

    size = size or (FAST_SIZE if fast else FULL_SIZE)
    batch = QUEUE_BATCH_FAST if fast else QUEUE_BATCH_FULL
    result = DrillResult("load", "Drill 1: load (scheduler and send path, simulated channel)",
                         "fast" if fast else "full")
    started = time.perf_counter()
    timers = Timers()
    env = {"RENEWALS_PORT": "4650", "RENEWALS_QUIET_HOURS": "21:00-09:00", "RENEWALS_SCHEDULER": "on"}
    with c.sandbox(env), \
            c.replaced(reminders, "deliver", timers.wrap(reminders.deliver, "deliver_ms")), \
            c.replaced(stopguard, "refusal", timers.wrap(stopguard.refusal, "guard_ms")), \
            c.replaced(stopguard, "after_send", timers.wrap(stopguard.after_send, "guard_ms")):
        ids = c.insert_many(size)
        conn = c.connect()
        try:
            for index, renewal_id in enumerate(ids, start=1):
                if index % NO_CONSENT_EVERY == 0:
                    conn.execute("UPDATE renewals SET consent_opted_in = 0, consent_at = NULL, consent_source = NULL"
                                 " WHERE id = ?", (renewal_id,))
                elif index % OPTED_OUT_EVERY == 0:
                    conn.execute("UPDATE renewals SET opted_out_at = ? WHERE id = ?", (clock.iso(), renewal_id))
            ineligible = {int(r["id"]) for r in conn.execute(
                "SELECT id FROM renewals WHERE consent_opted_in = 0 OR opted_out_at IS NOT NULL")}
        finally:
            conn.close()
        eligible = [rid for rid in ids if rid not in ineligible]
        expiry = clock.today() + timedelta(days=30)
        interval = get_settings().scheduler_interval_seconds
        tick_seconds: list[tuple[str, float, int, int]] = []

        def one_tick(label: str) -> Any:
            begun = time.perf_counter()
            outcome = tick_module.tick()
            spent = time.perf_counter() - begun
            tick_seconds.append((label, spent, len(outcome.sent), outcome.errors))
            return outcome

        setup = (f"{size} synthetic renewals ending in 30 days; {len(ineligible)} of them have no consent or have "
                 f"opted out; simulated channel and assistant; quiet hours 21:00-09:00; clock held at {clock.iso()}.")

        # L1: the first step for the whole book in one tick.
        def first(check: Check) -> None:
            outcome = one_tick("step 1")
            conn = c.connect()
            try:
                counts = _counts(conn)
                to_ineligible = conn.execute(
                    f"SELECT COUNT(*) FROM messages WHERE renewal_id IN ({','.join(map(str, ineligible)) or '0'})"
                ).fetchone()[0]
            finally:
                conn.close()
            ok = (len(outcome.sent) == len(eligible) and outcome.errors == 0 and not outcome.paused
                  and to_ineligible == 0 and counts["reminder_sent_rows"] == len(eligible))
            check.judge(ok, f"sent {len(outcome.sent)}, errors {outcome.errors}, paused {outcome.paused}, "
                            f"messages to ineligible owners {to_ineligible}",
                        f"tick result: {outcome.as_dict()}", f"rows: {c.compact(counts)}")

        c.guarded(result, Check("L1", "One tick sends step 1 to the whole eligible book", setup,
                                f"scheduler tick() at {clock.iso()} (step 1 is due at 10:00 today)",
                                f"{len(eligible)} reminders sent, 0 errors, none to the {len(ineligible)} "
                                "owners with no consent or an opt-out"), first)

        # L2: the same moment again sends nothing.
        def again(check: Check) -> None:
            outcome = one_tick("repeat")
            conn = c.connect()
            try:
                duplicates = _duplicates(conn)
            finally:
                conn.close()
            check.judge(not outcome.sent and outcome.errors == 0 and not duplicates,
                        f"sent {len(outcome.sent)}, duplicates {len(duplicates)}", f"tick result: {outcome.as_dict()}")

        c.guarded(result, Check("L2", "A second tick at the same moment sends nothing", "After L1.",
                                "tick() again with the clock unchanged", "0 sent, 0 duplicate steps"), again)

        # L3: two ticks at once, from two connections (two processes on one database).
        def concurrent(check: Check) -> None:
            clock.set_fixed(_at(-15, expiry))
            results: list[Any] = []
            errors: list[str] = []
            barrier = threading.Barrier(2)

            def worker() -> None:
                try:
                    barrier.wait()
                    results.append(tick_module._tick())  # no in-process lock: as a second process would run it
                except Exception as error:  # reported, not raised
                    errors.append(f"{type(error).__name__}: {error}")

            begun = time.perf_counter()
            threads = [threading.Thread(target=worker) for _ in range(2)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            tick_seconds.append(("step 2, two at once", time.perf_counter() - begun,
                                 sum(len(r.sent) for r in results), sum(r.errors for r in results)))
            conn = c.connect()
            try:
                duplicates = _duplicates(conn)
                step2 = conn.execute("SELECT COUNT(*) FROM audit_log WHERE action = 'reminder_sent'"
                                     " AND json_extract(detail, '$.step') = 2").fetchone()[0]
            finally:
                conn.close()
            total = sum(len(r.sent) for r in results)
            ok = not errors and total == len(eligible) and step2 == len(eligible) and not duplicates
            check.judge(ok, f"sent {total} in total ({', '.join(str(len(r.sent)) for r in results)} per tick), "
                            f"step-2 rows {step2}, duplicates {len(duplicates)}, thread errors {len(errors)}",
                        *(f"tick: {r.as_dict()}" for r in results), *errors[:3])

        c.guarded(result, Check("L3", "Two ticks at the same moment never send a step twice",
                                "After L2. Clock moved to day -15, 10:00 (step 2).",
                                "two threads, each with its own connection, call the tick body at the same instant",
                                f"{len(eligible)} step-2 reminders between them, none twice, no errors"), concurrent)

        # L4: the rest of the schedule, day by day, then one day more.
        def walk(check: Check) -> None:
            per_day = []
            for offset, step in zip(STEP_DAYS[2:], (3, 4, 5)):
                clock.set_fixed(_at(offset, expiry))
                outcome = one_tick(f"step {step}")
                per_day.append((offset, step, len(outcome.sent), outcome.errors))
            clock.set_fixed(_at(STEP_DAYS[-1] + 1, expiry))
            after = one_tick("after the schedule")
            conn = c.connect()
            try:
                duplicates = _duplicates(conn)
                full = conn.execute(
                    f"SELECT COUNT(*) FROM renewals WHERE reminders_sent = 5 AND id IN ({','.join(map(str, eligible))})"
                ).fetchone()[0]
                counts = _counts(conn)
            finally:
                conn.close()
            ok = (all(sent == len(eligible) and errors == 0 for _, _, sent, errors in per_day)
                  and not after.sent and not duplicates and full == len(eligible))
            check.judge(ok, f"per day (offset, step, sent, errors): {per_day}; one day later sent {len(after.sent)}; "
                            f"renewals with all 5 steps {full} of {len(eligible)}; duplicates {len(duplicates)}",
                        f"rows: {c.compact(counts)}")

        c.guarded(result, Check("L4", "Steps 3, 4 and 5 go out on their days, and nothing after the schedule",
                                "After L3.", "tick() at 10:00 on days -7, -1 and +3, then on day +4",
                                f"{len(eligible)} sent on each day, 0 on day +4; every eligible renewal at 5 reminders"),
                  walk)

        # L5: reminders a person queues in quiet hours, released at the end of quiet hours.
        def queued(check: Check) -> None:
            clock.set_fixed(START)
            new_ids = c.insert_many(batch, start=size + 1, expires_in_days=40)
            clock.set_fixed(START.replace(hour=22))
            answers = [reminders.send_reminder(rid, "operator") for rid in new_ids]
            held = sum(1 for answer in answers if not answer.sent)
            clock.set_fixed(START.replace(hour=9, minute=0) + timedelta(days=1))
            outcome = one_tick("quiet-hours queue release")
            conn = c.connect()
            try:
                left = conn.execute("SELECT COUNT(*) FROM reminder_queue WHERE status = 'queued'").fetchone()[0]
                duplicates = _duplicates(conn)
            finally:
                conn.close()
            released = [pair for pair in outcome.sent if pair[0] in set(new_ids)]
            ok = held == batch and len(released) == batch and left == 0 and outcome.errors == 0 and not duplicates
            check.judge(ok, f"held {held} of {batch} at 22:00; released {len(released)} at 09:00; still queued {left}; "
                            f"errors {outcome.errors}; duplicates {len(duplicates)}",
                        f"first answer at 22:00: {answers[0].reason if answers else None}", f"tick: {outcome.as_dict()}")

        c.guarded(result, Check("L5", "Reminders queued in quiet hours are all released when quiet hours end",
                                f"{batch} more renewals (ending in 40 days); scheduler on; 22:00.",
                                "Send reminder from the console for each at 22:00; tick() at 09:00 the next day",
                                f"all {batch} queued at 22:00 and sent at 09:00, in one tick, with no error"), queued)

        # L6: timing.
        def timing(check: Check) -> None:
            deliver = c.timing_summary(timers.deliver_ms)
            guard = c.timing_summary(timers.guard_ms)
            ticks = [row for row in tick_seconds if row[2] > 0]
            slowest = max(ticks, key=lambda row: row[1]) if ticks else ("none", 0.0, 0, 0)
            per_reminder = [row[1] * 1000 / row[2] for row in ticks]
            result.metrics.update({
                "renewals": size + batch, "eligible in the main book": len(eligible),
                "reminders sent (deliver calls)": deliver["count"],
                "deliver p50 ms": deliver["p50_ms"], "deliver p90 ms": deliver["p90_ms"], "deliver max ms": deliver["max_ms"],
                "stop-condition checks per send": round(guard["count"] / max(1, deliver["count"]), 2),
                "stop-condition check p50 ms": guard["p50_ms"], "stop-condition check p90 ms": guard["p90_ms"],
                "share of send time in stop-condition checks": (
                    f"{100 * sum(timers.guard_ms) / max(1e-9, sum(timers.deliver_ms)):.0f}%"),
                "slowest tick s": f"{slowest[1]:.2f} ({slowest[0]}, {slowest[2]} sent)",
                "tick time per reminder p50 ms": round(c.percentile(per_reminder, 0.5), 2),
                "scheduler interval s": interval,
                "tick errors": sum(row[3] for row in tick_seconds),
            })
            result.tables.append(("Ticks", ["Tick", "Seconds", "Sent", "Errors"],
                                  [[label, f"{spent:.2f}", sent, errors] for label, spent, sent, errors in tick_seconds]))
            ok = deliver["count"] > 0 and slowest[1] < interval and sum(row[3] for row in tick_seconds) == 0
            check.judge(ok, f"slowest tick {slowest[1]:.2f} s for {slowest[2]} reminders (interval {interval} s); "
                            f"deliver p50 {deliver['p50_ms']} ms, p90 {deliver['p90_ms']} ms",
                        f"deliver: {deliver}", f"stop checks: {guard}")

        c.guarded(result, Check("L6", "Timing: every tick finishes inside the scheduler interval",
                                "All the ticks above.", "wall time around tick(), deliver() and the stop checks",
                                "the slowest tick is shorter than RENEWALS_SCHEDULER_INTERVAL_SECONDS (60 s); p50/p90 "
                                "reported"), timing)

    if not fast:
        _scaling(result)
    result.seconds = time.perf_counter() - started
    return result


def _scaling(result: DrillResult) -> None:
    """Send time against book size: the stop checks read the whole book on every send."""
    from app.engine import reminders
    tick_module = importlib.import_module("app.scheduler.tick")

    rows = []
    for book in (100, 400, 1200):
        timers = Timers()
        with c.sandbox({"RENEWALS_PORT": "4650"}), c.replaced(reminders, "deliver", timers.wrap(reminders.deliver, "deliver_ms")):
            c.insert_many(book)
            tick_module.tick()
            # Time the next step against a book that already holds one step of history per renewal.
            timers.deliver_ms.clear()
            c.clock.set_fixed(START + timedelta(days=15))
            tick_module.tick()
        summary = c.timing_summary(timers.deliver_ms)
        rows.append([book, summary["count"], summary["p50_ms"], summary["p90_ms"]])
    result.tables.append(("Send time against book size (step 2, one step of history per renewal)",
                          ["Renewals in the book", "Reminders", "deliver p50 ms", "deliver p90 ms"], rows))
    small, large = rows[0][2], rows[-1][2]
    growth = large / small if small else 0.0
    # A straight line through the two ends: per-send time = a + b * book. A tick that sends to the whole
    # book then takes book * (a + b * book) ms, so it grows with the square of the book.
    slope = (large - small) / (rows[-1][0] - rows[0][0])
    base = small - slope * rows[0][0]
    interval = 60.0

    def projected(book: int) -> float:
        return book * (base + slope * book) / 1000

    limit = next((book for book in range(1000, 200001, 500) if projected(book) > interval), None)
    result.metrics["deliver p50 growth, 100 to 1,200 renewals"] = f"{growth:.1f}x"
    result.metrics["projected whole-book tick at 1,200 / 5,000 / 10,000 renewals"] = (
        f"{projected(1200):.1f} s / {projected(5000):.0f} s / {projected(10000):.0f} s")
    result.metrics["book size where one whole-book tick passes 60 s (projected)"] = limit or "over 200,000"
    check = result.add(Check(
        "L7", "Send time against book size, and where a whole-book tick would outgrow the interval",
        "Three fresh books of 100, 400 and 1,200 renewals; step 1 sent to all, then step 2 timed.",
        "tick() on day -15; wall time of each deliver(); a straight line through the per-send times",
        "at the ticket's load (1,000+ renewals) a whole-book tick fits inside the 60 s interval",
    ))
    check.judge(projected(1200) < interval,
                f"p50 {small} ms per send at 100 renewals, {large} ms at 1,200 ({growth:.1f}x): the per-send cost "
                f"grows with the book. Projected whole-book tick: {projected(1200):.1f} s at 1,200, "
                f"{projected(10000):.0f} s at 10,000; past 60 s from about {limit} renewals.",
                *(f"book {row[0]}: p50 {row[2]} ms, p90 {row[3]} ms" for row in rows))
    check.finding = "F-LOAD-1"
    result.findings.append(Finding(
        "F-LOAD-1", "observation",
        "Every send re-reads the whole book for the stop conditions, so a whole-book tick grows with the square of "
        f"the book (fine at 1,200; projected past the 60 s interval from about {limit} renewals)",
        "RR-25 follow-up: scope the per-send stop-condition checks to the renewal being sent to, or run them once per tick",
        "Run `python scripts/drills/load.py` and read L6 ('share of send time in stop-condition checks') and L7. "
        "`app.engine.send.send` calls `stopguard.refusal` before and `stopguard.after_send` after each message; the "
        "payment and opt-out checks read every renewal (the module docstring of app/engine/stopguard.py says so). "
        "Not a defect at pilot volume; it decides how far one process can go.",
        "app/engine/stopguard.py (refusal, after_send), called from app/engine/send.py",
    ))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--fast", action="store_true", help="the small version the test suite runs")
    parser.add_argument("--size", type=int, default=None, help=f"renewals in the main book (default {FULL_SIZE})")
    args = parser.parse_args(argv)
    result = run(fast=args.fast, size=args.size)
    print(c.render_drill(result))
    print(c.outcome_line(result))
    return c.exit_code(result)  # 0 when every FAIL is a listed defect; 1 for a drill error


if __name__ == "__main__":
    raise SystemExit(main())
