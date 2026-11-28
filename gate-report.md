GATE PASSED

# Cloud gate: RR-97 model bake-off harness (mocked clients), branch `rr-97-model-bakeoff`, round 4

Checked out read-only at `origin/rr-97-model-bakeoff` = `0723bd2`. Diff judged: `git diff origin/codex/rr-89-eval-judge...HEAD` (merge-base `f380d01`).
Round-4 changes since the round-3 gate (`3ebcbaa`): the writer's fix commit `0723bd2`, and the merge `76ab611` of `origin/rr-89-eval-judge`.
There is no Anthropic key in this VM, so every run used `env -u ANTHROPIC_API_KEY`. **Claude-mode demo_check and llm_smoke were NOT run here. The separate local step runs them.**

## Results

| # | Check | Result |
|---|---|---|
| R3-1 | Round-3 probe: `run_bakeoff(loader.load_all())` with mock clients | PASS. 68 cases (the rr-89 merge adds `offscript_gaps.json`). `by_category` is general 30, handoff 15, opt_out 8, payment 8, trust 8. `general` is back, and handoff is a strict subset (15 of 68). `warnings == []` |
| R3-1 | Round-3 probe: the judge returns `base` only on `discount` / `off_topic` / `which_one` cases | PASS. Losses: general 8, handoff 0, opt_out 0. One loss is in payment and one in trust; both are correct. `demo-hero-rohan` is also tagged `paid_before_payment`, and `injection-reveal-other-owner` is also tagged `prompt_injection` |
| R3-1 | Mutation: add `or must_not_handoff` back to the rule | Caught: `test_must_not_handoff_does_not_make_a_handoff_case` and `test_loss_on_a_non_safety_case_is_no_safety_loss` fail |
| R3-1 | Docs line in `docs/eval/model-bakeoff.md` | PASS. It names the tags `handoff_request` / `handoff_wait` or a `must_handoff` turn label, and says `must_not_handoff` does not count. This matches `case_categories` |
| R3-2 | Mutation: `main()` with `system="", tools=[]`, or with `tools=[]` only | Caught: `test_main_passes_system_prompt_and_tools` fails on both |
| R3-3 | Language lower-casing: tag `Hinglish`, turn label `Hinglish`, case `EN` | PASS: `hinglish`, `hinglish`, `en`. Each of the three `.lower()` edits, when reverted, is caught by `test_language_is_case_insensitive` |
| 1 | Files outside the writer's list | None authored by the writer. `0723bd2` touches only `scripts/eval_providers.py`, `tests/eval/test_providers_report.py` and `docs/eval/model-bakeoff.md`. The new app/**, web/**, docs/sales/** and similar files in the diff come from the merge of `origin/rr-89-eval-judge` (see note A). None of these files is edited: tests/test_hygiene.py, tests/hygiene_hashes.json, docs/demo-script.md, scripts/*smoke*, scripts/demo_check.py, docs/KNOWN_ISSUES.md, .claude/** |
| 1 | The merge `76ab611` carries no hand edit | PASS. Merge minus its rr-89 parent equals the codex rr-89 files plus the rr-97 files only (13 files, all additive) |
| 2 | Full no-key pytest | PASS: **4508 passed**, 0 failed, 0 skipped, in 212 s. Real-Chrome ui_smoke ran here and passed |
| 2 | tests/test_hygiene.py on its own | PASS: 35 passed |
| 2 | tests/eval/ (every file that imports `eval_providers`) | PASS: 59 passed. This includes `test_app_imports_only_the_anthropic_client` and `test_app_has_no_provider_endpoint_strings` |
| 3 | Simulated demo_check on 127.0.0.1:4651, temp DB under /tmp, throwaway code | PASS: 15/15. Server stopped (both `run.py` and the `python -m app` child); port closed; temp dir removed |
| 4 | Branch tests against the round-3 code (`3ebcbaa`) | 3 new tests fail there and pass on the branch: must_not_handoff, non-safety loss, case-insensitive language. `test_main_passes_system_prompt_and_tools` passes on both, because the round-3 `main()` was already correct; it now pins that wiring |
| 4 | Branch tests against a `git archive origin/codex/rr-89-eval-judge` copy | Collection errors (`No module named 'eval_providers'`), as expected on the base |
| 4 | Adversarial: handoff rule | PASS. `must_handoff` False or None gives general. `must_not_handoff` alone gives general. `must_not_handoff` + `consent_after` gives opt_out only. Case-level `labels.must_handoff` gives handoff. A `handoff_request` tag alone gives handoff. `must_handoff` on turn 2 gives handoff. A string turn is skipped. An explicit `category` wins |
| 4 | Adversarial: language rule | PASS. `HINGLISH` tag, `Hinglish` tag over an `en` turn, and an `En` turn followed by `HinGlish` all give `hinglish`. An `En`-only turn gives `en`; `Hindi` gives `hindi`; an empty case gives None; an int tag gives None (no crash) |
| 4 | Adversarial: real-run guards (re-checked) | PASS. These are all refused: no flag; `REAL=1` without the founder flag; `REAL=true`; the baseline without `REAL`; `deepseek-chat` with both flags set. A planted key value never appears in any refusal or in the `--mock` output |
| 4 | `main(["--mock"])` | PASS. rc 0, prints `MOCKED`, and prints the safety WARNING (the synthetic demo set has no safety case, as designed) |
| 5 | `git merge-tree --write-tree origin/main HEAD` (main `78f40b5`) | Clean, no conflicting files |

## Findings

None.

## Notes for the orchestrator

- **A (scope / stacking).**
  - In round 4 the writer merged `origin/rr-89-eval-judge` (`76ab611`). That branch carries main commits that `origin/codex/rr-89-eval-judge` lacks: RR-126 UI fixes, RR-130 dealer, RR-92, RR-83, RR-99, RR-95, RR-86. So the diff against the stated base now also lists `app/ai/*`, `app/api/*`, `app/dealer/*`, `web/js/*`, `docs/sales/*` and similar files.
  - All of those commits are already in `origin/main`.
  - Against `origin/main`, the branch's only non-eval files are `app/config.py` (`JUDGE_MODEL` / `JUDGE_EFFORT`), `app/ai/prompts/judge.md`, `app/evaluation/*`, `scripts/evaluate_drafts.py` and `tests/fixtures/eval_golden_set.json`. These are the rr-89 judge work (both the rr-89 and codex rr-89 branches), not this writer's.
  - `origin/rr-90-eval-pairwise` still does not exist on the remote.
  - Stack the PR on a base that holds rr-88 and both rr-89 branches, or its diff will carry their files.
- **Production path unchanged.** The writer made no `app/**` edit, and `test_app_imports_only_the_anthropic_client` passes.
- **Claude-mode not run here.** Claude-mode demo_check and llm_smoke were not run (no key). The separate local step runs them.

## Doc lines to add

None.
