GATE FAILED

# Cloud gate: RR-75 grievances (`rr-75-grievances`), round 2

Head judged: `d3a76d6` (fix commit `2dab389`, merge of `origin/main` in `53fc83f`, latest `origin/rr-16-scheduler` merged). Diff: `git diff origin/rr-16-scheduler...HEAD`. Read-only gate: no product code or tests were edited.

Claude-mode `demo_check` and `llm_smoke` were **not** run here, because this VM has no Anthropic key. A separate local step runs them.

## Results

| Step | Result |
|---|---|
| 1. Diff scope | 11 files. 9 are in the writer's list. `tests/test_foundation.py` (`NINE_TABLES` set) and `tests/test_rr16_quiet_queue.py` (assert and docstring) are outside it, but they are the one-line edits round 1 asked the orchestrator to allow. `app/db.py` also rewrites the `connect()` new-table check: it now counts all `TABLES` instead of looking at `TABLES[-1]`. That goes past "one table", but it is the fix round 1 finding 1 asked for. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/**`, `scripts/*smoke*`, `scripts/demo_check.py`, `app/channel/templates.py` or `.claude/**`. |
| 2. Full no-key pytest | **4223 passed**, 0 failed (148 s). The real-Chrome ui_smoke tests passed in this VM. |
| 2. `tests/test_hygiene.py` alone | 35 passed |
| 2. Touched tests (`test_rr75_grievances`, `test_foundation`, `test_rr16_quiet_queue`, `test_hygiene`) | 235 passed |
| 3. Simulated demo_check (127.0.0.1:4651, temp DB, throwaway code) | **15/15 passed**. Server stopped afterwards. |
| 4a. New tests against the base | Against an `origin/rr-16-scheduler` archive, the new file fails at collection (no `app.engine.grievance`). Against the branch with only the `conversation.py` hook removed, 6 of 52 fail: ticket and handoff, reminders stop, one open ticket, complaint plus STOP, opted-out complainant, repeat while held. The detection, clock, API and 409 tests are unit tests on the new modules. |
| 4b. Adversarial probes (engine and HTTP) | 2 new Major findings and 1 Medium (below) |
| 5. `git merge-tree --write-tree origin/main HEAD` | Clean, no conflicts (main at `7f878ad`) |

### Round 1 findings, re-probed

