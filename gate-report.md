GATE FAILED

# Cloud gate: RR-16 scheduler, snooze choices, quiet-hours queue (`rr-16-scheduler`), round 2

- **Judged commit:** `c7ac105` (origin/rr-16-scheduler), checked out read-only (detached). The diff judged is `git diff origin/main...HEAD`.
- **What changed since the previous gate (`4ec36a0`):** one commit, `c7ac105`. It merges PR #36 (RR-85 owner self-service) into this branch. **The branch has no RR-16 fix commit.** `app/scheduler/*` and `app/engine/reminders.py` are byte-identical to `4ec36a0`.
  - The RR-85 change is 7 files: `app/engine/{cards_self,self_service}.py` (new), `app/engine/conversation.py` (+12), `app/engine/handlers_more.py` (+3), `tests/test_rr85_self_service.py` (new), `tests/test_engine.py` and `tests/test_verify_fixes.py`.
  - Its +/- lines are identical to RR-85's own diff `bcab4ef..baa774d`, which passed the RR-85 gate in round 4 (`gate-rr-85-owner-self-service-r4`).
- **Keys:** only no-key suites ran (`env -u ANTHROPIC_API_KEY`). **Claude-mode demo_check and llm_smoke were NOT run in this VM.** A separate local step runs them.

## Results

