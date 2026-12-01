GATE FAILED

# Cloud gate: RR-131 scheduler review nits (`rr-131-scheduler-nits`), round 2

Checked out read-only (detached) at `origin/rr-131-scheduler-nits` = `74816ab`. Product code and tests were not edited. Probes ran from `git archive` copies in the session scratchpad.

**Not run here:** the Claude-mode demo_check and llm_smoke. This VM has no Anthropic key, and a separate local step runs them.

## Why this fails, and what to do instead

The gated ref has no fix on it. In short: nothing is wrong on main, and nothing is left to fix on this branch.

- **`rr-131-scheduler-nits` is already on main.** It was merged by PR #72 (`2a1cf72`). `git log origin/main..HEAD` is empty, so `git diff origin/main...HEAD` is empty and there is nothing to gate.
- **The fix round went to a different branch.** It was committed on `rr-fix-131-scheduler-nits` (`fcef9bc`, `6995fd3`, `ad4f94d`). That branch passed gate `gate-rr-fix-131-scheduler-nits-r3` and was merged to main by PR #90 (`231bfb8`). None of those commits is an ancestor of `74816ab`.
- **So finding 1 still reproduces at the gated ref, and it passes on `origin/main` (`48b30b7`).**
- **Do not start a writer fix round on `rr-131-scheduler-nits`:** that work is already on main. The orchestrator should close RR-131 against main, or re-gate `origin/main` if it wants a record.

## Results

| # | Step | Result |
|---|---|---|
| 1 | Scope (`git diff origin/main...HEAD --stat`) | **Empty.** HEAD is an ancestor of origin/main. No files are out of scope. There are no edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py` or `docs/KNOWN_ISSUES.md`. The writer added nothing outside scope, because the writer added nothing to this branch. |
| R2-F1 | Finding 1, original probe (scheduler on with quiet hours 21:00-09:00 → operator queues at 25 Nov 22:00 → scheduler off and quiet hours off → step 1 sent by hand at 27 Nov 12:00 → `GET /api/console/renewals/{id}`) | **At HEAD `74816ab`: still fails.** `queued = {step: 1, release_at: 2026-11-26T09:00+05:30, by: operator, …}` has no `scheduler`, `step_is_next` or `state`. `web/js/console-detail.js:726-730` still prints "A reminder (step 1) is queued and goes out at …" unconditionally. **At `origin/main`: passes**, with `state: sent_since, scheduler: false, step_is_next: false`. |
| R2-F1a | Adversarial probes (6), same engine and HTTP path | **HEAD: 6/6 fail** (no `state` key). **main: 6/6 pass:** (a) scheduler off only gives `scheduler_off`; (b) scheduler off with quiet hours still on, at 23:00, gives `scheduler_off`; (c) scheduler on, quiet hours off, release time passed, gives `overdue`; (d) after the hand send, the scheduler is switched back on: the page says `sent_since`, the next `tick()` drops `(renewal 1, step 1)`, and `reminder_sent` stays at 1, so the page and the tick agree; (e) the original probe; (f) the JS words `scheduler_off` and `sent_since` (main `console-detail.js:1050-1054`). |
| 2a | Full no-key pytest | **Not run**, per the round-2 rule: there are no fix commits on this branch, so no file outside the list was touched, and this is round 2. |
| 2b | Tests touching changed modules, at HEAD: `tests/test_rr131_scheduler_nits.py` and `tests/test_rr16_quiet_queue.py` | **54 passed** |
| 2c | `tests/test_hygiene.py` alone, at HEAD | **35 passed** |
| 2d | main's `tests/test_rr131_scheduler_nits.py` (informational) | **33 passed** on an `origin/main` copy. That includes `test_the_queued_state_says_it_will_be_dropped_once_the_step_was_sent_by_hand` and `test_the_queued_state_says_the_scheduler_is_off`. |
| 3 | Simulated demo_check at HEAD (127.0.0.1:4651, temp DB under /tmp, throwaway access code) | **15/15 passed** in 0.8 s. The server was stopped, and no `run.py` was left. |
| 4 | New tests vs base | **N/A.** The diff adds no tests. The fix's tests live on main and were checked against base in `gate-rr-fix-131-scheduler-nits-r1..r3`. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean: tree `a22b5e4`, identical to `origin/main^{tree}`, so merging is a no-op. There are no conflicting files. |
| — | Scheduler/reset race fix | Untouched, because the branch is unchanged since round 1. |

## Findings

1. **The gated ref `origin/rr-131-scheduler-nits` (`74816ab`) does not contain the round-1 fix, so round-1 finding 1 still reproduces there.**
   - Where: `web/js/console-detail.js:726-730` and `app/api/console.py:340-380` at `74816ab`.
   - What happens: the queued line says "goes out at <time>" with the scheduler off and after the step was sent by hand.
   - The fix exists on `origin/main` through PR #90 (`rr-fix-131-scheduler-nits`), and there the probe and all 6 adversarial variants pass.
   - Action: this is a targeting problem, not a code defect on main. Close RR-131 against main, or re-gate `origin/main`. No writer fix round is needed.

## Doc lines for the orchestrator

- RR-131: the branch was merged by PR #72 and the fix by PR #90 (`rr-fix-131-scheduler-nits`). On main, the console's queued line reports `waiting` / `overdue` / `scheduler_off` / `sent_since` / `will_be_dropped` / `paused`, and the tick agrees with it, as probed.
- The Claude-mode demo_check and llm_smoke are still to be run by the local key step.
- Non-blocking notes from round 1 still stand: prune runs on paused ticks, and dropped rows are never pruned (deliberate, and bounded).
