GATE FAILED

# Gate report: RR-10 `rr-10-known-issues`, round 1

Head `7e4438c` (3 commits on merge-base `7e22b31`; origin/main is now `97daf13`). Diff judged: `git diff origin/main...HEAD`.
Run in a cloud VM with no Anthropic key. **Claude-mode demo_check and llm_smoke were NOT run here**; the orchestrator's local key step runs them.

## Results

| # | Check | Result |
|---|-------|--------|
| 1 | Files changed | `app/ai/simulated.py` (+39), `tests/test_rr10_simulated_plain.py` (new), `tests/test_rr10_payment_handoff.py` (new), `tests/golden/offscript_trust.json` (-3). All are inside the writer's list. The golden edit is justified: it removes the `model_only: ["must_mention"]` mark from the case `discount-after-claim-hinglish-mix`, turn 2 ("kya mera NCB chala gaya?"). With the old file restored on the branch, `tests/test_golden_set.py::test_every_model_only_label_really_fails_on_the_simulated_assistant` fails. The edit makes the check stricter, not weaker. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `docs/KNOWN_ISSUES.md`, `scripts/*smoke*` or `scripts/demo_check.py`. |
| 2 | Full no-key pytest (branch) | **5717 passed** in 368 s, 0 failed, 0 skipped (ui_smoke real-Chrome tests included and passing) |
| 2b | `tests/test_hygiene.py` alone | 35 passed |
| 3 | Simulated demo_check, 127.0.0.1:4651, temp DB, throwaway code | **15/15 passed** (0.8 s). Server stopped, temp DB removed |
| 4a | New tests on base code (`git archive` of merge-base `7e22b31` and of origin/main `97daf13`) | `test_rr10_simulated_plain.py`: 19 failed, 4 passed on both bases. The 4 that pass are the negative/guard cases: the unclear-text miss and handover, and the 2 out-of-scope cases. `test_rr10_payment_handoff.py`: passes on both bases, as expected for a regression test of item 23, which is already fixed. |
| 4b | New tests on branch | all pass |
| 4c | Adversarial probes over HTTP (`/api/sim/conversations/{id}/inbound`, simulated assistant), about 60 messages across due, quotes_shown, insurer_chosen, payment_pending, expired hold and issued, compared with base | 2 should-fix false positives (findings 1 and 2), 1 nit (finding 3). No new payment, choice, state change or handoff came from typed text. Change requests ("Can you cancel my policy?", "Can you change my IDV?", "...also please remove the bank's name") and person requests are still handed over before the new code runs. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean, no conflicting files (tree `87e67c0`). main has since changed `app/ai/simulated.py` (+225/-15, e.g. #38 rr-bug-sim-handoff). On the merged tree, the simulated, golden, eval, review-fix and sim-bug suites (11 files) gave **837 passed**, and the probes behave the same as on the branch. |
| - | Claude-mode demo_check / llm_smoke | Not run (no key in this VM); left to the local key step |

## Findings

1. **should-fix: the POLICY_END rule reads "is this cover/insurance valid for X" as "when does my policy end", and answers with the lapse note** (`app/ai/simulated.py`, `POLICY_END`, patterns `\b(policy|insurance|cover)\s+(is\s+)?(active|valid|in\s+force)\b` and `...\bstill\s+(active|valid|running|on)\b`).
   - Repro (quotes_shown, over HTTP): "Is zero dep cover valid for glass?", "Is the engine protect cover valid in floods?", "Is my insurance valid in Nepal?", "how long is the policy valid?".
   - Each now gets "A lapsed policy has ended without renewal, so the car is not insured. ... Your policy ends on 25 Dec 2026." On base each was a miss.
   - The answer is off-topic and starts with "the car is not insured". Because it counts as understood, a repeat never reaches a person, which the second miss would have done before.
   - Also: "Is my policy still active? I sold the car" gets the same note, and "sold the car" is ignored.
   - Fix direction: limit the rule to questions about the owner's own policy ending. Leave "cover/insurance valid for/in ..." as a miss, or route it to the term note when a KB term is named. Add negative tests for these phrasings.
2. **should-fix: the CLAIM_HOW rule catches No Claim Bonus questions and says "That is outside what I can answer"** (`CLAIM_HOW` pattern `\b(how|where)\b[^.?!]*\bclaims?\b`, which matches "no claim bonus").
   - Repro (quotes_shown): "How does the no claim bonus work?", "how do I keep my no claim bonus", "how will a claim affect my ncb".
   - Each now gets the "outside what I can answer ... A person can answer it" reply. Yet the NCB note exists, and the same assistant answers "will I lose my NCB?" with it ("A claim resets it to zero ...").
   - The owner is told an in-scope question cannot be answered. On base it was a miss that offered to explain terms.
   - "Where can I see my claims history?" also gets the claims reply. That one is acceptable.
   - Fix direction: skip CLAIM_HOW when the claim word is part of "no claim bonus"/NCB, or check `kb.resolve` for `ncb` first. Add negative tests.
3. **nit (wording): the answer to "When does my policy end?" / "Is my policy still active?" before payment starts with the general lapse note.**
   - The reply opens "A lapsed policy has ended without renewal, so the car is not insured." and the end date comes after it. This is pinned by `test_when_the_policy_ends_gets_the_end_date`.
   - It is true, but it reads alarming as the first line to an owner whose policy is active. It is a consequence of the "no new wording" constraint.
   - Optional: the orchestrator could allow `render.status`-style wording, or put the end-date sentence first.

Observations (no action needed from this branch):
- At payment_pending, "What is my premium?" gets the closed-card reply ("Choosing is done with a tap on the price card ..."). That is the same reply base gives to "show me the prices" in that state.
- After the hold has run out, the price questions get the expired-link card (RR-107 on main still holds).
- A term note at an expired hold still quotes the add-on price ("roadside assistance costs ₹600"). That is unchanged from base for "What is roadside assistance?".
- Hinglish forms of the new rules ("policy kab khatam hogi?", "claim kaise karu?") are not covered. They keep their base behaviour.
- The writer's STEP 1 table (STILL OPEN / ALREADY FIXED per item) is not in the branch or in PR #75's body, so the gate could not check it line by line.
  - The diff contains code for item 12 only (simulated "didn't follow") and a regression test for item 23 (payment during a handoff).
  - The other four items (expired hold restart, never-offered taps, phone keeps the old chat after reset, timing strip) got no code and no new test. The full suite passes.
  - An expired **pay link** still cannot be restarted from the chat, as KNOWN_ISSUES item 20 says: "To renew at today's prices a person from the team has to help". The orchestrator should confirm that the writer's "ALREADY FIXED" for that item refers to RR-13's quote-hold re-pricing and that item 20's text stays as written.
- The branch is behind main. It merges cleanly, and the merged tree passes the relevant suites. The writer should plain-merge origin/main when fixing findings 1 and 2.

## Doc lines for the orchestrator (docs/KNOWN_ISSUES.md, item 12), once findings 1 and 2 are fixed

- In item 12, add to "Understood, and never a miss":
  - since RR-10: "What is my premium?" (the prices and the card, or the closed-card reply once a link is open);
  - "When does my policy end?", "Is my policy still active?" (the end date; after issue, the new policy);
  - "When will I get my policy?" (the next step towards it);
  - a yes/no question about a term in the notes ("Is my no claim bonus kept?", "Is roadside assistance included?", "kya mera NCB chala gaya?");
  - "How do I make a claim?", "Is there a customer care number for claims?" (claims are phase 2: the reply says a person can answer it and how to ask for one; nobody is brought in).
- In item 12, remove: "Still a miss in this mode: "Is there a customer care number for claims?" (claims are phase 2; the reply offers a person)."
