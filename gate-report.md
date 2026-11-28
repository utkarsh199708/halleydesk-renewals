GATE PASSED

# Gate report: RR-89 eval judge rubric, re-gate round 3 (report branch r4)

Branch `rr-89-eval-judge` at `32b9092`, checked out read-only (detached). Diff judged: `git diff origin/main...HEAD`. Merge base is `4d84121`, which is current `origin/main`; main now contains rr-88, so the base is main.

What changed since the last gate: the last gate (report branch r3) passed the branch at `33febac`. The only new commit is `32b9092`, which merges `origin/main` into the branch. The branch's own 9 files are byte-identical between `33febac` and `32b9092`. This round's prompt listed no previous findings, so I re-ran the round-2 findings (the last open ones) against the merged HEAD.

Gate run 2026-11-28 in a cloud VM with no Anthropic key. Every command ran with `env -u ANTHROPIC_API_KEY`.

## Results

| # | Check | Result |
|---|-------|--------|
| 1 | Scope: `git diff origin/main...HEAD --stat` | PASS. 9 files, +2010 lines, all in the allowed list: `app/ai/prompts/judge.md`, `app/config.py` (+3 lines, the pinned judge id), `scripts/eval_judge.py`, `tests/eval/judge.py`, 4 files `tests/eval/test_judge_*.py`, and `tests/golden/judge/judge_calibration.yaml`. There are no edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `docs/KNOWN_ISSUES.md` or any other `app/ai/*` file. Nothing was added outside scope. |
| 2 | Round-2 finding 1: a broken real judge on `--calibrate --judge anthropic` must exit 2, not 1 | PASS. I wrote my own probe: a placeholder key, a fake `httpx.MockTransport` on `AnthropicJudge`, no sleeps, driven through `scripts/eval_judge.py main()`. All 4 original cases exit 2 with "The judge failed: ..." and write no output file: an HTML 200; `{truncated` batch results with `--batch`; a 200 that is not a verdict; a 429 that persists after the retries. |
| 2a | Adversarial cases on the same path (11) | PASS. Each exits 2 with "The judge failed" and writes no file: a persistent 500, a ConnectError, a score of 9, a bool score, a missing dimension, a multi-line reason, a JSON list body, a 401, a batch with no id, and a slow batch without `--sync-fallback` (the message names `--sync-fallback`). The placeholder key never appears in the output or in any file. |
| 2b | Non-regression: exit 1 still means a quality failure | PASS. A valid real judge that always answers 3 exits 1 and writes the calibration JSON. A slow batch with `--sync-fallback` falls back to the synchronous API, writes the JSON and exits 1 on quality, because a constant-4 judge disagrees with the bad labels. The mock `--calibrate` exits 0 with 19/20 (writer's test). |
| 3 | Round-2 nit 2: no duplicate batch create | FIXED. A batch create that answers 500, 502, 504, 408 or 409 is POSTed once. A ConnectError on the create is also POSTed once. A 429 or 529 gives 3 POSTs, a bounded retry, since those requests were not processed. |
| 4 | Round-2 nit 3: calibration file path | Unchanged and non-blocking. The file is at `tests/golden/judge/judge_calibration.yaml` (`eval.judge.CALIBRATION_PATH`), not at the ticket's path. See the doc line below. |
| 5 | Tests that touch or import the changed modules, plus hygiene: `pytest tests/eval tests/test_hygiene.py` | PASS, 74 passed. `tests/test_hygiene.py` on its own: 35 passed. Only `app/config.py`, `scripts/eval_judge.py` and `tests/eval/*judge*` reference the new code. |
| 6 | Full no-key suite | PASS: 5354 passed in 227 s, with 0 failures, 0 errors and 0 skips, including the real-Chrome ui_smoke tests. The round-3 rule did not require this run. I ran it because `32b9092` is a new merge state with main, and no gate had tested it. |
| 7 | The new tests fail on base code | PASS. On a `git archive origin/main` copy, all 4 `test_judge_*.py` files fail at collection, because `eval.judge` does not exist. On round-2 code (`50bd6c2`), exactly the 6 round-3 fix tests fail and 33 pass: the 4 parametrised calibration-path cases, the slow-batch calibration test and `test_a_batch_create_is_not_resent_after_an_ambiguous_failure`. |
| 8 | Judged 10-conversation sample (the ticket's gate run, mock judge, simulated assistant): `scripts/eval_judge.py --sample 10` | PASS, exit 0. 10 conversations, 21 owner turns, 10 judged. Every report states judge id `mock-judge (scripted, simulated)` and rubric `judge-v2`. Outcomes: 21 pass. No deterministic failure was overridden. |
| 8a | The judge never overrides a deterministic failure: `combine()` with adversarial inputs | PASS. A deterministic failure with judge scores of all 5s gives `fail` (decided by: deterministic). So does a failure with all 1s, and a failure with no verdict. A turn that passes the checks but gets all 1s is only `flagged` (judge, advisory). |
| 9 | Simulated demo_check (port 4651, bound to 127.0.0.1, temp `RENEWALS_DB_PATH`, throwaway access code) | PASS, 15/15 steps in 0.3 s. The server was stopped afterwards and nothing answers on 4651. Note: killing the `run.py` parent left its `python -m app` child serving. I stopped that process separately. |
| 10 | Secrets, prices, real data in the diff | None found. The only `sk-`, email and money-shaped hits are redaction regexes. The key used in the probes is a placeholder. |
| 11 | Merge-readiness: `git merge-tree --write-tree origin/main HEAD` | Clean: exit 0, tree `28bfd7a`, no conflicting files. |
| 12 | Claude-mode demo_check and llm_smoke | Not run here: this VM has no Anthropic key. A separate local step runs them. |

## Findings

(none)

## Doc lines for the orchestrator

- RR-89 re-gate after the merge of main (`32b9092`): passed. The branch's own files are unchanged from the round-3 pass at `33febac`. The diff against `origin/main` is exactly the 9 RR-89 files, and the merge with main is clean.
- RR-89: the calibration set is at `tests/golden/judge/judge_calibration.yaml`, not at `tests/golden/judge_calibration.yaml`. rr-90 and rr-91 should use `eval.judge.CALIBRATION_PATH` rather than a hard-coded path.
- RR-89: the exit codes of `scripts/eval_judge.py` are the same for `--calibrate` and `--sample`:
  - 0: passed.
  - 1: calibration below 85%, or a deterministic failure.
  - 2: the run could not start, or the judge could not give its verdicts.

  rr-91's CI gate may treat 2 as "infrastructure, not quality".
- RR-89: Claude-mode demo_check and llm_smoke are not run in the cloud gate. They wait for the local step.
- Gate hygiene, not an RR-89 issue: stopping `run.py` with SIGTERM to the parent can leave a `python -m app` child listening. Gates should stop the child too, or kill the whole process group.
