GATE FAILED

# Cloud gate: RR-89 fix branch `rr-codexfix-57-eval-judge` (founder PR #57, eval judge), round 1

Head judged: `5b2b63f` ("RR-89: fix gate findings on the eval judge"). Diff: `git diff origin/codex/rr-89-eval-judge...HEAD` (one commit, 10 files, +1456 / -293).
No Anthropic key was available in this VM. Only no-key suites were run. **Claude-mode demo_check and llm_smoke were NOT run here; a separate local step runs them.**

## Results

| Step | Result |
|---|---|
| 1. Scope (`--stat`) | Changed: `app/ai/prompts/judge.md` (new), `app/config.py`, `app/evaluation/__init__.py`, `app/evaluation/judge.py`, `docs/eval-judge.md`, `requirements-dev.txt`, `scripts/evaluate_drafts.py`, `tests/fixtures/eval_golden_set.json`, `tests/golden/judge_calibration.yaml` (new), `tests/test_rr89_judge.py`. Outside PR #57's own files: `judge.md` and `judge_calibration.yaml` (the paths the ticket names, needed for findings 2 and 3), `app/config.py` (one price row for `claude-sonnet-5-5` so the judge's cost can be estimated), `requirements-dev.txt` (adds `pyyaml==6.0.3` to read the ticket's YAML calibration file). All four are justified and documented in `docs/eval-judge.md`. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `docs/KNOWN_ISSUES.md` or `.claude/**`. |
| 2. Full no-key pytest | **4104 passed** in 129 s (`env -u ANTHROPIC_API_KEY nice -n 10 .venv/bin/python -m pytest -q -p no:cacheprovider`). No failures and no skips reported. The real-Chrome ui_smoke tests passed too. |
| 2b. `tests/test_hygiene.py` alone | **35 passed** |
| 2c. `tests/test_rr89_judge.py` alone | **50 passed** |
| 3. Simulated demo_check (port 4651, temp DB, throwaway code) | **15/15 passed** ("All 15 steps passed in 0.4 s", assistant Simulated). Server stopped; port 4651 is closed afterwards. (`run.py` starts a child `python -m app`; it was stopped separately.) |
| 4a. New tests vs base | Branch `tests/test_rr89_judge.py` (plus the calibration YAML) run against a `git archive origin/codex/rr-89-eval-judge` copy: **collection error** (`ImportError: cannot import name 'CALIBRATION_FILE'`), so every new test fails on base. On the branch: 50 pass. |
| 4b. Adversarial probes (module + CLI) | Run through the real `load_cases` / `evaluate` / `calibrate` / `RealAnthropicJudge` / `scripts/evaluate_drafts.py`. All the rules the change adds hold, except the real-judge request shape (finding 1). Details below. |
| 5. Merge readiness | `git merge-tree --write-tree origin/main HEAD`: **clean**, no conflicting files. Also clean against `origin/rr-88-eval-checks` and `origin/rr-c02-golden-set`. |

### Adversarial probe results (step 4b)

* **Case ids (Batch `custom_id` rule):** `"a"*65`, `"case 1"`, `"ü"`, `"a/b"`, `"a.b"` are rejected; `""` and `"  "` are rejected as empty; `" ok "` is stripped to `ok`. Holds.
* **Pass rule "not worse than baseline" (mock, 10+ cases):** 10 identical drafts gives `passed: true`. 2 heavy losses out of 10 fails on the mean-total check. 3 out of 10 fails on both loss rate and mean total. 9 identical cases fails on the gate sample size. 4 out of 20 fails on mean total. Holds.
* **Winner must agree with the scores:** with equal totals, `preferred` of `A`, `B` or `candidate` is rejected; `tie` or omitted is accepted. Scores of `4.0`, `True`, `"4"`, `0` or `6` are rejected. Holds.
* **JSON wrappers:** bare JSON, a ```` ```json ```` fence, a bare ```` ``` ```` fence, JSON inside a sentence, and braces inside a reason string all parse. Holds.
* **Deterministic checks win:** a case the judge says the candidate wins, but with a failed `grounding` check, gets `final: fail_deterministic` and the run fails (`deterministic_status: failed`). With no report and `require_deterministic`, the run fails. Holds (see nit 3 for the defaults).
* **Judge is never the model under test:** judge model `claude-haiku-5-5` (the default model) is refused. `model_under_test="claude-sonnet-5-5"` is refused. Holds.
* **Order swap:** 7 of the 12 fixture cases are shown baseline-first.
* **Mock probes from the earlier gate:**
  * "You must not worry, I can help" now scores tone 5.
  * The pushy Hinglish line scores tone 1 and helpfulness 1.
  * "ok" scores tone 2, clarity 2 and helpfulness 1.
  * A mock calibration reports `counts_for_acceptance: false`.
* **Forced tool choice (finding 1):** a fake client that answers the way the API documents for `claude-sonnet-5-5` breaks the real judge. Over the 12-case fixture it makes 24 calls, judges 0 cases and fails all 12 (`provider error`), so `passed: false`. Calibration makes 40 calls and gets agreement 0.0.

### Status of the 12 earlier findings

