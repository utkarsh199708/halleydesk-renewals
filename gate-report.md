GATE PASSED

# Gate RR-10 `rr-10-known-issues`, round 3

Judged: `origin/rr-10-known-issues` at `f8de9f0`, diff `origin/main...HEAD` (merge base = origin/main `97daf13`).
Fix commits since round 2: `02e8283` (failing tests), `539a68a` (policy-end rule narrowed, NCB before claims, end date first), `f8de9f0` (add-on cover "end" questions; STEP 1 table in the test docstring).

Claude-mode demo_check and llm_smoke were **not** run here: this VM has no Anthropic key. The orchestrator's separate local key step runs them.

## Results

| Check | Result |
|---|---|
| Files changed vs origin/main | `app/ai/simulated.py`, `tests/test_rr10_simulated_plain.py`, `tests/test_rr10_payment_handoff.py` (new), `tests/golden/offscript_trust.json` (−3 lines, from round 1). Fix commits touched only `app/ai/simulated.py` and `tests/test_rr10_simulated_plain.py`, both in scope. No edits to test_hygiene.py, hygiene_hashes.json, docs/*, scripts/*smoke*, scripts/demo_check.py |
| Round 2 finding 1 (POLICY_END over-match) | FIXED. All 6 phrasings re-probed over HTTP: none gets the lapse note. "Is zero dep cover valid for glass?" and "Is the engine protect cover valid in floods?" get the term note. "Is my insurance valid in Nepal?", "how long is the policy valid?", "Is my policy still active? I sold the car" and "when does the roadside cover end" are a plain miss, the same as on base. Pinned by `test_a_question_about_what_a_cover_is_valid_for_is_not_read_as_the_policy_end` (7 cases) |
| Round 2 finding 2 (CLAIM_HOW catches NCB) | FIXED. "How does the no claim bonus work?", "how do I keep my no claim bonus" and "how will a claim affect my ncb" all get the NCB note. Pinned by `test_a_question_about_the_no_claim_bonus_gets_the_ncb_note` (3 cases) |
| Round 2 finding 3 (nit, lapse sentence first) | FIXED. "When does my policy end?" and "Is my policy still active?" now open with "Your policy ends on 25 Dec 2026." and the lapse sentence comes after. Pinned by `test_the_end_date_comes_first_in_the_answer_about_the_policy_end` |
| Round 2 finding 4 (process) | RESOLVED. The fix commits are on the branch |
| Full no-key pytest (`env -u ANTHROPIC_API_KEY`) | **6500 passed**, 0 failed, in 227 s. The real-Chrome ui_smoke tests passed here too |
| tests/test_hygiene.py on its own | 35 passed |
| Simulated demo_check (127.0.0.1:4651, temp DB, throwaway code) | **15/15 passed**. Server stopped afterwards (no `run.py` left running) |
| New tests on a `git archive origin/main` copy | `test_rr10_simulated_plain.py`: 23 failed, 11 passed. The 11 that pass on base are the expected ones: the regression cases (NOT_THE_POLICY_END, unclear text, out of scope), which are a miss on base. `test_rr10_payment_handoff.py` passes on base, as expected: it pins an item that was already fixed |
| Adversarial probes (29 inputs over HTTP) | No lapse note for add-on or cover-validity questions. NCB variants ("How do I claim my no claim bonus?", "how many claims can I make and keep my no-claim bonus", "Does my no claim bonus go if I sell the car?") get the NCB note. Real claim questions still get the "a person can answer" reply. Nothing hands over, and `handled_by` stays `assistant` everywhere. Two nits are listed below |
| Merge readiness `git merge-tree --write-tree origin/main HEAD` | Clean (tree `e466c4f`), no conflicts |
| Out-of-scope additions | None. The STEP 1 table was added as a test docstring, which is fine |

## Findings

No blocking or should-fix findings. Nits and observations only; none blocks the merge:

1. **nit: POLICY_END still matches a few questions that are not about the policy ending.** It needs "my/the policy|insurance" followed by "end".
   - "When does my insurance claim end?" gets the end-date and lapse reply. CLAIM_HOW needs how/where, so it does not catch this one.
   - "when does the policy renewal offer end" gets the same reply.
   - "When does the cover under my policy end for the engine?" gets the same reply. On base all three were a miss.
   - The reply is factual and nothing changes, so this is low impact. If wanted, the fix is to skip POLICY_END when "claim" or "offer" appears.
2. **observation: `tests/golden/offscript_trust.json`.** The round-1 commit removed `model_only: ["must_mention"]` from one case, so simulated mode must now mention "20%" as well. This tightens the check rather than weakening it, and it is an existing pin of the old behaviour, which the task allowed. Listing it for the record.
3. **observation (pre-existing, not this branch):** "how do I transfer my ncb to a new car" gets the out-of-scope reply on both base and branch.
4. **observation carried over:** KNOWN_ISSUES item 20 (an expired pay link cannot be restarted from the chat) is unchanged. The writer's docstring records it as staying with a person by decision (e9ee5f0, PRD review decision 11). The orchestrator should confirm that "expired hold restart" in RR-10 means RR-13's quote-hold re-pricing.

## Doc lines for the orchestrator (docs/KNOWN_ISSUES.md, not edited here)

- Item 12 (simulated "didn't follow" on plain questions): mark it fixed by RR-10. These no longer count as a miss in simulated mode:
  - the premium in the owner's own words,
  - when the owner's own policy ends,
  - yes/no questions on known terms,
  - NCB questions,
  - how to claim (a person can answer; nobody is brought in),
  - when the policy comes.

  Unclear text is still a miss, and two misses in a row still hand over.
- The items for the payment event while a person holds the chat, the phone keeping the old chat after a reset, and the timing strip jump: mark them fixed (rr-24-payment-handoff, rr-24-reset-chat, rr-24-timing-strip), if not already done.
- Item 20: unchanged, pending the orchestrator's confirmation in observation 4.
