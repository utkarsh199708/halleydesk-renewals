GATE FAILED

# Gate report: RR-75 grievances (`rr-75-grievances` @ 6be4b0b), round 10

Checked out read-only (detached at `origin/rr-75-grievances`). The diff judged is `git diff origin/main...HEAD`, where the merge base is origin/main 10014f4. Setup: `.venv` from requirements-dev.txt. Every run had `ANTHROPIC_API_KEY` unset.

**Not run here:** Claude-mode demo_check and llm_smoke. This VM has no Anthropic key, so a separate local step runs them.

## Results

| Step | Result |
|---|---|
| 1. Diff scope (`--stat`) | 11 files. All are on the writer's list except `tests/test_foundation.py` and `tests/test_rr16_quiet_queue.py`. Those two only change the table-count pins (9 to 10 tables, because RR-75 adds `grievances`), which the db.py change requires. Accepted as justified. No edits to test_hygiene.py, hygiene_hashes.json, docs/demo-script.md, scripts/*smoke* or scripts/demo_check.py. Hooks: db.py (one table, two indexes, plus a "connect adds any missing table" check), conversation.py (one import and a 3-line hook), console.html (one script tag). |
| 2a. Full no-key pytest | **9 failed**, 8706 passed, 2 skipped, 9 xfailed (5 min). 6 of the failures also fail on origin/main and are pre-existing: drills harness, idempotency I8, security S1 ×3, and rr44 minimum-role (on main it already lists rm-notifications and the whatsapp webhook). S1 still reports 4 problems on both, so the grievance routes add none there. **4 fail only on the branch**: `test_rr78_library_router.py` ×3 and the rr44 minimum-role test now also lists the 2 grievance routes. See finding 1. No ui_smoke/Chrome failures. |
| 2b. tests/test_hygiene.py (with test_rr75, test_foundation, test_rr16_quiet_queue) | 557 passed |
| 3. Simulated demo_check (port 4651, temp DB, throwaway code) | **15/15 passed**. Server stopped. |
| 4a. New tests against `git archive origin/main` | Fail: collection error, because `app.engine.grievance` does not exist there. Pass on the branch. |
| 4b. Previous findings 1-3, re-probed (function level, and over HTTP where they were marked) | All 22 strings from the previous findings now give the expected result. |
| 4c. Adversarial probes (engine and HTTP), about 60 strings | **New misses and new false positives**, several of them regressions this round (see findings). |
| 5. `git merge-tree --write-tree origin/main HEAD` | Clean (tree 1746215), no conflicts. |

### Re-check of previous findings (all pass now)
- F1 (IRDAI plus another complaint word): all 6 strings are detected, including over HTTP ("How do I complain to IRDAI, you people are frauds?" gives a ticket and hands off to an operator).
- F2a-d (court with a day word, FIR over a claim, disputed closed complaint, IRDAI intent, and both judgement-call strings): all detected.
- F3a-c (closed complaint plus "back", Hinglish FIR for a claim, IRDAI process questions): none detected now, as expected.
- F4 (corpus): partly addressed. A `RULE_GROUPS` table was added (4 groups, 42 strings), but nearly every string in it is a previous-gate string copied verbatim. COMPLAINTS has 186 strings and NOT_COMPLAINTS has 125.

Nothing was added outside scope.

## Findings

