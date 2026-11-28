GATE FAILED

# Gate report: RR-10 `rr-10-known-issues`, round 2

Head `e33a889`; origin/main `97daf13`, which is an ancestor of the head. Diff judged: `git diff origin/main...HEAD`.
Run in a cloud VM with no Anthropic key. **Claude-mode demo_check and llm_smoke were NOT run here**; the orchestrator's local key step runs them.

**No fix round was pushed.** Since round 1 (`7e4438c`), the branch has only one new commit: `e33a889`, a plain merge of origin/main (17:41 UTC, before the r1 report at 17:48). `app/ai/simulated.py` and both new test files are the same as in round 1, apart from what main brought in. PR #75's body still says "fix round in progress (still draft)". Every round-1 finding still holds.

## Results

| # | Check | Result |
|---|-------|--------|
| 0 | Round-1 findings re-probed over HTTP (`/api/sim/conversations/{id}/inbound`, simulated assistant, quotes_shown) | **Findings 1, 2 and 3 all reproduce, word for word** (see below) |
| 1 | Files changed vs origin/main | `app/ai/simulated.py` (+39), `tests/test_rr10_simulated_plain.py` (new), `tests/test_rr10_payment_handoff.py` (new), `tests/golden/offscript_trust.json` (-3). Same as round 1, all inside the writer's list, and the golden edit is justified as before. There are no edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `docs/KNOWN_ISSUES.md`, `scripts/*smoke*` or `scripts/demo_check.py`. Nothing outside scope was added. |
| 2 | Targeted no-key pytest: the rr10 files, `test_hygiene.py`, `test_golden_set.py`, and every test file that names the simulated assistant or the golden file (47 files) | **4563 passed**, 0 failed (180 s) |
| 2a | Full no-key suite | Not run. The round-2 rule needs it only if a fix touched files outside the list (none was pushed) or from round 5 on. Round 1 ran it on `7e4438c`: 5717 passed. |
| 2b | `tests/test_hygiene.py` alone | 35 passed |
| 3 | Simulated demo_check, 127.0.0.1:4651, temp DB, throwaway code | **15/15 passed** (0.4 s). The server is stopped (`run.py` re-execs as `python -m app`, and that process was killed too) and the temp DB is removed. |
| 4a | New tests on base (`git archive origin/main` plus the branch's rr10 tests) | `test_rr10_simulated_plain.py`: 19 failed, 4 passed. The 4 that pass are the guard cases: an unclear message is still a miss and a second miss hands over, and the 2 out-of-scope cases. `test_rr10_payment_handoff.py`: passes, as expected for a regression test of item 23. |
| 4b | New tests on branch | all pass |
| 4c | Adversarial probes, branch vs base (18 messages) | 1 new false positive that is another case of finding 1: "when does the roadside cover end" gets the lapse note (base: a miss). "where do I claim my NCB discount?", "how much NCB can I claim?", "Is the cover active for my new car?" and "Will I get a refund?" get the same reply on branch and base. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean (tree `87e67c0`), and the branch already contains origin/main. |
| - | Claude-mode demo_check / llm_smoke | Not run (no key in this VM); left to the local key step |

## Findings

1. **should-fix (round 1 #1, still open): POLICY_END reads "is this cover/insurance valid for X" as "when does my policy end" and answers with the lapse note** (`app/ai/simulated.py`, `POLICY_END`).
   - Re-probed on `e33a889`: "Is zero dep cover valid for glass?", "Is the engine protect cover valid in floods?", "Is my insurance valid in Nepal?", "how long is the policy valid?" and "Is my policy still active? I sold the car".
   - Each gets "A lapsed policy has ended without renewal, so the car is not insured. ... Your policy ends on 25 Dec 2026. ..." and stays `handled_by=assistant`.
   - New case: "when does the roadside cover end" gets the same reply (on base it is a miss). The pattern `\bwhen\b...\b(policy|insurance|cover)\b...\bend\b` matches add-on cover names.
   - Fix direction (unchanged): limit the rule to questions about the owner's own policy ending. Leave "cover/insurance valid for/in ..." and add-on "X cover" as a miss, or send them to the term note when a KB term is named. Add negative tests for all of the phrasings above.
2. **should-fix (round 1 #2, still open): CLAIM_HOW catches No Claim Bonus questions and says "That is outside what I can answer"** (`CLAIM_HOW`, pattern `\b(how|where)\b[^.?!]*\bclaims?\b`).
   - Re-probed: "How does the no claim bonus work?", "how do I keep my no claim bonus" and "how will a claim affect my ncb".
   - Each gets the "outside what I can answer in this renewal chat ... A person ... can answer it" reply, although the NCB note exists.
   - Fix direction (unchanged): skip CLAIM_HOW when the claim word is part of "no claim bonus"/NCB, or check `kb.resolve` for `ncb` first. Add negative tests.
3. **nit (round 1 #3, still open): "When does my policy end?" / "Is my policy still active?" before payment open with "A lapsed policy has ended without renewal, so the car is not insured."**
   - The end date comes after that sentence. The wording is pinned by `test_when_the_policy_ends_gets_the_end_date`.
   - It is the orchestrator's call whether to allow `render.status`-style wording or to put the end-date sentence first.
4. **process: no fix commits for round 2.** This gate ran before the writer pushed fixes for findings 1 and 2 (PR #75: "fix round in progress"). Re-gate once the fix commits are on `rr-10-known-issues`.

Observations carried over from round 1 (no action from this branch): the writer's STEP 1 table (STILL OPEN / ALREADY FIXED for each of the six items) is still not in the branch or in PR #75's body. KNOWN_ISSUES item 20 (an expired pay link cannot be restarted from the chat) is unchanged; the orchestrator should confirm that "expired hold restart" refers to RR-13's quote-hold re-pricing.

## Doc lines for the orchestrator

None from this round. docs/KNOWN_ISSUES.md item 12 should not be marked closed until findings 1 and 2 are fixed.
