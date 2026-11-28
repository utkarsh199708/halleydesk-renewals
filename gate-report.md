GATE FAILED

# Cloud gate: RR-75 grievances (`rr-75-grievances`), round 6

HEAD checked: `331fa58` (fix commit `34bcc6b`, then a merge of origin/main). Base: `origin/main` (rr-16-scheduler is now merged into main). Checkout was read-only and detached. No product code or tests were edited.

Claude-mode demo_check and llm_smoke were **not run here**, because no Anthropic key exists in this VM. A separate local step runs them.

## Results

| Step | Result |
|---|---|
| 1. Diff scope (`git diff origin/main...HEAD --stat`) | 12 files. In list: grievance.py (engine and api), grievance_line.py, grievance.js/.css, db.py table, conversation.py hook (2 lines), console.html script tag (1 line), tests/test_rr75_grievances.py. Outside the list: `app/config.py`, `tests/test_foundation.py`, `tests/test_rr16_quiet_queue.py` (see finding 4). No edits to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/**, scripts/*smoke*, scripts/demo_check.py. |
| Round-6 fix commit scope | Only `app/engine/grievance.py` and `tests/test_rr75_grievances.py`, both in the list. |
| 2. Full no-key pytest | **5879 passed** in 196 s, exit 0. No ui_smoke failures. |
| tests/test_hygiene.py, plus test_rr75 / test_foundation / test_rr16_quiet_queue | 367 passed |
| 3. Simulated demo_check (port 4651, temp DB, throwaway code) | **15/15 passed**. Server stopped and temp DB removed. |
| 4. New tests against `git archive origin/main` | test_rr75_grievances.py fails on base (collection error, because `app.engine.grievance` is missing) and passes on the branch. |
| 4. Prior finding 1 (a)–(f): all 24 strings, engine path | All now detected. HTTP spot checks r15, r17, r19, r28: ticket opened, `handled_by=operator`, the complaint line sent. r25 ("meri shikayat nahi sunte aap log") opened a ticket and got the fixed "messages band hain" line, because that seeded owner is opted out. That is by design. |
| 4. Prior finding 2: all 9 strings, engine path | None detected now. HTTP r34 (thieves/insurance): no ticket, assistant answered. HTTP r32 (FIR claim question): no ticket. |
| 4. Adversarial probes, about 100 new strings | **Regressions and misses found** (findings 1–3) |
| 5. `git merge-tree --write-tree origin/main HEAD` | Clean (`fae4c94`), no conflicts |

## Findings

1. **Major (regression in this round): the new "asks about cover" exception covers the whole message, so complaints that mention a claim or insurance are no longer caught.**
   - **Cause:** `asks_about_cover` in `is_complaint()` (`app/engine/grievance.py`) returns False when all three of these hold anywhere in the message:
     - a "?" (or the message starts with a question word);
     - "claim", "claims", "insurance" or "cover…";
     - no `_YOU` word.
   - **Effect:** this check runs before the anger and fraud checks, so it turns them off. It is the same message-wide pattern that prior finding 1 asked the writer to remove.
   - **Missed on HEAD, all caught on round 5 (`9805054`):**
     - "Total fraud! Where is my insurance policy?"
     - "This is a scam. I paid for insurance twice and no policy. Why?"
     - "My claim was rejected. Total fraud. Why?"
     - "Cheated! Claim rejected after 2 months, why?"
     - "Scammers! Where is my claim money?"
     - "This insurance is a scam, why did I pay?"
     - "Pure scam. Claim not settled in 3 months, what is going on?"
     - "Is this a scam? I paid for insurance and got nothing"
     - "I got cheated on my claim, what now?"
     - "claim rejected, I was cheated. why?"
     - "Why was my claim rejected? This is fraud"
     - "Cheaters!! where is my policy? paid insurance 2 weeks ago"
     - "Is this a scam? Why is my claim not paid?"
   - **HTTP evidence:** r39, r48, r60 and r1 were all answered by the simulated assistant ("I'm Ria, an automated assistant…" or "Sorry, I didn't follow that…"). They stayed `handled_by=assistant` with no ticket. Claim disputes are a core grievance case, so this is worse than the false positives the exception was added to fix.
   - **Fix direction:**
     - Scope the exception to the clause that asks about cover.
     - Never apply it to a clause that holds an anger word or an aimed fraud word.
     - Never apply it when another clause holds a grievance. One way to check: strip the cover question's own clause and re-test the rest.

2. **Medium: prior finding 1(b) is fixed only for its literal string. A family member who was cheated is still missed whenever the accusation clause names them.**
   - **How the literal string passes:** "My father paid 12000 and got cheated, no policy yet" is caught only because the clause split at "and" leaves "got cheated" without the word "father".
   - **Still missed:**
     - "My father was cheated, no policy and no refund"
     - "My father got cheated, he paid 12000, still no policy"
     - "My mother was cheated. Paid twice."
     - "My father was scammed"
     - "My brother got scammed, he paid you 9000" (caught on round 5; regression)
   - **HTTP evidence:** r2 opened no ticket. The simulated assistant raised an unrelated handoff ("an endorsement").
   - **Why this matters:** prior finding 1(b) stated that family members often manage the policy.
   - **Fix direction:** treat a first-person possessive relative ("my father", "my mother", "meri maa" and so on) as the owner's side, not as a third party. Only "someone else was cheated by another agent or insurer" should be excused. Add the strings above to the test corpus.

3. **Medium: other new misses and false positives in the round-6 rules.**
   - **(a) The closed-complaint check ignores negation that comes after the closed word.**
     - "I complained, you said it was resolved but it is not"
     - "I complained, they marked it resolved but nothing happened"
     - "you said it is fixed but it is not, I complained 3 times"
     - HTTP r4: answered by the assistant, no ticket.
   - **(b) "stole" is not an anger word.** "you stole my money" is missed (HTTP r5: assistant answered, no ticket), and so is "you took my money and gave nothing".
   - **(c) Contractions typed without the apostrophe are not expanded.**
     - "Thats a scam" and "thats fraud" are missed. "That's a scam" is caught.
     - "It's all a scam" and "scam by your company" / "another scam by your company" are also missed.
   - **(d) Hinglish "complaint hai meri" is missed.** "meri complaint hai" is caught.
   - **(e) False positives.**
     - "My wife complained about the price but please renew": HTTP r6 opened a ticket, set `handled_by=operator` and sent the complaint line. `_COMPLAIN_TO_FAMILY` covers only "complained to my wife", not "my wife complained".
     - "my friend said it is a scam, is it?" is detected.
   - **Judgement calls, not counted:**
     - "Tomorrow I will go to court" and "I will go to the police" name no target.
     - "I will file an FIR for this theft of my money" is excused by the claim-word check.
   - **Fix direction:** add every string in findings 1–3 to `COMPLAINTS` / `NOT_COMPLAINTS` as regression cases.

4. **Minor (scope): `app/config.py` is outside the file list.**
   - **What changed:** the diff against main only moves `bsp_markup_inr` and `usd_inr` below the scheduler fields, in the dataclass and in `get_settings()`. It is a merge-resolution artefact with no change in behaviour.
   - **Fix:** restore main's order so the PR does not touch a file it does not own.
   - **Test edits are justified:** the edits to `tests/test_foundation.py` and `tests/test_rr16_quiet_queue.py` only update the table count for the new `grievances` table.

## Doc lines for the orchestrator

- RR-75 round 6:
  - Prior findings 1(a)–(f) and 2 now pass for their exact strings.
  - The new claim/insurance question exception covers the whole message. It silences claim-dispute complaints that round 5 caught (finding 1).
  - Re-gate after the fix. On the next round, run the full adversarial corpus from rounds 4–6 against the engine, not only the listed strings.
- Claude-mode demo_check and llm_smoke for rr-75 must still be run locally with a key.
