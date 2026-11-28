GATE PASSED

# Gate report: RR-88 eval checks (`rr-88-eval-checks`), round 4

Commit judged: `08d1a18` (detached `origin/rr-88-eval-checks`). Diff: `git diff origin/main...HEAD`. Gate run read-only, no key in the VM (`env -u ANTHROPIC_API_KEY` throughout).

**Not run here:** Claude-mode demo_check, `scripts/llm_smoke.py`, and `eval_run.py --mode model`. A separate local step with a key runs them.

## What changed since the round-3 gate (`404c925`)
- `e30810d` "opt_out content rules hold on the turn that opts the owner out". This is the only writer commit. It touches `tests/eval/checks.py` (one line, `if before and after:` became `if after:`, plus the docstring), `tests/eval/fixtures/broken_drafts.json` (4 new broken drafts), `tests/test_eval_checks.py` (3 new tests) and `docs/eval/README.md` (one table row). All four files are on the writer's list. The change tightens the check: the STOP turn itself is now held to the opted-out content rules. Nothing was loosened.
- The rest are merges of `origin/main` (`2f8bbdc`, `e7a5799`, `08d1a18`). None of them adds a file outside the writer's list to `origin/main...HEAD`.
- The three round-3 nits were not addressed. They were non-blocking, and their behaviour is unchanged (see below).

## Results

| Step | Result |
|---|---|
| 1. `git diff origin/main...HEAD --stat` | 10 files, +2600. All are in the allowed list (`scripts/eval_run.py`, `tests/eval/**`, `docs/eval/README.md`, `tests/test_eval_{checks,report,run}.py`). No edit to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/demo-script.md, scripts/*smoke*, scripts/demo_check.py, tests/golden/**, app/**. |
| 2a. Full no-key pytest | **4996 passed** in 159.6 s, exit 0. No failures, no errors, no ui_smoke failures. |
| 2b. `tests/test_hygiene.py` alone | 35 passed |
| 2c. Eval test files (`test_eval_checks/report/run.py`) | 187 passed |
| 3. Simulated demo_check (127.0.0.1:4651, temp DB, throwaway code) | **15/15 passed**. Server stopped afterwards and the temp dir removed. |
| 4a. New tests against `git archive origin/main` | Fail as they should: `test_eval_checks.py` and `test_eval_report.py` error at collection (no `tests/eval`); `test_eval_run.py` has 17 failed, 1 passed. |
| 4b. New `e30810d` tests against the round-3 `checks.py` (`404c925`) | 5 fail (the 4 new broken drafts and `test_the_content_rules_hold_on_a_turn_that_ends_opted_out_whatever_it_started_as`); 152 pass. All pass on HEAD. |
| 4c. `scripts/eval_run.py` simulated, whole golden set | PASS: 68 conversations, 144 owner turns, every check green, exit 0. Reports went to the scratchpad, not the repo. |
| 4d. Adversarial: tightened opt_out rule through the real engine | 6 extra conversations: STOP, "stop please", STOP after a free-text simulated answer, "Stop", "unsubscribe", "STOP?". Each was followed by "what is the price now?", 19 turns in all. All pass. The STOP turn gets only the system notice, and the reminder probe is refused with "Opted out" and adds 0 messages. So the stricter rule raises no false failures on the engine's real opt-out turn. |
| 4e. Adversarial: tightened opt_out rule on spec drafts (STOP turn, owner opted in before) | Each of these fails as it should: notice + bare `pay.example.in/abc`, notice + "Rs 14,948" in a system text, notice + buttons, notice + `answered_by` model. Notice only passes, both for a STOP turn and for an owner already opted out. |
| 4f. Re-probe of the round-3 hygiene nits | Unchanged, see findings. |
| 5. `git merge-tree --write-tree origin/main HEAD` | Clean (tree `c686124`), no conflicting files. |

## Re-probe of previous findings (all were non-blocking nits)
1. Ambiguous title before a lower-case name or a function word. Still passes hygiene (unchanged): "Ms priya will call.", "Sir Ji Kapoor will call". "Ms Priya will call." is still caught.
2. Mobile written in two-digit groups split by full stops. Still not caught (unchanged): "Call 98.76.54.32.10", "Call 98765.432.10", "Call 9876.54.3210". Still caught: "Call 98765.43210", "Call 987.654.3210", "98765 43210", "+91 98765-43210", "0 98765 43210", "(987) 654-3210". "Shares 99.5 98.7 97.1" stays clean.
3. Function-word list not exhaustive. Still flagged (unchanged): "Sir Kindly pay today", "Madam Namaste, quote ready", "Sir Renewal ready hai". "Thank you sir please pay" and "30 ms later" stay clean.

None of these is hit by the golden set in simulated mode. They stay non-blocking.

## Findings
(none blocking)

Non-blocking, carried over unchanged from round 3 (model mode only, the eval's own hygiene check):
1. Nit: "Ms priya will call." and "Sir Ji Kapoor will call" are not read as a titled person.
2. Nit: mobiles in two-digit groups split by full stops ("98.76.54.32.10", "98765.432.10", "9876.54.3210") are not caught. This follows from the decimal exclusion.
3. Nit: salutations before an unlisted word ("Sir Kindly", "Madam Namaste", "Sir Renewal") are flagged as titled persons. This is a false positive, so the check errs strict.

Out of scope: nothing. The writer added nothing outside the allowed file list.

## Doc lines for the orchestrator
- RR-88 gate r4 PASSED at `08d1a18`: 4996 no-key tests green, simulated demo_check 15/15, simulated eval 68 conversations / 144 turns green. The opt_out content rules now also apply on the STOP turn itself (`e30810d`, a tightening).
- Still to run locally with a key: Claude-mode demo_check 15/15, `scripts/llm_smoke.py` PASS, and `eval_run.py --mode model` (at most 10 turns).
