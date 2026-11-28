GATE FAILED

# Cloud gate: RR-16 scheduler, snooze choices, quiet-hours queue (branch `rr-16-scheduler`), round 1

Judged commit: `e98a7fa` (origin/rr-16-scheduler). Diff: `git diff origin/main...HEAD`. The merge base is `eecbf7d`; origin/main has moved on to `acd0163`.
No Anthropic key in this VM. Claude-mode demo_check and llm_smoke were **not run here**. A separate local step runs them.

## Results

| # | Check | Result |
|---|---|---|
| 1 | Files outside the allowed list | None. 21 files: `app/scheduler/*` (new), `app/config.py`, `app/db.py`, `app/runtime.py`, `app/main.py`, `app/data/reminder_schedule.json`, `app/engine/{conversation,reminders,handlers_more,cards_more,state}.py`, `tests/test_rr16_*.py` (4 new). Two existing tests edited, both allowed and justified: `tests/test_foundation.py` (eight to nine tables) and `tests/test_engine_more.py` (the snooze list now has 6 rows and 2 new tap ids). No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*` or `scripts/demo_check.py`. Nothing under the do-not-touch paths. |
| 2a | Full no-key pytest on the branch | **3193 passed**, 0 failed, 0 skipped (66 s). The real-Chrome ui_smoke tests passed too. |
| 2b | `tests/test_hygiene.py` alone | **35 passed** |
| 3 | Simulated demo_check (port 4651, temp DB, scheduler at its default of off) | **15/15 passed**. Server stopped. |
| 3+ | Extra check: simulated demo_check with `RENEWALS_SCHEDULER=on` (port 4652) | 15/15 passed. The first tick ran at start-up and sent 1 reminder. Server stopped. |
| 4a | New tests against the base code (`git archive origin/main` plus the branch's `tests/test_rr16_*.py`) | All 4 new files fail on base with a collection error (`app.scheduler` does not exist). The branch versions of `test_foundation.py` and `test_engine_more.py` also fail on base. All of them pass on the branch. |
| 4b | Adversarial probes through the engine and HTTP paths (13 probes) | 12 behaved correctly. **1 defect found (finding 1)**, reproduced through `POST /api/console/renewals/{id}/remind`. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | **1 conflicting file: `app/config.py`**. Both sides add `Settings` fields after `reminder_style` and add `get_settings()` arguments after `reminder_style=style`. A union resolution in a scratch worktree (nothing pushed) passes the full suite: **4166 passed**. |

### Adversarial probes (rules the change adds)

Unless noted, quiet hours are 21:00-09:00 and the scheduler is on. Rohan's policy ends 25 Dec 2026, so step 1 is due 25 Nov and step 2 is due 10 Dec, each at 10:00.

- **Quiet-hours queue, drop rules**
  - Probe 5: the "Stop reminders" list row is tapped while a reminder is queued, then START. Dropped ("opted out"). Correct.
  - Probe 6: "Not my car" is tapped while queued. Dropped. Correct.
  - Probe 11: over HTTP, takeover and then release before morning. Dropped ("A person took the conversation over"). Correct.
  - The writer's tests cover a reply, a choice, a payment and a team close.
- **Queue idempotency**
  - Probe 8: the button is pressed twice in quiet hours. The second press says "already queued" (also checked over HTTP).
  - Probe 8: the button is pressed at 09:00 before the tick. One message is sent and the queue row is dropped as "That step was sent". Correct.
- **Midnight-spanning window**
  - Probe 4: quiet hours 23:00-01:00. A 3-day snooze lands at 23:30. It is queued, nothing goes out at 00:30 or 00:59, and it is sent at 01:00, once. Correct.
- **Snooze choices**
  - Probe 10: an unknown `snooze:99d` gets the "option is not available" reply and nothing is stored.
  - Probe 10: `snooze:7d` on a closed renewal stores nothing.
  - On the policy's last day no row is offered and the break reply leaves out Remind me later (writer's tests).
  - All correct.
- **Schedule spacing (finding 1)**
  - Probe 1: an operator presses Send at 22:00 on 9 Dec and the reminder is queued. It is released at 09:00 on 10 Dec, and the scheduler sends step 2 at 10:00. **Two template reminders 60 minutes apart.**
  - Probe 2: a press at 22:00 on 25 Nov is queued and the process is down until 10 Dec. It is held at 03:00, released at 09:00, and step 2 goes out at 10:00. **Same burst.** This is the "restart mid-queue" case.
  - Probe 3: a console send at 09:30 on 10 Dec is followed by a scheduler send of step 2 at 10:00. **Same root cause.**
  - Probe 12: the same burst reproduced end to end over HTTP.
- **Time of day for snoozes (finding 2)**
  - Probe 9: quiet hours off (the demo default). A 3-day snooze tapped at 23:50 is sent at 23:50 three days later.

## Findings

1. **[Blocking] A reminder released from the quiet-hours queue on a step's day is followed by the next step one hour later.** This happens in the pilot configuration (PRD 4.2: quiet hours 21:00-09:00) with the shipped `send_time` of 10:00.
   - **Cause:** `app/scheduler/due.py` `due_step()` treats a day as dealt with only when `max(last_reminder_at, last_queued_at) >= latest_day`. `latest_day` is the step's *moment* (10:00), not its day. So a reminder sent at 09:00 (queue release) or 09:30 (console) on that day does not count, and the scheduler sends the next step at 10:00.
   - **Reproduction:**
     - `make_renewal()` (ends 25 Dec), with `RENEWALS_SCHEDULER=on` and `RENEWALS_QUIET_HOURS=21:00-09:00`.
     - At 2026-12-09 22:00, `POST /api/console/renewals/1/remind` returns "queued, goes out at 9:00 am on 10 Dec".
     - `tick()` at 2026-12-10 09:00 sends `renewal_first`.
     - `tick()` at 2026-12-10 10:00 sends `renewal_followup`.
   - **Same burst after downtime:** a reminder queued on 25 Nov, with the process down until 10 Dec, gives step 1 at 09:00 and step 2 at 10:00.
   - **Why it matters:** two paid template messages to one owner within an hour. The writer's own docstring in `due.py` says rule 2 is "what keeps a renewal that arrives late from getting a burst". The prompt also asks the scheduler to survive a restart mid-queue.
   - **Fix direction (writer's choice):** count anything sent, queued or dropped on the step's calendar day (or at least a minimum spacing, for example 24 h, between two scheduled reminders) as dealing with that day. Add a test that pins this case.
2. **[Non-blocking, nit] A snoozed reminder ignores the time of day.**
   - `due_step()` returns the asked-for step at the exact `snooze_until` moment ("same time of day" as the tap). So with quiet hours off, which is the demo default, a "Remind me in 3 days" tapped at 23:50 goes out at 23:50.
   - The module says "nothing goes out at three in the night" for overdue steps, but snoozes are exempt.
   - Consider moving a day-count snooze to `send_time` on that day, or document the choice.
3. **[Before merge, not a code defect] Merge conflict with current main in `app/config.py`.**
   - The conflict is additive on both sides: main adds `bsp_markup_inr` and `usd_inr` (RR-C15), and this branch adds `scheduler` and `scheduler_interval_seconds`.
   - Keeping both sides gives a green suite (4166 passed). The writer must merge or rebase main.

## Doc lines the orchestrator should add

The writer was not allowed to edit `docs/`, so these PRD lines are now out of date:

- PRD 4.3 (line 87): "The demo has no background scheduler." should say that a background scheduler (`app/scheduler`, RR-16) sends the next step from `send_time` (10:00 India time, in `reminder_schedule.json`) on the step's day, through the same gate. It is off unless `RENEWALS_SCHEDULER=on`, and off by default so the demo never waits for a tick.
- PRD 4.2 (quiet-hours bullet, line 70): add that with the scheduler on, a reminder that only quiet hours block is queued (`reminder_queue`) and sent when they end, in queue order. It is dropped if the owner has since replied, chosen, paid or opted out, or a person took over. With the scheduler off it is refused as before.
- PRD 4.2 (line 69), 4.9 table (line 289), FR-5 (line 524), deferred table (line 634, "Three snooze choices ... One: 3 days"): replace these with the three choices: **Remind me in 3 days**, **Remind me in 7 days** and **A day before it ends** (10:00 on the day before the end date). A choice is offered only while its reminder comes before the policy ends.
- D-4 (line 700) and section 12 (line 900): change "eight tables" to "nine tables" and add the `reminder_queue` table and its columns.
- Section 13 audit actions (line 799): add `reminder_queued` and `reminder_dropped`.
- Settings table (near line 867): add `RENEWALS_SCHEDULER` (default `off`) and `RENEWALS_SCHEDULER_INTERVAL_SECONDS` (default `60`, minimum 1).
- runtime settings: the `scheduler_last_tick` key (JSON with the time and the sent, queued, dropped and errors counts).
