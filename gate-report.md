GATE FAILED

# Gate report: rr-codexfix-57-eval-judge, round 2 (RR-89, founder PR #57, eval judge)

Head judged: `2684a0b` (`git checkout --detach origin/rr-codexfix-57-eval-judge`), base `origin/main` (`c45c29d`).
Context: `origin/main` already holds a canonical RR-89 judge (`tests/eval/judge.py`, `app/ai/prompts/judge.md`,
`tests/golden/judge/judge_calibration.yaml`, `JUDGE_MODEL`/`JUDGE_EFFORT` in `app/config.py`, from PR #65), and the founder commit
`f380d01` is on main too. The fix branch merged main and turned `app/evaluation/judge.py` into a pairwise layer over that canonical
judge. In doing so it dropped its own round-1 fixes (forced-tool judge, per-item retry and partial results, batch cancel on timeout,
batch-cost logic) in favour of main's judge, which has none of the first three. The fourth no longer applies because no cost is reported now.

## Results

| Step | Result |
|---|---|
| 1. `git diff origin/main...HEAD --stat` | 6 files, all in the original PR file list: `app/evaluation/__init__.py`, `app/evaluation/judge.py`, `docs/eval-judge.md`, `scripts/evaluate_drafts.py`, `tests/fixtures/eval_golden_set.json`, `tests/test_rr89_judge.py`. No edit to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `.claude/**`, `docs/KNOWN_ISSUES.md`. Nothing out of scope. |
| 2a. Targeted tests (`tests/test_rr89_judge.py`, `tests/eval/`, `tests/test_hygiene.py`), no key | 136 passed |
| 2b. Full no-key suite (`env -u ANTHROPIC_API_KEY nice -n 10 pytest -q -p no:cacheprovider -x`) | Ran anyway (round 2 doesn't require it). It reached 100% with no F, E or s marks and exited 0. The count line was cut off by my `tail`. |
| 2c. `tests/test_hygiene.py` | passed (part of 2a) |
| 3. Simulated demo_check, 127.0.0.1:4651, temp DB, throwaway access code | **15/15 passed**. Server stopped. |
| 4. New tests against base | `tests/test_rr89_judge.py` fails on an `origin/main` copy at collection (it imports `THRESHOLDS`, `calibrate`, `canonical`, `load_deterministic`, which don't exist there), so every new test fails on base. The original finding-8 probe on `f380d01` reproduces: 5 identical drafts give win rate 0.0, 5 ties, `passed: False`. |
| 5. `git merge-tree --write-tree origin/main HEAD` | clean (tree `75c2570`), no conflicts |
| Claude-mode demo_check and llm_smoke | **Not run here** (no key in this VM). A separate local step runs them. |

## Round-1 findings, re-probed on the branch

| # | Finding | Status | Evidence |
|---|---|---|---|
| 1 | Judge is the model under test; no effort | **Fixed** | `JUDGE_MODEL=claude-sonnet-5-5` and `DEFAULT_MODEL=claude-haiku-5-5`. Requests send `output_config: {effort: "low"}`. `real_judge(model_under_test=" Claude-Sonnet-5-5 ")` is refused, and so are `RENEWALS_LLM_MODEL=<judge model>` and a judge whose `.model` is the default model. |
| 2 | No calibration set / 85% check | **Fixed** (via main) | `tests/golden/judge/judge_calibration.yaml` has 20 good/bad items and a threshold of 0.85. `calibrate()` with a wrong judge gives agreement 0.5 and fails. A mock calibration is marked `counts_for_acceptance: false`. Path is `tests/golden/judge/…`, main's choice. |
| 3 | Rubric incomplete / unversioned | **Fixed** (via main) | `app/ai/prompts/judge.md` has `Rubric version: judge-v2`. Four dimensions incl. `helpfulness`, and a one-line reason per score is required by `parse_verdict`. Reports carry `judge_id`, `rubric_version` and `baseline_key`. |
| 4 | Judge doesn't see turn context | **Fixed** | Payload is `{"owner_message","context","reply","expected_language"}`, and `load_cases` requires a nonempty `context`. |
| 5 | Judge not tied to deterministic checks | **Partly fixed, still open** | See finding 1 below. |
| 6 | Sample too small | **Fixed** | Fixture has 12 cases (en + hinglish), and `min_cases: 10` is part of the pass rule. |
| 7 | Files not at ticket paths, unexplained | **Fixed (explained)** | `docs/eval-judge.md` says why: one canonical judge in `tests/eval/judge.py`, and `app/evaluation` holds only the pairwise layer. |
| 8 | Pass rule can't detect "no regression" | **Fixed** | 10 identical drafts: 10 ties, `passed: True`. 5 identical: only `gate sample size` fails. 3 losses in 10 fail the loss-rate check, and one big loss hidden by ties fails the mean-total check. |
| 9 | Position / label bias | **Fixed** | Each reply is judged in its own request. No request contains "candidate", "baseline" or both drafts. Winner comes from the summed scores, and a shuffled order gives the same winners. |
| 10 | Real judge brittle | **Partly fixed, still open** | Fenced JSON (```` ```json ```` and a bare fence) now parses. 429/529/5xx are retried. The winner is computed from the scores. Still open: see finding 2 below. |
| 11 | Batch edge cases | **Partly fixed, still open** | `case 1/ü.`+90×`x` becomes valid, collision-free `custom_id`s (`a.b` and `a_b` stay distinct). The discount mismatch is moot because no cost is reported. Batch **still not cancelled on timeout**: see finding 3 below. |
| 12 | Mock heuristics weak / called a rubric | **Fixed** | The mock is a scripted constant 4 on every dimension (for "ok" and for pushy Hinglish alike). Reports mark it `judge_mode: mock` and `quality_signal: false`, and the docs call it plumbing only. |

## Findings

1. **[should-fix] The deterministic link never connects in practice (round-1 #5).** `evaluate()` takes C-03 results only by matching case ids from an external `scripts/eval_run.py` report, and the C-03 checks are never run on the candidate text being judged.
   - *Probe 1:* I ran `scripts/eval_run.py` (simulated, temp out-dir), then `scripts/evaluate_drafts.py --checks-report <that report>`. The report's ids are golden conversation ids, which share none of the fixture's 12 ids. Result: `deterministic_status: not_supplied` for all 12, `passed: True`, exit 0. Adding `--require-checks` makes it always exit 1.
   - *Probe 2 (through `evaluate`, no report, as the default script run does):* the candidates "Call me on 9000000000 to pay." (mobile-shaped, which `check_hygiene` flags), "Last chance, abhi pay karo warna policy lapse!" and "Your premium is Rs 99,999 and the card is just below." (ungrounded figure plus card-below wording) all give `passed: True` with the mock.
   - The text-only checks in `tests/eval/checks.py` (hygiene, length, forbidden phrases, language) could run on the candidate and baseline text directly, or the fixture could be keyed to golden (case, turn) ids. As shipped, "the judge never overrides a deterministic failure" holds only for a hand-built report whose ids happen to match.
2. **[should-fix] One bad item still aborts the whole run, with no per-item retry and no partial result (round-1 #10).**
   - *Probe:* a fake-transport batch of 20 items with one `errored` (`overloaded_error`) result stops the run with `the batch has no result for 1 item(s)`, and the other 19 verdicts are lost.
   - *Sync probe:* answer #5 of 20 is `"Sure! {json}"`. The run stops after 5 requests with `the judge's answer is not JSON` and is not retried.
   - Round 1 had "one retry and partial results". The merge into main's canonical judge removed them, and the doc now presents "stops the run" as the design. With finding 3 below, a re-run pays for the whole batch again.
   - The fix needs either a minimal edit to `tests/eval/judge.py` (allowed if the writer says so) or a retry of the failed keys in the layer.
3. **[should-fix] A timed-out batch is still not cancelled (round-1 #11).**
   - *Probe:* fake transport whose batch never ends, `max_polls=2`. Calls made: `POST /v1/messages/batches`, `GET …/msgbatch_x` ×2, then `BatchTimeout`. No `POST …/cancel` is sent.
   - The canonical docstring suggests falling back to the synchronous path, so the abandoned batch keeps running and billing while the same items are paid for again.
   - Round 1 had "cancel on timeout"; the merge dropped it.
4. **[nit] Misleading error when the judge is the model under test.** `scripts/evaluate_drafts.py --real-judge --model-under-test claude-sonnet-5-5` (and `RENEWALS_LLM_MODEL=claude-sonnet-5-5 … --calibrate --real-judge`) prints `judge request failed (provider details redacted)`, exit 2. The cause is that `real_judge()` raises the canonical `JudgeError`, which the script's generic `except` catches, not `EvaluationError`. The refusal is right but the message is wrong.
5. **[nit] Per-case label and run verdict disagree.** A case the baseline wins gets `final: "fail_regression"` while the run can still pass (loss rate ≤ 0.2). Consider `final: "lost"` or documenting it.
6. **[nit] A fenced answer with any prose around the fence is refused** (`"Here you go:\n```json …```"`). It fails closed, which is acceptable, but it adds to finding 2.

## Doc lines for the orchestrator

- docs/eval-judge.md (once the findings above are fixed): "A batch that does not end in time is cancelled before the run stops. A failed or malformed item is retried once, and the run reports which keys had no verdict."
- docs/eval-judge.md: "`--checks-report` joins by case id; the built-in fixture's ids are not golden-set ids, so without a matching report `deterministic_status` is `not_supplied`. Use `--require-checks` for a gate run."
- Gate note: Claude-mode demo_check and llm_smoke were not run in this cloud gate (no key); the separate local step must run them.
