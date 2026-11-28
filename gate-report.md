GATE PASSED

Cloud gate, round 2, for RR-89: fix branch `rr-codexfix-57-eval-judge` (head `71d0073`) into founder PR #57 base `origin/codex/rr-89-eval-judge`. The round-2 fix commit is `71d0073`; the round-1 head is `5b2b63f`.

## Results

| Check | Result |
|---|---|
| Diff scope (`origin/codex/rr-89-eval-judge...HEAD`) | 10 files, all on the round-1 list. The round-2 commit touches only `app/ai/prompts/judge.md`, `app/evaluation/judge.py`, `docs/eval-judge.md` and `tests/test_rr89_judge.py`. It does not touch `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `docs/KNOWN_ISSUES.md` or `.claude/**`. |
| Previous finding 1: original probe on round-1 head `5b2b63f` | Reproduced. I used the real `anthropic==2.9.0` SDK against a fake Messages API on 127.0.0.1:4656 that returns the documented 400 for forced `tool_choice`. The request carried `tool_choice {"type":"tool","name":"record_scores"}`, and the fake answered `tool_choice: type "tool" and "any" are not supported for this model.`. All 12 cases failed with `provider error`, and calibration predicted `None` for all 20 items. |
| Previous finding 1: same probe on HEAD `71d0073` | **Passes.** The request is `model claude-sonnet-5-5`, `tool_choice {"type":"auto"}`, `output_config {"effort":"low"}`. The tool is `strict: true`, every object has `additionalProperties: false`, every field is required, and there is no temperature or thinking override. The fake also checks the strict-schema rules. 12/12 cases judged with no failures, and all 20 calibration items got a prediction. |
| Finding 1: adversarial, response shapes on HEAD | Tool call after an empty thinking block: judged. Text-only fenced JSON with no tool call: judged 12/12. A `preferred` that contradicts the scores: every case is rejected with `judge preference contradicts its own scores`, and the run keeps going. |
| Finding 1: adversarial, Batch path on HEAD | The batch create carrying the 12 items was accepted by the validating fake (`tool_choice auto`). Results were read and 12/12 cases judged. |
| Finding 1: adversarial, retry rule through real SDK errors | 400, 401, 404, 413, 422: one request each, recorded as `request rejected`, not retried. 408, 409, 429, 500, 529 followed by a success: retried once, then judged. 500 twice: `provider error`. The provider error text (`secret-detail.example`) never appears in the report. |
| New/changed tests vs older code | Branch `tests/test_rr89_judge.py` against the round-1 head: **17 failed**, 35 passed. The fake now rejects forced `tool_choice` the way the API does. Against the base `origin/codex/rr-89-eval-judge`: collection error, because the new API surface does not exist there. On HEAD: all pass. |
| Targeted tests (`test_rr89_judge.py`, `test_hygiene.py`, plus `test_foundation.py`, `test_rr100_cost_telemetry.py`, `test_rr94_utility_wording.py`, which import `app.config`) | 87 passed (judge + hygiene); 194 passed (the other three + hygiene). |
| `tests/test_hygiene.py` on its own | Passed (included in both runs above). |
| Full no-key suite (`env -u ANTHROPIC_API_KEY nice -n 10 .venv/bin/python -m pytest -q -p no:cacheprovider`) | **4106 passed** in 106 s, exit 0. No ui_smoke failures. The full run was not required this round because the fix stayed inside the original file list; I ran it anyway. |
| Simulated demo_check (127.0.0.1:4651, temp DB, throwaway access code) | **15/15 passed** in 0.2 s. Server stopped afterwards (healthz returns 000). |
| Merge-readiness (`git merge-tree --write-tree origin/main HEAD`) | Clean, no conflicting files (tree `43ede35`). |
| Claude-mode demo_check and llm_smoke | **Not run here**: no Anthropic key in this VM. A separate local step runs them. |

## Findings

None blocking. Non-blocking notes for the writer (no change required to pass):

1. Nit: in `BatchAnthropicJudge.judge_many` (`app/evaluation/judge.py:465`), an `errored` batch item gets a second round whatever the error type. That includes a request the API rejected as invalid, which cannot succeed on a retry. The single-request path now skips the retry for those 4xx errors. This only costs one wasted batch item; the run is still correct.
2. Note: the local step's Claude-mode demo_check and llm_smoke do not call the judge. So nothing yet checks against the live API that `claude-sonnet-5-5` takes this request, or that it reaches the 85% calibration agreement on the real model. The fake-API probes here match the documented validation, but they are not a live call.

## Doc lines for the orchestrator

- Under RR-89 in the PR description or status note, add: "Judge request verified against a fake API that applies the documented claude-sonnet-5-5 validation (no forced tool_choice, strict tool schema). A live check still needs a key: `ANTHROPIC_API_KEY=... python scripts/evaluate_drafts.py --calibrate --real-judge` (must report agreement >= 0.85), then a judged run on the 12-case fixture with `--real-judge`. Neither demo_check nor llm_smoke exercises the judge."
