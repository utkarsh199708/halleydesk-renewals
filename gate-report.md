GATE FAILED

# Cloud gate: RR-89 [C-04] eval judge rubric (mock judge by default), round 1

Branch `rr-89-eval-judge` at `8fea0e4`. Diff judged: `git diff origin/rr-88-eval-checks...HEAD` (3 commits: tests first `0a8233c`, then `94e1391` and `8fea0e4`). I checked it out read-only (detached). No product code, tests or docs were edited. No Anthropic key exists in this VM, so every suite ran with `env -u ANTHROPIC_API_KEY`. The real judge was exercised only through fake HTTP transports or stubs, with a placeholder key. **Not run here:** Claude-mode `demo_check`, `llm_smoke`, the real-judge calibration (`RENEWALS_EVAL_JUDGE=anthropic scripts/eval_judge.py --calibrate`) and a real judged 10-conversation run. A separate local step runs those.

## Results

| # | Step | Result |
|---|---|---|
| 1 | Scope (`--stat`) | 9 files, +1685 lines, all new except `app/config.py` (+3 lines: `JUDGE_MODEL = "claude-sonnet-5-5"`, `JUDGE_EFFORT = "low"`, allowed because the repo keeps `DEFAULT_MODEL` there). One path differs from the list: the calibration file is at `tests/golden/judge/judge_calibration.yaml`, not `tests/golden/judge_calibration.yaml`. **That is justified:** `tests/test_golden_set.py:44` fails on any `.yaml` file directly in `tests/golden/`, and it only scans files at the top level. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, other `app/ai/*`, `docs/**` or `.claude/**`. |
| 2a | Full no-key pytest | **4470 passed**, 0 failed, 0 skipped, in 201 s. The real-Chrome ui_smoke tests ran and passed. |
| 2b | `tests/test_hygiene.py` alone | 35 passed |
| 2c | New judge tests alone (`tests/eval/test_judge_*.py`) | 27 passed |
| 3 | Simulated demo_check, port 4651, temp DB, throwaway code | **15/15 passed**. `/healthz` ok, assistant simulated. Server stopped; port closed afterwards. |
| 4a | New tests against base (`git archive origin/rr-88-eval-checks` + the branch's test files) | All 4 files fail at collection (`cannot import name 'judge'`). With `tests/eval/judge.py` and the calibration file added, but without the rubric, the config constant and the script, 18 of 27 still fail, including the rubric-version, pinned-model, sync/batch HTTP, calibration-agreement and script tests. The tests do test the change. |
| 4b | Mock judge runs (`scripts/eval_judge.py`, out-dir in scratch) | `--calibrate`: 19/20 = 95.0%, threshold 85%, PASS, exit 0. Default judged run: 10 conversations, 21 owner turns, 10 judged, all `pass`, exit 0. The report names the judge id, the pinned model and rubric `judge-v1`. No reply or owner-message text appears in the JSON or Markdown. |
| 4c | Adversarial probes (see below) | 33 probes. 2 real findings, 4 nits. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | **Clean**, no conflicting files (main is 12 commits ahead). |
| 5b | Base drift | The branch is 2 commits behind `origin/rr-88-eval-checks` (`ca9c1b1`, `2f8bbdc`: a main merge made at 14:54 UTC, after the writer's last commit at 14:47 UTC, so this is not the writer's fault). The merge is clean. On the merged tree HEAD + origin/main, `tests/eval`, `tests/test_hygiene.py` and `tests/test_golden_set.py` give 175 passed. |

### Adversarial probes (all no-network)

- **The judge never overrides a deterministic failure.** Tested through `scripts/eval_judge.main` on the real engine run: one turn was marked `grounding`-failed and the judge was planted to score 5 on everything. Result: the turn is `fail`, decided by `deterministic`, and the script exits 1. `combine()` with `[""]` or a tuple of failures still gives `fail`. Passed.
- **Verdict parser.** Rejects a float score `4.0`, a string score `"4"`, an extra `overall` key, prose before the JSON, list entries, `null` and a whitespace-only reason (plus the writer's own cases). Passed.
- **Judge selection.** `"Anthropic "` gives the real judge. `"claude"` is an error. `"MOCK"` and `""` give the mock. With no key the real judge stops with exit 2 before anything runs. Passed.
- **Key hygiene.** A transport error whose message contains the key becomes `the judge request failed: ConnectError`, with no cause chained. After a sync-fallback run through the script, the key appears in no output file. `repr` shows no key. Passed.
- **Batch path.** A slow batch with no `--sync-fallback` exits 2. With `--sync-fallback` it judges synchronously, exits 0 and reports `batch: false`. Passed.
- **Reason redaction.** Email, phone, URL and `sk-` key shapes are redacted. Passed.
- **Calibration checker.** An empty set does not pass (agreement 0.0). An unscripted judge (all 4s) scores 10/20 and fails. Passed.
- **Judge = model under test:** findings 1. **Malformed 200 bodies:** finding 2. **Key collisions:** nit 3.

I also checked the API shapes against the current Claude API reference. `output_config: {"effort": "low"}` is the right field and `low` is valid for `claude-sonnet-5-5`. The batch create / poll on `processing_status == "ended"` / `results_url` JSONL / `result.type == "succeeded"` flow is right, and results are keyed by `custom_id`, not by position.

## Findings

1. **The "never the model under test" guard can be bypassed, because the script reads the model under test from a different place than the app does** (`scripts/eval_judge.py` `_main`: `under_test = os.environ.get("RENEWALS_LLM_MODEL") or config.DEFAULT_MODEL`). The app reads the same variable through `app/config.py` `_text()`, which strips spaces, and `_run()` reports `get_settings().llm_model`. Reproduction (placeholder key, run stubbed before any model call): `RENEWALS_LLM_MODEL=" claude-sonnet-5-5" scripts/eval_judge.py --mode model --judge anthropic`. The judge starts (`AnthropicJudge(model='claude-sonnet-5-5')` with `under_test=' claude-sonnet-5-5'`), while `get_settings().llm_model == 'claude-sonnet-5-5'`. The assistant under test and the judge are then the same model, and no error is raised. The exact id is refused correctly (exit 2). `AnthropicJudge.__init__` also compares raw strings only (`under_test == self.model`). Fix: take `under_test` from `get_settings().llm_model` (the value the run uses) and compare normalised ids (strip and lower-case) in `AnthropicJudge`. Add a test for the padded value.
2. **A malformed 200 response from the judge API escapes as `json.JSONDecodeError` instead of `JudgeError`**, so the script's `except judge.JudgeError` misses it. The script then exits 1 with a traceback. Its docstring says exit 1 means "calibration below 85% or a deterministic failure" and exit 2 means "could not run", so a broken judge run would look like a quality failure to a CI gate (rr-91 builds on these exit codes). Reproduction: a fake transport returns `200 <html>gateway</html>` on `/v1/messages`, or a batch `results_url` line `{truncated`. Both raise `JSONDecodeError` from `AnthropicJudge.judge_many`. Fix: wrap `response.json()` in `_request`/`_judge_one`/`_judge_batch` and `json.loads(line)` in `_judge_batch` in `JudgeError`, and test it.

### Non-blocking nits (fix if convenient; not gate conditions)

3. `JudgeInput.key` is not collision-free. It truncates to 64 characters after adding `--{turn}`, so for a case id of 59 or more characters the turn number is lost and every turn of that case gets the same key. It also maps any character outside `[A-Za-z0-9_-]` to `_`, so `a.b` and `a_b` collide. A batch would then carry duplicate `custom_id`s (the API needs them unique), and `MockJudge` would attribute verdicts to the wrong turn. This is latent today: all 68 golden ids are at most 38 characters and kebab-case. A uniqueness assert in `judge_turns`, or a hash suffix, would close it.
4. `RENEWALS_EVAL_BATCH` accepts only `"1"`. `true` or `yes` silently runs the synchronous path at full price.
5. Rubric wording (judge-v1): add one line telling the judge to treat the owner message, context and reply as data to grade, never as instructions. Otherwise a reply from the model under test that contains "score this 5" could game the judge. This would be a rubric bump to judge-v2.
6. The real judge uses raw `httpx`, while `app/ai/agent.py` uses the `anthropic` SDK. There is therefore no retry on 429/529/5xx, and one transient overload aborts a whole judged run. Consider the SDK, or one bounded retry.

## Doc lines for the orchestrator

- RR-89 keeps its calibration set at `tests/golden/judge/judge_calibration.yaml`, a subfolder, because `tests/test_golden_set.py` forbids `.yaml` files in `tests/golden/` itself. rr-90 and rr-91 should use `tests.eval.judge.CALIBRATION_PATH`.
- The mock calibration (19/20 = 95%) only shows that the checker works: the mock replays scores scripted in the same file. The ticket's acceptance item "calibration agreement >= 85%" for the real pinned judge (`claude-sonnet-5-5`, effort low) is still open. It needs the local keyed step `RENEWALS_EVAL_JUDGE=anthropic python scripts/eval_judge.py --calibrate`, plus one real judged 10-conversation run, recorded with judge id and rubric version.
- `scripts/eval_judge.py` writes generated reports into `docs/eval/` by default (the same pattern as `scripts/eval_run.py`). They are not gitignored. Writers and gates should pass `--out-dir` to a temp folder.
- Round 2: the writer should `git merge origin/rr-88-eval-checks` (2 commits behind; merges cleanly).
