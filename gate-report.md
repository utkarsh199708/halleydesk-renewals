GATE PASSED

# Gate report: RR-89 fix branch `rr-codexfix-57-eval-judge`, round 3

Head judged: `7934c41` (fix commit of round 3: `7934c41`; earlier commit `2684a0b` changed the UTF-8 test and script output only). Diff base: `origin/main` (`c45c29d`).
No-key only: `ANTHROPIC_API_KEY` was unset for every command. **Claude-mode demo_check and llm_smoke were NOT run here**; the separate local step runs them.

## Results

| Step | Result |
|---|---|
| 1. Diff scope (`git diff origin/main...HEAD --stat`) | 8 files: `app/evaluation/__init__.py`, `app/evaluation/judge.py`, `docs/eval-judge.md`, `scripts/evaluate_drafts.py`, `tests/eval/judge.py`, `tests/eval/test_judge_partial.py` (new), `tests/fixtures/eval_golden_set.json`, `tests/test_rr89_judge.py`. No change to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `docs/KNOWN_ISSUES.md` or `.claude/**`. `tests/eval/judge.py` is outside the original list, but finding 2 allowed it and the commit message says so (`judge_each` added, `judge_many` contract kept strict). Justified. |
| R2 #1 deterministic link | Fixed (see probes below) |
| R2 #2 one bad item aborts the run | Fixed |
| R2 #3 timed-out batch not cancelled | Fixed |
| R2 #4 misleading "model under test" error | Fixed |
| R2 #5 per-case `fail_regression` vs run pass | Fixed (`lost`, documented) |
| R2 #6 prose around a fence refused | Fixed (content still checked strictly) |
| 2. Full no-key pytest (run because `tests/eval/judge.py` is outside the original list) | **6900 passed**, 0 failed, 0 skipped, 252 s (ui_smoke included, Chrome rendered) |
| 2b. `tests/test_hygiene.py` alone | 35 passed |
| Targeted: `tests/test_rr89_judge.py tests/eval/ tests/test_eval_report.py` | 134 passed |
| 3. Simulated demo_check, 127.0.0.1:4651, temp DB, throwaway code | **15/15 passed**, server stopped, temp DB removed |
| 4. New tests vs older code | On `git archive origin/main` + new test files: `test_judge_partial.py` 10 failed / 2 passed; `test_rr89_judge.py` fails at collection (imports new names). On the round-2 head `2684a0b` + new test files: 24 failed / 24 passed (all 10 partial/cancel tests and 14 new `test_rr89_judge` tests fail). All pass on the branch. |
| 5. `git merge-tree --write-tree origin/main HEAD` | Clean, tree `3a113b2`, no conflicts |

## Probes per round-2 finding (reproduced, now passing)

1. **Deterministic link.**
   - *Probe 1:* I ran `scripts/eval_run.py` in simulated mode with a temp out-dir (PASS, 144 turns), then `evaluate_drafts.py --checks-report <report>`. Round 2: `not_supplied` for all cases, exit 0. Now: exit 2 with `the checks report shares no case with the evaluation cases: key each case to its golden conversation with golden_case (and golden_turn)`. A case keyed to `demo-hero-rohan` turn 2 gets `runner_report: passed`. A hand-made report with a failure on that (case, turn) gives `fail_deterministic` and `passed: False`.
   - *Probe 2:* I ran the three round-2 candidates through `evaluate` with the mock judge and no report.

     | Candidate | Failed checks | Final | Run |
     |---|---|---|---|
     | "Call me on 9000000000 to pay." | grounding, hygiene | fail_deterministic | fails |
     | "Last chance, abhi pay karo warna policy lapse!" | grounding | fail_deterministic | fails |
     | "Your premium is Rs 99,999 and the card is just below." | grounding, options_wording | fail_deterministic | fails |
   - *Adversarial:*

     | Input | Result |
     |---|---|
     | "+91 90000 00000" | hygiene fails |
     | "₹12,345" | grounding fails |
     | "12345 rupees" | grounding fails |
     | "See the card below" with no card | options_wording fails |
     | Same figure with `card_sent` | grounding fails |
     | Figure present in `tool_results` | passes, correctly |
     | Pushy Hinglish labelled `en` | language and grounding fail |
     | `owner@example.com` | passes (the synthetic domain is allowed by C-03's design) |
2. **Partial results.**
   - *Batch:* 20 items, one `errored` (overloaded). A second batch is sent holding only that key, and 20 verdicts come back. If the item errors in both rounds, 19 verdicts are kept and one `Failure` is recorded.
   - *Sync:* answer #5 is `"Sure! {json}"`. It is read: 20 verdicts from 20 requests. An answer that stays malformed is asked once more (21 requests), then 19 verdicts and 1 `Failure`. A 529 on one item gives 19 verdicts and 1 `Failure`. A 401 still stops the run.
   - *Through `evaluate`:* the case is listed in `failed_cases` with `final: not_judged` and `"all cases judged": False`. The run fails, 11 of 12 cases are judged and their rows are kept.
   - *Strict path:* `judge_many` still raises on a missing item.
3. **Cancel on timeout.** I used a fake batch that never ends, with `max_polls=2`. Both `judge_many` and `judge_each` now send `POST /v1/messages/batches/msgbatch_x/cancel` before raising `BatchTimeout` ("cancel requested"). A cancel that answers 500 still surfaces the `BatchTimeout`.
4. **Model-under-test error.** `--real-judge --model-under-test claude-sonnet-5-5` now prints `the judge model claude-sonnet-5-5 is the model under test: pick another judge (a new baseline)`, exit 2. The same happens with `RENEWALS_LLM_MODEL=claude-sonnet-5-5 --calibrate --real-judge` and with an upper-case model id.
5. **Per-case label.** A case the baseline wins gets `final: lost`, and the run still passes (loss rate 0.083). `docs/eval-judge.md` line 84 explains this.
6. **Prose around a fence.** `"Here you go:\n```json …```\nHope that helps."` is now read.
   - Content is still checked strictly: `"Sure! {\"tone\": 1}"` is refused (wrong keys), and so is a fenced `{}`.
   - Two JSON objects in one answer are refused ("Extra data").

## Findings

(none blocking)

## Notes for the orchestrator (non-blocking observations, not gate failures)

- In `judge_each`'s batch path, if the *retry* batch (only the failed items) times out, the `BatchTimeout` propagates and the round-1 verdicts are discarded (probe: round 1 ended with one errored item, round 2 never ended; the run raised, after cancelling `b2`). This is rare, it fails closed, and the cancel is sent. A possible follow-up is to return round-1 verdicts plus `Failure`s for the retried keys.
- The shipped fixture (`tests/fixtures/eval_golden_set.json`) has no `golden_case`/`golden_turn` keys. Runs therefore report `deterministic_status: text_only`, and `--checks-report` with the current golden set stops with exit 2 (by design: fail closed). The state-dependent C-03 checks (R-1, hand-off, opt-out) only apply once cases are keyed.
- Pre-existing in the canonical `tests/eval/judge.py` on main, not this change: `normalise_model` does not strip a context suffix, so `--model-under-test "claude-sonnet-5-5[1m]"` is not recognised as the judge model.

## Doc lines to add

- docs/eval-judge.md (or the PR body): "Claude-mode demo_check and llm_smoke for RR-89 round 3 are run by the separate local step; the cloud gate ran no-key suites only."
