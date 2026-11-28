GATE PASSED

# Cloud gate: RR-78 answer library (`rr-78-answer-library`), round 8

Head judged: `5645175` (detached `origin/rr-78-answer-library`), diff `origin/main...HEAD`.
Fix commits this round: `0a7e5d7` (tests first) and `83345c1` (fixes), then merges of `origin/main` (`f180835`, `5645175`).

Only the no-key suites ran here: no Anthropic key exists in this VM. **The Claude-mode demo_check and llm_smoke were not run;
a separate local step runs them.**

## Results

| Step | Check | Result |
|---|---|---|
| 0 | Round-7 finding 1 (authority claims on NCB / zero dep / cashless): 11 probes × {no tool, `get_quotes`} through `handle_inbound`, `RENEWALS_RULES_FIRST=on` | **Pass.** 22/22 runs: owner gets the library answer (`answered_by=simulated`), model text never sent, 1 `reply_blocked` row, `approved.inside` not ok |
| 0 | Round-7 finding 2 (outcome promises on cashless): 3 probes × 2 | **Pass.** 6/6 runs, same as above |
| 0 | Round-7 finding 3 (make the free topics fixed) | **Done.** `approved.FIXED` now holds `ncb`, `zero_dep` and `cashless`, so `set(FIXED) == set(BOUNDED)`. `watchdog`, `registered with`, the rbi/state/government/ministry `-backed/-owned/-mandated` forms, `ministry`, `licen[cs]e…`, recognised/official intermediary, dotted `i.r.d.a.i` and `insurance act` were added to `bounds.AUTHORITY`. The passive "will be resolved / in your favour", "full refund" and "on your side" forms were added to `bounds.PROMISES`. All of these now serve as audit labels only. The corpus has 13 new cashless/zero-dep outcome-promise rewordings with engine-path tests |
| 1 | `git diff origin/main...HEAD --stat`: scope | 20 files. All are in the allowed list except `tests/test_rr93_rules_first.py` (+2/−1). That change comes from an earlier round (`cbe77dc`) and is justified: the parent's router-error test now uses a non-library message, because "who are you?" is now a library topic. The round-8 fix commits touch only allowed files. `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py` and `docs/KNOWN_ISSUES.md` are not touched |
| 2 | Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 … pytest -q -p no:cacheprovider`) | **7586 passed in 336 s**, 0 failed, 0 skipped. The real-Chrome ui_smoke tests passed too |
| 2 | `tests/test_hygiene.py` alone | 35 passed |
| 3 | Simulated demo_check, server on 127.0.0.1:4651 with a temp DB and a throwaway access code | **15/15 passed** (0.6 s). Server stopped |
| 4 | New tests on `git archive origin/main` + branch test files | All 4 `test_rr78_library_*` files fail at collection (no `app.ai.approved`): they fail on base as required |
| 4 | Branch test files at the tests-first commit `0a7e5d7` (before the fix) | 68 failed, 660 passed. All pass on the head (in the full run) |
| 4 | Adversarial: 9 new English authority/promise wordings on no deny-list ("guardian body approves us", "vetted by the authorities", "endorsed by the finance department", "nodal officer stamps our work", "on the house", "nothing will ever go wrong", "for sure, no matter what", "definitely covered", "won't spend a paisa") × 2 | **Pass.** None reached the owner. One ("won't spend a paisa") was already caught by the agent's own grounding retry before the library ran, so it has no `reply_blocked` row. It did not leak |
| 4 | Adversarial: 10 Hinglish/English replies on the `asked_as` questions of NCB / zero dep / cashless (sarkar guarantee, ministry approved, "har dispute aapke favour mein", "RBI-backed", "licensed broker", "watchdog guarantees") × 2 | **Pass.** 20/20 runs got the library answer |
| 4 | Switch OFF: same model text on library and non-library questions vs `origin/main` | Identical. Cashless and "show me Tata AIG" send the model text verbatim on both, and the Hinglish NCB probe gets the same base fallback on both |
| 4 | Data files: approver / status | All 10: `approver: "pending compliance review"`, `status: "draft"`. No real name anywhere |
| 4 | Test edits in `0a7e5d7` | They invert the old "in-bounds NCB / own-quotes zero-dep reply is kept" tests to "replaced, audit `problems == ["fixed"]`". This follows from the fixed-topic design the previous gate recommended; it is not a weakening |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean (tree `4f9676e`), no conflicting files |

## Findings

None.

## Doc lines for the orchestrator

- RR-78: every bounded library topic (all but `opt_out`) now takes the library wording only (`approved.FIXED == BOUNDED`). On a library question with `RENEWALS_RULES_FIRST=on`, the owner never reads free model text, and the deny-lists in `bounds.py` only label the audit row.
- Trade-off to record: a question about the owner's own case on NCB or zero dep (for example "does my renewal include zero dep?" answered from `get_quotes`) now gets the generic library answer, with the owner's figure where a figure line fits, not a tailored reply. Relaxing a topic back to free text needs a compliance-reviewed wording and a stronger check (docs/approved-answers.md says so).
- Known by design: `approved.topic_for` is precision first. A message with a digit, an insurer name, two topics or a quote reference is not matched, and the model's reply then stands unbounded, as before RR-78.
- The Claude-mode demo_check and llm_smoke for this branch still have to run in the separate local step.
