GATE FAILED

# Cloud gate: RR-75 grievances (`rr-75-grievances` at 5625a13), round 8

Judged diff: `git diff origin/main...HEAD` (origin/main ae5b88d; `rr-16-scheduler` is already in main, so main is the true base). Model opus, high effort. Run with no key (`env -u ANTHROPIC_API_KEY`). **Claude-mode demo_check and llm_smoke were NOT run here.** A separate local step runs them.

## Results

| Step | Result |
|---|---|
| 1. Diff scope | 12 files. Out-of-list: `app/config.py` (a pure reorder of two dataclass fields and their kwargs, `bsp_markup_inr`/`usd_inr` moved below `scheduler*`, which is a merge artifact with no behaviour change), and `tests/test_foundation.py` + `tests/test_rr16_quiet_queue.py` (table count 9→10, needed by the new table). There is no `app/main.py` line because routers are auto-discovered. No edits to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/**, scripts/*, .claude/**. The fix round (8cd9b90) touched only `app/engine/grievance.py` and `tests/test_rr75_grievances.py`, so nothing in this round is out of scope. |
| 1a. Prior findings, exact probes | **36/36 now pass** (all of 1a–1g complaints are detected; all of 2a–2e non-complaints are not). |
| 2. Full no-key pytest | **7095 passed**, 0 failed (241 s). The real-Chrome ui_smoke tests ran and passed. |
| 2b. tests/test_hygiene.py alone | 35 passed |
| Touched/importing tests (rr75, hygiene, foundation, rr16_quiet_queue) | 420 passed |
| 3. Simulated demo_check (127.0.0.1:4651, temp DB, throwaway code) | **15/15 passed**. Server stopped. |
| 4a. New tests vs `git archive origin/main` | fails (collection error: `app.engine.grievance` missing), as required |
| 4b. Adversarial variants (not in any corpus) | **8/50 complaints missed, 5/47 non-complaints flagged**. A further IRDAI process-question family is flagged. Confirmed over HTTP (see below). |
| 5. `git merge-tree --write-tree origin/main HEAD` | clean, no conflicts (tree c45c29d) |

HTTP confirmation (simulated server, `/api/sim/conversations/{id}/inbound` after a reminder; ticket checked via `/api/console/grievances`):

| Text | Ticket | handled_by | Want |
|---|---|---|---|
| Where is my policy? Give it by tomorrow or I will go to court | no | assistant | complaint |
| If I don't get my policy today I am going to court | no | assistant | complaint |
| You keep delaying my claim, I will file an FIR | no | assistant | complaint |
| I complained and it was resolved, but the issue came back | no | assistant | complaint |
| How do I complain to IRDAI if needed? | **yes** | operator | process question (see 2c) |
| I complained earlier and it was resolved, nobody needs to call now | **yes** | operator | not a complaint |
| My bike got damaged, I will file an FIR today, will the claim be pending till then? | **yes** | (seeded opted-out owner, so the designed opted-out path) | not a complaint |

## Findings

Every string from the previous gate now passes, but only because each string is fixed on its own. Each rule family that gate named still fails on close rewordings. The cause is the same as in rounds 6 and 7: fixed word lists (`_DEMAND`, `_OWN_LIFE`, `_CLAIM_GRIEVANCE`, `_DISPUTED_AFTER`) decide the outcome. A word missing from a list flips the result one way, and an unrelated word that is in a list flips it the other way.

1. **Major: complaints still missed, on the same rule families as the previous gate's finding 1.** In each case the assistant answers, and no ticket, clock or handoff starts.
   - (a) **Court ultimatum (prior 1b).** `_DEMAND` needs "give/send/issue … policy" or a listed phrase. Without one, any day word in `_OWN_LIFE` ("today", "tomorrow", "kal", "Friday") cancels the threat.
     - "Where is my policy? Give it by tomorrow or I will go to court" (HTTP: no ticket)
     - "If I don't get my policy today I am going to court" (HTTP: no ticket)
     - "I paid on Friday and still no policy, I will go to court"
     - "Policy kal tak bhejo warna court jaunga"
     - "Policy nahi aayi abhi tak, kal court jaunga"
     - Fix direction: a court threat with a grievance anywhere in the sentence (no policy, not received, paid and nothing) should count. `_OWN_LIFE` should exempt only when it names an own-life matter (hearing, case, land, divorce), not a bare day word.
   - (b) **FIR over a claim (prior 1e).** `_CLAIM_GRIEVANCE` is still a fixed list, and "delaying", "processing", "on hold" and "since march" are not in it.
     - "You keep delaying my claim, I will file an FIR" (HTTP: no ticket)
     - "No one is processing my claim, I will file an FIR"
     - "My claim is on hold since march, I will file an FIR"
   - (c) **Disputed closed complaint (prior 1f).** `_DISPUTED_AFTER` matches "problem is back" but not "the issue came back".
     - "I complained and it was resolved, but the issue came back" (HTTP: no ticket)
     - "Issue came back after I complained and they resolved it"

2. **Major: false positives.** Each one opens a ticket, hands the owner to a person, stops reminders and sends the complaint line.
   - (a) **Closed complaint plus a bystander word (prior 2d family).** Any of "still", "nobody" or "again" within 10 words after "resolved/fixed" is read as a dispute.
     - "I complained earlier and it was resolved, nobody needs to call now" (HTTP: ticket, operator)
     - "I complained earlier, it was fixed, still happy with you"
     - "I complained once, resolved quickly, still a happy customer"
     - "My complaint was resolved, nobody to blame"
     - "I complained before and it got resolved, again thanks"
   - (b) **Claim FIR plus a grievance word inside a question (prior 2b family).** `_CLAIM_GRIEVANCE` is checked over the whole sentence, so the owner's own question re-enables the threat.
     - "My bike got damaged, I will file an FIR today, will the claim be pending till then?" (ticket opened over HTTP)
   - (c) **Judgement call, not raised before: IRDAI process questions.** `_THREATENS` ("complain/report/escalate … to IRDAI") runs before any question check, so asking how to reach the regulator opens a ticket:
     - "How do I complain to IRDAI if needed?" (HTTP: ticket, operator)
     - "How can I complain to IRDAI?"
     - "What is the process to complain to IRDAI?"
     - "If needed, how to escalate to IRDAI?"
     - "Kya main IRDAI me complaint kar sakta hu?"
     - The module's own design says "a plain question about the process is not" a complaint, yet "What is the grievance process?" is exempt while these are not. Compliance should decide whether an IRDAI process question routes to the grievance officer. If it should, add it as an explicit rule with a test. If not, these are false positives.

3. **Minor: test corpus.** The writer added all 36 previous-gate strings (COMPLAINTS is now 131 and NOT_COMPLAINTS 85). But the corpus still holds only strings a gate has already probed, which is why every round passes its own corpus and fails on rewordings. Each rule (court ultimatum, claim FIR, closed/disputed, cover question, third party, doubt/retraction, negation, IRDAI) should get a small set of written-ahead paraphrases, at least 3 positive and 3 negative per rule, including the strings in findings 1 and 2.

4. **Minor, out of scope but harmless:** `app/config.py` carries a field-order-only change, from a merge resolution. Ask the writer to restore main's order so the file drops out of the diff.

## Doc lines for the orchestrator
- Grievance fixed lines for compliance review are unchanged this round (`app/channel/grievance_line.py`): `complaint_received_line()`, `grievance_line()`, plus `handoff.pay_paused` when a payment link is paused. The officer details are synthetic placeholders (`RENEWALS_GRIEVANCE_OFFICER_NAME/_EMAIL/_PHONE`).
- Claude-mode demo_check and llm_smoke were not run in this VM (no key). The local step must run them.
