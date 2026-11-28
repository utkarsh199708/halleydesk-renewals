GATE FAILED

# Cloud gate: RR-25 stop conditions that pause sending (`rr-25-stop-conditions`), round 1

- Change judged: `git diff origin/rr-16-scheduler...HEAD` at `856f992` (base merge-base is the rr-16-scheduler commit the writer last merged).
- Environment: no Anthropic key. Only the no-key suites ran (`env -u ANTHROPIC_API_KEY`). **The Claude-mode demo_check and llm_smoke were NOT run here.** A separate local step runs them.
- Servers: 127.0.0.1:4651 (branch) and 127.0.0.1:4652 (clean base, used to compare demo_check output). Each had a unique temp `RENEWALS_DB_PATH` under /tmp and a throwaway access code. Both servers are stopped.

## Results

| # | Step | Result |
|---|------|--------|
| 1 | Diff scope (`--stat`) | PASS. 11 files, all on the writer's list: NEW `app/engine/stopguard.py`, `app/engine/pause.py`, `app/api/pause.py`, `web/js/pause.js`, `tests/test_rr25_{stop_conditions,pause_api,demo_journey}.py`. Additive hooks: `app/audit.py` (+6, three actions), `app/engine/send.py` (+1 import, +4 refusal lines, +1 `after_send`, +2 docstring), `app/scheduler/tick.py` (+1 import, +1 field, `as_dict` adds `paused` only when true, +3 lines that skip release and send while paused), `web/console.html` (+1 banner div, +1 script tag). `app/main.py` is unchanged because routers are auto-discovered with pkgutil. No edits to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/demo-script.md, scripts/*smoke*, scripts/demo_check.py, docs/KNOWN_ISSUES.md, app/ai/*, app/payments/*, app/quotes/*, web/js/console.js. |
| 2a | Full no-key pytest | PASS. 3245 passed, 0 failed, 0 skipped (74 s). The 21 real-Chrome/browser UI tests rendered and passed in this VM. |
| 2b | tests/test_hygiene.py alone | PASS. 35 passed. |
| 3 | Simulated demo_check (port 4651) | PASS. 15/15. Output is byte-identical to a clean `origin/rr-16-scheduler` server except the port and the timings. |
| 4a | New tests fail on the base | PASS. On a `git archive origin/rr-16-scheduler` copy, all 3 new files fail to import (`app.engine.pause` is missing). With only the new modules copied in (no send.py/tick.py hooks), 8 key tests still fail: refusal while paused, after-send catch, payment/opt-in held, scheduler skip, API incident pause, inbound/payment kept. So the hooks are what those tests check. All 52 pass on the branch. |
| 4b | Adversarial probes, HTTP (44 checks) | 44/44 behaved as specified. Details below. |
| 4c | Adversarial probes, engine (26 checks) | 22 as specified. 4 gaps, reported as findings 1, 2, 4 and 5. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | CONFLICTS in `app/audit.py`, `app/config.py` (inherited from the rr-16 parent, not RR-25) and `web/console.html`. Against its own base, `git merge-tree origin/rr-16-scheduler HEAD` also conflicts in `app/audit.py` and `web/console.html` (finding 3). |
| 5b | Trial merge of current base (scratch worktree, not pushed) | Keeping both sides of each additive conflict: full suite 4218 passed, hygiene included. The new RR-17 bulk reminders go through `reminders.send_reminder` → `send`, so the pause covers them. |

### Adversarial probes that behaved as specified
- **Access code**: without the code, GET pause, POST incident, POST resume and POST check all return 401.
- **Incident validation** (each returned 422, and nothing was paused afterwards): blank name, whitespace-only note, extra field (`paused_by`), note of 501 characters, 51 renewal ids, non-integer renewal id, missing note, null name.
- **Valid incident**: sends pause. The banner names "a data incident was reported" and the evidence ids. Duplicate renewal ids are collapsed and the reporter name is normalised. An HTML-looking note (`<img onerror=…>`) renders as text in real Chromium (no `<img>`, no dialog). The banner is red (`is-danger`).
- **While paused**:
  - An operator reminder to another owner is refused, and `send_refused` names the condition.
  - Free text from the owner: the inbound message is stored and no assistant reply goes out.
  - Paying on the simulated page: the payment becomes `paid` and the policy is issued. The receipt and the policy message are refused and audited, so a pause never undoes a payment.
  - STOP: the opt-out confirmation goes out, and a following message gets the "messages are stopped" line. Neither exempt reply added a stop condition. The START confirmation is held, as designed.
  - A wrong figure sent through `send()` goes out and then pauses the next send to any owner.
- **Detectors**:
  - Policy detector caught: a policy with a failed payment, a policy pointing at another renewal's paid payment, `policy_issued` audited before `payment_confirmed`, and a missing payment row.
  - Figure detector caught a wrong figure written as `₹99,999`, `Rs. 54,321`, `INR 23456`, `₹1.5 lakh`, `35%` and `12,999 rupees`. It also caught a figure with no tool call, and a figure supported only by a later tool call. It does not flag a correct figure or an operator figure.
  - Opt-out detector caught: a direct message after an opt-out, a second confirmation for one opt-out, and a stopped line with no inbound message before it. A second confirmation after STOP → START → STOP is correctly allowed.
