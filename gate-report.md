GATE FAILED

# Cloud gate: RR-75 grievances (`rr-75-grievances`), round 9

Head judged: `6b4b799` (fix commit `c501845` plus merges of origin/main). Diff: `git diff origin/main...HEAD`.
Claude-mode demo_check and llm_smoke were NOT run here (no Anthropic key in this VM). A separate local step runs them.

## Results

| Check | Result |
|---|---|
| Diff scope (`--stat`) | 11 files. All are in the allowed list except `tests/test_foundation.py` and `tests/test_rr16_quiet_queue.py`, which only update the table-count pins (9 to 10 tables) for the new `grievances` table. Those edits come from earlier rounds and are justified. `app/config.py` is out of the diff (prior finding 4 fixed). No edits to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/**, scripts/*smoke*, scripts/demo_check.py. |
| Fix commit scope (`c501845`) | Only `app/engine/grievance.py`, `tests/test_rr75_grievances.py`, and `app/config.py` (restored to main's order). Nothing added outside scope. |
| Full no-key pytest | **7328 passed** in 320 s. No failures, including ui_smoke. |
| tests/test_hygiene.py alone | 35 passed |
| Touched/importing tests (rr75, foundation, rr16 quiet queue, hygiene) | 508 passed |
| Simulated demo_check (127.0.0.1:4651) | **15/15 passed**. Server stopped afterwards. |
| New tests on a `git archive origin/main` copy | Fail at collection (`app.engine.grievance` does not exist on main), as expected |
| Merge-readiness (`git merge-tree --write-tree origin/main HEAD`) | Clean, no conflicts (tree `0d8085c`) |
| Prior findings re-probed (36 strings) | All 36 now pass at the matcher. Spot-checked 7 over HTTP: all correct. |
| New paraphrases (about 90, engine and HTTP) | 11 missed complaints and 5 false positives. One of the misses is a **new regression added by this fix round** (finding 1). |

## Findings

1. **Major, new regression in this round: adding "IRDAI" to a question now hides every other complaint word in that sentence.** `is_complaint` (app/engine/grievance.py:307-309) runs `continue` for a sentence that starts like a process question, mentions IRDAI and has no intent word. That skips every rule for the sentence: accusations, fraud words, consumer court and legal action. A complaint that was caught before gets lost once "IRDAI" is in it:
   - "How do I complain, you people are frauds?": complaint. "How do I complain **to IRDAI**, you people are frauds?": **not** a complaint. Over HTTP it gets no ticket; the simulated assistant's "didn't follow" fallback answers and then hands off.
   - "How do I complain about you cheating me?": complaint. "How do I complain to IRDAI about you cheating me?": **not** a complaint (HTTP: no ticket, assistant answers).
   - "How do I report you to IRDAI, you scammed me": not a complaint.
   - "What is the way to complain to IRDAI against you thieves": not a complaint.
   - "How do I complain to IRDAI and go to consumer court?": not a complaint.
   - "Where do I take legal action to IRDAI and consumer court?": not a complaint.
   - Fix direction: the process-question exemption should only stop the IRDAI threat rule (`_THREATENS`). It must not skip the other rules for the sentence. Add tests that pair each IRDAI process question with an accusation, a consumer-court threat and a legal-notice threat.

2. **Major: complaints still missed in the families from prior finding 1.** In each case the assistant answers and no ticket or 14-day clock starts (checked over HTTP where marked).
   - (a) **Court threat with a bare day word.** Line 327 still lets any day word ("tomorrow", "kal") cancel the threat. The prior gate asked for `_OWN_LIFE` to exempt only real own-life matters. Instead the writer widened `_GRIEVANCE_CUE`, so a grievance worded outside that list still flips to "not a complaint":
     - "You charged me twice, I'm going to court tomorrow" (HTTP: no ticket; the simulated fallback handed off, but no grievance)
     - "Payment done 10 days ago, policy missing, kal court jaunga" (HTTP: no ticket, assistant answers)
   - (b) **FIR over a claim.** `_BLAME` is a fixed list, and an event word ("accident") excuses the threat:
     - "My accident claim is being ignored, I will file an FIR" (HTTP: no ticket)
   - (c) **Disputed closed complaint.** `_DISPUTED_AFTER` is a fixed list:
     - "I complained, they fixed it, and the same error showed up again" (HTTP: no ticket)
     - "Complaint resolved last month, the wrong charge appeared again this month"
     - "I complained and it was fixed, but the same issue is happening once more"
   - (d) **IRDAI threat stated as intent, missed:**
     - "What else can I do but complain to IRDAI, I am doing it today" (HTTP: no ticket). `_PROCESS_Q` matches "what" and `_INTENT` has no "am doing".
     - Judgement call: "How about I complain to IRDAI then?" and "How can I complain to IRDAI? You took my money and sent no policy" are also not detected.

3. **Major: false positives.** Each one opens a ticket, hands the owner to a person, stops reminders and sends the complaint line.
   - (a) **Closed complaint plus "back" (prior 2a family).** `_DISPUTED_AFTER` matches `it ... back` and `came back`, so returning to renew reads as a dispute:
     - "I complained earlier and it was resolved, came back to renew" (HTTP: ticket, operator)
     - "I complained last time, it got fixed, back to renew now"
   - (b) **Hinglish FIR for a claim.** `_STRONG_CASED` ("FIR karunga/darj/lodge", line 288) returns True before any claim or event check:
     - "Accident hua, FIR karunga kal, claim ke liye kya chahiye?" (HTTP: ticket, operator)
   - (c) **IRDAI process questions outside the fixed opener list.** `_PROCESS_Q` covers only how/what/where/which/when/kaise/kya/can i/could i/may i:
     - "Just asking, how would I complain to IRDAI?" (HTTP: ticket, operator)
     - "Is there a way to complain to IRDAI?" (HTTP: ticket, operator)

4. **Minor: test corpus (prior finding 3, partly addressed).** COMPLAINTS has grown to 179 and NOT_COMPLAINTS to 125, and some of the new strings are written-ahead paraphrases. But the corpus is still one flat list, not grouped by rule. It has no test pairing an IRDAI process question with another complaint word, which is how finding 1 got in unnoticed. The cause is the same as rounds 6 to 8: fixed word lists (`_GRIEVANCE_CUE`, `_BLAME`, `_DISPUTED_AFTER`, `_PROCESS_Q`, `_DAY_WORDS`) decide the outcome. Every string in this report should go into the corpus, and each rule should get its own group of paraphrases written before the code.

Prior finding 4 (`app/config.py` order) is fixed: the file is no longer in the diff.

## Doc lines for the orchestrator

- RR-75 r9 gate: full no-key suite 7328 passed, simulated demo_check 15/15, merge with main is clean. Gate failed on detection: an IRDAI process-question exemption added this round hides accusations and court or legal threats in the same sentence. Misses and false positives remain in the court/day-word, claim-FIR, closed-complaint and IRDAI-question rules.
- Claude-mode demo_check and llm_smoke are still to be run by the local step.
