GATE PASSED

# Cloud gate: RR-131 `rr-fix-131-scheduler-nits` (PR #72 fix), round 3

Checked out read-only at `origin/rr-fix-131-scheduler-nits` = `ad4f94d`. Base `origin/rr-131-scheduler-nits`. The diff judged is `git diff origin/rr-131-scheduler-nits...HEAD`: 3 fix commits (`fcef9bc`, `6995fd3`, `ad4f94d`). Round 3 added only `ad4f94d`, which touches `app/api/console.py` and `tests/test_rr131_scheduler_nits.py`.

No Anthropic key in this VM. All suites ran with `env -u ANTHROPIC_API_KEY`. **The Claude-mode demo_check and llm_smoke were NOT run here.** The orchestrator's separate local step runs them.

## Results

| Check | Result |
|---|---|
| Diff scope (`--stat` vs base) | `app/api/console.py`, `docs/PRD.md`, `tests/test_rr131_scheduler_nits.py`, `web/js/console-detail.js`. All are on the allowed list. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `docs/KNOWN_ISSUES.md` or `.claude/**`. |
| Finding 1 (GET pauses sending): original probe | Fixed. Fails at `6995fd3` (`pause.current()` set after one GET). Passes at HEAD: `pause.current()` stays None and no audit rows are written. |
| Finding 1: adversarial (6 variants + 2 controls) | Passes. Tried scheduler off, a GET inside quiet hours, a GET the next day, 5 repeated GETs of A, B, the book list and `GET /pause`, and a `failed` payment instead of `pending`. In every case the audit_log row count was unchanged and there were 0 `stop_condition_found`/`sends_paused` rows. Control: an explicit `POST /api/console/pause/check` does pause, and the detail page then shows `paused` and writes nothing. An unreadable pause row shows `paused` read-only. |
| Finding 2 (gate asked at old release): original probe | Fixed. Fails at `6995fd3`. Passes at HEAD with snooze 27 Nov 08:00, viewed at 26 Nov 23:00: `state=waiting`, `next_release_at=27 Nov 09:00`. The tick at 23:00 postpones, and the tick at 27 Nov 09:05 sends. The page and the tick agree. |
| Finding 2: adversarial (6) | Passes. With snooze at 27 Nov 10:00 and 12:00 the page says `will_be_dropped` and the 09:00 tick drops the row. With snooze at exactly 09:00 the page says `waiting` and the tick sends. Viewed in quiet hours the same night, `next_release_at` stays 26 Nov 09:00. Viewed at 27 Nov 03:00, it is 27 Nov 09:00. With quiet hours removed and the release time passed, the state is `overdue`. With the scheduler off in quiet hours, the state is `scheduler_off`. |
| Observation 3 (bad `release_at`) | Unchanged and acceptable. Tried `"not a time"`, `""` and `2026-13-45T99:…`. The page returns 200 with state `waiting`. Inside quiet hours `next_release_at` becomes the quiet-hours end, which matches what the tick's `postpone` does. |
| Branch tests vs base | All 15 RR-131 console-state tests fail on `origin/rr-131-scheduler-nits` and pass on HEAD. The 3 round-3 tests also fail on `6995fd3`. |
| Targeted no-key suite | **2687 passed**. Covers every test file that imports or exercises `app.api.console`, `/api/console/renewals`, `console-detail.js` or `PRD.md` (23 files), plus `test_rr25_stop_conditions.py`. |
| `tests/test_ui_smoke.py` (real Chrome) | 8 passed. Run because `console-detail.js` changed. |
| `tests/test_hygiene.py` alone | 35 passed |
| Full no-key suite | Not run, as round-3 rules allow: no file outside the original list was touched, and this is round 3, not round 5 or later. |
| Simulated demo_check (127.0.0.1:4651, temp DB, throwaway code) | **15/15 passed**. Server stopped afterwards. |
| Scheduler/reset race fix (e98a7fa) | Not touched. The fix branch has no changes under `app/scheduler/` or `app/seed*`. |
| `git merge-tree --write-tree origin/main HEAD` | Clean (`5daab89…`), no conflicting files. |

## Findings

None.

Minor note, not a finding: in `test_viewing_the_detail_page_never_runs_the_stop_checks`, the `sends_paused` assertion is scoped to renewal A, so on its own it is weak. The test's `pause.current(conn) is None` assertion is decisive, and the test fails on `6995fd3` as it should.

## Doc lines for the orchestrator

- RR-131 fix round 3 gate: the detail page reads the pause read-only through `pause.current`. A GET never runs the stop checks. The queued line asks the gate at the real next release (the quiet-hours end when quiet hours are on again).
- The Claude-mode demo_check and llm_smoke are still to be run by the local key step.
