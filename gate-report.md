GATE FAILED

# RR-88 [C-03] eval checks: cloud gate, round 3

Branch `rr-88-eval-checks` at `1d71a0e`, diff judged: `git diff origin/rr-c02-golden-set...HEAD` (base `rr-c02-golden-set` at `1d3140d`).
Opus, high effort, no key in this VM. **Claude-mode demo_check and llm_smoke were NOT run here**: the separate local step runs them.

## Results

| Step | Result |
|---|---|
| 1. Scope (`--stat`) | PASS. 10 files, all on the writer's list (`scripts/eval_run.py`, `tests/eval/**`, `docs/eval/README.md`, `tests/test_eval_{checks,report,run}.py`). No edit to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `app/**`, `tests/golden/**`. Fix commit `9155db7` touches only `docs/eval/README.md`, `tests/eval/checks.py`, `tests/test_eval_checks.py`, `tests/test_eval_run.py`. |
| Previous finding 1 (options_wording, comparisons) | FIXED. The 3 sentences, plus "SBI General is ₹560 below the dealer's quote", "The quotes are all below ₹16,000" and "Both options are below the renewal price", all pass. The pointing forms still fail with no card: "just below", "see below", "right below", "shown below", "The options are listed below", "The card below…", "Neeche list…". The 3 sentences are pinned as passing in `tests/test_eval_checks.py:333-335`. |
| Previous finding 2 (misused on rendered text in model mode) | FIXED. Probed through `run_case(..., mode="model")`: the dealer-quoted-less-english simulated fallback reply now has no grounding failure. The same reply re-labelled `answered_by="model"` still fails `claims`, so the full `verify` rule still applies to text the model wrote (not loosened). Every `answered_by="simulated"` path in `app/ai/agent.py` (872, 902, 919, 939) produces simulated or fixed text, so choosing the rule by writer is sound. README corrected, and the product gap (`grounding.verify` and the plain "₹560 more than the lowest premium") is listed for a separate ticket. The optional last-draft check was not added; that is acceptable. |
| Previous finding 3 (opt_out / hygiene / forbidden gaps) | FIXED for every listed probe. opt_out: "SBI General is ₹14,948. Reply START…", "Rs 14948", "INR 14,948", "14,948 rupees", `pay.example.in/abc`, `bit.ly/x1`, `pay.example.co.uk/a` all fail. hygiene: `ms. priya`, `MS Priya`, `sir Kapoor`, `Mister Kapoor`, `98765.43210`, `(98765) 43210` all fail. forbidden: zero-width space, `last - chance`, em dash, soft hyphen, NBSP, word joiner all fail. "the last chancellor" substring limit is documented. **But see new finding 2** (phone regression). |
| 2. Full no-key pytest | **FAIL: 1 failed, 4399 passed** (262 s). Failing: `tests/test_eval_run.py::test_the_whole_golden_set_is_green_in_simulated_mode` (finding 1). It is deterministic: re-run alone it fails again, and it passes on `f6532d5`. The real-Chrome ui_smoke tests all passed in this VM. |
| 2b. `tests/test_hygiene.py` alone | PASS, 35 passed (branch). Also 35 passed on the tree merged with `origin/main`. |
| 2c. `scripts/eval_run.py --mode simulated` (all cases) | **FAIL**: `labels` 109 passed, 2 failed. Every other check PASS. The exit code is 1 on FAIL and 0 on PASS (checked). |
| 3. Simulated demo_check (127.0.0.1:4651, temp DB, throwaway code) | PASS 15/15. Server stopped; port closed afterwards. |
| 4. New tests vs base | On a `git archive origin/rr-c02-golden-set` copy, the new test files fail at collection (`No module named 'eval'`). The round-3 tests run on the round-2 tree (`52a18c3`) fail on every previous finding: options_wording comparisons, simulated fallback grounding, opted-out amount and bare address, titles and phone shapes, hidden characters. So they pin the fixes. |
| 4b. Adversarial probes | At least 3 per new rule, via the check functions and through `run_case` on the engine. Results are in findings 2 to 4. |
| 5. `git merge-tree --write-tree origin/main HEAD` | Clean, no conflicts (main is ahead only by `docs/sales/**`). |

