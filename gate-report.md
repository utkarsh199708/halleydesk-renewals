GATE FAILED

# Cloud gate: RR-16 scheduler, snooze choices, quiet-hours queue (branch `rr-16-scheduler`), round 1 of this stack

- **Judged commit:** `4ec36a0` (origin/rr-16-scheduler), checked out read-only (detached).
- **Diff:** `git diff origin/main...HEAD`. The merge base is `78f40b5`; origin/main has moved on to `ed96fd3`.
- **What changed since the round-2 pass at `e54bd78`:**
  - PRs #15 (RR-15), #35 (RR-74) and #52 (RR-25) were merged *into* this branch.
  - origin/main was merged in twice.
  - Two RR-16 follow-up commits: `2657494` (a test pin) and `4ec36a0` (a regenerated doc).
- **Keys:** only no-key suites ran (`env -u ANTHROPIC_API_KEY`). **Claude-mode demo_check and llm_smoke were NOT run in this VM.** A separate local step runs them.

## Results

| # | Check | Result |
|---|---|---|
| 1 | `git diff origin/main...HEAD --stat`: scope | 48 files. By commit, the RR-16 files are all on the allowed list, with two exceptions; both are justified (finding 3). Every other file comes from the merged RR-15, RR-74 and RR-25 PRs, and each of those passed its own gate (rr-15 r2, rr-74 r3, rr-25 r3). Those files include `web/console.html`, `web/js/pause.js`, `app/ai/*`, `app/i18n/*`, `app/engine/{stopguard,pause,registry,cards_choose,cards_lang,send}.py` and `app/api/pause.py`. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py` or `docs/KNOWN_ISSUES.md`. |
| 2a | Full no-key pytest | **5026 passed**, 0 failed, 0 skipped (152 s). The real-Chrome ui_smoke tests ran and passed. |
| 2b | `tests/test_hygiene.py` on its own | **35 passed** |
| 3 | Simulated demo_check (port 4651, temp DB, throwaway access code, scheduler at its default of off) | **15/15 passed** in 0.3 s. Server stopped. |
| 4a | New tests against a `git archive origin/main` copy | All 4 `tests/test_rr16_*.py` files fail at collection (`app.scheduler` does not exist), and so do the 7 carried RR-15/25/74 files. The branch versions also fail on base: `test_engine_more.py` (2 failed), `test_foundation.py` (2 failed) and `test_rr83_prompt_files.py` (1 failed). All of them pass on the branch. |
| 4b | Gate probes on the engine path (20) | **16 pass. 4 fail** (findings 1 and 2). |
| 5 | `git merge-tree --write-tree origin/main HEAD` | **Clean**, tree `6c7c9a1`. No conflicting files. |

### Probes (engine path, product clock held; scheduler on unless noted)

**Rules that hold (16 pass)**
- **Idempotency:**
  - 3 threads running `_tick()` at the same moment over 5 due renewals send one reminder each.
  - A tick, then a console press in the same minute: the press is refused, and nothing more goes out that day.
  - A schedule file whose `send_time` is edited to `25:99` falls back to 10:00 and sends nothing twice.
- **Queue drop rules** (quiet hours 22:00-06:00):
  - STOP then START while queued: dropped as "opted out".
  - A typed "hindi" while queued: dropped as a reply.
  - Release: nothing at 00:00, 03:00 or 05:59; one send at 06:00; nothing at 10:00.
- **Pause and queue:**
  - With a pause already in place, the queue waits: nothing is sent or dropped.
  - After a reviewed resume, the queued reminder goes out once.
- **Snooze choices:**
  - `snooze:0d`, `snooze:3d:x`, `snooze:-3d`, `snooze:`, `snooze:7D` and `snooze:day_before ` (trailing space) store nothing.
  - `snooze:7d` with 5 days left stores nothing.
  - 7 days and then 3 days: the later choice wins, and one send goes out on 28 Nov at 10:00.

**Fail: findings 1 and 2**
- A pause that begins mid-tick drops that day's due reminder. It also drops a queued reminder, and it permanently silences a snoozed owner.
- One refused send of a snoozed reminder permanently silences the owner.

## Findings

1. **[Blocking] A snoozed owner whose asked-for reminder is dropped is never reminded by the scheduler again.**
   - **What happens:** the "Remind me later" reminder can be dropped instead of sent, through any of three paths:
     - a channel refusal, in `_send_one` → `queue.record_dropped`;
     - an error, in `_give_up`;
     - a queue release that is dropped, in `_release_one`.
   - After a drop, `renewals.snooze_until` stays set. In `app/scheduler/due.py`, `due_step()` then takes the snooze branch for good: `latest >= asked` returns None, and the schedule rules below that branch are never reached again.
   - The owner asked for a reminder and gets none, up to and past the policy end. Only a manual console press clears it.
   - **Reproduction:**
     - Owner state `engaged`, `reminders_sent=1`, `snooze_until=28 Nov 10:00`.
     - The first template send is refused once (`SendOutcome(ok=False, "Channel error 503")`), which writes a dropped row.
     - Hourly ticks from 28 Nov 09:30 to 24 Dec 12:00 send **nothing**.
     - `snooze_until` is still `2026-11-28T10:00+05:30`.
   - **Origin:** this is RR-16's own code. It reproduces at the round-2 commit `e54bd78` too, so the round-2 gate missed it. With RR-25 merged, a stop-condition pause is a new, ordinary way to cause the refusal (finding 2).
   - **Fix direction (writer's choice):** a dropped snooze reminder should use up or clear the snooze, so the schedule resumes, or should leave it to be tried again. Add a test.

2. **[Blocking] A stop-condition pause that begins during a tick drops every remaining due or queued reminder of that tick.** This should have held them.
   - **The contract it breaks:** `tick.py` says "while paused the queue waits, and nothing is sent or dropped". That holds only when the pause already exists at the start of the tick (`stopguard.check` in `_tick`).
   - **What happens:**
     - Each renewal is sent in its own transaction, and the send path runs `stopguard.refusal` before every message (RR-25, `app/engine/send.py`).
     - So a pause that starts mid-tick turns the next `deliver` into a refusal. Two sources can start one: a data incident posted from the console while the tick is running, or a violation another request commits, which the next send's check finds.
     - The scheduler treats that refusal as a channel refusal. `_send_one` calls `record_dropped`, which marks the schedule day as dealt with. `_release_one` drops the queued row with the pause reason.
     - After a resume, the day is not retried.
   - **Reproduction** (the pause is recorded just before the second renewal's send, which is the stored state a concurrent `POST /api/console/pause/incident` leaves behind):
     - **(a) A due reminder is lost.** Two renewals are due 25 Nov 10:00. Renewal 1 is sent. Renewal 2 is dropped with "Sending is paused by a stop condition: a data incident was reported…". After a reviewed resume, 30-minute ticks to 9 Dec 23:30 send **nothing** to renewal 2: its 25 Nov reminder is lost and the next one waits for 10 Dec.
     - **(b) A snoozed owner is silenced.** The same, with renewal 2 snoozed to 25 Nov 10:00. Renewal 2 is never reminded again through 25 Dec (finding 1).
     - **(c) A queued reminder is lost.** Two console presses at 22:00 (quiet hours 21:00-09:00) queue both reminders. At the 09:00 release the pause begins after the first. The second queue row is `dropped` with the pause reason and is never sent after the resume.
   - **Origin:** the RR-16 × RR-25 interaction in `app/scheduler/tick.py`. Each gate passed on its own.
   - **Fix direction (writer's choice):**
     - Treat a pause refusal as "wait", not as "dropped". For example, check `pause.current(conn)` before each renewal's send or release and stop the pass. Or recognise the stop-condition refusal and leave the queue row queued and the day undealt with.
     - Pin it with a mid-tick pause test.

3. **[Justified, informational] RR-16 commits outside the "may change" list.**
   - `tests/test_rr83_prompt_files.py` (`2657494`): the `GOLDEN_HISTORY_KEY` pin was updated, with a comment. RR-15 changed the `compare_quotes` tool schema, and the history key hashes the tool schemas. The system-prompt pin is unchanged.
   - `docs/compliance/hinglish-wording.md` (`4ec36a0`): regenerated with `scripts/compliance_pack.py`. Its only change is the five new snooze strings.
   - Both are side effects of merging main and the stacked PRs. They are not product changes.

4. **[Nit] A console press in quiet hours while sending is paused gives a misleading answer.**
   - The press answers "The reminder is queued and goes out at 9:00 am on 26 Nov 2026, unless the owner replies first."
   - Nothing will go out at 9:00 while the pause holds. The answer could say that sending is paused.

5. **[Informational] Merging this branch lands four tickets.**
   - Merging `rr-16-scheduler` into main also lands RR-15, RR-74 and RR-25, including RR-25's edits under `web/**` (`web/console.html`, `web/js/pause.js`).
   - Each of those passed its own gate.

## Doc lines for the orchestrator

- Merging `rr-16-scheduler` lands RR-15, RR-74 and RR-25 as well. Their PRs (#15, #35, #52) were merged into this branch.
- The scheduler is off by default (`RENEWALS_SCHEDULER`). The demo does not depend on it: simulated demo_check passed 15/15.
- Claude-mode demo_check and llm_smoke for this commit still need the local step.
