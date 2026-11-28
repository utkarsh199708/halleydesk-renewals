GATE FAILED

# Cloud gate: RR-75 grievances (`rr-75-grievances`), round 1

Checked: `origin/rr-75-grievances` at 576a5f2, diff against `origin/rr-16-scheduler` (1f30cdb; the base has not moved since the branch started). The check was read-only. Product code and tests were not changed.

## Results

| Step | Check | Result |
|---|---|---|
| 1 | Files changed vs the allowed list | PASS. 9 files, all in the list: `app/api/grievance.py`, `app/channel/grievance_line.py`, `app/engine/grievance.py`, `web/js/grievance.js`, `web/css/grievance.css`, `tests/test_rr75_grievances.py` (all new), plus additive lines in `app/db.py` (+15, one table, two indexes), `app/engine/conversation.py` (+5/-1, import and hook), `web/console.html` (+1 script tag). `app/main.py` is unchanged: routers are auto-included. No edits to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/**, scripts/*smoke*, scripts/demo_check.py, templates.py, app/ai/*, or console.js. |
| 2a | Full no-key pytest (`env -u ANTHROPIC_API_KEY ... pytest -q`) | **FAIL. 3 failed, 3212 passed** (68.5 s). Failing: `test_foundation.py::test_schema_has_exactly_the_nine_tables`, `test_foundation.py::test_a_fresh_file_gets_its_tables_on_first_connect`, `test_rr16_quiet_queue.py::test_a_database_made_before_the_queue_gets_the_table_on_connect`. Each fails with "extra table 'grievances'". The real-Chrome ui_smoke tests ran and passed; nothing was skipped. |
| 2b | tests/test_hygiene.py on its own | PASS (35 passed) |
| 2c | tests/test_rr75_grievances.py | PASS (27 passed) |
| 3 | Simulated demo_check on 127.0.0.1:4651 with a fresh temp DB | PASS, 15/15. Server stopped. |
| 3b | Extra HTTP check: demo reset after a complaint (fresh DB, port 4652) | **FAIL.** The first reset returned 200. Then `POST /api/sim/conversations/1/inbound` "You cheated me, I will go to consumer court" returned 200 and opened the ticket. The next `POST /api/demo/reset` returned **500**, with `sqlite3.IntegrityError: FOREIGN KEY constraint failed` in the server log. |
| 3c | Extra HTTP check: DB made by the base build, then served by the branch (ports 4653 and 4654) | PASS. Startup `init_schema` adds `grievances`; the complaint, list and masked mobile all work. |
| 3d | Access code on the new routes | PASS. GET and POST `/api/console/grievances...` without the cookie return 401. `/js/grievance.js` and `/css/grievance.css` return 200. |
| 4a | New tests on base code (a `git archive origin/rr-16-scheduler` copy) | PASS. On pure base, collection fails with an ImportError. With the new modules copied in but without the conversation.py hook, 5 of 27 fail: handoff/ticket, reminders stop, one open ticket, complaint+STOP, console script tag. With the branch, all pass. |
| 4b | Adversarial inputs through the engine path (`handle_inbound`) and the HTTP API | **FAIL.** See findings 2 to 7. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | CONFLICT in `web/console.html`, trivial. main (RR-17, d74fc81) adds `<script type="module" src="/js/console-tools.js"></script>` on the same line where this branch adds `grievance.js`; keep both lines. The base `rr-16-scheduler` merges cleanly with main. |
| – | Claude-mode demo_check and llm_smoke | NOT RUN here: there is no Anthropic key in this VM. A separate local step runs them. |

## Findings

1. **Blocker: `grievances` was not added to `db.TABLES`.**
   - Three existing schema tests fail (step 2a).
   - `seed._empty()` only clears `db.TABLES`, so the grievance rows that point at `renewals` survive a reset. Once one complaint has been made, every `POST /api/demo/reset` fails with HTTP 500 (FOREIGN KEY constraint failed) until the DB file is deleted (step 3b). In the demo, typing one complaint breaks the reset.
   - `db.connect()` also uses `TABLES[-1]` to decide whether an older file needs `init_schema`. A file opened outside the app's startup (scripts, tests) therefore never gets the new table. The server is fine because its startup calls `init_schema`.
   - Fix: add `"grievances"` at the end of `db.TABLES` (it references `renewals`, so the reverse-order delete stays FK-safe), and fix the "nine tables" docstrings.
   - Scope: the expected table sets in `tests/test_foundation.py` (`NINE_TABLES`) and the docstring in `tests/test_rr16_quiet_queue.py` must then change too. Both files are outside the writer's list, so the orchestrator must allow those one-line test edits.

2. **Major: false positives stop a normal renewal.** Every `_STRONG` word counts as a complaint even inside a question or a negation. Each of these opened a ticket, handed off to a person (the assistant goes silent, the pay link pauses, reminders stop) and got the complaint reply:
   - "Is this insurer IRDAI approved?"
   - "No complaints, please renew it"
   - "I am a lawyer, send me the link"
   - "Police seized my car, can I still renew?"
   - "my vakil asked for the policy copy"
   - "What is the grievance process?"

   `irdai`, `lawyer`, `vakil` and `police` on their own are not complaint wording. Words like `complain*` and `grievance` need a check for negations and info questions, the same way `_WEAK` already gets one.

3. **Medium: false negatives.**
   - A `?` anywhere in the message turns off the weak words. "Fraud! Why did you charge me twice?" and "This is a scam. Why no refund?" are not detected.
   - Hinglish gaps: "aap log dhokebaaz ho" (`dhokh?a\w*` does not match "dhoke…"), "chor company", "I will file an FIR", "will report you to IRDA", "consumer case karunga".
   - Devanagari ("शिकायत करूंगा") is not detected. The ticket asked for English and Hinglish only, so this is noted for RR-74.

4. **Medium: an opted-out owner who complains gets no reply.**
   - The hook sits before the opted-out branch in `_before_the_assistant`. A ticket opens and `handled_by` becomes `operator`, but the complaint line is refused (audit `send_refused`: "The owner has opted out…").
   - The owner gets nothing: no grievance contact and no Bima Bharosa link. The base would have sent the fixed `messages_stopped` line.
   - Decide on purpose whether an opted-out complainant gets the grievance line (for example, a dedicated purpose like `MESSAGES_STOPPED`), or keep the old line.

5. **Low: reopening a ticket can crash with a 500.** `POST /api/console/grievances/{id}` with `{"status":"open"}` on a resolved ticket, while that owner already has a newer open ticket, raises an unhandled `sqlite3.IntegrityError` (UNIQUE `idx_grievance_one_open`), which is an HTTP 500. The UI only offers "Mark resolved", but the API accepts `open`. It should return a 409.

6. **Low (from reading the code): the "payment link paused" notice is lost.** `raise_handoff(..., message=reply)` replaces the standard handoff text. The standard text is the only one that appends `handoff.pay_paused`. An owner with an open payment link who complains is not told the link is paused, though `_pause_pay_link` still pauses it.

7. **Low: an unclear stop combined with a complaint gets no confirm question.** "STOP fraud" and "stop it, I will complain" have opt-out intent `confirm`. The complaint path drops it, so no opt-out confirm card is offered. Reminders still stop through the handoff.

8. **Nit (tests):**
   - The masking assertion `"0000000101" not in str(body) or "•" in str(body)` passes whenever any bullet character is in the body.
   - `test_reminders_stop_for_the_owner` checks only `not ok and reason`, which quiet hours could satisfy. I confirmed directly that `reminders.blocked()` returns "A person has this conversation…", so the behaviour is right but the test is weak.

9. **Nit:** while a person holds the conversation, each new message with a complaint word resends the full complaint line.

10. **Merge:** trivial `web/console.html` conflict with main (step 5).

## Fixed owner-facing lines (for compliance review)

From `app/channel/grievance_line.py`. The officer details are synthetic placeholders, set by `RENEWALS_GRIEVANCE_OFFICER_NAME`, `_EMAIL` and `_PHONE`.
- `complaint_received_line()`: "We are sorry about this. Your complaint is with our grievance officer {name}, who will reply within 14 days. Contact: {email} or {phone}. You can also use IRDAI Bima Bharosa: https://bimabharosa.irdai.gov.in/ Reminders to you are stopped."
- `grievance_line()`, not wired into any reminder: "For a complaint, write to our grievance officer {name} at {email} or {phone}. You can also reach IRDAI through Bima Bharosa: https://bimabharosa.irdai.gov.in/"

The reminder templates were not edited, as the brief required. The writer's report should say exactly where `grievance_line()` would go in the reminder texts; this gate could not check that report.

## Doc lines for the orchestrator to add (I did not edit docs)

- KNOWN_ISSUES: "Grievance officer name, email and phone are synthetic placeholders (`RENEWALS_GRIEVANCE_OFFICER_*`). Replace them before any real launch."
- KNOWN_ISSUES: "The reminder texts do not yet carry the grievance contact line (`app/channel/grievance_line.grievance_line()`). Adding it needs founder sign-off on the reminder wording."
- KNOWN_ISSUES: "Complaint detection is English and Hinglish keyword rules only. Devanagari and paraphrased complaints are not detected."
