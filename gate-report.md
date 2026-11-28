GATE FAILED

# Gate report: RR-96 fix branch `rr-fix-96-fewer-messages`, round 8

- **Change judged:** `git diff origin/rr-96-fewer-messages...HEAD` at `94fb587`. The parent is `origin/rr-96-fewer-messages` at `51a6d26`; main is at `10014f4`.
- **Session:** a separate cloud session, opus / high, read-only on the branch.
- **No Anthropic key in this VM:** `HALLEY_ANTHROPIC_API_KEY` is not set. The Claude-mode demo_check and llm_smoke were **not run here**; the orchestrator's separate local step runs them.

**Verdict:** the code passes the floor gate. Every failing test also fails on main in the same way. The gate still fails because the acceptance criterion is not met (finding 1). That is a decision for the orchestrator or the founder; the writer cannot fix it.

## Results

| # | Check | Result |
|---|-------|--------|
| 1 | Scope: `git diff origin/rr-96-fewer-messages...HEAD --stat` | 2 files, both new tests: `tests/test_rr96_cloud.py` (+83) and `tests/test_rr96_fix_followups.py` (+69). Nothing outside the writer's list. No edit to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py` or `docs/KNOWN_ISSUES.md`. |
| 1b | Parent since the last gate (`origin/main...HEAD`) | It brings in `d879e2c` (a merge of main) and `51a6d26`, which edits `scripts/drills/_common.py` and `scripts/drills/pins.py`. Those two files are new to the RR-96 diff (see finding 3). `app/engine/conversation.py` is still untouched compared with main. |
| 2 | Full no-key pytest (`env -u ANTHROPIC_API_KEY`, nice 10) | 6 failed, 8,373 passed, 2 skipped, 9 xfailed (506.9 s). **All 6 also fail on `origin/main` in the same way**, so this branch did not cause them (see note N1). The real-Chrome ui_smoke tests ran and passed (`tests/test_ui_smoke*.py`: no failures, no skips when re-run). I did not trace which 2 tests skipped; they were not among the ui_smoke, golden-set, node or port tests I re-ran. |
| 2b | `tests/test_hygiene.py` on its own | 35 passed |
| 2c | Every RR-96 test file plus the files that import changed modules (`test_rr96_cloud`, `test_rr96_fix_followups`, `test_rr96_fewer_messages`, `test_rr26_compliance_pack`, `test_rr18_cloud_send`) | 108 passed |
| 2d | `tests/drills` | 5 failed, 76 passed, 9 xfailed. Main has the same 5 failures. On the parent before `51a6d26` it was 19 failed; `51a6d26` fixes the 14 that the combined template caused. |
| 3 | Simulated demo_check, 127.0.0.1:4651, temp DB, throwaway access code | **15/15 passed** in 0.8 s. Step 13 got policy DEMO-SBI_GENERAL-2026-000101 and its PDF. The server was stopped afterwards. |
| 4a | The new fix-branch tests against a `git archive` copy of the parent | 10 passed. They are regression pins: they pass on the parent and fail to collect on main (`MAX_TEXT` is not on main), as expected for a tests-only fix branch. |
| 4b | Adversarial probes through the engine path (`handle_payment_event` and `send`), plus the drill counters | 10 probes. All behave correctly; two first runs that looked like failures were my own forged state (details below). |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean (tree `bf1777b4`), no conflicts |
| — | `scripts/message_count.py` (demo journey) | 11 → 10 outbound messages, 3 → 2 templates. Saved: **1** message and 1 template, both from the combined template. |
| — | Claude-mode demo_check and llm_smoke | **Not run here (no key).** Run in the orchestrator's local key step. |

### Probe details (step 4b)

**The combined payment+policy rule in `send._combined_receipt` (60 seconds)**
- Policy issued 60 s after the payment: one combined message. **Pass.**
- Policy issued 61 s after: `payment_received` and then `policy_issued`. **Pass.**
- The paid event replayed twice, once with the same event object: nothing more is sent. There is exactly 1 combined message, and no separate `payment_received` or `policy_issued`. **Pass.**
- Hindi owner: two localised messages and no combined one, as already known from N3. **Pass.**
- Opt-out recorded after the payment link, then a confirmed payment: the combined message goes out. **Pass.**

**Two probes that first sent nothing were probe artefacts. RR-25 held both times, which is correct.**
- Forged `issued_at` 59 s *before* `paid_at`: nothing was sent. The stop guard read the forged state as "a policy was issued without a confirmed payment" and held the receipt and the policy message.
- Opt-out stamped at the same instant as messages already sent: nothing was sent. The guard tripped with "a message was sent to an owner who opted out" and held both messages.

