GATE FAILED

# RR-75 grievances: cloud gate, round 7

- **Branch:** `rr-75-grievances` at `00432c8`, checked out read-only. This round's fix commit is `c46549e`. It touched only `app/engine/grievance.py`, `app/api/grievance.py` and `tests/test_rr75_grievances.py`. `00432c8` is a merge of `origin/main` (CI concurrency, PR #89).
- **Base:** `origin/main`.
- **How it ran:** no Anthropic key, simulated assistant only.
- **Not run here:** Claude-mode demo_check and llm_smoke. A separate local step runs them.

## Results

| Step | Result |
|---|---|
| Prior findings re-probed (engine, 28 strings) | **22/28 pass.** Findings 1, 2a, 2b, 3 and 4 pass in full. Still wrong: 2c "My claim is pending 3 months, I will file an FIR"; 2d "…they marked it resolved without doing anything" and "…it got fixed, now the same problem is back and nobody answers"; and 3 of the 4 finding-5 strings (minor). |
| Prior finding 6 (tests) | **Partly addressed.** The fix added 15 of the previous gate's 28 strings, 1 variant and an id-bound test. 13 round-6 strings are still missing from the tests: "I always thought you were frauds, now it is proven", "I will complain to the boss of your company", "My claim is pending 3 months…", "I will file an FIR, you rejected my claim unfairly", the two finding-2d strings, three finding-3 strings, "shikayat nahi karni mujhe", and three finding-5 strings. The combined round 4/5/6 corpus was not added, although the previous gate asked for it. |
| Round 4 + 5 + 6 gate corpora run together (93 strings) | 87/93 on HEAD (the 6 above). Round 6 (`8d1e2c5`) scored 65/93 and round 5 (`fcf08e8`) 52/93. **No regression against earlier corpora.** |
| New adversarial probes (34 strings on the rules this round added) | **HEAD gets 22 wrong.** 14 of them are regressions: round 6 (`8d1e2c5`) handled them correctly. See findings 1 and 2. |
| HTTP check (simulated, port 4651, temp DB) | 10 HEAD-wrong strings sent through `POST /api/sim/conversations/{id}/inbound`. All 10 reproduce: 5 misses are answered by the assistant ("Sorry, I didn't follow that…", `handled_by=assistant`, no ticket), and 5 false positives open a ticket with `handled_by=operator` and get "We are sorry about this. Your complaint is with our grievance officer…". |
| 1. Diff stat / scope | 12 files, the same set as round 6. Outside the list and carried from earlier rounds: `app/config.py` (two Settings fields reordered, no change in behaviour, merge drift), `tests/test_foundation.py` and `tests/test_rr16_quiet_queue.py` (table-count pins, needed for the additive table). The edit to `app/api/grievance.py` (an id bound reusing `SQLITE_MAX_INT` from `app/api/console.py`) is in-list. No edits to tests/test_hygiene.py, hygiene_hashes.json, docs/**, scripts/*smoke* or scripts/demo_check.py. **Nothing new outside scope this round.** |
| 2. Full no-key pytest | **7059 passed** in 324 s, 0 failed, 0 errors. The ui_smoke tests ran and passed. |
| 2b. tests/test_hygiene.py alone | 35 passed |
| 2c. Touched-module tests (test_rr75_grievances, test_foundation, test_rr16_quiet_queue) | 349 passed |
| 3. Simulated demo_check (127.0.0.1:4651) | **15/15 passed.** Server stopped. |
| 4a. New tests against `git archive origin/main` | Collection error (`app.engine.grievance` missing), so the tests fail on the base. They pass on the branch. |
| 4b. Branch test file against round 6 code (`8d1e2c5`) | 16 failed, 185 passed. These are exactly the newly added cases and the id-bound test, so the new tests do discriminate. |
| 5. `git merge-tree --write-tree origin/main HEAD` | Clean (tree `8909b2a`), no conflicting files. |

## Findings

1. **Major (regression in this round): the new exceptions are again scoped to the whole message, and they now suppress complaints that round 6 caught.** In each case the assistant answers, and no ticket, 14-day clock or handoff starts. "(R)" marks a regression against round 6.
   - **(a) `_SWITCHED` anywhere in the message turns off `_angry_at_us` entirely.**
     - (R) "I moved to your company and got cheated, no policy yet" (HTTP: assistant answered, no ticket)
     - (R) "I switched to you last year and got scammed, refund my 12000"
     - (R) "Came to you after my friend's advice and got cheated"
     - Here the anger is aimed at this company, after the switch.
   - **(b) Court: `_DEMAND` is now required with an ultimatum, but its list has no word for the policy itself.** A day word (`_OWN_LIFE`) then cancels the threat.
     - (R) "Issue my policy today or I am going to court" (HTTP: assistant answered, no ticket)
     - (R) "Give my policy by Friday, otherwise I will go to court"
     - (R) "Agar kal tak policy nahi aayi to court jaunga"
   - **(c) The new `_NEGATED` branch "complaint/shikayat nahi kar|dal|likh…" deletes the noun when the owner says the company is not taking their complaint.**
     - (R) "aap meri complaint nahi dal rahe" (HTTP: assistant answered, no ticket)
     - (R) "complaint nahi likh rahe aap log"
     - Round 6's fix direction was to exclude the owner's own verbs. A subject such as "aap" or "aap log", or a progressive "rahe", means the company is the one not acting.
   - **(d) `_RETRACTED` anywhere in the message removes the doubt.** Its word list ("received", "thanks", "sorry") also turns up in complaints. Missed by round 6 too (not regressions):
     - "I suspected fraud from day one, still not received my policy"
     - "Thanks for nothing, I always thought you were frauds"
     - "I thought it was a scam, sorry is not enough, give my money back"
   - **(e) FIR over a claim:** `_CLAIM_GRIEVANCE` is a fixed word list. Missed:
     - "My claim is pending 3 months, I will file an FIR" (prior 2c, still missed; HTTP: assistant answered, no ticket)
     - "Claim not approved for 2 months, I will file an FIR"
     - "You are not settling my claim, I will file an FIR"
     - "My claim is stuck for 3 months, I will lodge an FIR"
   - **(f) Closed check (prior 2d, still missed):** `_BUT_NOT_AFTER` needs "but … not" within 6 words, so "without", "again" and "back" do not cancel it.
     - "I complained, they marked it resolved without doing anything" (HTTP: assistant answered, no ticket)
     - "I complained, it got fixed, now the same problem is back and nobody answers"
     - "I complained, it was resolved, then it happened again"
     - "I complained, ticket marked resolved, problem is back"
   - **(g) The cover-question clause skip in `_angry_at_us` also skips an accusation that is phrased as a question about the insurer.** A judgement call:
     - "Why did the insurance cheat me?"
     - "Did the insurer cheat me on the claim?"

2. **Major (regression in this round): new false positives.** Each opens a ticket, hands the owner to a person, pauses the pay link, stops reminders and sends the complaint line. "(R)" marks a regression against round 6.
   - **(a) `_CONFIRMED` + any fraud word, anywhere in the message, is a complaint.** This new rule ignores negation, third parties and product names.
     - (R) "Payment confirmed, is the fraud protection add-on included?" (HTTP: ticket opened, `handled_by=operator`, complaint line sent)
     - (R) "It turned out my card had a fraud alert, I will pay again"
     - "My bank confirmed it was a fraud call, not from you" (HTTP: ticket opened). Also wrong in round 6, by another path.
     - "Someone called pretending to be from you, my bank confirmed it was a scam, just letting you know"
     - Fix direction: tie the confirmation to a doubt in the same sentence ("thought/suspected … scam … and I was right / now I know"). Do not use a message-wide check.
   - **(b) `_CLAIM_GRIEVANCE` anywhere in the message re-enables an FIR threat.** "delay" in an ordinary claim question is enough:
     - (R) "Accident happened, I will file an FIR today, should I delay the claim?" (HTTP: ticket opened, `handled_by=operator`)
     - (R) "My bike was stolen yesterday, I will file an FIR, will the claim be delayed?"
   - **(c) Court: `_DEMAND` matches "back" and "reply"**, so a court date plus "call me back … or" is an ultimatum again:
     - "I am going to court tomorrow, call me back later or Thursday" (HTTP: ticket opened, `handled_by=operator`)
     - "Going to court tomorrow, please reply on WhatsApp or SMS"
     - "I am going to court on Friday for my property case, I will pay once I am back, or send the link"
     - These are not regressions: round 6 flagged them as finding 3. They show that the new `_DEMAND` gate does not close prior finding 3 in general, only its exact strings.
   - **(d) `_BUT_NOT_AFTER` treats any "but … not/no" after "resolved/fixed" as a dispute**, so a closed complaint with an unrelated request becomes a complaint:
     - (R) "I complained earlier and it is resolved now, but please do not send messages at night" (HTTP: ticket opened, `handled_by=operator`)
     - (R) "I complained before, it got fixed, but no need to call me now"
   - **(e) Minor, still open from prior finding 5:**
     - "Other insurers cheated me, hope you are better"
     - "My previous agent cheated me, so please send everything in writing"
     - "My friend said this is a scam but I trust you, please renew"
     - "My brother complained that the premium is high"
     - `_SWITCHED` fixes only the "switched to you" wording, and it causes 1a.

3. **Tests (prior finding 6, partly addressed):**
   - Added this round: 10 round-6 complaint strings, 5 round-6 non-complaints plus 1 variant, and an id-bound test.
   - Missing: the other 13 round-6 strings, and the round 4/5/6 corpora the previous gate asked for. The 93-string combined corpus used here scores 87/93 on HEAD. Adding it as fixed regression cases would lock that in.
   - None of the forms in findings 1 and 2 is covered.

**Note for the orchestrator:** this is the fourth round in a row where the fix for one gate's strings adds message-wide exceptions (`_SWITCHED`, `_RETRACTED`, `_CONFIRMED`, `_DEMAND`, `_CLAIM_GRIEVANCE`, `_BUT_NOT_AFTER`) that break nearby wording. Against the prior corpora the net trend is better (52 → 65 → 87 of 93), but each round adds about as many new misses as it fixes. Two options:
- Accept the classifier with a KNOWN_ISSUES entry and a person reviewing tickets.
- Ask for a design change: one clause-scoped matcher where every exemption must sit in the same clause as the word it excuses, with the full combined corpus as a fixed test.

## Doc lines for the orchestrator

- KNOWN_ISSUES candidate, if merged as is: "RR-75 complaint rules miss some accusations: after 'switched/moved to you', a court ultimatum about the policy ('Issue my policy today or I am going to court'), 'aap meri complaint nahi dal rahe', an FIR over a pending or stuck claim, and a complaint whose 'resolved' is disputed with 'without', 'again' or 'back'. They open a ticket when 'confirmed' or 'turned out' appears with any fraud word ('Payment confirmed, is the fraud protection add-on included?'), for an FIR next to a claim 'delay', and for a court date with 'call me back … or'."
- Compliance review of the fixed lines (unchanged this round, in `app/channel/grievance_line.py`):
  - Complaint reply: "We are sorry about this. Your complaint is with our grievance officer {name}, who will reply within 14 days. Contact: {email} or {phone}. You can also use IRDAI Bima Bharosa: https://bimabharosa.irdai.gov.in/ Reminders to you are stopped."
  - Contact line: "For a complaint, write to our grievance officer {name} at {email} or {phone}. You can also reach IRDAI through Bima Bharosa: https://bimabharosa.irdai.gov.in/"
  - The officer details are synthetic placeholders and must be replaced before launch.
- The reminder templates do not carry the grievance line yet, as instructed. The founder-approved wording in `app/channel/templates.py` is untouched.
- Claude-mode demo_check and llm_smoke were not run in this VM, because no key is available. The local step must run them.
