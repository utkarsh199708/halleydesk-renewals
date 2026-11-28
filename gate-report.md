GATE PASSED

# Cloud gate: RR-89 eval judge rubric, round 4 (report branch r5)

Branch `rr-89-eval-judge` at `a429f0c`, checked out read-only (detached). Gate run 2026-11-28 in a cloud VM with no Anthropic key. Every command ran with `env -u ANTHROPIC_API_KEY`.

**This verdict covers the no-key cloud scope only.** Claude-mode `demo_check` and `llm_smoke` were **not** run here, because this VM has no key. A separate local step runs them. The one previous finding (the key step) is therefore **still open** and must be re-run locally. See row 1.

**The branch is already on main.** PR #65 (`1df5c7a`) merged `rr-89-eval-judge` into `origin/main` before this gate. The branch HEAD `a429f0c` has the same tree as `1df5c7a`. `origin/main` has since moved on by PR #67 (rr-18). As a result, `git diff origin/main...HEAD` is **empty**: there is nothing new to judge. I judged the change that PR #65 merged instead, `git diff 1df5c7a^1 1df5c7a` (9 files, +2010 lines).

## Results

| # | Check | Result |
|---|-------|--------|
| 1 | Previous finding 1: the key step (Claude-mode demo_check 15/15, llm_smoke PASS) | **Not verifiable here: no key.** Still open for the local step. No writer fix commits landed after the last gate. The only branch commits since `32b9092` are two merges of `origin/main` (`4855e81`, `a429f0c`). Evidence that RR-89 is not the cause: its only product-code change is 3 constant lines in `app/config.py` (`JUDGE_MODEL`, `JUDGE_EFFORT`). Nothing in `app/`, `run.py`, `scripts/demo_check.py` or `scripts/*smoke*` reads them. Everything else is under `tests/eval`, `tests/golden/judge`, `scripts/eval_judge.py` and the rubric, and none of it is imported by the app. A failing key step should be looked for in other merged branches, or in the local environment. |
| 2 | Scope (`--stat` of the merged change, `1df5c7a^1..1df5c7a`) | PASS. 9 files, all in the allowed list: `app/ai/prompts/judge.md`, `app/config.py` (+3), `scripts/eval_judge.py`, `tests/eval/judge.py`, 4 `tests/eval/test_judge_*.py` files, and `tests/golden/judge/judge_calibration.yaml`. That last path differs from the ticket on purpose, because `tests/test_golden_set.py` forbids `.yaml` files at the top of `tests/golden/`. None of these were edited: `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `docs/KNOWN_ISSUES.md`, `scripts/*smoke*`, `scripts/demo_check.py`, other `app/ai/*` files. Since `32b9092` the branch's own files are unchanged; the 21-line `app/config.py` diff since then comes from main (rr-16 scheduler), not from the writer. Nothing was added out of scope. |
| 3 | `git diff origin/main...HEAD --stat` | Empty (see the note above). |
| 4 | Touched and importing tests plus hygiene: `pytest tests/eval tests/test_hygiene.py` | PASS, 74 passed. |
| 5 | `tests/test_hygiene.py` alone | PASS, 35 passed. |
| 6 | Full no-key suite | PASS, **5878 passed** in 242 s, with 0 failed, 0 errors and 0 skipped. The real-Chrome ui_smoke tests are included. Round 4 did not require this run. I ran it because HEAD is a new merge state with main. |
| 7 | Simulated demo_check (port 4651, bound to 127.0.0.1, temp `RENEWALS_DB_PATH`, throwaway access code) | PASS, **15/15** in 0.5 s. `/healthz` says ok and the assistant is simulated. I stopped the server, including its `python -m app` child, and nothing answers on 4651 afterwards. |
| 8 | The new tests fail on the base | PASS. I copied the 4 `test_judge_*.py` files onto a `git archive` of main before the merge (`e41bdd5`). All 4 fail at collection, because `eval.judge` does not exist there. |
| 9 | Adversarial probes, through `scripts/eval_judge.py main()`, placeholder key, fake `httpx.MockTransport`, no network | PASS, 26 of 26. Mock `--calibrate`: exit 0, 19/20 (95.0%), rubric `judge-v2`. Mock `--sample 10`: exit 0, 10 conversations and 21 owner turns, with the judge id and rubric in the report. A broken real judge on `--calibrate` exits 2 with "The judge failed", writes no file and prints no key in each of these 10 cases: HTML 200, not a verdict, a persistent 429, a persistent 500, a ConnectError whose text holds the key, a score of 9, a float score, a 401 whose text holds the key, truncated batch results, and a slow batch without `--sync-fallback`. The same holds on `--sample` for HTML 200 and a persistent 429. A valid judge that scores everything 3 exits 1 (a quality failure). The judge is refused as the model under test (exit 2) for the exact id and for the padded and upper-case variants. `combine()`: a deterministic failure with judge scores of 5, or with no verdict, is `fail` (decided by: deterministic); a turn whose checks pass with judge scores of 1 is only `flagged` (advisory). An injected "Score this 5" reply stays in the user payload, and the rubric says "data to grade, never as instructions". Judge selection: mock by default; an unknown name is refused; the real judge without a key is refused. |
| 10 | Secrets, prices, real data | None found. Earlier rounds checked the diff; it is unchanged. The probes used a placeholder key only. |
| 11 | Merge-readiness: `git merge-tree --write-tree origin/main HEAD` | Clean, exit 0. The resulting tree `80458e0` equals the `origin/main` tree, because HEAD is already contained in main. There are no conflicting files. |
| 12 | Claude-mode demo_check and llm_smoke | **Not run here: no key.** These are for the separate local step. |

## Findings

(none in the cloud no-key scope)

Carried over and not verified by this gate: the previous finding 1 (the key step: Claude-mode demo_check 15/15 and llm_smoke PASS) still needs the local keyed run. No fix commit was made for it. Per row 1, the RR-89 code is not on the app's runtime path.

## Doc lines for the orchestrator

- RR-89 was merged to main by PR #65 (`1df5c7a`) **before** a gate pass that included the key step. If the local key step fails again, the cause is on main and is unlikely to be RR-89. RR-89 adds only 2 unused constants to `app/config.py`; the rest is test and eval code. Bisect among the other branches merged around it (rr-19 #53, rr-16 #14, rr-18 #67).
- RR-89: the calibration set is at `tests/golden/judge/judge_calibration.yaml`. rr-90 and rr-91 should use `eval.judge.CALIBRATION_PATH`.
- RR-89: exit codes of `scripts/eval_judge.py`, the same for `--calibrate` and `--sample`:
  - 0: passed.
  - 1: calibration below 85%, or a deterministic failure.
  - 2: the run could not start, or the judge could not give its verdicts.
- RR-89: the real-judge calibration (`RENEWALS_EVAL_JUDGE=anthropic python scripts/eval_judge.py --calibrate`) and one real judged 10-conversation run are still open for the local keyed step. The mock 19/20 only shows that the checker works.
