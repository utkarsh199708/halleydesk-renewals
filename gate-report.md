GATE FAILED

# Cloud gate: RR-131 fix branch `rr-fix-131-scheduler-nits` (PR #72), round 2

Head checked: `6995fd3`, detached and read-only. Diff judged: `git diff origin/rr-131-scheduler-nits...HEAD` (commits fcef9bc and 6995fd3).
Claude-mode demo_check and llm_smoke were **not run here**, because this VM has no Anthropic key. The orchestrator's separate local key step runs them.

## Results

| Check | Result |
|---|---|
| Diff scope (`--stat`) | 4 files: `app/api/console.py`, `docs/PRD.md`, `tests/test_rr131_scheduler_nits.py`, `web/js/console-detail.js`. All are on the allowed list. No edits to test_hygiene.py, hygiene_hashes.json, demo-script.md, scripts/*smoke* or demo_check.py. |
| Prev. finding 1: "waiting" when the tick will drop | **Fixed.** A real reply (`/api/sim/.../inbound`), a real `STOP`, a real `conversation.takeover`, and paid (state plus `payment_confirmed`) each give `will_be_dropped` with the matching `queue.*_SINCE` reason. `tick()` at 09:30 then drops each one. |
| Prev. finding 2: "overdue" while quiet hours are on again | **Fixed.** At 26 Nov 23:00 the state is `waiting` and `next_release_at` is 27 Nov 09:00. `tick()` sends nothing, drops nothing, and postpones the row to 27 Nov 09:00. |
| Prev. finding 3: sent_since wording | **Fixed.** It now says "…will be dropped when the scheduler next runs. The schedule goes on with the next step." |
| Prev. finding 4: malformed `release_at` breaks the page | **Fixed.** `'not a time'`, `''` and `'2026-13-40T99:99'` each return 200. The state is `waiting` and the UI shows "goes out at -". |
| Prev. finding 5: RR-25 pause not reflected | **Fixed.** A real `POST /api/console/pause/incident` gives `paused`, and `tick()` is paused with nothing sent or dropped. The branch's own test only monkeypatches `stopguard.check`. |
| Related test files (27 files that touch console, the queue or the scheduler, plus test_hygiene, ui_smoke included) | **2772 passed**, 0 failed (83 s). Real-Chrome ui_smoke rendered and passed. |
| `tests/test_hygiene.py` on its own | 35 passed |
| Full no-key suite | Not run. The fix touched only listed files and this is round 2, so per the round-2 rules the related-files run above stands in for it. |
| Simulated demo_check (127.0.0.1:4651, temp DB, throwaway code) | **15/15 passed**. Server stopped and port freed. |
| New tests fail on base, pass on branch | Branch `test_rr131_scheduler_nits.py` run on a `git archive origin/rr-131-scheduler-nits` copy: 14 new tests fail and 17 pass. The 17 are the earlier tests plus the malformed-time test, which also passes on base because base never parsed the time. All pass on the branch. |
| Adversarial probes (real HTTP / engine) | Snooze ending before release gives `waiting`, and the tick sends. Snooze ending after release gives `will_be_dropped`, and the tick drops. Scheduler off plus a reply gives `will_be_dropped`. Exactly at release the state is `overdue`, and the tick sends. **Two probes failed; see findings 1 and 2.** |
| Merge readiness: `git merge-tree --write-tree origin/main HEAD` | Clean, no conflicts (tree 6b9a963). main is 197 commits ahead of the base branch. |
| Out-of-scope additions | None. The PRD sentence was rewritten rather than expanded in topic. Finding 1 of round 1 asked for that line to be made true. |

## Findings

1. **should-fix: viewing a renewal's detail page can pause all sending** (`app/api/console.py:355-357`).
   - **What happens:** `_queued_view` calls `stopguard.check(conn, now=now)` from `GET /api/console/renewals/{id}`. That call is not read-only: on a new finding it runs `pause.trigger`, which writes the pause and the audit rows. The connection is autocommit (`db.connect`, `isolation_level=None`).
   - **Reproduced:** step 1 of renewal A was queued at 25 Nov 22:00 with the scheduler on. Then a policy row with an unpaid payment was planted on renewal B, using `plant_policy` from test_rr25_stop_conditions. Before the GET, `pause.current()` was None. After a single GET of A's detail page, `pause.current()` is set and the audit log gained 2 rows (`stop_condition_found`, `sends_paused`). Every send in the book is now paused. Control: the same GET on a renewal with no queued row writes nothing.
   - **Why it matters:**
     - A GET must not change state.
     - The pause status endpoint itself only reads `pause.current()`. Checks run only on send, on the tick, and on the explicit `POST /api/console/pause/check`.
     - Each such detail view also runs the whole-book checks, including the figure re-check of every assistant message.
   - **Missed by the tests:** the branch test `test_a_stop_condition_pause_shows_paused` monkeypatches `stopguard.check`, so it cannot see this.
   - **Suggested fix:** use `pause.current(conn) is not None`, which is read-only. Add a `tests/test_rr131_*` case that plants a stop condition, GETs the detail page, and asserts that `pause.current()` is still None and no `stop_condition_found` row was written.

2. **nit: with quiet hours on again, the gate is asked at the old release time, not the real one** (`app/api/console.py:342-345, 359-362`).
   - **What happens:** `blocked(row, max(now, release_at))` is evaluated before the quiet-hours branch. The quiet-hours branch is skipped once the state is `will_be_dropped`.
   - **Reproduced:** queued 25 Nov 22:00 with release 26 Nov 09:00. `snooze_until` is 27 Nov 08:00. At 26 Nov 23:00 the page says `will_be_dropped` ("…reminded later, not before 27 Nov 2026"), and `next_release_at` is still 26 Nov 09:00. The tick at 23:00 postpones the row, and at 27 Nov 09:05 it **sends** it.
   - **Limits:** this needs the daytime ticks of 26 Nov to have been missed, for example because the process was down. The PRD names that case.
   - **Suggested fix:** compute the real next release first (`quiet_hours_end(now)` when `in_quiet_hours(now)`), then ask the gate at that time.

3. **observation:** when `release_at` cannot be parsed, the page stays up, which fixes round-1 finding 4. It now shows "is queued and goes out at -" under state `waiting`. This is acceptable. The value is written only through `clock.iso`.

## Doc lines for the orchestrator
- None needed beyond what the branch already has. If finding 1 is fixed as suggested, the PRD sentence ("while a stop condition pauses the scheduler it is shown as paused") stays true.
- Record that Claude-mode demo_check and llm_smoke were not run in the cloud gate (no key) and are left to the local key step.
