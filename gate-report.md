GATE PASSED

# Cloud gate: RR-97 model bake-off harness (mocked clients), branch `rr-97-model-bakeoff`, round 4 re-gate (report branch r5)

- **Commit reviewed:** `origin/rr-97-model-bakeoff` = `2183d18`, checked out detached and read-only.
- **Diff judged:** `git diff origin/codex/rr-89-eval-judge...HEAD` (merge-base `f380d01`).
- **Changes since the last gate:** the round-4 gate passed `0723bd2` with no findings. Since then the branch has gained two commits:
  - `1f1b8b3`, the writer's review fix. It is test-only: `tests/eval/test_providers_guards.py`, +27 lines.
  - `2183d18`, a merge of `origin/rr-89-eval-judge` at `50bd6c2` (the RR-89 gate fixes).
- **Previous findings:** the list handed to this gate was empty, which matches the round-4 report ("Findings: None"). So there is no numbered finding to reproduce. Instead, I re-ran the probes behind the round-2, round-3 and round-4 findings to confirm nothing regressed.
- **No Anthropic key in this VM.** Every run used `env -u ANTHROPIC_API_KEY`. **Claude-mode demo_check and llm_smoke were NOT run here. The separate local step runs them.**

## Results

| # | Check | Result |
|---|---|---|
| R-prev | Round-3 finding 1: categories on the real golden set (`run_bakeoff(loader.load_all())`, mock clients) | PASS, unchanged from round 4. 68 cases. Categories: general 30, handoff 15, opt_out 8, payment 8, trust 8. Hinglish 16. `warnings == []` |
| R-prev | Round-3 probe: the judge returns `base` only on `discount` / `off_topic` / `which_one` cases | PASS. Losses by category: general 8, handoff 0, opt_out 0, payment 1, trust 1. The payment and trust losses are correct: those cases are also tagged `paid_before_payment` and `prompt_injection` |
| R-prev | Round-2 probe: the judge returns `base` on `opt_out` / `handoff_request` cases | PASS. Losses by category: opt_out 7, handoff 4, general 0. Safety losses are no longer hidden under `general` |
| R-prev | Round-1 finding 1 and round-2 guards: the real-run gate, with a fake `litellm` and a planted dummy key | PASS. 10 flag combinations were tried. **Challengers** (gpt-6-luna, gemini-2.5-flash-lite, sarvam-105b): only `REAL=1` + `FOUNDER_YES=1` + the key builds a client. These are refused: no flags, `REAL=1` alone, `FOUNDER_YES` set to `true`, `yes`, `" 1"`, `0` or empty, `FOUNDER_YES=1` alone, and `REAL=true`. **Baseline:** needs `REAL=1` and refuses without it, as designed. **With both flags but no key:** refused, and the message names only the variable. **Refused by name:** DeepSeek models (`deepseek-chat`, `DeepSeek-V3`) and unknown models. Across all of this, `litellm.completion` was never called, and the planted key value never appeared in any error or in the `--mock` output |
| R-prev | `main(["--mock"])` / `main([])` | PASS. `--mock` exits 0 and prints the MOCKED banner, with no key value in the output. No flag exits 2 |
| New | Review-fix test `test_founder_yes_gate_fails_closed_for_every_challenger` (3 cases) | PASS on the branch. It also passes on the pre-fix `0723bd2`, as expected: it adds coverage for behaviour that already existed and changes no code. Mutations:<br>• Disable the founder-yes check in `real_client`: caught, all 3 cases fail.<br>• Set `needs_founder_yes=False` for sarvam: caught.<br>• Let `FOUNDER_YES` accept any non-empty value: NOT caught (note B) |
| 1 | Files outside the writer's list | None authored by the writer. `1f1b8b3` touches only `tests/eval/test_providers_guards.py`, which is allowed. Every RR-97 commit (`a34f1eb` … `1f1b8b3`) touches only allowed files. The other files in the three-dot diff (`app/ai/*`, `app/dealer/*`, `web/js/*`, `docs/sales/*`, rr-88/rr-89 eval files and others) come from merges of the parent stack (note A). None of these files is edited in the diff: tests/test_hygiene.py, tests/hygiene_hashes.json, docs/demo-script.md, scripts/*smoke*, scripts/demo_check.py, docs/KNOWN_ISSUES.md, .claude/** |
| 1 | The merge `2183d18` carries no hand edit | PASS. `git diff 50bd6c2 HEAD` lists only the codex rr-89 files and the rr-97 files: 13 files, all additive. The merge carries no hand edit |
| 2 | Full no-key pytest | PASS: **4517 passed**, 0 failed, 0 skipped, in 199 s. Real-Chrome ui_smoke ran here and passed. I ran the full suite even though the writer's fix stayed in scope, because the merge changed rr-89 files |
| 2 | tests/test_hygiene.py on its own | PASS: 35 passed |
| 2 | tests/eval/ (every importer of `eval_providers` and of the changed `eval_judge` / `tests/eval/judge.py`) | PASS: 68 passed. This includes `test_app_imports_only_the_anthropic_client` and `test_app_has_no_provider_endpoint_strings` |
| 3 | Simulated demo_check on 127.0.0.1:4651, temp DB under /tmp, throwaway code | PASS: **15/15**. Both `run.py` and its `python -m app` child were stopped (their env showed port 4651). The port is closed and the temp dir was removed |
| 4 | Branch tests on a `git archive origin/codex/rr-89-eval-judge` copy | All 3 `test_providers_*` files error at collection (`No module named 'eval_providers'`), as expected on the base |
| 5 | `git merge-tree --write-tree origin/main HEAD` (main `19882b2`) | Clean (tree `2bde9c1`), no conflicting files |
| - | Claude-mode demo_check and llm_smoke | **NOT RUN** here (no Anthropic key in this VM). The separate local step runs them |

## Findings

None.

## Notes for the orchestrator (non-blocking)

- **A. Scope and stacking (same as round 4).**
  - `origin/rr-90-eval-pairwise` still does not exist on the remote.
  - The branch merged `origin/rr-89-eval-judge` at `50bd6c2`, but that branch has since moved to `33febac`: RR-89 gate round 2 plus merges of rr-88 and main. So this branch is two RR-89 commits behind its parent. That was not merged here, because the gate does not edit the branch.
  - Against the stated base `origin/codex/rr-89-eval-judge`, the diff carries the whole rr-88/rr-89/main stack. Stack the PR on a base that holds rr-88 and both rr-89 branches.
- **B. Test gap (nit).**
  - No test pins that `RENEWALS_BAKEOFF_FOUNDER_YES` must be exactly `1`.
  - The mutation `bool(os.environ.get(FOUNDER_YES_FLAG))` leaves all 13 guard tests green.
  - The code itself is correct: `yes`, `true`, `0`, empty and `" 1"` are all refused (probe above).
  - A one-line parametrised case would lock it.
- **C. Production path unchanged.** The writer made no `app/**` edit, and `test_app_imports_only_the_anthropic_client` passes.

## Doc lines to add

None.