| # | Check | Result |
|---|---|---|
| 0 | Re-probe of previous findings | **Findings 1, 2a, 2b, 2c and 4 all still reproduce** (5 of 5 probes fail; details below). There was no fix. |
| 1 | `git diff origin/main...HEAD --stat`: scope | 53 files. New since the last gate: the 7 RR-85 files. `app/engine/cards_self.py`, `app/engine/self_service.py`, `tests/test_rr85_self_service.py`, `tests/test_engine.py` and `tests/test_verify_fixes.py` are outside RR-16's list. They are RR-85's, which passed its own gate, so this is informational (finding 5). The earlier out-of-list RR-16 commits are unchanged (finding 3). No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*` or `docs/KNOWN_ISSUES.md`. |
| 2a | Full no-key pytest (run because the new commit touches files outside the original list) | **5076 passed**, 0 failed, 0 skipped (148 s). The real-Chrome ui_smoke tests ran and passed. The existing suite has no test for the mid-tick or dropped-snooze cases, which is why it is green. |
| 2b | `tests/test_hygiene.py` on its own | **35 passed** |
| 3 | Simulated demo_check (port 4651, temp DB, throwaway access code, scheduler at its default of off) | **15/15 passed** in 0.4 s. Server stopped. |
| 4a | New tests against a `git archive origin/main` copy | All 4 `tests/test_rr16_*.py` files fail at collection on base (`No module named 'app.scheduler'`). The branch's `test_rr85_self_service.py`, `test_engine.py` and `test_verify_fixes.py` give 51 failed / 340 passed on base. All of them pass on the branch. |
| 4b | Gate probes on the engine path (16) | **11 pass, 5 fail** (findings 1, 2 and 4). |
| 5 | `git merge-tree --write-tree origin/main HEAD` | **Clean**, tree `7cdce1d`. No conflicting files. |

### Probes (engine path, product clock held, scheduler on, quiet hours 21:00-09:00 unless noted)

The mid-tick pause is injected the same way as in the last round. A data incident is committed through `pause.trigger` on a separate connection just before the tick opens its second per-item transaction. This is the stored state that a concurrent `POST /api/console/pause/incident` leaves behind.

**Previous findings, re-probed (5 fail)**
- **Finding 1:**
  - Setup: owner `engaged`, `reminders_sent=1`, snoozed to 28 Nov 10:00. The first template send is refused once (`SendOutcome(ok=False, reason="Channel error 503")`).
  - Hourly ticks from 28 Nov 09:30 to 24 Dec 12:00 send **nothing**.
  - The queue holds one row, `dropped` / "Channel error 503". `snooze_until` is still `2026-11-28T10:00:00+05:30`. **Still fails.**
- **Finding 2a:**
  - Setup: two renewals due 25 Nov 10:00, and the pause begins between them.
  - The tick sends to renewal 1. It drops renewal 2 with "Sending is paused by a stop condition: a data incident was reported. Nothing goes out until a reviewer resumes sending."
  - After a reviewed resume, 30-minute ticks to 9 Dec 23:30 send **nothing** to renewal 2. **Still fails.**
- **Finding 2b:**
  - Setup: the same, with renewal 2 snoozed to 25 Nov 10:00.
  - After the resume, ticks to 25 Dec send steps 2, 3 and 4 to renewal 1 and **nothing** to renewal 2. Its `snooze_until` stays set. **Still fails.**
- **Finding 2c:**
  - Setup: two console presses at 22:00 queue both reminders. The pause begins after the first release at 09:00.
  - The second queue row is `dropped`. After the resume, hourly ticks to 9 Dec send **nothing** to it. **Still fails.**
- **Finding 4:** a console press at 22:00 while paused still answers "...The reminder is queued and goes out at 9:00 am on 26 Nov 2026, unless the owner replies first." The answer does not mention the pause. **Still open (nit).**

**Rules that hold (11 pass)**
- A pause that already holds at the start of the tick: the queue waits, and nothing is sent or dropped. After the resume, the reminder goes out once.
- Idempotency: a double and triple tick over 3 due renewals sends one reminder each.
- Quiet hours 22:00-06:00, spanning midnight: nothing goes out at 00:59, 03:59 or 05:59. One send goes out at 06:00, and nothing more at 10:00.
- Bad snooze ids store nothing: `snooze:0d`, `snooze:3d:x`, `snooze:-3d`, `snooze:`, `snooze:7D`, `snooze:day_before ` (trailing space) and `snooze:999d`.
- `snooze:3d` tapped at 25 Nov 10:00 stores 28 Nov 10:00. Hourly ticks to 29 Nov send step 2 exactly once.

## Findings

1. **[Blocking, still open: no fix was made] A snoozed owner whose asked-for reminder is dropped is never reminded by the scheduler again.**
   - **What happens:** a "Remind me later" reminder can be dropped instead of sent, through any of three paths:
     - a channel refusal, in `_send_one` → `queue.record_dropped`;
     - an error, in `_give_up`;
     - a dropped queue release, in `_release_one`.
   - After a drop, `renewals.snooze_until` stays set. `due_step()` in `app/scheduler/due.py` then returns None for good, because `latest >= asked`. The schedule rules below the snooze branch are never reached again.
   - **Reproduction:** see the probes above. The reproduction is unchanged at `c7ac105`.
   - **Fix direction (writer's choice):** a dropped snooze reminder should use up or clear the snooze, so the schedule resumes, or should leave it to be tried again. Add a test.

2. **[Blocking, still open: no fix was made] A stop-condition pause that begins during a tick drops every remaining due or queued reminder of that tick.** This should have held them.
   - `tick.py` says "while paused the queue waits, and nothing is sent or dropped". That holds only for a pause that already exists at the start of the tick.
   - A pause that begins mid-tick turns the next `deliver` into a refusal. `_send_one` records that refusal as dropped, which marks the schedule day as dealt with. `_release_one` drops the queue row.
   - **Reproduction:** probes 2a, 2b and 2c above all still lose the reminder after a reviewed resume.
   - **Fix direction (writer's choice):**
     - Treat a pause refusal as "wait": check `pause.current(conn)` before each renewal's send or release, and stop the pass. Or recognise the stop-condition refusal and leave the row queued and the day undealt with.
     - Pin it with a mid-tick pause test.

3. **[Justified, informational; unchanged] RR-16 commits outside the "may change" list.**
   - `tests/test_rr83_prompt_files.py` (`2657494`): the history-key pin, after RR-15's tool-schema change.
   - `docs/compliance/hinglish-wording.md` (`4ec36a0`): regenerated with `scripts/compliance_pack.py`. It adds the five snooze strings.

4. **[Nit, still open] A console press in quiet hours while sending is paused promises a 9:00 send.** The answer should say that sending is paused.

5. **[Informational] Merging this branch now lands five tickets: RR-16, RR-15, RR-74, RR-25 and RR-85.**
   - The merge includes RR-25's `web/**` edits and RR-85's new `app/engine/self_service.py` and `app/engine/cards_self.py`.
   - Each of the other four passed its own gate: RR-15 r2, RR-74 r3, RR-25 r3 and RR-85 r4.
   - The RR-85 delta merged here is line-for-line the delta its r4 gate judged.

## Doc lines for the orchestrator

- RR-16 round 2 re-gate: **no RR-16 fix commit landed**. The only new commit is the RR-85 merge (PR #36). Findings 1 and 2 (blocking) and 4 (nit) still reproduce at `c7ac105`. The writer still needs to make the fix round.
- Claude-mode demo_check and llm_smoke were not run in this VM. Run them in the local step.