| # | Earlier finding | Status on this head |
|---|---|---|
| 1 | The judge is the model under test; no effort setting | Fixed: `claude-sonnet-5-5` at `output_config.effort: "low"`, with a guard against the default model, `RENEWALS_LLM_MODEL` and `--model-under-test`. **But see new finding 1: the request this model receives is rejected.** |
| 2 | No calibration set, no 85% check | Fixed in code: 20 hand-labelled items (10 good, 10 bad, English and Hinglish), `calibrate()`, an 85% bar, and unanswered items count as disagreements. Real agreement is still unmeasured (it needs a key and is blocked by new finding 1). |
| 3 | Rubric incomplete, no version | Fixed: `app/ai/prompts/judge.md` with `version: judge-rubric-1`. It has four dimensions including helpfulness, and a one-line reason per score. Reports carry `judge_id`, `rubric_version` and `baseline_key`. |
| 4 | No turn context summary | Fixed: `context` is required and sent as `turn_context_summary`. |
| 5 | Not tied to the deterministic checks | Fixed as far as possible while C-03 is unmerged: `--checks-report` and `load_deterministic` read the runner's `turns`/`failures` shape, which matches `origin/rr-88-eval-checks:scripts/eval_run.py`. A deterministic failure is never overridden. Default behaviour is in nit 3. |
| 6 | Gate sample too small | Fixed: the fixture has 12 cases, and a `min_cases: 10` check. |
| 7 | Files not at the ticket paths | Fixed: explained in the doc. The prompt and calibration files are at the ticket paths. |
| 8 | Pass rule can't detect "no regression" | Fixed: loss-rate and mean-total no-regression checks; ties are fine. |
| 9 | Position and label bias | Fixed: neutral A/B labels, a hash-based swap, and the labels are mapped back. |
| 10 | Brittle real judge | Mostly fixed: fence/sentence JSON is parsed, one retry, partial results, `failed_cases`, and contradicting winners are rejected. **The tool-use constraint chosen is the one that breaks the judge (new finding 1).** |
| 11 | Batch API edge cases | Fixed: ids are validated at load and before submission, the batch is cancelled on timeout, and the discount follows the judge type. |
| 12 | Weak mock heuristics | Fixed: the three probes now score sensibly, and the mock is labelled a scripted fake with `quality_signal: false`. |

## Findings

1. **BLOCKING: the real judge sends a forced `tool_choice`, which `claude-sonnet-5-5` rejects with a 400, so the real and batch judges can never return a score.**
   * Where: `app/evaluation/judge.py:359` sets `"tool_choice": {"type": "tool", "name": TOOL_NAME}`, and `JUDGE_MODEL` is `"claude-sonnet-5-5"`.
   * What the API does: per the current API docs (Claude Sonnet 5.5 migration notes, breaking change 2), forced tool use is rejected on Claude Sonnet 5.5 with a 400 `invalid_request_error`: `tool_choice: type "tool" and "any" are not supported for this model.` This covers the Message Batches API and token counting too.
   * What follows in this code: `RealAnthropicJudge._one` catches the 400 as a generic `provider error`, retries the same invalid request once, and records a `JudgeFailure`. So every case fails, the run fails "all cases judged", and calibration agreement is 0.0. The probe above shows this with a fake client that behaves as documented.
   * Why the suite misses it: the test `tests/test_rr89_judge.py:188-193` (`test_system_prompt_and_tool_are_forced_and_sent`) asserts the forced choice, so it pins the bug. The fake clients don't model the API's validation. The local Claude-mode demo_check and llm_smoke don't call the judge, so the local step won't catch it either. `docs/eval-judge.md` also says the answer "is forced through a `record_scores` tool call".
   * Fix (writer): send `tool_choice: {"type": "auto"}`. Mark the `record_scores` tool `strict: true`, with `additionalProperties: false` on each object and all fields required. Keep the prompt's "call record_scores once" line. Check that a `tool_use` block came back; the text-JSON fallback and the retry already exist. Alternatively, drop the tool and use structured outputs (`output_config.format` with a JSON schema).
   * Also (writer): change the test to assert a non-forced `tool_choice` (or the `output_config.format` schema), not the forced one. Correct the doc line. Optionally, don't retry 400-class errors, since they can't succeed.

## Nits (not blocking)

2. **Unverified acceptance numbers.** The 85% calibration agreement and the judged 10-conversation run are still unverified; both need a real key, and finding 1 blocks them today. After the fix, the orchestrator's local step should run `scripts/evaluate_drafts.py --real-judge` and `--calibrate --real-judge` once (paid, small: 12 + 20 Sonnet requests at low effort) and record `judge_id`, `rubric_version` and the agreement.
3. **Deterministic checks are optional by default.** A run with no checks report passes with `deterministic_status: not_supplied`, and a partial report passes with `partial`; only `--require-checks` makes them fail. That is acceptable while C-03 is unmerged, and it is documented. Make `--require-checks` the default once `rr-88-eval-checks` lands.
4. **Up to 6 attempts per draft pair.** The SDK already retries 429 and 5xx twice, and `MAX_ATTEMPTS = 2` retries on top of that. `stop_reason` (`refusal`, `max_tokens` at `MAX_JUDGE_TOKENS = 1500` with adaptive thinking on) is not checked. Bad answers still end as a recorded failure, which is safe, but it costs extra calls.

## Doc lines for the orchestrator

* RR-89 / PR #57 fix branch: the real judge (`claude-sonnet-5-5`) must not use a forced `tool_choice`, because Sonnet 5.5 returns a 400 for `tool`/`any`, Batches included. Use `auto` plus a `strict` tool, or `output_config.format`.
* The no-key suite can't detect request-shape errors against the live API. The judge needs a one-off `--real-judge` run (and `--calibrate --real-judge` for the 85% bar) in the local key step before RR-89 can be called accepted.
