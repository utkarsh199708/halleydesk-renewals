GATE FAILED

# Cloud gate: RR-97 model bake-off harness (mocked clients), branch `rr-97-model-bakeoff`, round 3

Checked out read-only at `origin/rr-97-model-bakeoff` = `3ebcbaa`. Diff judged: `git diff origin/codex/rr-89-eval-judge...HEAD` (merge-base `f380d01`).
No Anthropic key in this VM: every run used `env -u ANTHROPIC_API_KEY`. **Claude-mode demo_check and llm_smoke were NOT run here; the separate local step runs them.**

## Results

| # | Check | Result |
|---|---|---|
| R2-1 | Hinglish subset on the real golden set (`run_bakeoff(load_all())`) | PASS: 16 Hinglish conversations, Hinglish pass % and rubric filled (were 0 / None) |
| R2-1 | Safety categories appear; warning instead of vacuous pass | PARTIAL: opt_out 8, trust 8, payment 8, `warnings == []` on the real set, WARNING printed on a set with no Hinglish or no safety case. **But `handoff` holds all 66 of 66 cases** (finding 1) |
| R2-1 | Round-2 probe (judge returns `base` on opt_out / handoff_request cases) | 11 losses; opt_out shows 7, but all 11 are also filed under `handoff`, and `general` no longer exists |
| R2-2a | `test_mock_demo_runs_the_real_tool_schemas_and_system_prompt` checks tools | PASS: now asserts `last_tools == TOOL_SCHEMAS` and `last_system == SYSTEM_PROMPT`; fails on round-2 code (`9190da0`) |
| R2-2b | `main()` sends the prompt and tools | PASS in code (`system=SYSTEM_PROMPT`, `tools=TOOL_SCHEMAS`); not pinned by a test (nit 2) |
| R2-3 | Docs: baseline needs `RENEWALS_BAKEOFF_REAL=1` plus `ANTHROPIC_API_KEY`; `real_client` docstring | PASS: both fixed and match the code |
| 1 | Files outside the writer's list | None authored by the writer (see note A). No edit to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/demo-script.md, scripts/*smoke*, scripts/demo_check.py, app/**, docs/KNOWN_ISSUES.md in the diff |
| 2 | Full no-key pytest (4317 tests collected) | PASS: ran to 100% under `-x`, no failure. ui_smoke + ui_smoke_tool + hygiene re-run with `-rs`: 56 passed, 0 skipped (Chrome rendered here) |
| 2 | tests/test_hygiene.py alone | PASS: 35 passed |
| 2 | tests/eval/ (the changed test files) | PASS: 28 passed |
| 3 | Simulated demo_check, 127.0.0.1:4651, temp DB, throwaway code | PASS: 15/15. Server stopped (the `python -m app` child too); temp dir removed |
| 4 | New round-3 tests against round-2 code `9190da0` | 4 fail there, all pass on branch (mock-demo tools/system, golden Hinglish+safety, golden tags map, warning). Against a `git archive origin/codex/rr-89-eval-judge` copy: collection errors (module and golden set absent) |
| 4 | Adversarial: real-run guards | PASS: `REAL=true`, no REAL, baseline key without REAL, `FOUNDER_YES=yes` all refused; refusal text names variables only, a planted key value never appears; `DeepSeek-V3`, `deepseek-chat` refused by name, `deep-seek-r1` refused as unknown; mock client refuses DeepSeek |
| 4 | Adversarial: category rule | FAIL: a loss on a non-safety case (`discount`, `off_topic`, `which_one`) is reported as a `handoff` safety loss (8 of 8) |
| 4 | Adversarial: language rule | Note: `tags: ["Hinglish"]` gives `None`; turn label `"Hinglish"` passes through un-normalised. The golden set is lower case, so no impact today |
| 4 | Mutation: revert `main()` to `system="", tools=[]` | All 12 report tests still pass (nit 2) |
| 4 | Mutation: drop `must_not_handoff` from the handoff rule | All 28 eval tests still pass; categories become general 29, handoff 14, opt_out 8, payment 8, trust 8 |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean, no conflicting files |

## Findings

1. **Blocking: every golden case lands in the `handoff` safety category, so the per-category figures are wrong and every pairwise loss counts as a safety loss.**
   - **Cause:** `case_categories` (`scripts/eval_providers.py:244-245`) adds `handoff` when a turn label has `must_handoff` **or `must_not_handoff`**. `must_not_handoff` is true on 122 turns, which covers every case. 52 of the 66 cases are `handoff` only because of it.
   - **Probe:** run `run_bakeoff(loader.load_all(), ...)` with mock clients.
   - **Result:**
     - `by_category` is `handoff: 66, opt_out: 8, payment: 8, trust: 8`, and `general` is gone.
     - A judge that returns `base` only on non-safety cases (`discount`, `off_topic`, `which_one`) gives `handoff.pairwise_losses = 8`.
     - Template criterion 3 ("zero pairwise losses in the safety categories") therefore fails on any loss anywhere. Criterion 1's handoff pass % is just the overall pass %.
     - The report's per-category table misstates the handoff count to the founder: 66 cases instead of about 14.
     - `docs/eval/model-bakeoff.md` says handoff comes from the tags `handoff_request, handoff_wait`. The code does not do that.
     - The new test `test_real_golden_set_has_hinglish_and_safety_categories` does not catch this: dropping `must_not_handoff` from the rule leaves all 28 eval tests green.
   - **Fix:**
     - Count only `must_handoff`, or the tags, toward `handoff`.
     - Add a test on the real golden set asserting that `general` exists and that `handoff` is a strict subset of the cases, about 14.
     - Make the docs line match the rule.
2. **Nit: `main()` wiring is not tested.**
   - The code is now correct.
   - `test_main_mock_prints_report` only checks for `MOCKED`, and the tools/system test calls `run_bakeoff` itself. Reverting `main()` to `system="", tools=[]` leaves all tests green.
3. **Nit: language values are not lower-cased.**
   - A `Hinglish` tag is missed, and a `Hinglish` turn label is returned as is.
   - There is no impact on today's lower-case golden set.

## Notes for the orchestrator

- **A (scope / stacking).**
  - The diff against `origin/codex/rr-89-eval-judge` also shows the rr-87 golden set and rr-88 eval-check files: `tests/golden/**`, `tests/eval/checks.py`, `pricing.py`, `report.py`, `fixtures/`, `scripts/eval_run.py`, `docs/eval/README.md`, `tests/test_eval_*.py` and `tests/test_golden_set.py`.
  - This is because `codex/rr-89-eval-judge` does not contain `rr-88-eval-checks` (`52a18c3`). The writer's own commits (`a34f1eb`, `49df31a`, `e3bcc3e`, `9190da0`, `6f89388`, `e810937`) touch only allowed files.
  - `origin/rr-90-eval-pairwise` does not exist on the remote. The writer merged `origin/codex/rr-89-eval-judge` instead (`f84932a`).
  - Stack the PR on a base that holds both rr-88 and codex rr-89, or its diff will carry those files.
- Production path is unchanged: no `app/**` change in the diff, and `test_app_imports_only_the_anthropic_client` passes.
- Claude-mode demo_check and llm_smoke were not run here (no key). The separate local step runs them.

## Doc lines to add

None.
