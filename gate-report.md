GATE FAILED

# Cloud gate: RR-96 fewer messages (`rr-96-fewer-messages`), round 6

- **Commit gated:** `1cb3e56`. This is the same commit as round 5. No writer commit and no base move since then. `origin/rr-16-scheduler` is still at `0b08486` and `origin/main` is still at `19882b2`.
- **Diff judged:** `git diff origin/rr-16-scheduler...HEAD` (16 files, +1,287/−58).
- **Run:** opus / high, no Anthropic key.
- **Not run here:** Claude-mode demo_check and llm_smoke. A separate local step runs them.

Nothing changed between rounds 5 and 6, and no orchestrator or founder decision is recorded anywhere I could find. I searched `docs/`, `.claude/` and `CLAUDE.md` on `main`, on `rr-16-scheduler` and on the branch for "RR-96" and `RENEWALS_MERGE_ANSWER_CARD`, and found nothing outside the generated register. So all three round-5 findings are still open. They are decisions, and **another writer round cannot close any of them**. Every technical check is green again.

## Results

| Check | Result |
|---|---|
| Finding 1 (a saving of at least 2 billable messages in the demo journey) | **Still open.** Reproduced with `scripts/message_count.py --golden` on the branch, and on a before-tree (`git archive origin/rr-16-scheduler`, with the branch's script copied in). The before-tree measures demo 11 / 3 templates and golden 233 / 66, and its own saving is 0 / 0. The branch measures demo **11 → 10** with the flag off or on. Golden goes 233 → 232 with the flag off and 233 → 231 with it on. The demo answer+card pair still does not fit one message (1 pair, 0 fitting). |
| Finding 2 (`app/engine/conversation.py` edited, but it is do-not-touch) | **Still open, unchanged.** The edit is still +13/−3 in `_after_the_assistant`, plus `import contextlib`. No approval is recorded. `RENEWALS_MERGE_ANSWER_CARD` is still read only from `os.environ` (`send.py:48-54`); it is not in `app/config.py` or `docs/`. `send.py:219` still imports the private `conversation._document_link`. |
| Finding 3 (`scripts/compliance_pack.py` +7, `docs/compliance/template-register.md` +22) | **Still open (sign-off only), unchanged.** I checked again that the edit is needed: HEAD with the base's two files fails `tests/test_rr26_compliance_pack.py` 15 of 23. The only new wording is the "Sent when" trigger line. |
| Diff scope | Same 16 files as round 5. 13 are on the allowed list or are message-count test pins: `test_channel`, `test_e2e_journey`, `test_engine`, `test_labels`, `test_review_fixes`, `test_rr16_quiet_queue`, `test_rr85_self_service`. The other 3 are outside the list: `conversation.py` (finding 2), plus `scripts/compliance_pack.py` and `docs/compliance/template-register.md` (finding 3). Nothing new is out of scope. |
| Protected paths (`tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `docs/KNOWN_ISSUES.md`, `scripts/demo_check.py`, `scripts/*smoke*`, `.claude/**`, `web/**`, `app/ai/*`, `app/quotes/*`, `app/payments/*`, `app/db.py`, `app/engine/reminders.py`) | Untouched: the diff is empty for every one of them. |
| Full no-key pytest (required, because this is round 6) | **5,512 passed, 0 failed, 0 errors, 0 skipped** (272 s). Nothing was skipped, so the real-Chrome ui_smoke tests ran and passed. |
| `tests/test_hygiene.py` on its own | 35 passed. |
| Touched and dependent test files (`test_rr96_fewer_messages`, `test_rr85_self_service`, `test_rr26_compliance_pack`, `test_channel`, `test_e2e_journey`, `test_engine`, `test_labels`, `test_review_fixes`, `test_rr16_quiet_queue`) | 359 passed. |
| Simulated demo_check (127.0.0.1:4651, temp DB, throwaway access code) | **15/15 passed** in 0.6 s. Step 13 shows policy `DEMO-SBI_GENERAL-2026-000101` with a 2,828-byte PDF. I stopped the server and deleted its temp directory; no `run.py` process is left. |
| New tests against the base (a `git archive origin/rr-16-scheduler` copy with the branch's test files) | I had to shim the `MAX_TEXT` import, because it does not exist on the base. `test_rr96_fewer_messages.py`: **32 of 40 fail** on the base. The 8 that pass are regression guards: a delayed issue keeps two messages, a payment held for a person, controls only on the last message, the flag-on fallbacks, and the policy-copy guard. With the branch's script also copied into the base, 29 of 40 fail. The 7 changed existing test files give 16 failed and 51 errors on the base. On the branch, all of them pass. |
| Adversarial probes (16, through the engine and the real send path; written to `tests/test__gate_probe_r6.py`, never committed, deleted afterwards) | **16/16 behave correctly** (details below). |
| `git merge-tree --write-tree origin/main HEAD` | Clean, no conflicts (tree `71fc6d0`, the same tree as round 5). |

### Message count (measured; "before" comes from the before-tree)

| | Before (`origin/rr-16-scheduler`) | After, flag off (ships) | After, flag on |
|---|---|---|---|
| Demo journey: all outbound messages | 11 | 10 | 10 |
| Demo journey: templates (always billed) | 3 | 2 | 2 |
| Demo journey: answer+card pairs / fitting one message | 1 / 0 | 1 / 0 | 1 / 0 |
| Golden set (68 conversations): all outbound messages | 233 | 232 | 231 |
| Golden set: templates | 66 | 65 | 65 |
| Golden set: answer+card pairs / fitting one message | 3 / 1 | 3 / 1 | 2 / 0 |
| **Saving: demo / golden set** | – | **1 / 1** | **1 / 2** |

### Adversarial probes (round 6)

| Rule | Probe | Result |
|---|---|---|
| Combined message only for an instant issue | Policy issued 59 s after the payment | One combined message |
| | 60 s after | One combined message |
| | 61 s after | `payment_received`, then `policy_issued` |
| | 1 h after | Two messages |
| | Policy issued 30 s or 61 s *before* the payment (an impossible state) | The RR-25 stop guard fires (`policy_without_payment`), and both the combined message and the single-receipt fallback are refused. So the combined path does not get around the stop guard. |
| | A replayed `paid` webhook after the issue | No new message. There is one combined message and no `policy_issued`. |
| | The owner types "send my policy copy again", or "policy pdf", after the combined message | One `policy_issued` is sent each time (not swallowed) |
| | Hindi owner (`set_language(..., "hi")`) | Two localised messages (N3, a safe fallback) |
| Packing threshold / limits | A text of exactly 4,096 characters | One piece |
| | 4,097 characters | Two pieces, each ≤ 4,096, no word lost |
| | 8,400 characters of Devanagari with no full stop | Every piece ≤ 4,096 and passes `validate`; words are identical |
| | A template of 1,025 characters, buttons of exactly 1,024, a list of 1,025 | Refused / accepted / refused |
| Answer+card merge (flag on) | A lead plus a card that come to exactly 1,024 characters, and then one character more | Merged and passes `validate` / not merged |
| | A template lead or an empty lead | Not merged |
| | The `lead_with` block raises | The held answer is not sent, and `_waiting` is cleared |
| | A lead held for renewal A while a card goes to renewal B on the same connection | B's card is not merged, and A's answer is sent alone when the block ends |
| | A short answer with `show_options`, flag on vs off, through `handle_inbound` | One message fewer with the flag on, the merged message starts with the answer, and the words are identical |

## Findings

1. **The acceptance criterion is not met (open since round 2, unchanged).**
   - The ticket asks for "at least 2 fewer billable messages in the demo journey". The demo journey saves 1 (11 → 10), with `RENEWALS_MERGE_ANSWER_CARD` off or on. The only saving is the combined payment+policy template.
   - The demo's answer+card pair is over the 1,024-character limit, so the merge never fires in the demo. The higher packing threshold saves nothing in the demo.
   - **The orchestrator or the founder must decide** one of two things:
     - accept a saving of 1 and restate the criterion; or
     - approve a change to the demo wording or flow, with founder sign-off on demo-script steps 6, 9, 12 and 13.

2. **A do-not-touch file is edited without approval: `app/engine/conversation.py` (open since round 2, unchanged).** The edit is +13/−3 in `_after_the_assistant`, plus `import contextlib`. It is flag-gated (off by default) and the probes pass.
   - The orchestrator must choose one of two options:
     - approve it as an additive hook; or
     - have it removed and drop "answer + card in one message" from RR-96. Removing it leaves `send.lead_with`, `_take_lead`, `_waiting` and `cards.merge_lead` as dead code.
   - Two smaller points are also undecided:
     - the flag is read straight from `os.environ`, not from `app/config.py`;
     - `send.py` imports the private `conversation._document_link`.

3. **The RR-26 compliance pack and register are edited outside the file list: commit `cd253cf` (minor; sign-off only, recommended yes).** The changes are `scripts/compliance_pack.py` +7 and `docs/compliance/template-register.md` +22.
   - The edit is needed: without it, `test_rr26_compliance_pack.py` fails 15 of 23.
   - The register text is generated, and the drift test passes.
   - If the orchestrator approves, nothing needs to change.

### Notes (not blocking on their own; unchanged from round 5)

- **N2.** `limits.validate` now allows 4,096 characters for `kind == "text"`. Templates (`kind="template"`) and interactive messages stay at 1,024 (probed).
- **N3.** Hindi and Marathi owners get no saving: there is no translated combined template, so they fall back to two messages.
- **N4.** The RR-25 stop guard covers the combined template, through `PAYMENT_TEMPLATES`, and through the refusal shown in this round's probe.
- **Process note.** Rounds 5 and 6 judged the same commit. Unless findings 1–3 are decided, a round 7 will report the same result. The next step is a decision, not another writer round or gate.

## Doc lines the orchestrator should add (if findings 1–3 are decided as recommended)

- `docs/KNOWN_ISSUES.md` (orchestrator only): "RR-96 saves 1 billable template per instant-issue renewal (demo 11 → 10). The answer+card merge is behind `RENEWALS_MERGE_ANSWER_CARD` (off) and does not fire in the demo, because the pair is over 1,024 characters. Hindi and Marathi owners keep two messages until the combined template is translated (RR-74 files)."
- If finding 2 is approved: document `RENEWALS_MERGE_ANSWER_CARD` (off by default; values 1/true/yes/on) wherever the environment flags are listed.
