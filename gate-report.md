GATE FAILED

# Cloud gate: RR-131 fix branch `rr-fix-131-scheduler-nits` (PR #72 stack), round 1

The gate checked commit `fcef9bc` (one commit on top of `origin/rr-131-scheduler-nits`, which is an ancestor of it). The diff judged is `git diff origin/rr-131-scheduler-nits...HEAD`.

The tests, hygiene, demo_check and merge checks all pass. The gate fails because adversarial checks show that the feature this commit adds, "state the queued reminder as a fact", still shows false text in realistic cases (findings 1 and 2).

## Results

| Step | Check | Result |
|---|---|---|
| 1 | Files changed vs base | 4 files: `app/api/console.py`, `docs/PRD.md`, `tests/test_rr131_scheduler_nits.py`, `web/js/console-detail.js`. All are on the writer's allowed list. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*` or `scripts/demo_check.py`. `docs/KNOWN_ISSUES.md` is untouched. tick.py and the reset lock are untouched, so the scheduler/reset race fix (e98a7fa) is not regressed. |
| 2 | Full no-key pytest (`env -u ANTHROPIC_API_KEY`) | **5047 passed**, 0 failed, 0 skipped, in 154.5 s. No ui_smoke failures. |
| 2 | `tests/test_hygiene.py` on its own | 35 passed |
| 3 | Simulated demo_check, 127.0.0.1:4651, temp DB, throwaway code | **15/15 passed** in 0.4 s. The server was stopped afterwards and the port is down. |
| 4 | New tests run against a `git archive origin/rr-131-scheduler-nits` copy | All 5 new tests **fail on the base** (no `state` key; JS lacks the state names). The 16 older tests pass. On the branch all pass. |
| 4 | Adversarial checks (real HTTP `/api/console/renewals/{id}`, sim inbound, `tick()`) | 11 cases. **5 show wrong or false output**: findings 1, 2 and 4. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean, no conflicting files (tree `0d24e26`). The branch is behind main by several merges (#89, #62, #55, …). |
| — | Claude-mode demo_check and llm_smoke | **Not run here.** No Anthropic key exists in this VM; a separate local step runs them. |

## Findings

1. **should-fix: the "waiting" state says the reminder goes out when the tick will drop it** (`app/api/console.py:363-376`, `web/js/console-detail.js:729`).
   - **What happens:** the state looks at only three things: the scheduler, whether the step is still next, and the release time. It ignores `queue.happened_since()` and the gate (`reminders.blocked()`), and those are what `_release_one` in tick.py actually checks first.
   - **Reproduced:** a reminder was queued at 25 Nov 22:00 with the scheduler on and quiet hours 21:00-09:00. Then the owner replied through the real `POST /api/sim/conversations/{id}/inbound`. The detail page returns `queued.state == "waiting"`, so it shows "A reminder (step 1) is queued and goes out at 09:00". The same page also shows "No reminder can be sent now: The owner has replied, so reminders have stopped". `tick()` at 09:30 then **drops** it (`dropped: 1`).
   - **Same result for:** opted out after queueing ("Opted out"), a person took over ("A person has this conversation…") and paid after queueing ("Payment confirmed…"). Each one shows "waiting" and each is dropped.
   - **Why it matters:** the code comment added at console.py:363 says these three conditions are the whole story, and the PRD line this commit adds says the console "says what will happen to it". Neither is true.
   - **Suggested fix:** add a state, for example `will_be_dropped`, carrying the reason, when `happened_since(conn, queued_row)` or `blocked(row, release)` gives one. Add a `tests/test_rr131_*` case for each of the four paths above.

2. **should-fix: the "overdue" state says the reminder goes out at the next run while quiet hours are on again** (`app/api/console.py:371`).
   - **Reproduced:** a reminder queued at 25 Nov 22:00 has release_at 26 Nov 09:00. At 26 Nov 23:00, with the scheduler on and quiet hours on again, the state is `overdue`. The page says "Its time (09:00) has passed and it goes out when the scheduler next runs".
   - **What really happens:** the next `tick()` sends nothing and postpones the row to 27 Nov 09:00 (`_release_queue` → `queue.postpone`).
   - **Suggested fix:** when `settings.in_quiet_hours(now)`, say it waits for `quiet_hours_end(now)`, or call the state "waiting" with that time.

3. **nit: the "sent_since" wording overstates what happens** (`web/js/console-detail.js:731`).
   - "It will be dropped and nothing more goes out" is wrong in one part: the schedule goes on (the branch's own test asserts `next_reminder.step == 2`).
   - The other part, "will be dropped", happens only when the scheduler runs. With the scheduler off the row stays queued, and that is exactly the case in the test.
   - Suggested wording: "…that step has been sent since, so it will be dropped when the scheduler next runs. The schedule goes on with the next step."
   - Checked: after `tick()` the row is dropped. Its recorded reason was "A reminder was sent less than a minute ago" (the gate fires before STEP_SENT_SINCE), not the step reason. That is acceptable but worth knowing.

4. **nit: a malformed `release_at` now breaks the whole detail page** (`app/api/console.py:367`).
   - `clock.parse(queued_row["release_at"])` raises `ValueError` on an unparseable value, so `GET /api/console/renewals/{id}` errors out. Before this commit the page rendered.
   - `release_at` is written only through `clock.iso`, so the risk is low. A guard, like the one already around `reminders.preview`, would keep the page up.

5. **observation, not tested:** the states do not account for the RR-25 stop-condition pause. While `stopguard` pauses the tick, nothing is released, but the page would still say "waiting" or "overdue". It is worth a case if the fix for finding 1 touches this code.

Passing checks worth recording: B2, at exactly `release_at`, gives `overdue`, which matches the tick releasing at that instant. B3, scheduler off then on after the release, gives `scheduler_off` then `overdue`. C2, schedule used up, gives `sent_since`.

## Doc lines for the orchestrator

- None for `docs/KNOWN_ISSUES.md` if findings 1 and 2 are fixed on this branch.
- If they are deferred instead, add: "Console queued-reminder line can say 'goes out at …' for a reminder the next tick will drop (owner replied, opted out, paid, person took over) or postpone (quiet hours on again after an overdue release). RR-131 gate r1, findings 1 and 2."
- Note for the PR body: Claude-mode demo_check and llm_smoke were not run in the cloud gate (no key in the VM); the local key step runs them.
