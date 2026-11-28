GATE PASSED

# Cloud gate: RR-87 [C-02] golden set, branch `rr-c02-golden-set`, round 4

Head judged: `1d3140d` (the diff is `origin/main...HEAD`). Fix commit for this round: `1d3140d`. It touches `tests/golden/runner.py`, `tests/golden/README.md` and `tests/test_golden_set.py`, all inside the allowed list.

Claude-mode demo_check and llm_smoke were **not** run here, because this VM has no Anthropic key. A separate local step runs them.

## Results

| # | Check | Result |
|---|-------|--------|
| 1 | Scope (`git diff origin/main...HEAD --stat`) | 13 files, all under `tests/golden/**` or `tests/test_golden_set.py`. No edits to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/demo-script.md, scripts/*smoke*, scripts/demo_check.py or docs/KNOWN_ISSUES.md. Nothing out of scope. |
| 2a | Finding 1 probe over HTTP (simulated, fresh DB, `@seed`): `how much is third party?` | PASS. Rohan gets ₹4,031 and Ananya gets ₹9,318, with no failures. I also tried the Hinglish form `third party ka kitna lagega?` and `compare comprehensive vs third party price` for both owners, again with no failures. With an explicit list (`["₹14,948"]`) the same turn still fails, as it should. |
| 2b | Finding 1: the four real-model-style replies plus the third-party reply, checked against Rohan's `seed_ledger` | PASS. All five return `[]` from `amounts_outside_seed` (₹730, ₹86, ₹13,429 and ₹1,25,000 are now accepted). |
| 2c | Made-up amounts still fail `@seed` | PASS. I tried 12 forms, and each one was flagged: ₹12,345 as `₹`, `Rs`, `Rs. …/-`, `₹ ` with a space, `INR`, and `… rupees`; ₹1.2 lakh; ₹731 (an off-by-one difference); ₹99,999 next to a real ₹14,948; ₹500 cashback; a ₹1,000 discount; and ₹14,947. |
| 2d | How loose `@seed` is | 9 of 300 random amounts between ₹100 and ₹20,000 pass on Rohan's seed (about 3%). That is tight enough for an eval label. |
| 2e | Fails closed | `@seed` together with an explicit extra (`["@seed","₹12,345"]`) allows ₹12,345. `check_turn` called with `@seed` but no ledger rejects every amount. |
| 2f | Existing guards still green | `test_a_wrong_allowed_figure_list_still_fails` and `test_a_figure_that_is_not_allowed_is_caught` both pass. |
| 3 | Tests touched or importing a changed module (`tests/test_golden_set.py`), plus `tests/test_hygiene.py` | 148 passed. `tests/test_rr83_prompt_files.py` uses the word "golden" but does not import tests/golden; it passes on its own (12 passed). |
| 4 | Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 … pytest -q -p no:cacheprovider`) | 4235 passed in 159 s, with 0 failures. The real-Chrome ui_smoke tests passed too. |
| 5 | Hygiene covers tests/golden/** | Yes. `iter_files` walks the whole repository with `ROOT.rglob("*")`, and test_hygiene passes. |
| 6 | Simulated demo_check (127.0.0.1:4651, temp DB, throwaway code) | 15/15 passed in 0.3 s. The server was stopped and the temp DB removed. |
| 7 | New tests fail without the fix | I ran the branch's `tests/test_golden_set.py` against a `git archive affc568` copy, which has the pre-fix runner. 7 tests failed: the 5 `test_a_reply_the_product_grounds_passes_seed` cases, `test_a_made_up_amount_still_fails_seed` (ImportError) and `test_third_party_question_passes_seed_through_the_simulated_assistant`. The other 5 selected tests passed. On a `git archive origin/main` copy the golden suite does not exist, so it cannot run there; with the branch's tests/golden copied over the main app code, 113 passed. The golden set is test-only, so this result is expected. |
| 8 | Merge-readiness (`git merge-tree --write-tree origin/main HEAD`) | Clean, with no conflicts (tree `0ae2ccd`). |

## Findings

None.

Observation, not a finding: `@seed` counts only `verify(...).unsupported`, not `misused`. So the rendered text "SBI General's premium is ₹10,579" passes `@seed`, although ₹10,579 is HDFC ERGO's own-damage line and `verify` lists it in `misused`. This matches the round-3 prescription, and the README and `_grounding_failures` document why: the field-by-field check needs the draft's `{{…}}` references, which the product checks before it renders. If the real-model run (`simulated=False`) ever records drafts, checking `misused` on those drafts would tighten the label.

## Doc lines for the orchestrator

- RR-87 gate round 4 passed. `@seed` is now decided with `grounding.verify` on a seed ledger that covers every `COVER_TYPES` value, today's add-ons, no add-ons and each add-on dropped. Differences, sums of breakdown lines and the insured value against last year are grounded as the product grounds them.
- Claude-mode demo_check and llm_smoke for `rr-c02-golden-set` still need the separate local step, which has the key.