**The drill counters from `51a6d26` (`pins._messages_with`, `_common.facts`)**
- A combined message counts as 1 receipt and 1 policy message. **Pass.**
- A combined message followed by a duplicate `policy_issued` gives a policy count of 2, so a double send is still caught. **Pass.**
- Another renewal's message is not counted, and a quote-injection template name returns 0 because the query is parameterised. **Pass.**

## Previous findings, re-checked

1. **The criterion (at least 2 fewer billable messages) is still not met.** I reproduced it: `message_count.py` shows 11 → 10 (3 → 2 templates), and `test_the_demo_journey_saves_one_message_the_combined_payment_and_policy_template` pins 1. The writer stated this in the pin test and changed nothing. I found no second merge that keeps `docs/demo-script.md` and the demo flow as they are.
2. **The RR-18 Cloud spec and limit-pin edits** in `app/channel/whatsapp_cloud.py` (+17/−1) and `tests/test_rr18_cloud_send.py` are unchanged and still awaiting the orchestrator's sign-off. Their tests pass.

## Findings

1. **Blocking, carried over: the acceptance criterion is not met.** The demo journey saves 1 billable message (11 → 10; 3 → 2 templates); the ticket asks for at least 2. No writer action is possible.
   - **The orchestrator or the founder must choose one:**
     - accept a saving of 1 and restate the criterion; or
     - approve a demo-script or flow change, with founder sign-off on steps 6, 9, 12 and 13.
   - Once the criterion is restated, this branch passes the floor gate as it stands.
2. **Needs the orchestrator's sign-off before PR #39 merges (carried over, not a writer fix):** the RR-18 Cloud spec and limit-pin edits on the parent, in `app/channel/whatsapp_cloud.py` and `tests/test_rr18_cloud_send.py`.
3. **New, needs the orchestrator's sign-off (recommend yes):** parent commit `51a6d26` edits `scripts/drills/_common.py` and `scripts/drills/pins.py`, which are outside the original RR-96 file list.
   - The edit is forced in the same way as the approved RR-26 edits. Without it, 14 drill tests fail: I1–I5, I9, I11, V1, the C3/R1b/R2b/R3b pins, and two "explained" tests. The drills counted only `payment_received` and `policy_issued`, so the combined message read as no receipt.
   - The edit counts the combined template as both of its parts and nothing else. Probes confirm it still catches a duplicate send.
   - The drills were added on main (RR-27), so their owner should be told.

### Notes (not blocking)

- **N1: six tests fail on `origin/main` too (pre-existing, not caused by RR-96).**
  - `tests/test_rr44_auth_routes.py::test_every_served_api_route_has_a_minimum_role`: `GET /api/console/rm-notifications` and `POST /webhooks/whatsapp` have no minimum role.
  - The drill tests `S1`, `test_no_route_answers_without_the_cookie`, security `test_every_failure_is_explained`, `I8` known-defect, and harness `test_run_all_writes_one_report_and_explains_every_failure`.
  - They appear to follow from the RR-22 console-auth merge (PR #77). Someone should fix them on main; it is not a job for this branch.
- **No before/after report file is committed.** The figures exist only as `scripts/message_count.py` output and as test pins. The orchestrator should decide whether that meets "message-count report before/after committed".
- **Earlier notes still hold:**
  - N2: the text limit is 4,096; messages with buttons or a list stay at 1,024.
  - N3: Hindi and Marathi owners get no saving (re-probed).
  - N4: RR-25 holds the combined template (re-probed above).
  - N6: billing and the EG deterministic suite work with the combined template.
- **Orchestrator decisions, recorded:** the old `conversation.py` hook finding is moot, because the parent removed the hook. The RR-26 register edits are approved and unchanged.
- **Nothing was added outside scope on the fix branch in this round.** Its only changes are the two test files.

## Doc lines the orchestrator should add

- In KNOWN_ISSUES, under its owner, not by this branch: "`test_rr44_auth_routes` and the RR-27 security and harness drills (S1, I8, the harness report) fail on main after RR-22: `/api/console/rm-notifications` and `/webhooks/whatsapp` have no minimum role in `app/auth/roles.py`."
- If a saving of 1 is accepted, restate RR-96's acceptance as: "1 fewer billable message (1 fewer template) in the demo journey, from the combined payment+policy template; answer + card merge dropped."