- **Resume**: rejected with 422 for a blank reviewer, a blank note, a missing reviewer, an extra field (`force`) and a 501-character note. A valid reviewed resume lifts the pause and keeps the history. A check afterwards does not re-pause on reviewed rows, a new violation does re-pause, and a second resume returns 409.
- **Restart**: the pause survived a real kill and restart of the server (same DB). GET pause still showed it paused, with the banner.

## Findings

1. **[medium] A resume needs no visible reviewer or note.** Zero-width characters satisfy both required fields, so the rule "only an explicit reviewed resume (reviewer name plus note) lifts it" can be bypassed.
   - Reproduced over HTTP: with a pause in place, `POST /api/console/pause/resume {"reviewer": "​", "note": "⁠"}` returns 200 and `paused: false`. The history and the `sends_resumed` audit row record an invisible reviewer.
   - Cause: `app/engine/pause.py` `_clean` and `app/api/pause.py` `_required` blank-check with `" ".join(str.split())`, which does not remove U+200B, U+2060 or U+FEFF. The same applies to the incident's `reported_by` and `note`.
   - Fix: strip format and invisible characters (Unicode category `Cf`) before the emptiness check, plus a test.
2. **[medium] The opt-out detector misses an opt-out recorded only in `renewals.opted_out_at`.**
   - `stopguard._opted_out_renewals` deliberately unions `renewals.opted_out_at IS NOT NULL`. But `messages_to_opted_out` then `continue`s when the renewal has no `opted_out`/`opted_in` audit rows (`if not steps: continue  # never opted out`). So that half of the union does nothing.
   - Planted violation, in the style of the branch's own tests: set `opted_out_at` five minutes ago with no audit row, then store an outbound message. `stopguard.find()` returns `[]` and sending is never paused.
   - Fix: when `opted_out_at` is set and there is no audit step, treat the opt-out as starting at `opted_out_at`, plus a test.
3. **[medium, process] The branch is behind its base and conflicts with it.**
   - `origin/rr-16-scheduler` moved to `e01286f` (it merged main: RR-17 bulk reminders, RR-100 cost telemetry, RR-77, RR-79, …) at 12:27 UTC. The writer's last base merge (`856f992`) was at 12:04 UTC.
   - `git merge-tree origin/rr-16-scheduler HEAD` conflicts in `app/audit.py` (RR-100 `assistant_turn_cost` sits next to the RR-25 actions) and `web/console.html` (the `console-tools.js` script tag sits next to `pause.js`). Both conflicts are adjacent additive lines; keep both sides.
   - The writer must `git merge origin/rr-16-scheduler` (never rebase) and re-run. My trial merge shows it then passes: 4218 tests, hygiene included.
4. **[low] The policy detector checks the payment status, not its timing.**
   - A `policies` row whose `issued_at` is earlier than its payment's `paid_at` is not flagged once the payment is later marked paid, if there are no audit rows. Planted: `find()` returns `[]`.
   - The real issuance path writes `policy_issued` after `payment_confirmed`, and the audit check covers that path. So this only matters for a write that bypasses the audit trail.
   - Suggested: also flag `pol.issued_at < pay.paid_at`.
5. **[low] A corrupt pause row lifts the pause silently (fails open).**
   - If the `send_pause` settings value is unreadable JSON, `pause.current()` returns None and sending resumes, with no review and no audit row. Planted and confirmed.
   - Suggested: treat an unreadable pause row as paused ("pause state unreadable") so a reviewer has to resume.

## Notes for the orchestrator (doc lines to add)

- RR-25 exempt replies while paused (PRD 4.8): the opt-out confirmation (`purpose=opt_out_confirmation`) and the "messages are stopped" line (`purpose=messages_stopped`, answering an inbound message). Everything else is refused and audited as `send_refused`, with `detail.stop_conditions`: START confirmation, receipts, policy messages, reminders (including bulk), assistant replies and operator texts.
- Received messages are always stored while paused. Payments are confirmed and policies issued while paused. The receipt and policy messages refused during a pause are **not re-sent** after a resume, so the operator must re-send them.
- Detector exceptions fail open by design: the failure is logged, the send goes, and the check runs again on the next send or tick. This is documented in `stopguard.py`.
- `POST /api/demo/reset` empties the `settings` table (and the audit trail), so a demo reset clears an active pause and its history without a reviewed resume. This is acceptable for the demo; pilot runbooks should not allow resets.
- `POST /api/console/pause/incident` accepts renewal ids that do not exist as evidence (for example `renewals:999999`).
- UI nit: `web/js/pause.js` re-renders only when the banner text changes. A second incident with no new evidence ids does not show its detail until the page reloads.
- The rr25-a/b/c checker reports under /workspace/halleydesk/logs/renewals/ are not reachable in this VM and were not used.
