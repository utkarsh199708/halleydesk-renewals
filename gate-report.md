GATE FAILED

# Cloud gate: RR-75 grievances (`rr-75-grievances`), round 4

Checked out read-only at `origin/rr-75-grievances` = `cfbfb0a` and judged against `origin/rr-16-scheduler` = `c7ac105`, which is an ancestor of the branch. The one fix commit this round is `6cd66ee`. It changes `app/engine/grievance.py` and `tests/test_rr75_grievances.py`.

No Anthropic key exists in this VM, so every run used `env -u ANTHROPIC_API_KEY`. **Claude-mode demo_check and llm_smoke were NOT run here.** A separate local step runs them.

## Results

| Step | Result |
|---|---|
| Prior finding 1 (false positives): all 17 original probes | PASS. All return `is_complaint == False`, including the bare "chor do", "What is the grievance process?" and all the others. |
| Prior finding 2 (false negatives): all 9 original probes | PASS. All return `True`. |
| Prior finding 3 (a person already holds the conversation, so no reply) | PASS over real HTTP. On renewal 3 I sent "I want to talk to a person", then "This is fraud, legal notice". The owner got the fixed line (officer name, 14 days, email and phone, Bima Bharosa link). One ticket is listed by `GET /api/console/grievances` with `days_left` 14. |
| Prior finding 4 (scope nit) | Unchanged. It is still justified (see finding 3 below). |
| Fresh variants of each rule (engine + HTTP) | **FAIL.** There are regressions on common complaint forms (finding 1) and new false positives of the same kinds as before (finding 2). |
| 1. Diff scope | Writer-authored files are all in the allowed list, except the carried nit (`app/config.py` reorder, and the table-count pins in `tests/test_foundation.py` and `tests/test_rr16_quiet_queue.py`). The other files in `git diff origin/rr-16-scheduler...HEAD` (`.github/workflows/deploy.yml`, `docs/ops/**`, `app/dealer/*`, `app/security.py`, `app/api/health.py`, `tests/test_rr129_*`, `tests/test_rr81_*`) are byte-identical to `origin/main`. They arrived through merges of `origin/main`, so the writer did not write them. There are no edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*` or `scripts/demo_check.py`. The router is auto-discovered (`app/api/__init__.py`), so `app/main.py` is untouched. |
| 2. Full no-key pytest | 5281 passed, 0 failed, 0 skipped (222.7 s). The real-Chrome ui_smoke tests ran and passed. |
| 2b. `tests/test_hygiene.py` alone | 35 passed |
| 3. Simulated demo_check (127.0.0.1:4651, temp DB, throwaway code) | 15/15 passed. The server was stopped. |
| 4a. Branch `tests/test_rr75_grievances.py` on base `origin/rr-16-scheduler` | Fails: collection error, because `app.engine.grievance` does not exist there. |
| 4b. Same file on round 3's code (`6cd66ee^`) | 25 failed, 78 passed. The 25 new cases are exactly the previous gate's probe strings plus the held-conversation test. |
| 5. `git merge-tree --write-tree origin/main HEAD` | Clean (tree `8389264`), no conflicting files. |

## Findings

1. **Major (regression in this round): ordinary complaints that round 3 caught are now missed.** In each case below the assistant answers, and no ticket, 14-day clock or handoff starts.
   - **Cause:** `is_complaint` now builds `raw` with `.replace("'", "")` and then runs `plain = consent.normalise(raw_clean)`. Contractions become `ill`, `im` and `youre`, but `_ME` lists `i ll` and `i m`, and `_AIMED` and `_YOU_FRAUD` need the word `you`. The rewrite also narrowed several rules. The new tests only cover the previous gate's exact strings, so none of these forms is tested.
   - **Caught on `6cd66ee^`, missed on HEAD (checked on both):**
     - "I'll complain"
     - "I'll file a complaint"
     - "I'm filing a complaint"
     - "You're a fraud"
     - "Total fraud!"
     - "I will write to IRDAI"
     - "complaint karunga"
   - **Also missed on HEAD:**
     - "you're frauds", "youre a scam" and "you're scammers"
     - "Scammers!" and "Cheats!"
     - "I was scammed by you" and "I got scammed"
     - "I'll write to IRDAI about this", "I am writing to IRDAI" and "main IRDAI ko likh dunga" (`_FUTURE_TAIL` only accepts `likh…unga` as one word, so "likh dunga" fails)
     - "Is this a scam? I paid and got nothing" and "Is this fraud? I paid 12000 and no policy" (`_GRIEF` has no "paid")
     - "I'm going to report this to the police"
   - **HTTP proof** (`POST /api/sim/conversations/{id}/inbound`, simulated mode):
     - "I'll file a complaint" on renewal 14 and "Total fraud!" on renewal 19 were answered by `simulated` (the assistant).
     - `handled_by` stayed null, and no ticket appeared in `GET /api/console/grievances`.
   - **Fix direction:**
     - Normalise contractions the same way for every rule ("I'll" becomes "i ll", "you're" becomes "you re"), or make the rules accept both forms.
     - Keep a larger fixed corpus in the tests (contractions, a bare noun with an intensifier, plural nouns, passive "was scammed", "write to IRDAI", Hinglish "kar dunga" and "likh dunga").
     - Re-run round 3's complaint list as regression cases.

2. **Medium (same kind as prior findings 1 and 2): new false positives.** Each one opens a ticket, hands the conversation to a person, pauses the pay link and stops reminders.
   - **Hinglish negation after the noun.** `_NEGATED` handles "complaint nahi" but not "shikayat nahi".
     - "koi shikayat nahi", "koi shikayat nahi hai, thanks" and "mujhe koi shikayat nahi"
     - Over HTTP, renewal 48 ("koi shikayat nahi hai, thanks") opened a ticket.
     - Round 3 had the same miss.
   - **Asking for the officer's contact in the first person.** `_OWN_COMPLAINT` matches `I … grievance`. The prior probe passes only because its "my" comes after "grievance".
     - "I want the grievance officer number for reference", "I need the grievance officer email" and "Please share my grievance officer details"
     - Over HTTP, renewal 32 opened a ticket.
     - This matters because the reminders are meant to carry the grievance line, so owners will ask for it.
   - **Court with a future verb.** The rule `(?:will|ll|gonna|going to) (?:go to|file in|approach) (?:the )?court` matches:
     - "I will go to court on Monday for my land case, remind me later"
     - The probe "I have to go to court…" passes only because it says "have to".
   - **Cheating done by someone else.** `cheated` is in `_STRONG`, and there is no check for someone other than this company:
     - "my neighbour was cheated by some other agent, so I am careful"
     - "my friend was cheated by a fake agent last year"
   - **A past complaint that has been resolved:**
     - "I complained earlier but it is resolved now, thanks"
     - "I complained last year, but you fixed it"
   - **A regulator mention that is not a threat.** `_THREATENS` matches `report\w*` within five words of "irdai":
     - "I'll report back after checking the IRDAI rules"

3. **Nit (scope, carried from round 3, unchanged):**
   - `app/config.py` has fields reordered by a merge resolution, with no change in behaviour.
   - `tests/test_foundation.py` and `tests/test_rr16_quiet_queue.py` (an rr-16 file) have their table-count pins changed. Adding a table makes these edits necessary.
   - The writer merged `origin/main` again this round (`9546d0b`), although the instructions said to merge `origin/rr-16-scheduler`. The only effect on the RR-75 diff is the `config.py` reorder. Everything else that came in through those merges is identical to `origin/main`.
   - The orchestrator should note these when stacking.

## Doc lines for the orchestrator

- RR-75 fixed reply sent on a complaint, for compliance review (`app/channel/grievance_line.complaint_received_line`):
  > "We are sorry about this. Your complaint is with our grievance officer {name}, who will reply within 14 days. Contact: {email} or {phone}. You can also use IRDAI Bima Bharosa: https://bimabharosa.irdai.gov.in/ Reminders to you are stopped."

  The last sentence is dropped when the same message is an unclear stop.
- The reminder grievance line (`grievance_line.grievance_line`) is not yet in the reminder templates. This is by design, because the reminder wording is founder-approved:
  > "For a complaint, write to our grievance officer {name} at {email} or {phone}. You can also reach IRDAI through Bima Bharosa: https://bimabharosa.irdai.gov.in/"
- The officer details are synthetic placeholders (`RENEWALS_GRIEVANCE_OFFICER_NAME`, `_EMAIL` and `_PHONE`). They must be set before a real launch.
- Claude-mode demo_check and llm_smoke were not run in this VM, because no key is available. The local step must run them.
