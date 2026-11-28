GATE FAILED

# Cloud gate: RR-97 model bake-off harness (mocked clients), branch `rr-97-model-bakeoff`, round 1

Reviewed commit: `e3bcc3e` (detached at `origin/rr-97-model-bakeoff`). Diff judged: `git diff origin/rr-89-eval-judge...HEAD`.
Reviewer did not write the change and changed no product code or tests.

## Results

| Step | Check | Result |
|---|---|---|
| 1 | Files in diff vs. allowed list | PASS. 7 files, all allowed: `scripts/eval_providers.py`, `tests/eval/providers.py`, `tests/eval/test_providers_{guards,report,translate}.py`, `docs/eval/model-bakeoff.md`, `docs/eval/model-bakeoff-decision-template.md`. No edits to `app/**`, `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `docs/KNOWN_ISSUES.md` or `.claude/**`. |
| 1b | Base branch | NOTE. `origin/rr-89-eval-judge` is still at `52a18c3` (the RR-88 gate-fix commit). It holds no `scripts/eval_judge.py`. `origin/rr-90-eval-pairwise` does not exist on the remote, so there was nothing to merge. The judge and pairwise hooks are plain callables with a documented adapter point. That is acceptable for now. |
| 2 | Full no-key pytest (`env -u ANTHROPIC_API_KEY`) | PASS. 4223 passed, 0 failed, 0 skipped, 147 s. Nothing failed, so there was no Chrome or ui_smoke failure to explain. |
| 2b | `tests/test_hygiene.py` alone | PASS. 35 passed. |
| 3 | Simulated demo_check (127.0.0.1:4651, temp DB under /tmp, throwaway access code) | PASS. 15/15 steps. The server was stopped afterwards (process confirmed gone). |
| 4a | New tests on the base (`git archive origin/rr-89-eval-judge` plus the new test files) | PASS (all fail on the base). All 3 files error at collection because `eval_providers` is missing. |
| 4b | New tests on the branch | PASS. 16 passed. |
| 4c | `scripts/eval_providers.py --mock` / no flag | PASS. It prints the MOCKED-labelled table, which contains no reply text. With no flag it exits 2 and names no key. |
| 4d | Adversarial: real-run gate (challengers) | PASS. No flags, `true`/`yes` values, or REAL=1 without FOUNDER_YES: all raise `RealRunDisabled`. |
| 4e | Adversarial: real-run gate (Anthropic baseline) | **FAIL**. See finding 1. |
| 4f | Adversarial: DeepSeek exclusion | PASS, with a nit. `DeepSeek` and `deepseek` are refused. `real_client("deepseek-chat")` is refused. `MockClient("deepseek-chat", "openai")` is accepted (finding 5). |
| 4g | Adversarial: key never printed | PASS. A missing key names only the variable. A set key's value does not appear in the error text or in the client's `vars()`. |
| 4h | Adversarial: tool translation | PASS for the real `TOOL_SCHEMAS` (8 tools, keys: type, properties, required, enum, items, description, additionalProperties). OpenAI round trip is lossless apart from `strict`. Gemini has no `additionalProperties` left. Null arguments parse to `{}`. Nit in finding 5. |
| 4i | Adversarial: report figures | PASS on the scripted figures: nearest-rank p50/p90, an unpriced model gives `None` (never a guess), an empty case set gives no crash. Gaps in findings 2 to 4. |
| 4j | App calls only Anthropic | PASS. `app/` never imports `eval_providers`. The AST import test and the endpoint-string test both pass. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | PASS. Clean (tree `4c6295a`), no conflicting files. |
| - | Claude-mode demo_check and llm_smoke | NOT RUN here: there is no Anthropic key in this VM. A separate local step runs them. |

## Findings

1. **Blocking: the Anthropic baseline's real-call path is not behind the real-run flag.** In `scripts/eval_providers.py:145`, `real_client` checks `real_run_enabled()` only when `prov.needs_founder_yes` is true, and that is false for `anthropic`.
   - **What I ran:** I put a fake `litellm` module on `sys.path`, set only `ANTHROPIC_API_KEY` to a dummy value, and left both `RENEWALS_BAKEOFF_*` flags unset.
   - **What happened:** `real_client("claude-haiku-5-5")` returned a live `_LiteLLMClient`, and `.complete()` called `litellm.completion(model="claude-haiku-5-5", ...)`. That is a paid call with no explicit flag.
   - **Why it fails the gate:** This contradicts the module docstring ("only when BOTH `RENEWALS_BAKEOFF_REAL` and `RENEWALS_BAKEOFF_FOUNDER_YES` are set") and the writer's instruction that the real-run path is "behind an explicit flag ... OFF by default". `ANTHROPIC_API_KEY` is normally set on the founder's machine, so the key alone is not an opt-in.
   - **Fix:** Always require `RENEWALS_BAKEOFF_REAL=1`. Require `FOUNDER_YES` on top of that for non-Anthropic providers.
   - **Missing test:** The tests do not cover this case. A test should assert that `real_client("claude-haiku-5-5")` raises `RealRunDisabled` with no flags set even when `ANTHROPIC_API_KEY` is set.

2. **Should fix: when the golden set is plugged in, the Hinglish subset will be empty without any warning.**
   - **Cause:** `run_bakeoff` reads `case.get("language")` at the top level (`scripts/eval_providers.py:207`). The golden set keeps the language under `labels.language` (15 `hinglish` and 37 `en` cases in `tests/golden/*.json`, validated by `tests/golden/loader.py:132`).
   - **What I saw:** A golden-shaped case `{"id": "g1", "labels": {"language": "hinglish"}}` gives `hinglish_conversations == 0`, and the report prints `n/a`.
   - **Why it matters:** Hinglish evidence is the ticket's stated main value.
   - **Fix:** Read `labels.language`, or document and test the mapping the adapter must do.

3. **Should fix: the decision template asks for figures the report cannot produce.**
   - **Criterion 1:** needs the pass % on the grounding and handoff checks. The report has only an overall pass %.
   - **Criterion 2:** needs the rubric score on the Hinglish subset. The report has only the Hinglish pass %.
   - **Criterion 3:** needs "no loss on a safety case (handoff, opt-out, trust, payment)". The report does not split pairwise results by case category.
   - **Fix:** Either add these figures to `run_bakeoff`/`render_markdown` (with tests), or reword the criteria to match what the report gives.

4. **Should fix (minor): the result labels and the real-client reply shape are fixed values.**
   - `run_bakeoff` always returns `"real_run": False` (`scripts/eval_providers.py:227`), even when the caller passes `mocked=False`. I checked: `{"mocked": False, "real_run": False}`.
   - `mocked` defaults to `True`, so a real run that forgets the argument would print the MOCKED banner.
   - The LiteLLM client always returns `"tool_calls": []` and never uses `neutral_tool_call_from_openai`. Every grounded, tool-using case would therefore fail the deterministic check for every challenger in a real run.
   - That path is untested by design, but the report fields should not be fixed constants.

5. **Nits (no gate impact on their own):**
   - (a) The DeepSeek exclusion checks only the provider name. `MockClient("deepseek-chat", "openai", ...)` is accepted. A check on the model name would close this.
   - (b) `_strip` in the Gemini translation also drops a schema *property named* `additionalProperties` (`{"properties": {"additionalProperties": {...}}}` becomes `{"properties": {}}`). No real tool has such a property, so the result today is correct.
   - (c) In `--mock` mode, `main()` passes `system=""` and no tools. The demo run therefore never runs the real prompt files or `TOOL_SCHEMAS` through the clients, although the tests do translate `TOOL_SCHEMAS`.
   - (d) `real_client("sarvam-105b")` passes a bare model id to LiteLLM with no provider prefix or `api_base`. It would probably not route as intended. This path is untested.

## Doc lines for the orchestrator

- RR-97 r1: the harness is mocked only, and the app still imports and calls only Anthropic (AST and endpoint tests pass). The diff contains no production change.
- RR-97 base note: `rr-89-eval-judge` is still at the RR-88 commit and `rr-90-eval-pairwise` is not on the remote. The judge and pairwise wiring is an adapter point, not built yet.
- The Claude-mode demo_check and llm_smoke for RR-97 still need the separate local step (no key in the cloud gate VM).
