GATE FAILED

# Gate report: RR-96 fix branch `rr-fix-96-fewer-messages`, round 7

- Checked: `origin/rr-fix-96-fewer-messages` at `2b3f6f2`.
- Base: `origin/rr-96-fewer-messages`, which is an ancestor of HEAD.
- Main: `origin/main` at `2b09c27`.
- Environment: no-key VM. `HALLEY_ANTHROPIC_API_KEY` is not set, so the Claude-mode demo_check and llm_smoke were **not run here**. The orchestrator's local key step must run them.

## Why it failed

The only blocking item is the carried-over acceptance criterion: the demo journey saves **1** billable message, and the ticket asks for at least 2. A writer round cannot close this; it needs the orchestrator or the founder. Everything else is clean:

- The previous blocking test failure is fixed.
- The full suite, hygiene and demo_check pass.
- Nothing was added outside scope.
- The branch merges cleanly into current main.

## Results

| Check | Result |
|---|---|
| Fix diff vs base (`git diff origin/rr-96-fewer-messages...HEAD --stat`) | 2 files, +152: `tests/test_rr96_cloud.py` (new), `tests/test_rr96_fix_followups.py` (new). Both match the allowed `tests/test_rr96_*.py` pattern. No product code changed on the fix branch. |
| Protected files (test_hygiene.py, hygiene_hashes.json, docs/demo-script.md, scripts/\*smoke\*, scripts/demo_check.py, docs/KNOWN_ISSUES.md, docs/PRD.md, .claude/\*\*) | Untouched by the fix branch, and also untouched in `origin/main...HEAD`. |
| Previous finding 1 (KeyError at `test_rr96_fix_followups.py:60`) | **Fixed.** See finding 1 below. |
| Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 .venv/bin/python -m pytest -q -p no:cacheprovider`) | **7175 passed**, 0 failed, 0 errors (6 min 19 s). The real-Chrome ui_smoke tests ran and passed. |
| `tests/test_hygiene.py` on its own (run with the rr96, rr18 and rr26 files) | Pass. The group gave 143 passed. |
| Targeted files: test_rr96_fewer_messages, test_rr96_cloud, test_rr96_fix_followups, test_rr18_cloud_send, test_rr26_compliance_pack, test_hygiene | 143 passed |
| `scripts/message_count.py --json` | Before RR-96: 11 outbound, 3 templates. After: 10 outbound, 2 billable templates. `demo_saved_messages` = 1, from `combined` = 1 and `long_text` = 0. |
| Simulated demo_check (port 4651, temp DB, throwaway access code) | **15/15 passed** in 0.8 s. The server was stopped afterwards and its process is gone. |
| New tests on base code (`git archive origin/rr-96-fewer-messages` plus the two new files) | 10/10 pass. This is expected: the fix branch adds only regression pins of the parent's code, so the code they test is already in the base. |
| New tests on `origin/main` | Fail at collection: `ImportError: MAX_TEXT` from `app.channel.limits`. So they do pin RR-96 behaviour. |
| Adversarial probes, engine path (throwaway copy, not committed) | See "Probes". No new defect. |
| Merge readiness (`git merge-tree --write-tree origin/main HEAD`) | Clean, tree `ff2bb3a`, no conflicts. Main has moved (RR-27 drills, PR #76). On the merged tree the targeted files above give 143 passed. |
| Claude-mode demo_check and llm_smoke | **Not run** (no key in this VM). The orchestrator's local step must run them. |

## Previous findings, re-checked

1. **Fixed: KeyError in `tests/test_rr96_fix_followups.py`.**
   - The `merge_answer_card_on` loop and the `demo_answer_card_pairs` assertion are gone.
   - The pins are kept, not weakened:
     - `(demo_all_outbound_before_rr96, demo_total) == (11, 10)`
     - `demo_saved_messages == 1`
     - `demo_saved_by["combined"] == 1`
   - One pin was added: `(demo_templates_before_rr96, demo_billable) == (3, 2)`.
   - The docstring no longer describes a `RENEWALS_MERGE_ANSWER_CARD` switch. It now states plainly that the saving is 1.
   - The test passes.
   - The only remaining references to the old flag and key are in the parent's `tests/test_rr96_fewer_messages.py`: line 332 asserts the key is absent, and line 482 sets the old env var to show it does nothing. Both are correct.
2. **Still blocking: the acceptance criterion is not met.** The saving is still 1 (11 → 10). The fix writer stopped and reported, as instructed.
   - I checked the writer's claim against the demo journey's actual outbound messages. The only case of an answer followed by a card is the 467-character answer and then the 752-character price list. Together they come to more than 1,219 characters, over the 1,024 limit for one interactive message.
   - The other free-text answer (403 characters) ends its turn. The next message, the "You chose SBI General" buttons, answers a separate owner tap.
   - So no second merge is possible without changing the demo flow or wording.
3. **Still needs orchestrator sign-off: the RR-18 Cloud edits on the parent.**
   - `app/channel/whatsapp_cloud.py` adds the combined template specs and extends `PAYMENT_TEMPLATES`.
   - `tests/test_rr18_cloud_send.py` changes the text-limit pin from 1025 to 4097 and adds the combined template to the demo-line refusal parametrize.
   - These are unchanged since round 6.

## Probes (engine path, `handle_payment_event` and `outbound.send`)

- **Instant-issue window (`INSTANT_ISSUE_SECONDS = 60`):**
  - Issue 59 s or 60 s after payment: one combined message.
  - Issue 61 s after payment: `payment_received` then `policy_issued`.
  - The boundary is correct.
- **Policy `issued_at` before `paid_at` (−30 s, −3600 s):** RR-25 stops all sending ("policy issued without a confirmed payment"). The combined message, the receipt and the policy message are all refused. This is RR-25's own rule, which I triggered with an artificial timestamp, and it matches earlier note N4. It is not an RR-96 defect.
- **Duplicate paid webhook:** no second combined message and no extra messages.
- **`app.api.policy.pdf_link` raises:**
  - The combined message goes without `document_url`, and its text does not say "attached".
  - The policy message is then skipped, so the owner gets no PDF.
  - This matches main: there, the `policy_issued` message also goes without a document when the link fails.
  - This differs from the round-6 note, which said "falls back to two messages". Commit `63b2fa2` deliberately keeps the combined message. Not a defect.
- **Owner opts out after the payment link but before payment** (clock advanced): the combined message is still delivered, as allowed for a confirmed payment. Without advancing the clock, RR-25 stops everything, because the earlier messages share the opt-out timestamp. That is a probe artefact.
- **Hindi owner (`language='hi'`):** two messages, no saving. This matches N3.
- **Limits:**
  - Plain text of 4,096 characters: accepted.
  - Plain text of 4,097 characters (ASCII or `é`): refused.
  - Buttons with 1,025 characters: refused.
  - Templates render with `kind="template"`, so they stay at 1,024.
  - (A hand-built `kind="text", category="template"` message of 2,000 characters is accepted. No code path builds one.)
- **`cards.split_text`:**
  - 5,001 characters with no spaces: pieces of 4,096 and 905.
  - 6,000-character text: 4,094 and 1,905.
  - 4,900-character text: 4,094 and 804.
  - Every piece is at most 4,096 characters, and the characters are the same in order.

## Findings

1. **Blocking, carried over: the acceptance criterion is not met.** The demo journey saves 1 billable message (11 → 10, 3 → 2 templates); the ticket asks for at least 2. The only saving is the combined payment+policy template. I confirmed there is no second merge that keeps `docs/demo-script.md` and the demo flow as they are. **The orchestrator or the founder must choose one:**
   - accept a saving of 1 and restate the criterion; or
   - approve a demo-script or flow change, with founder sign-off on steps 6, 9, 12 and 13.

   No writer action is possible. Once the criterion is restated, this branch would pass the floor gate as it stands.
2. **Needs orchestrator sign-off before PR #39 merges (carried over, not a writer fix):** the RR-18 Cloud spec and limit-pin edits on the parent, in `app/channel/whatsapp_cloud.py` and `tests/test_rr18_cloud_send.py`.

### Notes (not blocking)

- **Orchestrator decisions:** Finding 2 of the earlier rounds (the `conversation.py` hook) is moot: the parent removed the hook, and `origin/main...HEAD` no longer touches `app/engine/conversation.py`. Finding 3 (the RR-26 register edits in `scripts/compliance_pack.py` and `docs/compliance/template-register.md`) is approved and the edits are unchanged.
- **No before/after report file is committed.** The figures exist only as `scripts/message_count.py` output and as test pins. The orchestrator should decide whether that meets "message-count report before/after committed".
- **The new fix-branch tests are regression pins only.** They pass on the parent and fail on main, which is expected for a tests-only fix branch.
- **Main has moved** since the last merge (RR-27). The merge is clean, and the targeted suites pass on the merged tree.
- **Earlier notes still hold:** N2 (text limit 4,096, controls 1,024), N3 (Hindi and Marathi get no saving), N4 (RR-25 holds the combined template), N6 (billing and the EG deterministic suite work).
- **Nothing was added outside scope in this round.**

## Doc lines for the orchestrator

- For the PR #39 body: "Demo journey: 11 → 10 outbound messages, 3 → 2 billable templates (`scripts/message_count.py --json`). Saving of 1 comes from the combined payment+policy template; criterion '≥2 fewer' is pending an orchestrator or founder decision."
- If the criterion is restated, record in the ticket: "RR-96 saves 1 billable message per instant-issue renewal (English). The answer+card merge was dropped: the demo's answer+card pair is 1,219+ characters, over the 1,024 interactive limit."
