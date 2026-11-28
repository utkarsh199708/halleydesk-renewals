GATE FAILED

# RR-75 grievances: cloud gate, round 5

- **Branch:** `rr-75-grievances` at `8f91151`, checked out read-only.
- **Diff judged:** `origin/rr-16-scheduler...HEAD`. The rr-16 tip `0b08486` is contained in the branch.
- **Fix commit this round:** `fcf08e8`. It touches only `app/engine/grievance.py` and `tests/test_rr75_grievances.py`. Everything else since round 4 came in through merges of `origin/rr-16-scheduler` and `origin/main`.
- **Not run here:** Claude-mode demo_check and llm_smoke. This VM has no Anthropic key, so a separate local step runs them.

## Results

| Step | Result |
|---|---|
| Prior finding 1 (missed complaints): 20 probe strings, plus curly-apostrophe variants, through `is_complaint` | All detected |
| Prior finding 1, HTTP check | Pass. "I'll file a complaint" (r14) and "Total fraud!" (r19) each opened a ticket, set `handled_by=operator` and got the fixed grievance line. |
| Prior finding 2 (false positives): 12 probe strings | None detected |
| Prior finding 2, HTTP check | Pass. "koi shikayat nahi hai, thanks" (r48) opened no ticket and the assistant answered. "I want the grievance officer number for reference" (r32) opened no ticket. |
| Prior finding 3 (scope nit) | Unchanged. The writer merged `origin/main` again this round (`9896d05`). |
| 1. Diff stat / scope | 12 files. Out-of-list files: `app/config.py` (merge reorder, no change in behaviour), `tests/test_foundation.py` and `tests/test_rr16_quiet_queue.py` (table-count pins, needed because of the new table). No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/**`, `scripts/*`. `app/main.py` needs no change because routers are auto-discovered. |
| 2. Full no-key pytest | **5614 passed**, 0 failed, 0 skipped (221 s). The ui_smoke tests ran and passed. |
| 2. `tests/test_hygiene.py` alone | 35 passed |
| Touched-module tests (`test_rr75_*`, `test_foundation`, `test_rr16_quiet_queue`, and the 33 test files that import the conversation engine) | 3465 passed |
| 3. Simulated demo_check (port 4651, temp DB, throwaway code) | **15/15 passed**. Server stopped. |
| 4. New tests against an `origin/rr-16-scheduler` archive | Fail as expected: collection error, because `app.engine.grievance` does not exist there |
| 4. Adversarial corpus (68 inputs; the same corpus also run against round 3 `6cd66ee^` and round 4 `6cd66ee`) | HEAD misses 24 and gives 9 false positives. Round 4 missed 10 and round 3 missed 3. See finding 1. |
| 4. Adversarial HTTP (simulated mode, port 4652, temp DB) | 7 wrong outcomes reproduced over HTTP. See findings 1 and 2. Server stopped. |
| 5. `git merge-tree --write-tree origin/main HEAD` | Clean, no conflicting files (tree `a6866fd`) |

## Findings

1. **Major (regression in this round): the round-5 exceptions apply to the whole message, so they now suppress clear complaints that round 4 caught.**
   - **Effect:** in each case below no ticket, 14-day clock or grievance line starts. The assistant answers, or hands off for an unrelated reason.
   - **Shared cause:** each exception added for prior finding 2 is checked anywhere in the message, not tied to the complaint words it is meant to excuse.
   - **(a) Closed-past exception.** `_CLOSED_PAST` and `_CLOSED_WORD` strip "complained" whenever "resolved, fixed, solved, sorted or closed" appears anywhere, even negated.
     - "I complained twice and it is still not resolved"
     - "I complained 3 times and nothing is fixed"
     - "I complained last week, why is it not sorted yet?"
     - "I complained and you closed it without fixing anything"
     - HTTP: r21 and r34 were each answered by the assistant ("Sorry, I didn't follow that…"), stayed `handled_by=assistant`, and got no ticket.
   - **(b) Third-party exception.** `aimed_at_us` is false whenever any `_THIRD` word ("friend", "father", "brother", "colleague", "other", "another" and so on) appears anywhere and no `_YOU` word does.
     - "This is a scam, my friend also got cheated"
     - "My father paid 12000 and got cheated, no policy yet"
     - "the other agent cheated me"
     - "I paid twice, this is a scam, my colleague had the same problem"
     - "Total fraud, same thing happened to my brother" (also missed in round 4)
     - HTTP: r23 was answered by the assistant, with no ticket.
     - Family members often manage the policy, so "my father … got cheated" is a realistic complaint.
   - **(c) Own-life exception.** `_OWN_LIFE` blocks `_COURT_GO` whenever any day word ("Monday", "tomorrow", "today", "kal") or "date" or "family" appears anywhere. An ultimatum with a deadline is therefore never caught.
     - "Refund by Monday or I will go to court"
     - "I will go to court tomorrow if you don't refund my money"
     - "kal court jaunga agar refund nahi mila"
     - "If my money is not back today I am going to court" (also missed in round 4)
     - HTTP: r22 and r35 got no ticket and no grievance line. The simulated assistant raised an ordinary handoff instead; r22's reason was "an endorsement".
   - **(d) Hinglish negation after the noun.** `(?:complain|shikayat…) (?:nahi|nahin)` deletes the noun even when "nahi" negates the verb that follows.
     - "meri shikayat nahi sunte aap log" ("you people do not listen to my complaint"; HTTP r24: answered by the assistant, no ticket). Round 4 caught it.
     - "aap meri complaint nahi sun rahe" (missed in every round)
     - "complaint nahi li aapne, ab IRDAI jaunga" (missed in every round; "IRDAI jaunga" is not covered by `_THREATENS` either)
   - **(e) Other new misses.**
     - "Don't cheat me": `_NEGATED` deletes "not cheat".
     - "My complaint number is 1234, still no reply after 20 days": `_MACHINERY` deletes "complaint number".
     - Both were caught in round 4.
   - **(f) Still missed since round 4's rewrite, never listed in a prior finding.** Round 3 caught all of these.
     - "That's a scam!" (HTTP r27: the assistant answered)
     - "That is fraud"
     - "This whole thing is a scam" (`_AIMED` allows at most 3 words between the subject and the noun, and "that" is not a subject)
     - "aapne fraud kiya hai"
     - "Bima Bharosa pe complaint dalunga"
     - "Is this a scam? Answer me now!!"
   - **Tests:** this round added only the previous gate's exact strings (17 lines). The round-4 fix direction asked for a larger fixed corpus, and none of the forms above is covered.
   - **Judgement calls:** a few items ("Don't cheat me", "Answer me now!!", "My complaint number…") are borderline. Items (a) to (c) are not.
   - **Fix direction:**
     - Scope each exception to the words it excuses. For example:
       - The closed check must not fire when the closed word is negated ("not", "still", "nothing", "without").
       - The third-party check must apply only when the accusation's own clause names the third party.
       - A day word must not cancel a conditional threat ("… or I will go to court", "if … not …").
     - Make the Hinglish "noun + nahi" negation apply only at the end of a clause, or before "hai", "thanks" or "koi …". It must not apply before a verb ("sun", "sunte", "li", "mili").
     - Add every string in this report to the test corpus as regression cases.

2. **Medium (present since round 3, not reported before): ordinary claim and theft questions open a grievance ticket, hand the owner to a person and send "We are sorry about this. Your complaint is with our grievance officer…".** All of these are detected on HEAD, round 4 and round 3:
   - "I need to file an FIR for the accident, which documents do you need for the claim?" (HTTP r26: ticket opened, `handled_by=operator`, the complaint line sent)
   - "Thieves broke the lock last night, does insurance cover it?" (HTTP r33: same outcome)
   - "my bike was stolen by thieves, claim kaise karu?"
   - "Is cheating by a garage covered under the policy?"
   - **Why this matters:** filing an FIR is a normal step in a motor theft or accident claim, and "thieves" is a common word in theft claims. This is the same class as prior finding 2.
   - **Other false positives on HEAD:**
     - "I was worried it is a scam but the policy arrived, thanks" and "I thought it was a scam at first, sorry, please renew" (doubt the owner has taken back)
     - "I complained to my brother about the price, he said renew anyway"
     - "I will complain to my wife if you send messages at night haha"
     - "cheat code"
   - **Cause:** `thie(?:f|ves)` and `cheat…` in `_ANGER` are checked before the question test. `_THREAT` matches "file … fir" with no check that the FIR is aimed at the company.
   - **Fix direction:**
     - Count an FIR or "police" only when it is aimed at the company ("against you", "on you", "your company").
     - Drop thief and thieves from `_ANGER` unless they are aimed at "you".
     - Let a covered-or-claim question ("covered", "cover", "claim", "insurance") overrule the anger words.

3. **Nit (scope, carried, unchanged):**
   - `app/config.py` field reorder from a merge resolution, with no change in behaviour.
   - Table-count pin edits in `tests/test_foundation.py` and `tests/test_rr16_quiet_queue.py` (an rr-16 file). They are needed because of the new table.
   - Another `origin/main` merge this round (`9896d05`), although the instructions say to merge only `origin/rr-16-scheduler`. The only effect on the RR-75 diff is the `config.py` reorder.
   - The orchestrator should note these when stacking.

## Doc lines for the orchestrator

- **Compliance review of the fixed reply lines,** from `app/channel/grievance_line.py`, unchanged this round:
  - "We are sorry about this. Your complaint is with our grievance officer {name}, who will reply within 14 days. Contact: {email} or {phone}. You can also use IRDAI Bima Bharosa: https://bimabharosa.irdai.gov.in/ Reminders to you are stopped."
  - Contact line: "For a complaint, write to our grievance officer {name} at {email} or {phone}. You can also reach IRDAI through Bima Bharosa: https://bimabharosa.irdai.gov.in/"
  - The officer details are synthetic placeholders: "Meera Kulkarni (placeholder grievance officer)", `grievance.officer@example.com`, `+910000000199`. They are set with the `RENEWALS_GRIEVANCE_OFFICER_NAME`, `_EMAIL` and `_PHONE` environment variables and must be replaced before launch.
- **Reminder texts:** they do not carry the grievance line yet, as instructed. The founder-approved wording in `app/channel/templates.py` is untouched.
- **Not run here:** Claude-mode demo_check and llm_smoke, because this VM has no key. Run them locally.