| # | Original probe | Now |
|---|---|---|
| 1 | `grievances` missing from `db.TABLES`; reset 500 after a complaint; `connect()` misses the table | **Fixed.** `grievances` is the last entry of `TABLES`. Over HTTP: a complaint, then `POST /api/demo/reset` returns 200 and the open list is empty afterwards. A file whose `grievances` table was dropped gets it back on `db.connect()`. |
| 2 | 6 false positives | **Fixed.** All 6 now give 0 tickets through `handle_inbound` (one was handed off by the simulated assistant's "did not understand twice" rule, which is not a grievance). New false positives in finding 2 below. |
| 3 | False negatives | **Fixed** for all 7 listed phrases (engine path: ticket and handoff). Devanagari "शिकायत करूंगा" is still not detected, as agreed: noted for RR-74. New false negatives in finding 3 below. |
| 4 | Opted-out complainant gets nothing | **Resolved by design:** the fixed `messages_stopped` line is sent and the ticket opens. The owner gets no grievance contact. See finding 5. |
| 5 | Reopen gives a 500 | **Fixed:** 409 |
| 6 | "Payment link paused" text lost | **Fixed.** Engine path with a pending payment: the reply ends with `handoff.pay_paused`, and `payment_link_paused` is audited. |
| 7 | Unclear stop plus complaint gets no confirm card | **Fixed** when no person holds the conversation ("STOP fraud" and "stop it, I will complain" get the `stop_confirm` list). Still broken while a ticket is open: see finding 1. |
| 8 | Weak test asserts | **Fixed** (the mask is checked on the shown number; `reminders.blocked(...) == WITH_A_PERSON`) |
| 9 | Complaint line resent while held | **Fixed** (the second complaint sends nothing) |
| 10 | `console.html` merge conflict | **Fixed** (merge-tree is clean) |

## Findings

1. **Major (regression of rule R-6, opt-out at any time): a STOP is ignored while a grievance ticket is open.**
   - Where: `app/engine/grievance.py`, `handle_complaint`. `if held: return True` comes before the opt-out intent is read, and `conversation._before_the_assistant` then returns without reaching its STOP and confirm branches.
   - Probe: complaint "fraud, legal notice" (ticket opens, a person holds the conversation), then "stop messaging me, you cheated me" (intent `stop`). The owner is **not opted out** and nothing is sent.
   - "STOP. You cheated me." and "STOP fraud" (intent `confirm`) get no confirm card.
   - On the base, the same "stop messaging me, you cheated me" while a person holds the conversation opts the owner out (checked on an `origin/rr-16-scheduler` archive).
   - After the operator hands back, reminders go out again to an owner who typed STOP.
   - Fix: act on the STOP or confirm intent before the `held` early return, or return False on `held` so the base path runs. The base already handles STOP and confirm while a person holds the conversation and stores the typed text.

2. **Major: new false positives open a ticket, hand off to a person, pause the pay link and stop reminders.** Each of these returned `is_complaint == True`. The first one also went through the real HTTP path: `POST /api/sim/conversations/{id}/inbound` opened a ticket that showed in `GET /api/console/grievances`.
   - "kal fir karunga payment" and "abhi nahi, fir karunga": in Hinglish, *fir* means "phir" (then, later). The rule `fir (?:karunga|…)` treats it as FIR.
   - "chor do, baad me dekhte hai": *chor do* is the common spelling of "chhod do" (leave it). The bare `chor` in `_STRONG` catches it.
   - "kya ye company irdai me registered hai": `irdai (?:mein|me|…)` catches an information question.
   - "I need the policy copy to file a police report for the theft" and "I will go to the police station for the accident report, then pay": the threat-verb window `file|go … police` catches ordinary motor theft and accident steps.
   - "please contact my lawyer for the documents" and "please inform my advocate, he handles my papers".
   - "This is not fake right? send the link": `fake` is in `_WEAK` but not in `_NEGATED`.
   - "I got a scam call yesterday so checking this link is real".
   - "No cheating in the price I hope, send the quote": `_STRONG` ignores negation.

3. **Medium: new false negatives.**
   - The negation window `no|not|never|nahi … {0,3} words … fraud` cancels real complaints:
     - "No, this is fraud"
     - "nahi, ye fraud hai"
     - "Never got my refund, fraud"
     - "I did not authorise this charge, fraud"
   - The question-start rule drops exclamations:
     - "What a fraud company"
     - "How dare you, this is fraud"
     - "kya fraud hai ye"
     - "Why is this a scam"
   - Other wording not covered: "you are thieves", "I will take you to court", "main court jaaunga".

4. **Nit (wording, compliance review):** when a complaint comes with an unclear stop, the owner gets "… Reminders to you are stopped." and then right away the confirm card "I have not stopped anything yet. Do you want me to stop all renewal messages…". Read together, the two lines contradict each other.

5. **Nit:** for an opted-out complainant, `handle_complaint` calls `raise_handoff(..., message=complaint_reply(...))`. That send is always refused, so every such complaint leaves a `send_refused` audit row. The owner gets only `messages_stopped` and no grievance contact or Bima Bharosa link. This is a deliberate choice; the orchestrator or compliance should confirm it.

## Doc lines for the orchestrator

- Fixed lines for compliance review (`app/channel/grievance_line.py`):
  - `complaint_received_line()`: "We are sorry about this. Your complaint is with our grievance officer {name}, who will reply within 14 days. Contact: {email} or {phone}. You can also use IRDAI Bima Bharosa: https://bimabharosa.irdai.gov.in/ Reminders to you are stopped." When a pay link is open, the standard `handoff.pay_paused` sentence is added.
  - `grievance_line()`: "For a complaint, write to our grievance officer {name} at {email} or {phone}. You can also reach IRDAI through Bima Bharosa: https://bimabharosa.irdai.gov.in/"
- The officer details are placeholders (`RENEWALS_GRIEVANCE_OFFICER_NAME`, `_EMAIL`, `_PHONE`) and must be set before launch.
- The reminder templates in `app/channel/templates.py` do not carry the grievance line yet. Where it should go is in the writer's report.
- Known gap for RR-74: Devanagari complaint wording is not detected.
- Known gap (finding 5): an opted-out owner who complains gets no grievance contact.