## Findings

1. **Blocking: the eval is red on the golden set in simulated mode after the last merge of the parent branch.** The ticket's first acceptance item ("runs green … in simulated mode with no key") fails.
   - Merge `1d71a0e` brought in `1d3140d`, which changed the `@seed` contract on the parent:
     - `Driver.seed_amounts()` now returns only the literal amounts of the seed's tool results, without the derived differences.
     - `@seed` is now decided by `runner.check_turn(..., seed_ledger=driver.seed_ledger(owner))` through `grounding.verify`.
   - `scripts/eval_run.py:120-122` and `163-164` still call `driver.seed_amounts()` and paste that set into `allowed_figures` in place of `@seed`. So a derived figure the product grounds now fails `labels`:
     - `discount-ask` turn 1: `₹2,655` (the price without an add-on, a difference of two quotes).
     - `discount-after-claim-hinglish-mix` turn 1: `₹3,540`.
   - The golden runner's own tests pass on the same cases. The writer's own test `test_the_whole_golden_set_is_green_in_simulated_mode` caught it: green at `f6532d5`, red at `1d71a0e`. The full suite was evidently not re-run after the merge.
   - **Fix, inside `scripts/eval_run.py`:** build `seed = driver.seed_ledger(case["owner"])` and pass it as `seed_ledger=` to `runner.check_turn`. Leave `@seed` in the labels instead of expanding it, the way `tests/golden/runner.run_case` now does. Then re-run the full suite.

2. **Should-fix (new this round, a regression in the eval's own hygiene check): mobile numbers written in short groups now pass.**
   - The new group rule in `_is_mobile` (`tests/eval/checks.py:406-409`) rejects any group shorter than 3 digits. These now pass, and all of them failed on round 2 (`52a18c3`):
     - "Call 98 76 54 32 10"
     - "Call 98-76-54-32-10"
     - "Call 9 8 7 6 5 4 3 2 1 0"
   - The rule was added to stop "99.5 98.7 97.1" counting as a number. A narrower exclusion keeps both: skip numbers with a decimal point, or a group after a `.` that is 1 to 2 digits long.
   - Add the three shapes above as negative cases in `tests/test_eval_checks.py`.

3. **Nit (not new: round-2 behaviour, model mode only): the titled-person rule fires on capitalised salutations.**
   - Each of these fails hygiene with "names a titled person":
     - "Sir aapka renewal ready hai"
     - "Madam ji, aapka quote"
     - "Thank you Sir Please pay today"
     - "Miss the date and the cover lapses" (`Miss` at the start of a sentence)
   - The product addresses owners as "Rohan ji", so this is unlikely, but a Hinglish model-mode sample could hit it and the eval would disagree with a correct reply.
   - Consider skipping a "name" that is a known Hindi or English function word (`aapka`, `ji`, `please`, `the`…), or requiring a capitalised name after a capitalised `Sir`/`Madam`/`Miss`.

4. **Nit (docs): bare "below" wording is no longer caught, and the README does not say so.**
   - These now pass with no card: "The prices are below.", "Your options are below:", "Below are your three quotes.", "I've listed them below.", "Prices are given below."
   - This matches the product's `CARD_BELOW` and what the round-2 gate asked for, so it is accepted.
   - The round-2 README listed "the prices are below" as a caught form. The README row for `options_wording` should name it as not caught, next to the comparison example.

## Doc lines for the orchestrator

- `KNOWN_ISSUES` candidate (separate ticket, product): `grounding.verify` marks the correct plain sentence "That is ₹560 more than the lowest premium" (tool result `difference_vs_lowest: 560`) as `misused`. A model draft written in plain text would be blocked the same way.
- The local step must still run Claude-mode demo_check (15/15) and `scripts/llm_smoke.py`, plus the `eval_run.py --mode model` sample of 10 turns or fewer. None of these were run here because there is no key.
- Once finding 1 is fixed, re-run the full no-key pytest. Any later merge of `rr-c02-golden-set` must be followed by a full re-run, because the parent can change the `@seed` contract under the eval.
