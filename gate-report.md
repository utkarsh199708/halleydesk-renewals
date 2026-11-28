GATE PASSED

# RR-16 scheduler: cloud gate, round 3

- **Branch head:** `rr-16-scheduler` @ `0b08486`.
- **Base:** `origin/main` @ `19882b2`, which is the merge-base.
- **Fix commit under review:** `b5a31f2`, "A pause mid-tick holds, and an asked-for reminder stays owed". The merge `0b08486` that follows it only brings in `c7ac105`, which was already gated.
- **What `b5a31f2` changes:** `app/engine/reminders.py`, `app/scheduler/due.py`, `app/scheduler/queue.py`, `app/scheduler/tick.py`, and the new `tests/test_rr16_pause_and_snooze.py`. All five are on the writer's "may change" list.
- **Not run here:** Claude-mode `demo_check` and `llm_smoke`. This VM has no Anthropic key, so a separate local step runs them.

## Results

| # | Check | Result |
|---|---|---|
| 1 | Files outside the "may change" list (`git diff origin/main...HEAD`) | The only file added since round 2 is `tests/test_rr16_pause_and_snooze.py`, which is allowed. The other files are the same set already judged in round 2 (see note 3). No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py` or `docs/KNOWN_ISSUES.md`. |
| 2 | Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 pytest -q -p no:cacheprovider`) | **5470 passed, 0 failed** (151 s). There were no ui_smoke failures. |
| 2b | `tests/test_hygiene.py` on its own | 35 passed |
| 2c | Targeted files: the 21 test files that import the scheduler or the reminder engine, plus hygiene | 1708 passed |
| 3 | Simulated `demo_check`: `RENEWALS_LLM=simulated`, port 4651, 127.0.0.1, temp DB, throwaway access code | **15/15 passed** (0.4 s). The server was stopped afterwards. |
| 4a | `tests/test_rr16_pause_and_snooze.py` (new) against the round-2 head `c7ac105` | 10 failed, 1 passed. The one that passes is labelled "Unchanged" in the test: an owner who replied uses the reminder up. On the branch, all 11 pass. |
| 4b | The branch's `tests/test_rr16_*.py` against a `git archive origin/main` copy | Collection errors: `app.scheduler` does not exist on main, as expected. |
| 4c | 13 independent gate probes through the real tick, send path and console HTTP (see below) | Branch: **13/13 pass**. `c7ac105`: 11 fail; the 2 that pass are an informational count probe (F1e) and a pause that already holds when the tick starts (F2e). |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean (`8c5ea05`, exit 0). No conflicting files. |

## Previous findings, re-checked

1. **A snoozed owner's dropped reminder silenced the schedule for good. Fixed.**
   - **The fix:** `due_step` now treats an asked-for reminder as owed until it goes out or the owner comes back. One that was dropped is retried once a day, from `send_time`, never on every tick.
   - **All three drop paths now recover:**
     - Channel refusal in `_send_one` (probe F1a): it goes out the next day.
     - Error in `_give_up` (F1b): the drop is at 28 Nov 10:00 and the send at 29 Nov 10:00.
     - Queue release refused by the channel (F1c): it is sent the next day.
   - **Further probes:**
     - F1d: the queue release is dropped because a person took over, and the conversation is handed back. The reminder is sent the next day.
     - F1f: with ticks every 15 minutes over two days, there is exactly one drop and one send. No same-day retry and no double send.
     - F1g: a module reload (restart) between the drop and the retry still retries, because the state is in the database.
     - An owner who replied still uses the reminder up (the writer's test). Nothing more is sent.

2. **A stop-condition pause that begins mid-tick dropped the rest of the tick. Fixed.**
   - **The fix:**
     - `pause.current` is checked before each `_send_one` and `_release_one`, and again after a refused `deliver`.
     - On a pause the pass stops. Rows stay `queued`, nothing is written to `reminder_queue`, and the day is not marked dealt with.
   - **My probes use a *real* stop condition:** a stored `policy_issued` audit row with no `payment_confirmed`, found by stopguard, rather than a direct `pause.trigger`.
     - F2a: the violation is planted during the first send (found by `after_send`). The tick reports paused with 1 sent and 0 dropped. After the reviewed resume, the other two are sent.
     - F2b: the violation is planted just before the second send, so the send path's own refusal finds it. Nothing is dropped, and that renewal is sent after the resume.
     - F2c: the violation appears during the 09:00 release of 3 queued rows. The statuses become `sent, queued, queued`. A 09:30 tick while paused sends nothing. After the resume, both rows go out in order, ending `sent, sent, sent`.
     - F2d: a due snooze in quiet hours, with the pause beginning between two renewals. The first is queued, the second is held, and none is dropped.
   - The writer's tests cover the same cases with a direct `pause.trigger`.

3. **Commits outside the "may change" list. Justified; unchanged.**
   - `tests/test_rr83_prompt_files.py` and `docs/compliance/hinglish-wording.md`, as noted in round 2.
   - The fix round added no new out-of-scope file.

4. **The console in quiet hours while paused promised a 9:00 send. Fixed.**
   - `send_reminder` now refuses with the pause reason and queues nothing. Probe F4 went through HTTP:
     - `POST /api/console/renewals/{id}/remind` at 23:00 with the scheduler on → `sent: false`, reason "Sending is paused by a stop condition: a data incident was reported…", with no "queued" and no "9:00".
     - `POST /api/console/reminders/bulk` gave the same refusal.
     - `reminder_queue` stayed empty.
   - After a reviewed resume, the same press queues as before.

5. **Informational: merging this branch lands five tickets. Unchanged.**
   - The merge brings in RR-16, RR-15, RR-74, RR-25 and RR-85.
   - The RR-85 delta is the same 284-line diff of `cards_self.py` and `self_service.py` already in `c7ac105`.

## Findings

(none blocking)

## Non-blocking notes

1. **[Nit, new in this fix] An asked-for reminder against a channel that always refuses it is retried every day, with no end.**
   - **Probe F1e:**
     - Snooze reminder due 28 Nov, policy ends 25 Dec, and the channel refuses every send.
     - Result: 59 drops over 60 days, still retrying on 25 Jan 2027, a month after the policy ended.
     - Each try writes a `reminder_refused` and a `reminder_dropped` audit row.
   - **Compared with the plain schedule:** it is bounded. It stops after step 5, three days after the policy ends.
   - **Why it is not blocking:**
     - Nothing is sent twice.
     - No message reaches an owner who should not get it, because the gate still applies opt-out, paid, takeover and the cap.
     - A long outage falls under the stuck-scheduler and channel-outage runbooks.
   - **Suggestion for a follow-up:** stop retrying an asked-for reminder after the schedule's last step day, or after N tries.

## Doc lines for the orchestrator

- RR-16 r3 gate: passed.
  - All four round-2 findings are resolved; finding 3 was already justified.
  - Full no-key suite: 5470 passed. Simulated demo_check: 15/15.
  - Merges cleanly into main.
  - Claude-mode demo_check and llm_smoke are still to run locally.
- Possible KNOWN_ISSUES or follow-up line, for the orchestrator to decide: "An asked-for (Remind me later) reminder that the channel keeps refusing is retried once a day with no limit, including after the policy has ended (RR-16)."
