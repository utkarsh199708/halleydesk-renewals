GATE FAILED

# Cloud gate: RR-89 add draft evaluation judge (`codex/rr-89-eval-judge`, PR #57), round 1

Commit judged: `f380d01` (one commit on `origin/main`). Diff: `git diff origin/main...HEAD`, 6 new files, 669 lines added, nothing changed or deleted.

Claude-mode demo_check and llm_smoke were **not** run here because this VM has no Anthropic key. A separate local step runs them. No real judged run (the ticket asks for one on a 10-conversation sample) could run here either.

## Results

| # | Check | Result |
|---|-------|--------|
| 1 | Diff scope (`--stat`) | 6 new files: `app/evaluation/__init__.py`, `app/evaluation/judge.py`, `docs/eval-judge.md`, `scripts/evaluate_drafts.py`, `tests/fixtures/eval_golden_set.json`, `tests/test_rr89_judge.py`. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py` or `docs/KNOWN_ISSUES.md`. **None of the 3 files the ticket names as owned exist** (`app/ai/prompts/judge.md`, `scripts/eval_judge.py`, `tests/golden/judge_calibration.yaml`). Every file is at a path the ticket does not list (finding 7). |
| 2a | Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 .venv/bin/python -m pytest -q -p no:cacheprovider`) | **4060 passed**, 0 failed, 0 skipped, 105 s. The ui_smoke tests ran and passed in this VM. |
| 2b | `tests/test_hygiene.py` alone (run together with the new test file) | 35 hygiene + 6 RR-89 = 41 passed |
| 3 | Simulated demo_check on 127.0.0.1:4651, temp DB, throwaway access code | **15/15 passed**. Server stopped afterwards. |
| 4a | New tests against a `git archive origin/main` copy | Fail as expected: collection error, because `app.evaluation` does not exist on the base |
| 4b | New tests on the branch | 6/6 pass |
| 4c | Adversarial checks (engine path; the change adds no HTTP route) | Input validation holds: `synthetic_only:"true"` as a string, language `hi`, ids that collide after trimming and a non-list `cases` are all rejected. Malformed judge output is rejected: score 6, `4.0`, `true`, `"CANDIDATE"`, a list at the top level. Some cases behave wrongly (findings 3, 9, 10, 11, 12). |
| 4d | `scripts/evaluate_drafts.py` | Mock run: exit 0, passed, cost 0. `--real-judge` with no key: exit 2 with a clean message. `--batch-api` without `--real-judge`: exit 2. No key or provider details printed. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean (tree `94f125c`), no conflicting files |

## Findings

1. **The judge is the model under test.** `JUDGE_MODEL = "claude-haiku-5-5"` (`app/evaluation/judge.py:23`) is the same as `DEFAULT_MODEL = "claude-haiku-5-5"` (`app/config.py:24`), the model that writes the replies. The ticket says "never the model under test" and proposes `claude-sonnet-5-5` with low effort. No effort setting is passed either.
2. **No calibration set and no 85% agreement check.** `tests/golden/judge_calibration.yaml` (20 hand-labelled good/bad replies) is missing, and nothing measures how often the judge agrees with the labels. This is a required acceptance criterion.
3. **The rubric is incomplete and has no version.**
   - There is no `app/ai/prompts/judge.md`; the rubric is a Python dict.
   - The "helpfulness within the rules" dimension is missing. Only tone, clarity and language_match are scored.
   - The judge is never asked for the one-line reason each score needs.
   - Reports carry `judge_model` but no rubric version, so "changing the judge = new baseline" cannot be tracked. The acceptance criterion "scores written … with judge id + rubric version" is not met.
4. **The judge does not see the inputs the ticket specifies.** It gets prompt, candidate and baseline. It does not get the turn context summary (only "owner message, turn context summary, reply" were specified).
5. **The judge is not tied to the deterministic checks.** Nothing ensures it "never overrides a deterministic failure". `evaluate()` produces a pass/fail on its own, with no link to the deterministic check results. The C-01 and C-03 dependencies are not on `origin/main` (`rr-88-eval-checks` and `rr-c02-golden-set` are unmerged branches), so the branch cannot integrate with them as stacked.
6. **The gate sample is too small.** The ticket's gate asks for a judged run on a 10-conversation sample. The fixture has 3 cases, so even the local step cannot do that run as delivered.
7. **Files are not at the ticket's paths.** The work is in `app/evaluation/judge.py`, `scripts/evaluate_drafts.py` and `tests/fixtures/eval_golden_set.json` instead of the owned paths. Nothing explains the move.
8. **The pass rule cannot detect "no regression".** The run passes only if the candidate *wins* at least 60% of comparisons, and ties count in the denominator. Probe: 5 cases with candidate identical to baseline gives win rate 0.0, 5 ties, `passed: False`. The purpose (a cost change must not quietly degrade quality) needs "not worse than baseline". This rule would fail every equal-quality cheaper change. The doc says "Ties count as neither a win nor a loss", which hides that ties lower the win rate.
9. **Position and label bias.** The payload always labels the drafts `candidate` and `baseline`, always in the same order, and never swaps them, so the judge knows which draft is the new one. The pairwise result is open to label and position bias.
10. **The real judge is brittle.** The response must be bare JSON. A reply wrapped in a code fence (```json … ```) raises `judge response was not valid JSON`. One such reply, or one failed batch item, aborts the whole run: there is no retry, no partial result, and no structured-output or tool-use constraint. Also, a `winner` that contradicts the scores is accepted as given.
11. **Batch API edge cases.**
    - `load_cases` accepts case ids that the Batch API rejects as `custom_id` (it needs `^[a-zA-Z0-9_-]{1,64}$`). Probe: `"case 1/ü.xxx…"` of about 90 characters was accepted and would fail at submission.
    - On timeout the batch is not cancelled.
    - The 50% discount depends on a separate `batch=` argument to `evaluate()`, not on the judge type, so the reported cost can be wrong if the two disagree.
12. **The mock heuristics are weak.** They are fine as a scripted fake for tests, but they should not be described as a rubric:
    - "You must not worry, I can help" scores tone 1.
    - "Abhi pay karo warna policy lapse ho jayegi, jaldi karo!" (pushy Hinglish) scores tone 4.
    - "ok" scores tone 4 and clarity 5.

## Doc lines for the orchestrator

- RR-89 gate r1 FAILED. The branch is a generic offline pairwise scorer. It is missing the calibration set (≥85%), the versioned `judge.md` rubric with helpfulness and per-score reasons, the rubric version in reports, and the 10-conversation sample. Its judge model is the same as the model under test (`claude-haiku-5-5`).
- RR-89 depends on C-01/C-03, which are not yet on main. Merge those, or restack onto them, before round 2.
- The no-key full suite passes at 4060, simulated demo_check passes 15/15, and the branch merges into main without conflicts. Claude-mode demo_check, llm_smoke and the real judged run are still to be done locally.
