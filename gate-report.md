GATE PASSED

# RR-16 scheduler, snooze choices, quiet-hours queue: cloud gate, round 2

Branch `rr-16-scheduler` at `e54bd78`. Base `origin/main` at `7f878ad`. I checked it out read-only (detached). The fix round added three commits on top of round 1:
- `e01286f`: merge of main.
- `b5c0ad6`: finding 1.
- `e54bd78`: finding 2.

Only no-key suites ran here (`env -u ANTHROPIC_API_KEY`). **Claude-mode demo_check and llm_smoke were NOT run in this VM.** A separate local step runs them.

## Results

| # | Check | Result |
|---|-------|--------|
| 1 | `git diff origin/main...HEAD --stat`: scope | 21 files, all on the writer's allowed list. The fix commits touch only `app/scheduler/due.py`, `app/scheduler/queue.py`, `app/engine/handlers_more.py`, `tests/test_rr16_quiet_queue.py` and `tests/test_rr16_snooze.py`. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py` or `docs/KNOWN_ISSUES.md`. The existing tests edited are `tests/test_engine_more.py` and `tests/test_foundation.py` (both were already pins allowed in round 1). Nothing outside scope. |
| 1a | Finding 1 (blocking): a queue release on a step's day is followed by the next step an hour later | **Fixed.** Details below. |
| 1b | Finding 2 (nit): a snooze ignores the time of day | **Fixed.** Details below. |
| 1c | Finding 3: merge conflict in `app/config.py` | **Fixed.** `e01286f` merges main. The only hand-resolved hunk is `app/config.py`, and it keeps both sides (`bsp_markup_inr` and `usd_inr`, plus `scheduler` and `scheduler_interval_seconds`). |
| 2 | Full no-key pytest (`nice -n 10 .venv/bin/python -m pytest -q -p no:cacheprovider`) | **4171 passed**, 0 failed, 0 skipped, in 95.6 s. The real-Chrome ui_smoke tests ran and passed. I ran the full suite because the merge commit brings main's files into the branch. |
| 2a | `tests/test_hygiene.py` on its own | **35 passed** |
| 3 | Simulated demo_check (port 4651, temp DB, throwaway access code) | **15/15 passed** in 0.2 s. Server stopped afterwards. |
| 4a | New test files against a `git archive origin/main` copy | All 4 `tests/test_rr16_*.py` files fail at collection (`No module named 'app.scheduler'`). They pass on the branch. |
| 4b | The fix-round tests against the pre-fix code (`e01286f`) | **9 fail on the pre-fix code, all pass on the branch.** In `tests/test_rr16_quiet_queue.py`: the 4 new "one reminder on a day of the schedule" tests and the updated snooze-while-queued test. In `tests/test_rr16_snooze.py`: 4 tests. |
| 4c | Gate's own probes (12) on the engine and HTTP paths | **12/12 pass on the branch.** 7 of them fail on the pre-fix code. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | **Clean**, tree `851871a`, no conflicting files. |

### Finding 1: the probe and its fix

**Original probe, through HTTP.** Settings: `RENEWALS_SCHEDULER=on`, `RENEWALS_QUIET_HOURS=21:00-09:00`, the shipped `send_time` 10:00, a renewal ending 25 Dec.
- At 9 Dec 22:00, `POST /api/console/renewals/1/remind` answers "queued, goes out at 9:00 am on 10 Dec 2026".
- Ticks every 30 minutes from 10 Dec 09:00 to 17 Dec 23:30 send **exactly one** reminder, at 10 Dec 09:00. Nothing goes out at 10:00 or later that day.
- The next step goes out at 18 Dec 10:00.
- Note: the app's own runner ticks once at start-up (25 Nov) and sends step 1 then. So the HTTP-queued reminder is step 2 and the next one is step 3. The logic is the same as the original probe.

**Same burst after downtime.**
- A reminder is queued at 25 Nov 22:00 and nothing runs until 10 Dec 09:00.
- Result: one send at 09:00, and nothing more until 17 Dec.

**How it was fixed.**
- `due_step()` now treats a schedule day as handled by anything that happened on that calendar day: a reminder sent, queued, or released or dropped from the queue (`queue._touched` now includes `done_at`).

### Finding 2: the probe and its fix

- "Remind me in 3 days" or "in 7 days" now stores `send_time` on the target day.
- I tried taps at 23:59 (7 days), 00:01 (3 days) and 09:59 (3 days). Each stores 10:00 on the right day, and the scheduler sends at exactly that moment and at no other.
- The writer's own test covers a tap at 23:50.

### Adversarial probes on the new rules (engine or HTTP path; all pass)

**Rule: one scheduled reminder per calendar day of the schedule**
1. Console send at 00:05 on a step day, quiet hours off: no scheduled send for the rest of that day or the week.
2. Console send at 00:05 on a step day, quiet hours on: it is queued, released at 09:00, and nothing follows at 10:00.
3. A renewal that arrives on 20 Dec with three steps overdue gets one reminder on 20 Dec at 10:00. The next one comes on 24 Dec at 10:00. No two sends land on the same day.
4. Two ticks at the same moment send once.

**Rule: a snooze lands at `send_time` and is honoured once**
5. The owner snoozes 3 days at 25 Nov 14:30, which stores 28 Nov 10:00. The console is refused at 09:59 and allowed at 10:30. The scheduler then sends nothing more through 9 Dec.
6. "A day before it ends" falls on 24 Dec 10:00, which is also a schedule day. Only one reminder goes out that day.
7. Three tap times (23:59, 00:01, 09:59) each give exactly one send, at 10:00 on the chosen day.

## Findings

None blocking.

Observations for the orchestrator. They are not defects, and I am not asking for a fix:

1. **[Note] The spacing rule is by calendar day, not a minimum interval.**
   - Quiet hours off: a console reminder at 23:59 on 9 Dec is followed by the scheduled step at 10:00 on 10 Dec, about 10 hours later.
   - Quiet hours 21:00-09:00 (the pilot setting): the closest gap is a console send at 20:59, about 13 hours before.
   - This matches the fix direction the previous gate gave ("calendar day, or at least a minimum spacing").
2. **[Note] A queued reminder that is dropped on its morning counts as that day's answer.**
   - Example: a person took over and handed back overnight. The same step is not retried at 10:00; it waits for the next day of the schedule (8 days later in the test).
   - This is documented in `app/scheduler/due.py` and pinned by `test_a_queued_reminder_dropped_on_a_steps_day_deals_with_that_day`. It is a product choice the orchestrator may want to confirm against PRD 4.3.

## Doc lines the orchestrator may add

- RR-16: the scheduler sends at most one scheduled reminder per calendar day of the schedule. A reminder sent earlier that day by anyone (console, or released from the quiet-hours queue), or a queued reminder dropped that day, counts as that day's reminder.
- RR-16: all three "Remind me later" choices land at the schedule's `send_time` (10:00 India time) on the chosen day, never at the hour of the tap.
- RR-16 gate r2: Claude-mode demo_check and llm_smoke are still to be run by the local step (no key in the cloud VM).
