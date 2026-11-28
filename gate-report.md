GATE FAILED

# Gate report: RR-135 `rr-135-answered-by`, round 1

Head `ab1ae8e` (the RR-135 commit is `3d3d929`, plus a plain merge of origin/main). Base is `origin/main` `e6d116f`, which is current main. The gate ran in a cloud VM with no Anthropic key and changed no product code or tests.

**Claude-mode `demo_check` and `llm_smoke` were NOT run here.** No key is available in this VM. The orchestrator's separate local step runs them.

## Results

| # | Check | Result |
|---|-------|--------|
| 1 | Diff scope (`git diff origin/main...HEAD --stat`, 9 files, +178/-6) | One file is outside the list: `app/api/sim.py` (+2/-1, see finding 5). There are no edits to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/*, .claude/**, console.js, console-detail.js, console.css, app/ai/*, app/payments/*, app/quotes/*, app/models.py or app/db.py. `scripts/demo_check.py` changes one display line, and `scripts/llm_smoke.py` changes 3 display lines and adds 1 result key. Neither changes any check logic, step or pass criterion. |
| 2 | Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 .venv/bin/python -m pytest -q -p no:cacheprovider`) | **6071 passed**, 0 failed, 0 skipped (298 s). The real-Chrome ui_smoke tests ran and passed. |
| 2b | `tests/test_hygiene.py` on its own | 35 passed |
| 3 | Simulated demo_check (port 4651, temp DB, throwaway code) | **15/15 passed** (0.7 s). Step 7 now prints `answered by simulated (by rules) 0.0 s, simulated (by rules) 0.0 s`. Server stopped and temp DB removed. |
| 4a | New tests against a `git archive origin/main` copy | `tests/test_rr135_answered_by.py`: **13/13 fail on base** and 13/13 pass on the branch |
| 4b | Adversarial checks through real HTTP (simulated mode, 4651) | STOP, START, unclear stop (en and hinglish), ask for a person, policy-change handoff, prompt injection, unknown tap `choose:NOT_A_REAL_INSURER`, typed "I have already paid", and a free-text question all read `rules`. The owner's own messages read `None`. An operator reply reads `None`, and the assistant stays silent while a person holds the conversation. **A reviewer's pause and resume read `rules` (finding 1).** |
| 4c | Adversarial checks of the Claude path through `handle_inbound`, using the scripted `FakeClient` from tests/test_agent.py (scratch copy only, not committed) | 5/5 as expected. A grounded model reply reads `model`, and the list card after it reads `rules`; the audit `message_out` rows show the same. A draft ungrounded twice becomes `simulated` and reads `rules`, and its `reply_blocked` row reads `rules`. 8×HTTP 500 falls back and reads `rules`. A policy-change draft offering a person is replaced and reads `rules`. STOP never calls the model and reads `rules`. |
| 4d | Console label in real Chromium (Playwright) | The label `answered by rules` / `answered by model` appears on assistant and card rows, and not on owner rows. There are no duplicate labels after several polls and no page errors. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean, no conflicting files (tree `cfff435`) |

## Findings

1. **Should-fix (correctness): events decided by a person are labelled `rules`.**
   - `AnsweredBy.event()` checks the actor only for `message_out`. Every action in `RULES_ACTIONS` reads `rules` whoever the actor is.
   - The live check reproduced it:
     - `POST /api/console/pause/incident` with `reported_by` "Gate Reviewer" writes `operator stop_condition_found` and `operator sends_paused`, and both read `answered_by: rules`.
     - `POST /api/console/pause/resume` writes `operator sends_resumed` with `reviewer` "Gate Reviewer", and it also reads `rules`.
   - A resume is entirely a named person's decision. This contradicts the module's own rule that a person is neither rules nor model, which `reply()` gets right by returning None for operator.
   - Fix: return None for actor `operator` except on refusals (`send_refused`, `reminder_refused`, `transition_rejected`, where a rule refused the person). `reminder_refused` by operator correctly reads `rules` today and must stay that way.
   - Add a test for this.

2. **Should-fix (scope vs ticket): nothing is recorded on the record; the field exists only at read time.**
   - The ticket says "Add an `answered_by` field ... on the reply/event record" and "Set `answered_by='rules'` wherever a rule produced the outcome". The writer's brief also expected new rows to carry the field ("old rows without the field read as rules-or-unknown").
   - The branch writes nothing at record time. `answered_by` is derived from actor/action in two JSON endpoints: `/api/console/audit` and the `audit` key of `/api/console/renewals/{id}`.
   - The stored audit rows and the downloadable log `/api/console/audit.csv` carry no answered_by. So the log still cannot tell rules from model, which is half of the ticket's problem statement ("in the log and console").
   - The derivation is a hard-coded allow-list of action names, so any new rule-decided action silently reads None.
   - Suggested fix, within the allowed files:
     - In `audit.record`, add `answered_by` to the detail at write time from `AnsweredBy.event` when it gives a value.
     - Add an `answered_by` column to audit.csv. That is an additive change in `app/api/console.py`, but check that `AUDIT_CSV_COLUMNS` is not pinned by a test.
     - Keep the read-time derivation as the documented default for old rows.

3. **Should-fix (tests): no new test drives a real engine path.**
   - `tests/test_rr135_answered_by.py` tests the mapping function and rows inserted by hand.
   - The ticket's claim is "every reply". No test sends STOP, START, a handoff, a refusal or a Claude turn through `handle_inbound` or the HTTP inbound and asserts the resulting `answered_by_kind`.
   - The gate's probes (4b, 4c) show the behaviour is right today, but nothing pins it. For example, a later change that stores `answered_by="model"` on a replaced draft would pass every new test.
   - Add engine-path tests: use the scripted `FakeClient` from `tests/test_agent.py` for grounded-model versus replaced-draft, and the sim inbound for STOP, START, handoff and unknown tap.

4. **Nit (naming and one-place rule):**
   - The same concept has two names. Message payloads use `answered_by_kind`, because `answered_by` already holds system/model/simulated/operator. Audit rows use `answered_by`. Document this, or pick one name for both.
   - `web/js/answered-by.js` re-derives the label from the CSS classes (`by-model` reads model, anything else reads rules) rather than from the payload. That is a second copy of the mapping outside `audit.AnsweredBy`. It is consistent today.

5. **Scope note: `app/api/sim.py` is outside the writer's list.**
   - It is a 2-line additive change: an import and `answered_by_kind` in `_message_dict`. It is needed so the phone/sim thread, which demo_check reads, carries the kind.
   - It is justified, but PR #74's body does not list it as the brief requires. List it in the report.

6. **Nit: the allow-list is inconsistent for rule-decided tap and funnel events.**
   - `choice_cleared` reads `rules`.
   - `insurer_chosen`, `quotes_shown` (via tap), `reminder_sent` and `payment_link_created` read None.
   - The thread is unaffected, because the matching `message_out` rows read `rules`.

7. **Nit: dead aliases.** `ANSWERED_RULES` and `ANSWERED_MODEL` in `app/engine/send.py:68` are unused. Only `ANSWERED_BY` is used, and only in the new test.

8. **Nit: `llm_smoke` shows a kind when nothing answered.** It prints `no reply (rules)` on the console line and `none (rules)` in the report. When there is no reply it should show no kind.

## Doc lines for the orchestrator to add (after the fixes)

- RR-135: `answered_by` (who answered) is `rules` or `model`.
  - Messages show it as `answered_by_kind`, read from the stored `messages.answered_by`:
    - `model` reads model.
    - `system`, `simulated`, a missing value or an unknown value reads rules.
    - `owner` and `operator` read None.
  - Audit rows show it as `answered_by`. It comes from `detail.answered_by` when that holds a value; otherwise from the action and the actor. Where nobody answered (payments, v2 pushes, tool calls, a person's actions) it reads None.
  - Old rows need no migration.
- The console thread shows a small "answered by rules/model" label per assistant or card row. demo_check step 7 and the llm_smoke lines print the kind in brackets.
- Claude-mode demo_check and llm_smoke for RR-135 were run only by the orchestrator's local key step, not in the cloud gate.
