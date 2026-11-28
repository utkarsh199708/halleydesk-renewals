GATE PASSED

# Gate report: RR-89 eval judge rubric, round 3

Branch `rr-89-eval-judge` at `33febac`, checked out read-only (detached). Diff judged: `git diff origin/rr-88-eval-checks...HEAD`.
Fix commits this round: `b8f8655` (failing tests) and `33febac` (fix). Gate run 2026-11-28 in a cloud VM with no Anthropic key.

## Results

| # | Check | Result |
|---|-------|--------|
| 1 | Prior finding 1: a broken real judge on `--calibrate --judge anthropic` exits 2, not 1 | PASS. I wrote my own probe (placeholder key, fake `httpx.MockTransport` on `AnthropicJudge`, retries without sleeping). All 4 original cases now exit 2 with "The judge failed: ...". The cases: an HTML 200; `{truncated` batch results with `--batch`; a 200 that is not a verdict; a 429 that persists after the retries. No output file is written and the placeholder key is never printed. |
| 1a | Adversarial cases on the same path | PASS. These 8 cases also exit 2 with "The judge failed": a 500 that persists, a ConnectError, a score of 9, a missing dimension, a slow batch without `--sync-fallback` (the message names `--sync-fallback`), a batch with no id, "errored" batch results, and a 401. |
| 1b | Non-regression: a real calibration failure still exits 1 | PASS. A valid real judge that always answers 3 exits 1 (10/20, 50%) and writes the calibration JSON. The mock `--calibrate` exits 0 with 19/20 and PASS. |
| 1c | The `--batch --sync-fallback` calibration path | PASS (writer's test). A slow batch exits 2 without the flag. With the flag it falls back to the synchronous API and passes 20/20. |
| 2 | Nit 2: no duplicate batch create | FIXED. One 500, 502, 504, 408 or 409 on `POST /v1/messages/batches` now gives exactly 1 POST, so no second billed batch. A 429 or 529 still gives 3 POSTs (bounded retry). A lost connection on the create is not retried. |
| 3 | Nit 3: calibration file path | Unchanged: the file is still at `tests/golden/judge/judge_calibration.yaml` (`CALIBRATION_PATH` in `tests/eval/judge.py:27`). This is non-blocking and needs a doc line (below). |
| 4 | Scope (`--stat`, base to HEAD) | PASS. 9 files, all in the allowed list: the rubric, `app/config.py` (3 lines for the pinned id), the script, `tests/eval/judge.py`, the `test_judge_*` files and the calibration YAML. The fix round touched only `scripts/eval_judge.py`, `tests/eval/judge.py`, `tests/eval/test_judge_anthropic.py` and `tests/eval/test_judge_script.py`. There are no edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `docs/KNOWN_ISSUES.md` or other `app/ai/*` files. |
| 5 | Touched and importing tests plus hygiene: `env -u ANTHROPIC_API_KEY pytest tests/eval tests/test_hygiene.py` | PASS, 74 passed in 6.6 s. |
| 6 | Full no-key suite | Not run. The round-3 rule asks for it only when the fix touches files outside the original list or the round is 5 or later; neither applies. |
| 7 | New tests fail on the old code | PASS. On a `git archive` of round-2 code (`50bd6c2`), all 6 new tests fail: the 4 parametrised calibration-path cases, the slow-batch calibration test and `test_a_batch_create_is_not_resent_after_an_ambiguous_failure` (3 POSTs != 1). On `origin/rr-88-eval-checks` the files fail at collection because `eval.judge` does not exist there. |
| 8 | Simulated demo_check (port 4651, bound to 127.0.0.1, temp `RENEWALS_DB_PATH`, throwaway access code) | PASS, 15/15 steps in 0.3 s. The server was stopped afterwards and port 4651 is free. |
| 9 | Secrets, prices, real data in the fix diff | None found: no key-shaped strings, no prices or fees. The key in tests is a placeholder. |
| 10 | Merge-readiness: `git merge-tree --write-tree origin/main HEAD` | Clean: exit 0, tree `4f6dfff`, no conflicting files. |
| 11 | Claude-mode demo_check and llm_smoke | Not run here: this VM has no key. A separate local step runs them. |

## Findings

(none blocking)

Non-blocking note, carried over: the calibration file path in nit 3 still differs from the ticket. The path is harmless, but it needs the doc line below.

## Doc lines for the orchestrator

- RR-89: the calibration set is at `tests/golden/judge/judge_calibration.yaml`, not `tests/golden/judge_calibration.yaml`. rr-90 and rr-91 should use `eval.judge.CALIBRATION_PATH` rather than a hard-coded path.
- RR-89: the exit-code contract of `scripts/eval_judge.py` is the same for `--calibrate` and `--sample`:
  - 0: passed.
  - 1: calibration below 85%, or a deterministic failure.
  - 2: the run could not start, or the judge could not give its verdicts (a malformed answer, an API error after the retries, a slow batch without `--sync-fallback`).

  rr-91's CI gate may rely on 2 meaning "infrastructure, not quality".
- RR-89: a batch create is retried only after 429 or 529. After a 5xx or a lost connection it fails once and is not re-sent, so a duplicate billed batch cannot happen.
