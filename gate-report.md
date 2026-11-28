GATE FAILED

# Cloud gate: RR-131 scheduler review nits (`rr-131-scheduler-nits`), round 1

Judged `git diff origin/main...HEAD`, with HEAD at `origin/rr-131-scheduler-nits` = `f35e289`. The checkout was read-only (detached). Product code and tests were not edited. Probes ran from a `git archive HEAD` copy in the session scratchpad.

**Not run here:** the Claude-mode demo_check and llm_smoke. This VM has no Anthropic key, and a separate local step runs them.

## Results

| # | Step | Result |
|---|---|---|
| 1 | Scope (`git diff origin/main...HEAD --stat`) | 12 files, all on the branch. There are no edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `docs/KNOWN_ISSUES.md` or `.claude/**`. One existing test was edited: `tests/test_rr16_quiet_queue.py:573` changes the asserted actor from `system` to `operator`. This is justified, because it is exactly review nit 6, and it is not weakened (it still asserts `queued_by == operator`). |
| 2a | Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 .venv/bin/python -m pytest -q -p no:cacheprovider`) | **5042 passed**, 0 failed, 0 skipped, in 204 s, exit 0. No ui_smoke test failed or skipped. |
| 2b | `tests/test_hygiene.py` alone | **35 passed** |
| 3 | Simulated demo_check (127.0.0.1:4651, temp DB under /tmp, throwaway access code) | **15/15 passed** in 0.5 s. The server was stopped afterwards, and no `run.py` process was left. |
| 4a | New tests against a `git archive origin/main` copy | `tests/test_rr131_scheduler_nits.py`: **13 failed, 5 passed**. The branch version of the edited RR-16 test also fails on base, as expected. The 5 tests that pass on base pin behaviour that has not changed: the two late-release re-gate tests, `last_queued` latest-per-renewal, and the scheduler-queued release as `system`. Every test that pins a fix fails on base. |
| 4b | Adversarial probes, through the engine, `tick()` and the console HTTP route (see below) | 17 probes behave correctly. **1 defect found** (finding 1). |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean (tree `e9a2211`), no conflicting files. |

### Probes run (scratch only, not committed)

- **Console `queued` field** (`GET /api/console/renewals/{id}`):
  - It is null with no queue row.
  - It is null after a queued row is released, and null after one is dropped (opted out overnight).
  - It shows only on its own renewal; a second renewal gets null.
  - With the scheduler off and step 1 sent by hand, it is still shown. This is finding 1.
- **Operator actor:**
  - An operator-queued release that the channel refuses is audited `reminder_refused` with actor `operator`.
  - An operator-queued release becomes the pinned "This renewal" strip (`metrics.live_renewal`), which follows `reminder_sent` rows with actor `operator`. This is consistent with the operator having pressed the button.
  - A forged `queued_by` value is rejected by the table's CHECK constraint. That is defence in depth.
- **Prune:**
  - Two 60-day tick runs with 3 renewals and `send_time` 22:30 (every step queued, then released) gave **identical** tick logs with prune on and with prune off. That was 15 queued and 15 sent, with no duplicates and no extra sends. With prune the queue held 3 rows at the end; without it, 15.
  - Boundary: a row exactly 3 days old is kept and one at 3 days and 1 minute is pruned.
  - A UTC `now` is handled correctly.
  - A negative `days` never prunes a queued row.
- **Bounded first look:**
  - With `LAST_QUEUED_LIMIT = 1`, 4 renewals and a 40-day tick run, each step went out exactly once. A missed renewal only makes `due_step` more willing, and the exact `last_queued_for` re-read inside the transaction corrects it.
- **`_offered` reading the schedule once:**
  - The list equals the per-row `snooze_moment` result at 23:50, at 00:05 and on the day before the policy ends.

## Findings

1. **The new console line says a queued reminder "goes out at <time>" when it will not, and it keeps saying it after that step was sent by hand.**
   - Where: `web/js/console-detail.js:726-730`, fed by `app/api/console.py:358-369`.
   - What the page shows: `A reminder (step N) is queued and goes out at <release_at>.` for any row with status `queued`, whatever the state of the scheduler.
   - The detail payload does not say whether the scheduler is on. It also does not say whether the queued step is still the renewal's next step.
   - This is the exact situation review nit 3 is about: the scheduler switched off with rows still queued.
   - Reproduction (engine, then the console route, with the project's fixtures):
     1. Turn the scheduler on and set quiet hours to 21:00-09:00.
     2. At 25 Nov 22:00, the operator presses Send. The reminder is queued with `release_at` 26 Nov 09:00.
     3. Switch the scheduler off and quiet hours off.
     4. At 27 Nov 12:00, the operator presses Send. Step 1 is sent and `reminders_sent` becomes 1.
     5. `GET /api/console/renewals/{id}` still returns `queued = {step: 1, release_at: 2026-11-26T09:00:00+05:30, by: operator, ...}`.
   - So on 27 Nov the console says step 1 "is queued and goes out at 26 Nov 09:00". That time has passed, nothing will release it while the scheduler is off, and step 1 has already gone out.
   - The PRD line this change adds says a queued reminder "goes out when they end". That is true only while the scheduler is on.
   - Suggested fix, inside the writer's files:
     - Add the scheduler's on/off state (`get_settings().scheduler`) to the detail payload. Optionally also add whether `queued.step` is still the next step.
     - When the scheduler is off, word the line as a fact. For example: "A reminder (step N) was queued for <time>. The scheduler is off, so it will not go out; if the scheduler is switched on, it is checked again first."
     - When the queued step has been sent since, say that it will be dropped.
     - Add a test for both cases.

### Non-blocking notes (for the orchestrator's record; not findings)

- `queue.prune` runs on every tick, including while RR-25 has the scheduler paused (`tick.py:120`). The probe deleted a 5-day-old sent row on a paused tick.
  - This is harmless: sent rows duplicate `last_reminder_at` and the audit trail, and the prune comparison above shows no change in behaviour.
  - But "while paused nothing happens" is not literally true any more.
- Dropped queue rows are never pruned. That is deliberate and documented: they stop re-attempts. They are bounded by renewals × steps.

## Doc lines the orchestrator should add

- None needed for the docs this change already fixes. Once finding 1 is fixed, the PRD 4.3 sentence "The console shows the queued reminder, with its step and release time, even while the scheduler is off" should also say that the console states the scheduler is off and the reminder will not go out until it is on.
