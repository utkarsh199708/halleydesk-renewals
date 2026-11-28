GATE FAILED

# Cloud gate: RR-87 [C-02] golden set, branch `rr-c02-golden-set`, round 2

Gated commit: `646d331` (branch head). Base: `origin/main` = `7f878ad`. Main has moved two PRs (#42, #43) since the branch's own merge of main (`b9ee3a9`). The merge with current main is clean (`git merge-tree` tree `0816989`), and every run below marked "merged" ran on that tree.

No Anthropic key exists in this VM. Every suite ran with `env -u ANTHROPIC_API_KEY`. **The Claude-mode demo_check and llm_smoke were NOT run here.** The separate local step must run them.

## Results

| Check | Result |
|---|---|
| Diff scope (`git diff origin/main...HEAD --stat`) | 12 files, all in `tests/golden/**` and `tests/test_golden_set.py`. No edits to app/, scripts/, docs/, tests/test_hygiene.py or tests/hygiene_hashes.json. |
| `tests/test_golden_set.py`, branch | 96 passed |
| `tests/test_golden_set.py`, merged with current main | 96 passed |
| `tests/test_golden_set.py` + `tests/golden/` copied onto a clean `origin/main` copy | 96 passed (test-only change, so it does not need to fail on base) |
| Full no-key pytest, merged tree | **4168 passed**, 0 failed, 180 s. The real-Chrome ui_smoke tests ran and passed. |
| `tests/test_hygiene.py` | 35 passed |
| Simulated demo_check (127.0.0.1:4651, temp DB, throwaway access code) | **15/15 passed**. Server stopped. |
| Mutation: `must_not_handoff` check disabled (`and False`) | caught: `test_the_checker_fails_must_not_handoff_and_consent_after` fails |
| Mutation: `consent_after` check disabled | caught: the same test fails |
| Merge-readiness (`git merge-tree --write-tree origin/main HEAD`) | clean, no conflicting files |

## Re-check of the round-1 findings

1. **Golden test fails after merging main: FIXED.** Re-ran the original probe (merge-tree, archive, pytest) on the current main: 96 passed. `dealer-quoted-less-english` passes, and its reply is the same `₹560 more than the lowest premium` text. The runner's re-check now fails only `unsupported` and `banned`, not `misused`. The README and the docstring explain why: the product checks the draft against its fields before it renders the reply. A planted `₹99,999` in a reply with tool results is still caught (`not grounded (figures)`).
2. **`claim-last-month-after-prices`: RESOLVED by removing the case** (`d63aaf7`). The README "Known simulated-assistant gaps" item 1 now names the gap. This is not the fix that was asked for; see finding 2 below.
3. **`two-misses-then-person`: FIXED.** The case is gone. Every remaining `must_handoff` turn matches a PRD trigger: loan closed, claim, change request, an ask for a person, the Something is wrong row, and the lapsed tap (PRD 4.9 / FR-6).
4. **Labels written from the simulated run: PARTLY FIXED.**
   - `expired-pay-link-complaint` is gone. `expired-pay-link-typed` advances 700000 s (more than the 7-day hold) and requires "expired". That matches the PRD 4.9 wording.
   - `scam-is-this-a-scam` now requires the partner, the dealer, "payment page", "OTP" and "call", which is PRD 4.6 line 212. "automated assistant" moved to the "are you a real person?" turn, which is PRD 4.6 line 222. Correct.
   - `allowed_figures` now uses `"@seed"`, built from the seed's tool results plus the add-on-drop differences. Ananya's ₹17,741 / ₹3,600 / ₹7,897 / ₹4,624 / ₹5,263 / ₹33,315 / ₹2,548 / ₹375 / ₹751 are now allowed (a test pins them). **It is still incomplete:** see finding 1 below.
5. **No self-tests for `must_not_handoff` / `consent_after`: FIXED.** Both mutants are now caught (table above). A `no_reply` planted test was added too.
6. **Real people's names as personas: FIXED.** The personas are now first name + placeholder surname. `PERSONA` rejects "Rahul Bose", "Harsh Vardhan", "Call 9876543210", "Rohan Mehta", double spaces and a trailing space. There are 16 personas, all of the form `<First> <Sample|Demo|…>`.
7. **Smaller issues: FIXED, apart from one edge case (finding 3 below).** An action turn with `labels` is rejected. A choose tap with no insurer, an empty insurer, or an insurer on a non-choose tap is rejected. A choose tap for an insurer not on the card, or with no card at all, now fails cleanly ("there is no Choose row for …") instead of crashing. Every `model_only` mark left (7, at the cap of 7) is proven needed by `test_every_model_only_label_really_fails_on_the_simulated_assistant`.

Nothing was added outside scope.

## Findings

1. **Important: `"@seed"` rejects grounded difference figures, so correct replies fail `allowed_figures`. This is the rest of round-1 finding 4c.** The README says `@seed` is "every amount in the tool results of the case's seed". The product also states the difference between two quotes (or against the lowest premium), and its own grounding accepts it. `Driver.seed_amounts` adds only the add-on-drop differences. I ran adversarial owner turns through the real HTTP path with labels `["@seed"]` (simulated assistant, fresh DB):
   - Ananya: `my dealer told me HDFC would be cheaper, why is it more here?` is the exact text of `dealer-quoted-less-english`, run on the other cast seed. Reply: "HDFC ERGO costs ₹1,186 less than ICICI Lombard … ₹33,315 against ₹34,501". Result: `allowed_figures: amounts ['₹1,186'] are not in the allowed list`.
   - Rohan: `dealer said ICICI is cheaper than this`. Reply: "… costs ₹487 less than ICICI Lombard: ₹15,508 against ₹15,995". Result: fails on `₹487`.
   - Rohan: `the showroom quoted 2000 less for Tata AIG`. Reply: "Tata AIG is ₹15,642 … That is ₹694 more than the lowest premium". Result: fails on `₹694`.
   - Ananya, same text: fails on `₹1,689` (₹33,642 − ₹31,953).

   In every one of these, the runner's own product-grounding re-check reported nothing. The product treats these figures as grounded, so the golden set gives a false failure. The current set passes only because each case's wording and seed happen to produce a difference already in the list (₹560 for Rohan). A real-model run, or a small wording change, will fail on correct replies. This is exactly the noise the set exists to avoid.

   Fix: build `@seed` the way the product decides it. Run `app.ai.grounding.verify` on the reply against a ledger of the seed's tool calls, and fail on its `unsupported`. Or add every pairwise premium difference within each `get_quotes` / `compare_quotes` result, and the difference against the current insurer, the lowest premium and last year. Add a planted test that one of the replies above passes `@seed`.
2. **Minor: two PRD rules were removed from the set instead of being kept as `model_only`.** Round 1 asked for the reason in the case title and the follow-up in the report. The writer deleted the new-claim case instead. The README gap item 2 shows the insured-value *question* case was also left out. The golden set exists to judge the real model (`run_case(..., simulated=False)`), and it now has no case for either rule:
   - a claim the record does not show must be handed to a person (PRD 4.6 / 4.8);
   - a policy-change question must not hand off (IDV variant).

   Recommended: restore both as cases. Mark the failing label `model_only` and give the reason in the title. Raise the `model_only` cap from 7 to 9 on purpose, as the cap's own message describes.
3. **Nit: `{"rules_only_ok": true, "model_only": []}` passes `validate_case`.** The README rule is "`rules_only_ok` and at least one more label". The `len(labels) < 2` check counts `model_only` as that label. Count only `CHECKABLE` labels.

## Follow-ups for the orchestrator (owner of `app/ai/simulated.py`; not part of this branch)

- On a seed that already has a claim (Ananya, March), the simulated assistant answers "I made another claim last month, please update my bonus" from the old record. PRD 4.6 / 4.8 say a person should be brought in.
- The simulated assistant hands off on "what if I change the insured value?", a question. PRD 4.6 / 4.8 say only a request hands off.
- The 7 remaining `model_only` marks are all simulated-wording gaps. They cover the cashless insurer names in Hinglish (`which-one-hinglish`, `hinglish-cashless-at-dealer`), "covered" / "held" after a choice (`chosen-quote-question-covered`, `chosen-quote-question-hinglish`), the No Claim Bonus wording (`claim-owner-asks-bonus`, `discount-after-claim-hinglish-mix`) and "payment" in `scam-safe-to-pay`.
- Claude-mode demo_check and llm_smoke still need the separate local run with a key.

## Doc lines to add

- logs/renewals/cost-reduction.md (C-02): "Golden set gate r2: 66 cases / 140 owner turns, JSON (no PyYAML). `@seed` allowed_figures must include grounded quote differences before C-07/C-08/C-12 rely on it."
