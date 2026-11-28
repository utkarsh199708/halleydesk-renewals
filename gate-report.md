GATE PASSED

# Cloud gate: RR-97 model bake-off harness (mocked clients), branch `rr-97-model-bakeoff`, round 5 re-gate (report branch r6)

- **Commit reviewed:** `origin/rr-97-model-bakeoff` = `f9e43bc`, checked out detached and read-only.
- **Diff judged:** `git diff origin/codex/rr-89-eval-judge...HEAD` (merge-base `f380d01`, 141 files; see note A).
- **Changes since the last gate (`2183d18`):** one commit, `f9e43bc`. It merges `origin/rr-89-eval-judge` at `33febac` (RR-89 gate round 2, plus rr-88 and main merges). The writer added no RR-97 commit in this fix round.
- **No Anthropic key in this VM.** Every run used `env -u ANTHROPIC_API_KEY`. **Claude-mode demo_check and llm_smoke were NOT run here. The separate local step runs them, and it must be run again for finding 1.**

## Results

| # | Check | Result |
|---|---|---|
| F1 | Previous finding 1: the local key step (Claude-mode demo_check 15/15 and llm_smoke PASS) | **NOT REPRODUCIBLE HERE.** This VM has no key, and the failing log was not handed to this gate. What I could check: no RR-97 file is on the demo_check / llm_smoke / app path. `eval_providers` is imported only by its own tests, and no RR-97 commit touches `app/**` or `scripts/*smoke*`. Since `2183d18`, the only change on that path is `app/api/health.py` (+3 lines, from main via the rr-89 merge: health also served at `/api/healthz`). The local step must re-run on `f9e43bc` (see note B) |
| 1 | Files outside the writer's list | None authored by the writer. All 8 RR-97 commits (`a34f1eb` … `1f1b8b3`) touch only `scripts/eval_providers.py`, `tests/eval/providers.py`, `tests/eval/test_providers_*.py`, `docs/eval/model-bakeoff.md` and `docs/eval/model-bakeoff-decision-template.md`. Every other file in the three-dot diff comes from parent and main merges. None of these is edited in the diff: tests/test_hygiene.py, tests/hygiene_hashes.json, docs/demo-script.md, scripts/*smoke*, scripts/demo_check.py, docs/KNOWN_ISSUES.md, .claude/** |
| 1 | Merge `f9e43bc` carries no hand edit | PASS. `git merge-tree --write-tree 2183d18 33febac` gives tree `52d23ba`, identical to `f9e43bc^{tree}` |
| 1 | Production path vs main | PASS. `git diff origin/main...HEAD -- app/` holds only RR-89 files (`app/ai/prompts/judge.md`, `app/config.py` JUDGE_MODEL lines, `app/evaluation/*`). The writer made no `app/**` edit |
| 2 | Full no-key pytest | PASS: **5076 passed**, 0 failed, 0 skipped, in 223 s. Real-Chrome ui_smoke ran here and passed. Ran in full because this is round 5 |
| 2 | tests/test_hygiene.py on its own | PASS: 35 passed |
| 2 | tests/eval/ + tests/test_rr89_judge.py (importers of `eval_providers` and of the merged rr-89 modules) | PASS: 80 passed. This includes `test_app_imports_only_the_anthropic_client` |
| 3 | Simulated demo_check, 127.0.0.1:4651, temp DB under /tmp, throwaway code | PASS: **15/15**. Both `run.py` and its `python -m app` child were stopped (matched by RENEWALS_PORT=4651 in their env). The port is closed and the temp dir was removed |
| 4 | Branch tests on a `git archive origin/codex/rr-89-eval-judge` copy | All 3 `test_providers_*` files fail at collection (`No module named 'eval_providers'`), as expected |
| 4 | Adversarial: real-run gate, with a fake `litellm` and a planted dummy key | PASS. Only `REAL=1` + `FOUNDER_YES=1` + the key builds a challenger client. These are refused: no flags, `REAL=1` alone, `FOUNDER_YES=yes`, `FOUNDER_YES="1 "`, `REAL=true`, and `FOUNDER_YES=1` alone. The baseline needs `REAL=1`. With both flags but no key, the call is refused and the message names only the variable. These are refused by name: `deepseek-chat`, `DeepSeek-V3`, `provider("DeepSeek")` and unknown models. `litellm.completion` was called 0 times, and the dummy key appeared in no error and no `--mock` output |
| 4 | Adversarial: categories on the real golden set (`loader.load_all()`, mock clients) | PASS. 68 cases: general 30, handoff 15, opt_out 8, payment 8, trust 8. Hinglish 16. `warnings == []`. I scripted the judge to prefer the baseline on opt_out, handoff and injection cases. Those losses appear under handoff 4, opt_out 7 and trust 5, with general 0. They are not hidden in `general`. One planted deterministic failure gives 98.53 % |
| 4 | `main(["--mock"])` / `main([])` | PASS. `--mock` exits 0 and prints a MOCKED report with no key value. No flag exits 2 |
| 5 | `git merge-tree --write-tree origin/main HEAD` (main `4d84121`) | Clean (tree `e0b2762`), no conflicting files |
| - | Claude-mode demo_check and llm_smoke | **NOT RUN** here (no Anthropic key in this VM). The separate local step runs them |

## Findings

None found by this cloud gate. Previous finding 1 is a key-only local step, and this VM cannot re-check it. The pass above covers only the no-key checks. The orchestrator must re-run Claude-mode demo_check and llm_smoke locally on `f9e43bc` before this branch counts as gated.

## Notes for the orchestrator (non-blocking)

- **A. Stacking.**
  - `origin/rr-90-eval-pairwise` still does not exist on the remote.
  - The stated base `origin/codex/rr-89-eval-judge` (`f380d01`) is an ancestor of HEAD. So the three-dot diff carries the whole rr-88/rr-89/main stack: 141 files, of which RR-97 owns 6. Stack the PR on a base that already holds rr-88 and both rr-89 branches.
- **B. The branch is behind its parent and main.**
  - `origin/rr-89-eval-judge` has since moved to `32b9092`, a merge of main.
  - Main (`4d84121`) holds RR-93 (`243b9c1`: "llm_smoke runs the router when the switch is on") and RR-84. This branch does not have them, so its `scripts/llm_smoke.py` differs from main's (27 lines).
  - If the local llm_smoke failure came from that drift, the fix is for the writer to merge `origin/rr-89-eval-judge` (or main). That is not RR-97 code. The gate did not merge it, because the gate does not edit the branch.
- **C. Inherited from rr-89, not RR-97.**
  - `app/evaluation/judge.py` (codex rr-89) pins `JUDGE_MODEL = "claude-haiku-5-5"`.
  - `app/config.py` (rr-89) pins `JUDGE_MODEL = "claude-sonnet-5-5"`.
  - Two judge pins disagree. Raise it on the rr-89 gate.
- **D. Test gap from round 4, still open (nit).** No test pins that `RENEWALS_BAKEOFF_FOUNDER_YES` must be exactly `1`. The code itself is correct: the probes above refuse `yes` and `"1 "`.

## Doc lines to add

None.
