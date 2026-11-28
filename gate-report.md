GATE FAILED

# RR-75 grievances: cloud gate, round 6

- **Branch:** `rr-75-grievances` at 8d1e2c5. The fix commit is 34bcc6b, which touched only `app/engine/grievance.py` and `tests/test_rr75_grievances.py`.
- **Base:** origin/main.
- **How it ran:** no Anthropic key, simulated assistant only.
- **Not run here:** Claude-mode demo_check and llm_smoke. A separate local step runs them.

## Results

| Step | Result |
|---|---|
| 1. Diff stat / scope | 12 files. In-list: grievance.py (engine and api), grievance_line.py, grievance.js, grievance.css, db.py (one table plus the connect check), conversation.py (import plus a 3-line hook), console.html (1 script tag), test_rr75_grievances.py. Outside the list, all carried from earlier rounds: `app/config.py` (two Settings fields reordered, behaviour-neutral, apparently merge drift), and `tests/test_foundation.py` and `tests/test_rr16_quiet_queue.py` (table count 9→10, needed by the additive table). No edits to tests/test_hygiene.py, hygiene_hashes.json, docs/**, scripts/*smoke* or scripts/demo_check.py. This round added nothing outside scope. |
| 2. Full no-key pytest | **6651 passed** in 302 s, 0 failed. No ui_smoke failures. |
| 2b. tests/test_hygiene.py (+ rr75, foundation, rr16 queue) | 367 passed |
| 3. Simulated demo_check (port 4651) | **15/15 passed**. Server stopped. |
| 4a. New tests against `git archive origin/main` | test_rr75_grievances.py errors at collection on main because the module is missing, so it fails on base. On the branch it passes. |
| 4b. Prior findings re-probed (engine) | **33/33 pass.** All 24 strings from prior finding 1 (a to f) are now detected. All 9 from prior finding 2 are no longer detected. |
| 4c. Prior findings re-probed (HTTP, port 4652) | r21/r34-type, r23-type, r22/r35-type, r24-type and r27-type messages now open a ticket (`handled_by=operator`). The FIR/accident and thieves/cover questions (r26 and r33 type) stay with the assistant and get no ticket. |
| 4d. New adversarial probes | **14 misses and 10 false positives** on HEAD (see findings). The engine results are confirmed over HTTP. 15 of these are regressions against round 5 (fcf08e8), which handled them correctly. |
| 5. `git merge-tree --write-tree origin/main HEAD` | Clean (f4ab69e), no conflicts. |

## Findings

1. **Major (regression in this round): the new cover-question exception suppresses accusations whenever a message has a "?" and the word claim, insurance or cover.**
   - **Effect:** none of these gets a ticket. All four were detected in round 5.
     - "Cheated! paid 12000, where is my insurance?" (HTTP: answered by the assistant with "Sorry, I didn't follow that…", `handled_by=assistant`, no ticket)
     - "I got scammed, 12000 gone, is this how insurance works?" (HTTP: same outcome)
     - "My claim was rejected, total fraud. Why?"
     - "Scam! I paid for insurance and got nothing. Where is my policy?"
     - "dhokha hua, claim kab milega?"
   - **Cause:** `asks_about_cover` in `is_complaint` is checked before `_angry_at_us` and `_AIMED`, and `or "?" in raw` makes it true for any question mark anywhere. Only a `_YOU` word ("you", "company" and so on) escapes it.
   - **Fix direction:** apply the cover exception only when the message is a single question about cover, as `_only_asks` does. A grief or accusation sentence elsewhere in the message must end it.

2. **Major (regression): three more exceptions are scoped to the whole message, not to the words they excuse. This is the same class as prior finding 1.**
   - **(a) `_DOUBT_TAKEN_BACK`** deletes "thought/suspected … scam/fraud" even when the doubt is confirmed, not taken back. Missed, all caught in round 5 except the last:
     - "I thought it was a scam and now I know it is" (HTTP: no ticket)
     - "I always thought you were frauds, now it is proven"
     - "I suspected fraud and I was right, no policy after paying 12000" (also missed in rounds 4 and 5)
     - Fix direction: excuse the doubt only when a retraction follows it ("but", "sorry", "arrived", "thanks", "at first").
   - **(b) `_COMPLAIN_TO_FAMILY`** includes "them", "him", "her" and "boss", and makes "my/the" optional. Missed, both caught in round 5:
     - "I complained to them many times, no reply" (HTTP: no ticket). Here "them" is the company.
     - "I will complain to the boss of your company"
     - Fix direction: keep only family and friend nouns, and require "my".
   - **(c) `_FIR_FUTURE` with `_CLAIM_WORDS` anywhere** drops an FIR threat whenever "claim" appears, including when the claim is the grievance. Missed, all caught in round 5:
     - "Claim rejected for no reason, I will lodge an FIR" (HTTP: no ticket)
     - "My claim is pending 3 months, I will file an FIR"
     - "I will file an FIR, you rejected my claim unfairly"
     - Fix direction: excuse only when the FIR is tied to the incident ("FIR for the accident/theft"), or when the message asks which documents are needed.
   - **(d) Closed check looks only before the closed word.** Missed in rounds 5 and 6:
     - "I complained, you say it is resolved but it is not"
     - "I complained, they marked it resolved without doing anything"
     - "I complained, it got fixed, now the same problem is back and nobody answers"
     - `_closed_for_real` checks only the 4 words before "resolved/fixed". Fix direction: a negator or reversal after the word ("but it is not", "without", "again", "back") must also cancel it.

3. **Medium (regression): `_ULTIMATUM` is checked anywhere in the message, so a court date in the owner's own life becomes a complaint whenever "or", "if" or "otherwise" appears anywhere. This is the mirror of prior finding 1c.**
   - **Effect:** each of these opens a ticket, hands the owner to a person and sends "We are sorry about this. Your complaint is with our grievance officer…". All were not detected in round 5.
     - "I am going to court tomorrow for a hearing, if you call I may not pick up" (HTTP: ticket opened, `handled_by=operator`, the complaint line sent)
     - "I am going to court tomorrow, can you call Wednesday or Thursday?"
     - "Going to court tomorrow, send the link or call later"
     - "I am going to court tomorrow, otherwise free all week"
     - "Will go to court on Monday for my land case, send the link today or tomorrow"
   - **Fix direction:** count the ultimatum only in the same clause as the court phrase, or when it links a refund/payment demand to the court ("refund … or … court", "if … not … court").

4. **Medium (regression): the Hinglish "noun + nahi + verb" rule in `_OWN_COMPLAINT` treats "I do not want to complain" as a complaint.**
   - **Effect:** each of these opens a ticket and sends the complaint line. They were not detected in round 5, except the "shikayat nahi karunga" case, which was also a false positive in round 4.
     - "mujhe koi complaint nahi karni, bas renew karo" (HTTP: ticket opened, `handled_by=operator`, the complaint line sent)
     - "shikayat nahi karni mujhe"
     - "shikayat nahi karunga, bas link bhejo"
   - **Fix direction:** exclude the complaint verbs themselves (karni, karna, karunga, karungi, karenge) after "nahi". Only verbs of not being heard should count (sun, sunte, suni, li, mili).

5. **Minor (judgement call, present since round 4):** an accusation aimed at a previous provider is a complaint whenever "me" appears in the same clause.
   - **Effect:** a ticket opens.
     - "My old agent cheated me, that's why I switched to you" (HTTP: ticket opened)
     - "Other insurers cheated me, hope you are better"
   - Related false positives: "My friend said this is a scam but I trust you, please renew" and "My brother complained that the premium is high".
   - **Cause:** `_ME_VICTIM` overrides `_THIRD` in `_angry_at_us`.
   - **Fix direction:** "old", "previous", "other insurer" or "other company" as the subject of the clause should keep it third-party.

6. **Tests:** this round again added only the previous gate's exact strings (36 lines) and a few close variants. None of the forms in findings 1 to 4 is covered.
   - **Fix direction:**
     - Add every string in this report to `COMPLAINTS` or `NOT_COMPLAINTS`.
     - Before re-gating, run the round 4, round 5 and round 6 gate corpora together, so a fix for one exception cannot silently undo another.

**Note:** 24 of 52 adversarial strings failed this round. The pattern of the last three rounds is that every exception added for false positives creates new misses. The orchestrator may want to consider a different design: detect broadly, and apply a short list of narrowly anchored phrase exemptions, each with its own regression test.

## Doc lines for the orchestrator

- KNOWN_ISSUES candidate, if merged as is: "RR-75 complaint rules miss accusations that also ask about a claim or insurance ('Cheated! where is my insurance?'), confirmed doubts ('I thought it was a scam and now I know it is') and FIR threats over a rejected claim. They also open a ticket for an owner's own court date when 'or'/'if' appears, and for 'complaint nahi karni'."