1. **Major (integration, new since the merge of main at 6be4b0b): the branch breaks tests that pass on main.**
   - (a) RR-78 answer library (merged to main in #29). Plain grievance process questions are now detected as complaints. The hook in `conversation._before_the_assistant` runs before the library, so these questions open a ticket, hand the owner to a person and stop reminders, and the library's approved grievance answer (configured contact, insurer route, Ombudsman) never reaches the owner. Failing tests:
     - `test_fail_closed_on_each_kind_of_topic[how do I complain?...-grievance]` (KeyError 'grievance': the library never ran)
     - `test_a_grievance_reply_may_give_the_configured_contact_but_not_an_invented_one` (the reply is the RR-75 line, not the library answer)
     - `test_a_real_partner_without_a_contact_gets_no_placeholder_email` ("where do I file a grievance?" is answered by `system`, not `simulated`)
     - At function level, "how do I complain?", "where do I file a grievance?" and "How do I make a complaint?" all count as complaints. The task says a plain question about the process is not a complaint.
     - The two features need one agreed owner for process questions. Most likely the library answers them and RR-75 takes only real complaints. That decision belongs to the orchestrator, not the writer alone.
   - (b) RR-22/RR-44 console auth (merged to main in #77). `test_rr44_auth_routes.py::test_every_served_api_route_has_a_minimum_role` now also lists `GET /api/console/grievances` and `POST /api/console/grievances/{grievance_id}`. The new routes have no minimum role in `app/auth/roles.py`, which is outside the writer's file list. The orchestrator must grant that file or say where the role goes. The test already fails on main for two other routes; the branch adds these two.
   - The writer merged main this round but evidently did not re-run the full suite afterwards.

2. **Major, regression this round: a court errand on a day word now opens a ticket when the sentence contains any ordinary word on the "something is wrong" list.** The fix for prior 2a dropped the day-word exemption whenever `_NEG_STATE` matches the sentence or the one before it (grievance.py:372). `_NEG_STATE` includes everyday words: `no`, `not`, `still`, `late`, `week(s)`, `month(s)`, `keep`, `waiting`, `cut`, `extra`. Each string below was **not** a complaint at the round-9 head (6da23da) and **is** one now: a ticket opens, the owner goes to an operator, reminders stop and the complaint line is sent.
   - "I will go to court tomorrow, I will pay next week" (HTTP: ticket, operator)
   - "I am going to court tomorrow, will not be reachable, call me Friday" (HTTP: ticket, operator)
   - "I will go to court today so I may reply late" (HTTP: ticket, operator)
   - "I will go to court on Monday, will pay after that, no hurry" (HTTP: ticket, operator)
   - "I will go to court tomorrow, still want the renewal quote"
   - "I'm going to the court tomorrow, my brother's case, pay next week"
   - "I will go to court tomorrow, no network there, message me later"
   - Fix direction: the grievance must be about us (something we did or failed to do: a charge, a payment, the policy, a refund, the claim), not any negative or time word. Add NOT cases for errands that contain no, not, still, late and next week.

3. **Major, regression this round: an IRDAI process question followed by any routine sentence is a complaint.** The new fallback `return process_asked and other_grief` (grievance.py:402) uses `_GRIEF`, which matches routine words: `payment`, `paid`, `reply`, `respond`, `never`, `nothing`. So a neutral question plus any mention of payment or a reply opens a ticket.
   - "How can I reach IRDAI? I paid the premium yesterday, thanks" (not a complaint at 6da23da; HTTP now: ticket, operator)
   - "Is there a way to complain to IRDAI? Also when is my payment due?" (HTTP: ticket, operator)
   - "Is there a way to complain to IRDAI? Thanks for the reply"
   - "Is there a way to complain to IRDAI? Please reply on WhatsApp"
   - "How do I complain to IRDAI? Never mind, send the payment link"
   - "What is the IRDAI helpline? I have paid already"
   - The rule also misses the same grief when it is in the same sentence, because `other_grief` is set only in the `elif` for sentences that are not the process question:
     - "How do I complain to IRDAI, I paid twice and got no policy": not detected (HTTP: no ticket; the assistant answered "I don't see a payment...").
     - "How can I complain to IRDAI, you took my money and sent no policy": not detected. The same words split into two sentences are detected.

4. **Major: a question opener still hides a fraud accusation in a later clause (the prior F1 family, without IRDAI).** `_only_asks` (grievance.py:397) treats the whole sentence as a question when it starts with how/what/where. A later clause such as "this is a scam" is therefore dropped unless it contains "you".
   - "How do I get a refund, this is a scam": not detected (HTTP: no ticket, the assistant answered)
   - "How do I escalate to IRDAI, this is a total scam": not detected
   - "How do I escalate this, it is a total fraud": not detected
   - "What is your number, this is a scam": not detected
   - "How do I complain, this is a total scam" is detected, which shows the outcome depends on the opener's verb.

5. **Major: the disputed-closed-complaint rule is still decided by fixed lists, in both directions.**
   - Missed: "I complained, it was resolved, but now I am charged twice again" (HTTP: no ticket, the simulated "didn't follow" fallback answered).
   - False positives, because `_DISPUTED_AFTER` matches `thing|it|same \w+ ... again`:
     - "I complained earlier, it got sorted, back again this year to renew" (HTTP: ticket, operator)
     - "I complained once, it was fixed, renewing again with you"
     - "I complained before and it got resolved, it is time again to renew"
     - "I complained last year, it was resolved, the same agent called me again today, thanks"
   - False positives from the new early return at grievance.py:325. It scans the whole message for complaint + resolved + `_DISPUTED_AFTER` and returns before any third-party or sentence scoping:
     - "My brother's complaint was resolved but his issue came back, can you check my renewal?" (someone else's complaint)
     - "Complaint resolved, thanks. Same agent again for renewal please" (the "again" is in a different sentence)

6. **Minor: threats still missed outside the fixed phrase lists.**
   - "You took 12000 from me and no policy yet, see you in court tomorrow" (HTTP: no ticket, the "didn't follow" fallback answered). "See you in court." is also missed, though "See you in consumer court" is caught.
   - "Going straight to IRDAI with this" (HTTP: no ticket)
   - Judgement calls: "I have already written to IRDAI", "Why shouldn't I report you to IRDAI?", "Should I complain to IRDAI? Because I will."

7. **Minor: test corpus (prior F4, same cause for the fifth round).** The `RULE_GROUPS` added this round are the previous gate's strings plus a handful of near-copies, not paraphrases written ahead of the code. Every finding above is a short rewording of a group member that the code was tuned to. Each rule is a fixed word list (`_NEG_STATE`, `_GRIEF`, `_DISPUTED_AFTER`, `_DAY_WORDS`, `_OWN_LIFE`, `_COURT_GO`), so fixing it for one probe moves the miss to the next wording, and this round it also produced new false positives (findings 2 and 3). Recommendation for the orchestrator: stop tuning lists round by round. Either narrow the rule set to high-precision wording (explicit threats, accusations and "I want to file a complaint") and route the rest to a person through the existing handoff, or write each group's negative paraphrases (errands, routine follow-ups, renewing again) before the code changes. Every string in this report should go into the corpus.

## Doc lines for the orchestrator
- RR-75 gate r10: complaint detection is rule-based with fixed word lists. Rounds 6-10 each moved misses and false positives to new paraphrases, and r10 added false positives on court errands ("I will go to court tomorrow, I will pay next week") and on IRDAI process questions followed by routine payment text.
- RR-75 and RR-78 overlap: both claim grievance process questions ("how do I complain?"). Decide which one owns them before the next fix round. The grievance console routes also need an entry in app/auth/roles.py.
- Claude-mode demo_check and llm_smoke were not run in the cloud gate (no key); they need the separate local step.
