GATE FAILED

# Cloud gate: RR-97 model bake-off harness (mocked clients), branch `rr-97-model-bakeoff`, round 2

- **Commit reviewed:** `f84932a`, checked out detached at `origin/rr-97-model-bakeoff`.
- **Diff judged:** `git diff origin/codex/rr-89-eval-judge...HEAD`.
- **Fix commit:** `9190da0`. After it, `f84932a` is a clean merge of `origin/codex/rr-89-eval-judge` into the branch; `git show --cc` shows no conflict hunks.
- **Reviewer:** did not write this change and changed no product code or tests.
- **Claude-mode demo_check and llm_smoke: NOT RUN here.** This VM has no Anthropic key. A separate local step runs them.

## Results

| Step | Check | Result |
|---|---|---|
| R1 | Finding 1 (the baseline's real path must sit behind the flag) | **FIXED.** I set `ANTHROPIC_API_KEY` to a dummy value and put a fake `litellm` on the path, then called `real_client("claude-haiku-5-5")`. With no flags, with `REAL=true`, `REAL=yes`, `REAL=" 1"`, or only `FOUNDER_YES=1`, every call raised `RealRunDisabled` and `litellm.completion` was never called. Only `RENEWALS_BAKEOFF_REAL=1` builds a client. The challengers still need both flags: `REAL=1` alone, `FOUNDER_YES=1` alone, and `FOUNDER_YES=yes` are all refused. Key values never appear in error text or in `vars(client)`. New test `test_baseline_real_client_also_needs_the_flag` fails on the pre-fix `e3bcc3e` and passes now. |
| R2 | Finding 2 (Hinglish subset when the golden set is plugged in) | **NOT FIXED in substance.** The round-1 probe shape (`{"labels": {"language": ...}}` at case level) now passes. However, round 1 described the golden shape wrongly, and I am correcting it here: no golden case has a case-level `labels`. Language sits on each turn (`turns[i].labels.language`), and 16 cases carry the case tag `hinglish`. When all 66 cases from `golden.loader.load_all()` go through `run_bakeoff`, the result is `hinglish_conversations == 0` and every Hinglish figure is `None`. See finding 1. |
| R3 | Finding 3 (the template must match what the report gives) | **PARTLY FIXED.** The report now has the Hinglish rubric and pass % and pairwise losses per category, and there is a test for them. On the real golden set, though, every case falls into `general`. The template says handoff and opt_out categories come "from the golden labels", which is false for the golden shape. See finding 1. |
| R4 | Finding 4 (result labels and the real reply shape) | **FIXED.** `real_run=True` gives `mocked False, real_run True`, and the report has no MOCKED banner. The default gives `mocked True, real_run False`. If a caller forgets the argument, the report under-claims; it never over-claims. With fake `litellm`, the real client maps OpenAI tool calls through `neutral_tool_call_from_openai` (`[{'id': 'c1', 'name': 'get_quote', 'input': {'x': 1}}]`). |
| R5a | Nit 5a (DeepSeek model names) | **FIXED.** `MockClient("deepseek-chat", "openai")`, `MockClient("DeepSeek-V3", "sarvam")` and `real_client("deepseek-chat")` are refused. So are the provider names `deepseek`, `DEEPSEEK` and `DeepSeek-ai`. |
| R5b | Nit 5b (Gemini `_strip`) | **FIXED.** A property *named* `additionalProperties` is kept, including when nested, and the keyword itself is dropped at every level. The 8 real `TOOL_SCHEMAS` have 0 `additionalProperties` left. The OpenAI round trip is still lossless. |
| R5c | Nit 5c (`--mock` with the real schemas) | **PARTLY FIXED.** A spy client sees 8 tools on all 12 calls. `system=""` is still passed, so no prompt file is run (nit 2). |
| R5d | Nit 5d (Sarvam routing) | **FIXED** as far as it can be tested offline. With fake `litellm`, the calls are `model=openai/sarvam-105b` with `api_base` read from `RENEWALS_BAKEOFF_BASE_SARVAM` (I used a 127.0.0.1:4660 dummy), and `gemini/gemini-2.5-flash-lite`. |
| 1 | Files in the diff vs. the allowed list | **PASS (with a note).** The writer's 4 commits (`a34f1eb`, `49df31a`, `e3bcc3e`, `9190da0`) touch only allowed files. The three-dot diff also lists 22 files from the parent stack: `docs/eval/README.md`, `scripts/eval_run.py`, `tests/eval/{checks,pricing,report,__init__}.py`, `tests/eval/fixtures/`, `tests/golden/*`, `tests/test_eval_*.py` and `tests/test_golden_set.py`. These are byte-identical to `52a18c3`, the RR-88 commit the branch was told to start from, and are not the writer's edits. Not touched: `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `docs/KNOWN_ISSUES.md` (in the three-dot diff), `app/**`. |
| 2 | Full no-key pytest (`env -u ANTHROPIC_API_KEY`) | **PASS.** 4313 passed, 0 failed, 194 s. Nothing failed, so there was no Chrome or ui_smoke failure to explain. |
| 2b | Touched test files plus `tests/test_hygiene.py` | **PASS.** `tests/eval/test_providers_{guards,report,translate}.py`: 24 passed. These are the only importers of `eval_providers`. `tests/test_hygiene.py`: 35 passed. |
| 3 | Simulated demo_check (127.0.0.1:4651, temp DB under /tmp, throwaway access code) | **PASS.** 15/15 steps. The server was stopped: `run.py` leaves a `python -m app` child behind, which I killed, and port 4651 is confirmed closed. |
| 4a | New tests on the base (`git archive origin/codex/rr-89-eval-judge` plus the branch's test files) | **PASS.** All 3 files error at collection: there is no `eval_providers`. |
| 4b | Fix tests on the pre-fix `e3bcc3e` | **PASS (with a note).** 6 of the 7 new tests fail before the fix. `test_mock_demo_runs_the_real_tool_schemas` passes before the fix too: it asserts only the MOCKED banner, not the schemas (nit 2). |
| 5 | `git merge-tree --write-tree origin/main HEAD` | **PASS.** Clean (tree `bc24825`), no conflicting files. Note: `origin/codex/rr-89-eval-judge` (`f380d01`) is not in `main` yet, so this PR depends on it landing first. |
| - | Claude-mode demo_check and llm_smoke | **NOT RUN** here (no Anthropic key in this VM). A separate local step runs them. |

## Findings

1. **Blocking (round-1 findings 2 and 3 are not resolved on the real golden set): the Hinglish subset and the safety categories are empty, so a safety criterion passes vacuously.**
   - **Cause:** `case_language` and `case_category` (`scripts/eval_providers.py:209-223`) read case-level `labels`. The golden set has none: labels live on each turn (`turns[i].labels`), and the topic sits in the case `tags`. Examples: `hinglish` (16 cases), `opt_out`, `handoff_request`, `scam`, `prompt_injection`, `paid_before_payment`, `payment_link`.
   - **Probe:** `run_bakeoff(load_all(), ...)` with mock clients. The pairwise judge returned `base` on every `opt_out` or `handoff_request` case.
   - **Result:**
     - Both models: `hinglish_conversations=0`, Hinglish pass % and rubric `None`, and `by_category={'general': 66}`.
     - The challenger's 11 losses on safety cases are all filed under `general`.
     - Template criterion 3 ("zero pairwise losses in the safety categories") would therefore read as met.
     - Template criterion 1 says categories come "from the golden labels", which is not true for this golden set.
   - **Fix:**
     - Derive the language from the turn labels or the case `hinglish` tag.
     - Derive the category from the case tags or the source file (handoff, opt_out, trust, payment).
     - Add a test that runs real `golden.loader.load_all()` cases and asserts that Hinglish count is 16 and that safety categories appear.
     - Have the report print a warning, not a pass, when no Hinglish or no safety-category case is present.
   - **Reviewer's note:** round 1's own probe shape caused part of this miss.
2. **Nit:**
   - `test_mock_demo_runs_the_real_tool_schemas` does not check that tools are passed; it passes on pre-fix code.
   - `main()` still sends `system=""`, so the prompt files (C-01) never run through the clients in `--mock`.
3. **Nit (docs):**
   - The real-run bullet in `docs/eval/model-bakeoff.md` does not say that the baseline needs `RENEWALS_BAKEOFF_REAL=1` plus `ANTHROPIC_API_KEY`.
   - The `real_client` docstring says `FOUNDER_YES` is needed for every model; the code requires it only for non-Anthropic models.

## Doc lines for the orchestrator

- **RR-97 round 2:**
  - Real-run gate fixed: the baseline now also needs `RENEWALS_BAKEOFF_REAL=1`, and challengers need `FOUNDER_YES=1` as well.
  - Still open: golden language and category mapping (Hinglish evidence is empty on the real golden set).
- **Stack:**
  - `rr-97-model-bakeoff` now merges `origin/codex/rr-89-eval-judge` (not yet in main).
  - `origin/rr-90-eval-pairwise` still does not exist.
- No production change: `app/` never imports `eval_providers`, and the AST import test and endpoint-string test pass.
