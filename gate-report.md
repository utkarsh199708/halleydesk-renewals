GATE FAILED

# Cloud gate RR-75 grievances, round 3

Branch `rr-75-grievances` at `db94961`, judged as `git diff origin/rr-16-scheduler...HEAD` (base `ee65f7a`, which is an ancestor of HEAD). Checked out detached and read-only. No product code or tests were edited.

Claude-mode demo_check and llm_smoke were **not run here**: this VM has no Anthropic key. A separate local step runs them.

## Results

| # | Check | Result |
|---|-------|--------|
| 1 | Prior finding 1 (STOP ignored while a ticket is open and a person holds the conversation) | **Fixed.** On `held`, `handle_complaint` now returns False, so the base STOP and confirm path runs. "stop messaging me, you cheated me" → opted out. "STOP. You cheated me." and "STOP fraud" → confirm card. "STOP" and "band karo, dhokha hai" → opted out. After hand-back, reminders are blocked with "Opted out". |
| 2 | Prior finding 2 (false positives) | **Fixed for the exact strings only.** All 10 strings from the previous gate are now in `NOT_COMPLAINTS` and pass. New strings of the same kinds are still detected (finding 1 below), one of them through the real HTTP path. |
| 3 | Prior finding 3 (false negatives) | **Fixed for the exact strings only.** All 11 strings are now in `COMPLAINTS` and pass. New strings of the same kinds are still missed (finding 2 below). |
| 4 | Prior finding 4 (contradicting lines) | **Fixed.** With an unclear stop, the complaint line leaves out "Reminders to you are stopped." and the confirm card follows. |
| 5 | Prior finding 5 (`send_refused` row for an opted-out complainant) | **Fixed.** An opted-out complainant gets a ticket and the usual "Messages are stopped…" line. The audit trail has no `send_refused` row: `message_in, owner_replied, v2_status_pushed, grievance_opened, message_out`. Not sending the grievance contact to an opted-out owner is still a choice for the orchestrator or compliance to confirm. |
| 6 | Diff stat: files outside the allowed list | `app/config.py` (field order changed while merging main and rr-16-scheduler; no behaviour change). `tests/test_foundation.py` and `tests/test_rr16_quiet_queue.py` (table-count pins moved from 9 to 10, which the new table needs). See nit 4. No edits to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/**, scripts/*smoke* or scripts/demo_check.py. `app/main.py` is unchanged: routers are found automatically through `pkgutil`. |
| 7 | Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 … pytest -q -p no:cacheprovider`) | **4407 passed** in 112 s, 0 failed. The real-Chrome ui_smoke tests ran and passed. |
| 8 | tests/test_hygiene.py on its own | 35 passed |
| 9 | Touched or importing tests (test_rr75_grievances, test_foundation, test_rr16_quiet_queue) | 226 passed |
| 10 | Simulated demo_check (port 4651, temp DB, throwaway access code) | **15/15 passed**. Server stopped. |
| 11 | New tests against the base (`git archive origin/rr-16-scheduler`) | **Run alone on the base:** the file does not import (no `app.engine.grievance`), as expected. **Base plus the branch's new modules, without the conversation hook:** 7 behaviour tests fail. These cover handoff, reminders stop, one ticket, STOP plus complaint, the opted-out line, a repeat while held, and no `send_refused` row. The other 71 tests pass because they test only the module. **Updated pins on the base:** 3 tests fail as expected. The two new held-path STOP tests pass on that copy, because the base already handles STOP and confirm. |
| 12 | Adversarial probes (engine and HTTP path), at least 3 per rule | 15 false-positive probes: 15 detected. 12 false-negative probes: 9 missed. 1 new flow gap. See the findings. |
| 13 | `git merge-tree --write-tree origin/main HEAD` | Clean, exit 0 (tree `b040e2e`), no conflicting files. |

## Findings

1. **Major (same kind as prior finding 2): new false positives.** Each one opens a ticket, hands the conversation to a person, pauses the pay link and stops reminders. The fix added the gate's exact strings to the test lists rather than fixing each kind of mistake. Every input below returned `is_complaint == True`. The first one also went through `POST /api/sim/conversations/{id}/inbound`: it opened a ticket listed by `GET /api/console/grievances` and set `handled_by=operator`.
   - *chor do* with a pronoun (rule `(?:aap|tum|ye|yeh) (?:log )?chor`): "ye chor do, baad me dekhte hai" and "tum chor do yaar, main khud kar lunga". The bare "chor do, baad me dekhte hai" now passes, but the pronoun form, which is just as common, does not.
   - `dhok\w*` catches "dhokla": "main dhokla kha raha hu, baad me payment karta hu".
   - `(?:go|going) to (?:the )?court` and `court (?:mein|me)`: "I have to go to court tomorrow for a hearing, will pay after" and "court me date hai kal, parso payment karunga".
   - `_THREATENS` future-verb window: owners checking that the agent is registered. "I will go and check on the IRDAI website if you are registered" and "I'll reach out after checking IRDAI site".
   - The `_WEAK` question exemption works only when the message starts with a question word. "What is the grievance process?" is not a complaint, but "Please tell me the grievance process" and "Please send the grievance officer contact for my records" are.
   - Asking about cover: "I want a policy that covers fraud and theft" and "Fraud protection add-on available?".
   - Fraud elsewhere: "my friend got a fake policy from another agent, I want a genuine one". `_ELSEWHERE` lists only calls, SMS, messages, emails, links and numbers.
   - Other matches: "send me the cheat sheet of addons", "I need to file a case for my claim, how?", and "the price is not a loot, good deal" (`_NEGATED` does not cover `loot`).

2. **Medium (same kind as prior finding 3): new false negatives.** Each input below returned `is_complaint == False`, so the assistant answers a complaint and no ticket or 14-day clock starts.
   - The negation window still cancels "nahi" when it comes right before "fraud" or "scam": "Refund nahi, fraud" and "service nahi. scam company". Punctuation is removed first, so "nahi fraud" counts as negated.
   - Hinglish puts the verb last, and `_THREATENS` only reads the verb first: "IRDAI ko report karunga", "IRDAI ko likhunga" and "police me report karunga".
   - Accusing questions: "Are you people frauds?" "Is this fraud? you took my money twice" is missed because `_FIRST_PERSON` has no "my".
   - Plural noun not matched: "you are cheaters". `cheat(?:ed|ing|s)?` does not match it, which is the same kind of miss as "you are thieves".
   - No verb after the future: "I am going to IRDAI". `_FUTURE` needs one of go, write, reach, file or take after it.

3. **Medium (new, flow): a complaint made while a person already holds the conversation for another reason gets no reply.**
   - Where: `app/engine/grievance.py`, `handle_complaint`. `held` is True only when an **open ticket** exists. Otherwise the code calls `conversation.raise_handoff(..., message=reply)`, which returns False and sends nothing when `handled_by == 'operator'`.
   - Probe: "I want to talk to a person" (hands off), then "This is fraud, legal notice". A ticket opens, but no messages are sent.
   - The owner never gets the grievance officer's contact, the 14-day promise or the Bima Bharosa link. This contradicts the docstring ("answer with the fixed line").
   - Fix direction: when a person already holds the conversation and this complaint opened a new ticket, send the complaint line directly.

4. **Nit (scope):** three files are outside the allowed list.
   - `app/config.py` has its fields reordered by a merge resolution (`bsp_markup_inr` and `usd_inr` moved below `scheduler*`; no behaviour change).
   - `tests/test_foundation.py` and `tests/test_rr16_quiet_queue.py` (an rr-16 file) have their table-count pins changed. Adding a table makes these edits necessary.
   - The writer also merged `origin/main` into the branch several times, although the instructions said to merge `origin/rr-16-scheduler`. The only effect on the diff is the `config.py` reorder.
   - These are justified, but the orchestrator should note them, along with the rr-16 test edit, when stacking.

## Fixed lines for compliance review (unchanged wording, listed for the record)

- Complaint reply, `grievance_line.complaint_received_line()`: "We are sorry about this. Your complaint is with our grievance officer {name}, who will reply within 14 days. Contact: {email} or {phone}. You can also use IRDAI Bima Bharosa: https://bimabharosa.irdai.gov.in/ Reminders to you are stopped."
  - With an unclear stop, the last sentence is left out.
  - When a payment link is paused, the existing `handoff.pay_paused` sentence is added.
- Grievance contact helper, `grievance_line.grievance_line()`, kept for the reminders and not yet wired into them: "For a complaint, write to our grievance officer {name} at {email} or {phone}. You can also reach IRDAI through Bima Bharosa: https://bimabharosa.irdai.gov.in/"
- Placeholder officer from config: "Meera Kulkarni (placeholder grievance officer)", grievance.officer@example.com, +910000000199.

## Doc lines the orchestrator may add (not written by the gate)

- KNOWN_ISSUES (RR-75): complaint detection is rules only and imperfect. Hinglish verb-last threats ("IRDAI ko report karunga") and "nahi" next to "fraud" are missed. A few everyday phrases ("ye chor do", "go to court for a hearing", "check on the IRDAI website") open a ticket and hand off to a person.
- KNOWN_ISSUES (RR-75): an owner who has opted out and then complains gets a ticket and the "messages stopped" line, but not the grievance contact. Compliance to confirm.
- KNOWN_ISSUES (RR-75): the grievance contact line is not yet in the reminder templates. Those templates are a founder-approved contract.
