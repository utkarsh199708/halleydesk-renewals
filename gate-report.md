GATE FAILED

# Cloud gate: RR-87 [C-02] golden set, branch `rr-c02-golden-set`, round 3

Judged at `6b0b84f` (diff `origin/main...HEAD`, merge base `17aea88`; origin/main is `6dfafa3`). This was a read-only checkout and no product code or tests were edited. Claude-mode demo_check and llm_smoke were **not** run here because this VM has no key. A separate local step runs them.

## Results

| Step | Result |
|---|---|
| 1. Diff scope | 13 files, all under `tests/golden/**` plus `tests/test_golden_set.py`. No edits to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/demo-script.md, scripts/*smoke*, scripts/demo_check.py or docs/KNOWN_ISSUES.md. The fix commit touched only README, loader.py, runner.py, test_golden_set.py and a new `offscript_gaps.json`, all in scope. JSON is used instead of YAML because PyYAML is not in requirements*.txt, which is justified. |
| Round-2 finding 1 (`@seed` rejected quote differences) | **Fixed as stated.** All 4 original probes (Ananya/HDFC, Rohan/ICICI, Rohan and Ananya/"showroom quoted 2000 less for Tata AIG") now pass `@seed` over HTTP on a fresh DB. A new parametrized test covers them. The same family is **not** fully closed: see finding 1 below. |
| Round-2 finding 2 (two PRD rules removed) | **Fixed.** `claim-not-in-the-record-needs-a-person` (must_handoff, model_only) and `policy-change-question-insured-value` (must_not_handoff, model_only) were restored, with the reason in the title. The cap was raised from 7 to 9 on purpose. With `simulated=True` both pass (1 label skipped each). With `simulated=False` each fails on exactly its model_only label and nothing else. The labels match PRD line 207 / FR-24 (a claim the record does not show goes to a person) and the ticket's "policy-change *questions* must not hand off". |
| Round-2 finding 3 (`model_only` counted as a label) | **Fixed.** `{"rules_only_ok": true, "model_only": []}`, `{"rules_only_ok": true}` and `model_only:["rules_only_ok"]` are each rejected. A valid turn with `max_chars` passes. The check now counts only `CHECKABLE`. |
| New tests fail before the fix | On a `git archive origin/main` copy, `tests/test_golden_set.py` errors at collection (no `golden` package). On a `git archive 3cc0d56` (round-2) copy with the new test file overlaid, 6 of 7 selected tests fail: the 4 `@seed` difference cases, the model_only-only label count, and the two-known-gaps case. The cap test passes there. On the branch all pass. |
| 2. Full no-key pytest | `env -u ANTHROPIC_API_KEY nice -n 10 pytest -q -p no:cacheprovider`: **4194 passed** in 125 s. Nothing failed or was skipped, and the real-Chrome ui_smoke tests passed too. |
| 2b. tests/test_hygiene.py alone | **35 passed**. It scans every file under the repo root, so `tests/golden/**` is covered. |
| 3. Simulated demo_check (127.0.0.1:4651, temp DB, throwaway code) | **15/15 passed**. The server was stopped afterwards; its child `python -m app` was killed and healthz returns 000. |
| 4. Adversarial probes | 20 owner texts × 2 cast seeds through the real HTTP path with `["@seed"]`, plus 7 hand-written real-model-style replies checked with `app.ai.grounding.verify` against the seed's own ledger. **Product-grounded figures are still rejected by `@seed`** (finding 1). |
| 5. `git merge-tree --write-tree origin/main HEAD` | Clean, no conflicts (tree `be54ea5`). |

## Findings

1. **Important: `@seed` still fails grounded figures, so correct replies fail `allowed_figures`. This is the rest of round-1 4c and round-2 finding 1.** The fix added pairwise premium differences inside each `get_quotes` table. That closes the four planted texts, but `Driver.seed_amounts` is still a hand-built approximation of what the product grounds, and it misses whole classes the product accepts. The ticket defines allowed_figures as "from tool results for that seed", and the README defines `@seed` as "every amount in the tool results of the case's seed". The misses:
   - **Through the simulated assistant over HTTP (fresh DB):** the owner text `how much is third party?` gets the reply "Third-party-only cover is ₹4,031 with every insurer that answered…" for Rohan, and ₹9,318 for Ananya. The result is `allowed_figures: amounts ['₹4,031'] are not in the allowed list`, while the runner's own grounding re-check (`_grounding_failures`) reports nothing. The cause: `seed_amounts` never calls `get_quotes` with `cover_type` (`third_party`, `own_damage`), although that parameter is part of the tool schema. This is a policy-change *question*, a coverage area the ticket names.
   - **Real-model-style replies, Rohan's seed:** each was checked with `verify(reply, build_ledger(<the same calls seed_amounts makes>))`. For every one, `unsupported` and `misused` were empty, yet `@seed` rejects it:
     - "HDFC ERGO's own damage part is ₹10,579 against SBI General's ₹9,849: ₹730 more." `@seed` rejects ₹730. The product grounds this as the same breakdown line for two insurers.
     - "HDFC ERGO's GST is ₹2,366 and SBI General's is ₹2,280, ₹86 apart." `@seed` rejects ₹86, the same class.
     - "With HDFC ERGO, own damage of ₹10,579 and add-ons of ₹2,850 come to ₹13,429 before the bonus." `@seed` rejects ₹13,429, which is a sum of two lines of one breakdown.
     - "Your insured value is ₹1,25,000 lower than last year: ₹7,50,000 against ₹8,75,000." `@seed` rejects ₹1,25,000, the insured value today against last year.

   Failing these turns does nothing to protect against regressions: it is noise from the eval itself. That noise lands on exactly the run the set exists for (`run_case(..., simulated=False)` on a real model, used to judge C-07, C-08 and C-12). Every new arithmetic class needs another patch to `seed_amounts`.

   **Fix:** stop listing figures by hand, and decide `@seed` the way the product does. Build the seed ledger from the read tools: the calls `seed_amounts` already makes, plus `get_quotes` for each `COVER_TYPES` value. For a `@seed` turn, an amount passes when it is in the explicit list, or when `verify(reply, seed_ledger)` does not list it in `unsupported`. Add planted tests: the five replies above pass `@seed`, and a reply with a made-up amount such as ₹12,345 still fails (the existing `test_a_wrong_allowed_figure_list_still_fails` and `test_a_figure_that_is_not_allowed_is_caught` must stay green).

## Doc lines for the orchestrator

- RR-87 gate r3: round-2 findings 1–3 fixed as stated. The full no-key suite (4194), hygiene (35) and simulated demo_check (15/15) pass, and the branch merges clean into main. One Important finding remains: `@seed` still rejects amounts the product grounds (other cover types, same breakdown line across insurers, breakdown sums, insured-value change). The recommended fix is to use `app.ai.grounding.verify` on a seed ledger instead of a hand-built list.
- Claude-mode demo_check and llm_smoke for RR-87 still need the separate local run, which needs a key.
- Known simulated-assistant gaps (tickets to open, already in tests/golden/README.md): (1) a claim the record does not show is answered from the old record instead of being handed to a person (PRD 4.8 row "I had a claim", FR-24); (2) the question "what if I change the insured value?" is handed off, but a policy-change question should be answered.
