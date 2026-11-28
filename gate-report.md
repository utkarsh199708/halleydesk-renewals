GATE FAILED

# Cloud gate: RR-88 [C-03] eval checks, branch `rr-88-eval-checks`, round 1

Judged: `origin/rr-88-eval-checks` @ `299361e` (detached, read-only), diff `origin/rr-c02-golden-set...HEAD`, base `origin/rr-c02-golden-set` @ `2d00bda`. Branch HEAD already includes the latest parent (2d00bda).
No-key only (`env -u ANTHROPIC_API_KEY`). **Claude-mode demo_check, llm_smoke and `eval_run.py --mode model` were NOT run here** (there is no key in this VM); a separate local step has to run them.

## Results

| # | Step | Result |
|---|---|---|
| 1 | Diff scope (`--stat`) | 11 files. 10 are in the allowed list. `.gitignore` (+4 lines, ignores `docs/eval/*` except README) is outside it: see finding 4. No edits to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/demo-script.md, scripts/*smoke*, scripts/demo_check.py, tests/golden/**, app/** |
| 2a | Full no-key pytest | **FAIL: 2 failed, 4169 passed** (174.7 s). Failing: `tests/test_eval_run.py::test_the_whole_golden_set_is_green_in_simulated_mode`, `tests/test_eval_run.py::test_the_script_runs_in_simulated_mode_with_no_key_and_writes_json_and_markdown`. No ui_smoke/Chrome failures |
| 2b | tests/test_hygiene.py alone | PASS, 35 passed |
| 3 | Simulated demo_check on 127.0.0.1:4651, temp DB, throwaway code | PASS, 15/15 (server stopped afterwards) |
| 3b | `scripts/eval_run.py` (simulated, whole golden set) | **FAIL, exit 1**: 66 conversations, 140 owner turns, 49 failures: `labels` 48 (all `allowed_figures` vs `@seed`), `grounding` 1 (`dealer-quoted-less-english` turn 1, `₹560` "claims") |
| 4a | New tests on a `git archive origin/rr-c02-golden-set` copy | All 3 files fail on base (ModuleNotFoundError: `eval` / `eval_run`, the modules are new). On the branch: 95 of 97 pass (see 2a) |
| 4b | New tests on the writer's pre-merge commit `cab3712` | 97/97 pass. Shows the red came in with the merge of parent `2d00bda` |
| 4c | Adversarial inputs (engine path for opt-out, record path for all checks; 30 record probes, 8 engine sequences) | Most broken inputs caught. False positive on `START?`, plus several false negatives: findings 3 and 5 |
| 5 | `git merge-tree --write-tree origin/main HEAD` (main @ b9be754) | Clean, no conflicts (tree 05feef5) |

## Findings

1. **Blocking: the eval runner is red on the golden set in simulated mode (the ticket's main acceptance line).** The parent's latest commit (2d00bda) added the `"@seed"` token to `allowed_figures`. `tests/golden/runner.py:run_case` turns it into the seed's amounts (`driver.seed_amounts`, lines 281 and 307-308) before calling `check_turn`. `tests/eval/checks.py:check_labels` passes the raw labels straight to `runner.check_turn`, so every amount fails against the literal list `['@seed']`: 48 failures across 26 conversations. The writer merged 2d00bda into the branch (299361e) and pushed without re-running: the same tests pass on the pre-merge commit cab3712. Fix in eval_run/checks: resolve `@seed` the way the golden runner does, or reuse that code.
2. **Blocking: the grounding check fails a correct reply.** `dealer-quoted-less-english` turn 1, simulated reply "HDFC ERGO is ₹15,508 … That is ₹560 more than the lowest premium". 15,508 − 14,948 = 560, and the tool result has `difference_vs_lowest: 560`. `check_grounding` fails a reply whenever `verdict.misused` is non-empty, but it runs on the *rendered* text. The golden runner (`_grounding_failures`, runner.py:242-256) says this comparison cannot work on rendered text, because it needs the draft's `{{…}}` references, and the product already checks it before rendering. The verdict is the same with the message's own ledger and with the conversation's ledger. The claims check came in with the parent merge (`app/ai/claims.py`). Either apply `misused` only where the draft is available, or line it up with the golden runner (unsupported + banned) and record the gap. Do not mark the case as expected. If the orchestrator thinks this is a real product bug in `grounding.verify`/`claims.resolve`, it belongs in a separate ticket.
3. **Opt-out check copies the product's STOP/START rules and gets them wrong.** `check_opt_out` strips non-letters itself and does not call `app.engine.consent.is_opt_out` / `is_opt_in`. On the real engine path:
   - `STOP`, then `START?`: the product correctly keeps the owner opted out (`is_opt_in` docstring: a question is not START). Eval reports "START was typed and the owner is still opted out", which is a false failure.
   - `stop please` and `please stop messaging me` opt out in the product (a clear instruction). Without a `consent_after` label, eval fails them with "consent changed on a message that was not STOP or START".

   No golden turn hits these today, but the check fails correct behaviour. It should reuse the consent functions (the ticket says to reuse code).
4. **Out-of-scope file: `.gitignore`.** It is not in "Files you may change". The new lines ignore `docs/eval/*`, so the ticket's `docs/eval/<date>-<sha>.md` output can never be committed by accident, but it also cannot be committed on purpose without `-f`. That may be intended, but the writer has to justify it or drop it. Minor.
5. **False negatives found by the adversarial probes (should-fix, not blocking on their own):**
   - opt_out: an opted-out owner is supposedly "answered only by the fixed notice", but a plain-text message with a payment URL, or a `template` reminder text, passes. Only the kinds `list`/`link_button`/`button` and the assistant's replies are checked.
   - hygiene: a mobile number with a space (`98765 43210`), a `0` prefix (`098765-43210`), a lowercase title (`dr. kapoor`) and an untitled full name all pass.
   - options_wording: "prices right below" with no card passes (the literal "just below" and the product's `CARD_BELOW` are caught).
   - forbidden_phrases: a doubled space (`last  chance`) gets past the plain substring match.
6. **Coverage gap compared with the golden runner.** `eval_run.run_case` ignores the `expect` block of action turns (the golden runner checks it in `_expect_failures`; 2 golden action turns have one). It also has no `StopIteration`/`IndexError` guard for a tap with no Choose row, so a missing row crashes the run instead of being reported as a failure. Minor.

Checked and OK: the `r1` first-contact filter (only the four engine lines, only from `due`/`reminded`, tested; R-1 is not loosened); r1 and hygiene call `llm_smoke` functions and do not copy them; llm_smoke and demo_check are unchanged; reports hold no reply text; negative tests exist for every check; the pricing table is one dated table marked "list-price assumption"; the reminder probe is refused with "Opted out".

## Doc lines for the orchestrator

- RR-88 gate r1 FAILED: eval_run is red in simulated mode after the merge of rr-c02-golden-set 2d00bda (`@seed` not resolved in `check_labels`: 48 failures; claims `misused` on rendered text: 1 false failure in `dealer-quoted-less-english`). Green on the pre-merge commit cab3712.
- Claude-mode demo_check, llm_smoke and `eval_run.py --mode model` (≤10 turns) still have to run in the separate local step with a key.
