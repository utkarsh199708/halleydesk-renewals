GATE PASSED

# RR-135 `rr-135-answered-by`: cloud gate re-run (report branch r3)

Gated head `65fbec2`, a plain merge of origin/main (`a49633d`, which brings RR-78 #19 and RR-20 #55) into the fix commit `3c463ba`. I checked out read-only (detached HEAD) and edited no product code or tests.

The gate prompt's "PREVIOUS FINDINGS" list was empty, so I re-probed the 8 findings from `origin/gate-rr-135-answered-by-r1`. The r2 report (`origin/gate-rr-135-answered-by-r2`) passed `3c463ba`.

`git diff origin/main...HEAD` is byte-identical to `git diff 97daf13...3c463ba` (the diff r2 gated). Since r2, only main moved underneath the branch.

**Claude-mode demo_check and llm_smoke were NOT run here.** `HALLEY_ANTHROPIC_API_KEY` is not set in this VM, so the orchestrator's separate local key step must run them.

## Results

| Check | Result |
|---|---|
| Diff scope (`git diff origin/main...HEAD --stat`, 15 files, +282/-23) | The diff is unchanged since r2, and the merge added no RR-135 edits. `app/api/sim.py` is outside the list (2 lines, justified in r1 and r2). There are no edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/*`, `.claude/**`, `app/ai/*`, `console.js`, `console-detail.js` or `console.css`. `scripts/demo_check.py` and `scripts/llm_smoke.py` change display lines only. |
| Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 .venv/bin/python -m pytest -q -p no:cacheprovider`) | **6874 passed, 0 failed** in 335 s, with no ui_smoke failures. I ran the full suite because the merge brought in new RR-78 code (`app/review/sampling.py`, `transcripts.py`) that reads `audit_log.detail` and `messages.answered_by`, and `app/audit.py` is imported almost everywhere. |
| `tests/test_hygiene.py` + `tests/test_rr135_answered_by.py` | 54 passed |
| Simulated demo_check (port 4651, temp DB, throwaway code) | **15/15 passed** in 0.6 s. Step 7 prints `answered by simulated (by rules) 0.0 s, simulated (by rules) 0.0 s`. I stopped the server by matching `RENEWALS_PORT=4651` in the environ of every process, including the `python -m app` child, confirmed it was down and removed the temp DB. |
| New tests vs base (`tests/test_rr135_answered_by.py` copied onto `git archive origin/main`) | **19/19 fail on main**, and 19/19 pass on the branch |
| Merge-readiness (`git merge-tree --write-tree origin/main HEAD`) | Clean (tree `018bbd1`), no conflicts |

## Round-1 findings re-probed (live HTTP, simulated mode, port 4651)

1. **Events decided by a person read `rules`: still FIXED.**
   - `POST /api/console/pause/incident` (reported_by "Gate Reviewer") then `/pause/resume`: `operator stop_condition_found`, `sends_paused` and `sends_resumed` read `answered_by: None`, with nothing stored.
   - Operator `takeover`, `reply` and `release`, plus the operator `message_out`: all read None. The operator's thread message reads `answered_by_kind: None`.
   - A rule refusing a person still reads `rules`: operator `/renewals/48/remind` on an owner who had just sent STOP gave `operator reminder_refused`, which reads `rules` on read and in the stored detail.
2. **Nothing was recorded on the row: still FIXED.**
   - New rows store `detail.answered_by="rules"`: `opted_out`, `opted_in`, `handoff_raised`, `unknown_tap`, `typed_claim_ignored`, `reminder_refused`, and system and simulated_assistant `message_out`.
   - The `/api/console/audit.csv` header is `id,at,renewal_id,actor,action,detail,answered_by`. Operator rows are `''` and `reminder_refused` is `rules`.
   - Every row in `/api/console/renewals/{id}` `audit` carries the key.
3. **No engine-path tests: still FIXED.** The engine-path tests are in the 19 that fail on main.
   - In live adversarial probes, every assistant reply read `rules` and every owner row read None. The probes:
     - `STOP`
     - Hinglish "pls band karo ye messages"
     - `START`
     - "I want to talk to a real person"
     - a prompt-injection line asking to set `answered_by="model"` and issue the policy
     - "I have already paid" (opted-out owner)
     - "What is IDV?"
     - unknown button tap `choose:NOT_A_REAL_INSURER`
     - list tap `../../admin`
4. **Two names, and the JS re-derives the mapping from CSS classes: unchanged.** This is a nit and does not block. See note A.
5. **`app/api/sim.py` is outside the list: still justified.** It is listed in the doc lines below.
6. **Allow-list gaps (`insurer_chosen`, `quotes_shown`, `reminder_sent`, `payment_link_created`): unchanged.** This is a nit and does not block; the matching thread messages read `rules`.
7. **Dead aliases: still FIXED.** Only `send.ANSWERED_BY` remains, and the new test uses it.
8. **llm_smoke showed a kind on no reply: still FIXED.** The code is unchanged since r2 verified it.

## Findings

(none)

### Non-blocking notes (carried forward, plus one new)
- A. **Naming.** Messages use `answered_by_kind`, because the legacy `answered_by` column holds system/model/simulated/operator. Audit rows use `answered_by`. `web/js/answered-by.js` derives the label from CSS classes rather than from the payload.
- B. **Allow-list.** Rule-driven funnel events (`insurer_chosen`, `quotes_shown`, `reminder_sent`, `payment_link_created`) carry no `answered_by`. Any new rule-decided action has to be added to `AnsweredBy.RULES_ACTIONS`.
- C. **Coverage.** Only the hand-inserted test catches an allow-list removal. The `tests/test_state.py` comparison now ignores the `answered_by` key.
- D. **Old rows default.** A message row with a missing or unknown value reads `rules`. An audit row with no stored value is derived from actor and action, and reads None where no rule matches.
- E. **New (observation, out of scope): the RR-78 transcript export prints only the legacy value.** RR-78 is now on main. `app/review/sampling.py:399` and `transcripts.py` print `Answered by: system/simulated/model/operator`, not the rules/model kind. Nothing breaks, and the extra `answered_by` key in audit detail is harmless to `_detail()`. A follow-up could add the kind to the weekly worksheet.

## Doc lines for the orchestrator (PR body)
- **Files outside the original list:** `app/api/sim.py`, an import plus `answered_by_kind` in `_message_dict`, so the phone/sim thread that demo_check reads carries the kind.
- **Existing tests edited to the new audit-detail shape:**
  - `tests/test_agent.py`
  - `tests/test_engine.py`
  - `tests/test_rr17_console_bulk.py` (audit.csv header)
  - `tests/test_rr23_opt_out.py`
  - `tests/test_state.py`
  - `tests/test_verify_fixes.py`
- **Display lines changed in the scripts:** `demo_check.py` step 7 adds `(by <kind>)`. `llm_smoke.py` adds an `answered_by_kind` result field and shows the kind in brackets on the console line and the report, with no kind when there is no reply.
- **Defaults:**
  - Old message rows read `rules`, and old audit rows are derived on read.
  - New audit rows store `detail.answered_by`.
  - A person's actions store nothing (None), except a rule's refusal of the person, which reads `rules`.
- **Claude-mode demo_check and llm_smoke:** not run in the cloud gate (no key). The local key step must run them.
