GATE PASSED

# Gate report: RR-88 [C-03] eval checks, round 4

- Branch `rr-88-eval-checks` at `2f8bbdc`; base `origin/main` at `ca9c1b1` (the parent rr-c02-golden-set is merged into main as PR #25, so the diff is now only this ticket's files).
- Fix commits judged: `9b07469` (@seed decided on the seed ledger) and `404c925` (short-group mobiles, salutations, README), then merge `2f8bbdc` of main.
- Gate model opus, high effort, separate session, read-only checkout. No key in this VM: **Claude-mode demo_check and llm_smoke were NOT run here**; the separate local step runs them.

## Results

| Step | Result |
|---|---|
| Scope (`git diff origin/main...HEAD --stat`) | PASS: 10 files, all on the allowed list (`scripts/eval_run.py`, `tests/eval/**`, `docs/eval/README.md`, `tests/test_eval_*.py`). No edit to `app/**`, `tests/golden/**`, `scripts/llm_smoke.py`, `scripts/demo_check.py`, `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `docs/KNOWN_ISSUES.md`. Nothing added outside scope. |
| Finding 1: eval green on the golden set, simulated, no key | PASS: `scripts/eval_run.py` (out-dir in a temp folder): 68 conversations, 144 owner turns (the whole golden set), every check PASS, exit 0. Reproduction: the round-3 `eval_run.py` + `checks.py` (from `1d71a0e`) on today's tree still FAILS `discount-ask` turn 1 (`₹2,655`) and `discount-after-claim-hinglish-mix` turn 1 (`₹3,540`); the branch passes both. |
| Finding 2: short-group mobiles | PASS: "Call 98 76 54 32 10", "Call 98-76-54-32-10", "Call 9 8 7 6 5 4 3 2 1 0" now fail hygiene; "99.5 98.7 97.1 96.4", "99.50 98.70 …", "99.5, 98.7 and 97.1" still pass. The three shapes are negative cases in `tests/test_eval_checks.py`. |
| Finding 3: salutations | PASS: "Sir aapka renewal ready hai", "Madam ji, aapka quote", "Thank you Sir Please pay today", "Miss the date and the cover lapses" no longer fail hygiene; "Sir Kapoor", "Miss Kapoor", "ms. priya", "MS Priya", "Mr. Kapoor", "Mister Kapoor", "Madam Sharma ji" still fail. |
| Finding 4: README | PASS: the `options_wording` row names a bare "below" as not caught, with examples, next to the comparison example. |
| New tests are load-bearing | PASS: the branch's `tests/test_eval_checks.py` against the round-3 `checks.py`: 9 failed (the 3 mobile shapes, 4 salutations, the @seed-ledger test, the salutation/titled test), 137 passed. Against an `origin/main` copy the new test files cannot be collected (`tests/eval` does not exist there). |
| Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 .venv/bin/python -m pytest -q -p no:cacheprovider`) | PASS: 4443 passed in 205.6 s, 0 failed, 0 skipped (ui_smoke tests included, all passed). |
| `tests/test_hygiene.py` alone | PASS: 35 passed |
| Simulated demo_check (127.0.0.1:4651, temp DB under /tmp, throwaway access code) | PASS: 15/15. Server stopped. |
| Merge-readiness (`git merge-tree --write-tree origin/main HEAD`) | PASS: clean, tree `afcde00`, no conflicting files; `origin/main` is an ancestor of HEAD. |
| Claude-mode demo_check, llm_smoke, model-mode eval sample | NOT RUN here (no key in this VM); the separate local step runs them. |

## Findings

None blocking. Non-blocking nits for the record (all in the eval's own hygiene check, model mode only; the golden set in simulated mode does not hit them):

1. **Nit (new this round, tiny loosening of the eval's own check):** an ambiguous title before a lower-case name with no full stop is no longer a titled person: "Ms priya will call." fails at round 3 (`1d71a0e`) and passes now. Also "Sir Ji Kapoor will call" passes now (`Ji` is a function word, so the name after it is not read). A model writes "Ms Priya", which is still caught.
2. **Nit (not new: same at rounds 2 and 3):** a mobile written with full stops in two-digit groups is not caught: "Call 98.76.54.32.10", "Call 98765.432.10", "Call 9876.54.3210" pass. This follows from the decimal exclusion the round-3 gate suggested. The README's "full stops counts" holds for "98765.43210" and "987.654.3210" (both caught).
3. **Nit (not new: same at round 3):** the function-word list is not exhaustive, so some salutations still read as a titled person: "Sir Kindly pay today", "Madam Namaste, quote ready", "Sir Renewal ready hai" fail hygiene.

## Doc lines for the orchestrator

- RR-88 gate r4 (opus/high, cloud, no key): PASSED. Full no-key pytest 4443 passed; hygiene 35 passed; simulated demo_check 15/15; eval over the golden set in simulated mode 68/68 conversations, 144 turns, green; merges cleanly into main. Claude-mode demo_check and llm_smoke still to run in the separate local step.
- Eval hygiene known gaps (model mode only): full-stop two-digit-group mobiles, "Ms priya" lower-case name, salutations before an unlisted word ("Sir Kindly").
