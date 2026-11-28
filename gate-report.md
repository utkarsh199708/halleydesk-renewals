GATE FAILED

# Gate report: RR-96 fewer messages (`rr-96-fewer-messages`), round 8

- Head checked: `6e10960` (detached).
- Base: `origin/main` at `c45c29d`. The parent branch `rr-16-scheduler` is already merged into main, so the diff is `origin/main...HEAD`.
- Model: opus / high. This is a separate gate session. I did not write this change and fixed nothing.

The fix round (`6e10960`) dropped the "answer + card in one message" part of RR-96:
- it removed `RENEWALS_MERGE_ANSWER_CARD`, the `conversation.py` hook, `send.lead_with` / `_take_lead` / `_waiting` and `cards.merge_lead`;
- `app/engine/conversation.py` is now identical to main.

Everything that runs here is green. The gate fails only on the ticket's acceptance criterion, "at least 2 fewer billable messages in the demo journey", which is still not met (finding 1). Clearing it needs a decision from the orchestrator or the founder, not another writer round.

## Results

| Check | Result |
|---|---|
| Changed files outside the list (`git diff origin/main...HEAD --stat`) | `app/channel/whatsapp_cloud.py`, `scripts/compliance_pack.py`, `docs/compliance/template-register.md`. These are unchanged since round 7 (findings 3 and 4). `app/engine/conversation.py` is no longer changed. |
| Edits to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/demo-script.md, scripts/demo_check.py, scripts/*smoke*, docs/KNOWN_ISSUES.md | None |
| Full no-key pytest (`env -u ANTHROPIC_API_KEY`) | **6886 passed**, 0 failed, 0 skipped (326 s). The real-Chrome ui_smoke tests passed too. |
| tests/test_hygiene.py on its own | 35 passed |
| Test files touched by the fix, or that import a changed module (rr96, engine, e2e_journey, rr18_cloud_send, rr26_compliance_pack, channel, labels, review_fixes, rr16_quiet_queue, rr85_self_service) | 394 passed |
| Simulated demo_check (port 4651, temp DB, throwaway code) | **15/15 passed**. The server and its child process were stopped. |
| Demo thread over HTTP (`/api/sim/conversations/60/messages`) | 10 outbound messages. 2 are templates: `renewal_first`, and `payment_received_policy_issued` with the PDF. |
| `scripts/message_count.py --golden` | Demo journey: 11 → 10 messages and 3 → 2 templates, **saving 1**. Golden set: 233 → 232, saving 1. |
| EG deterministic checks (`scripts/eval_run.py --mode simulated`) | PASS, 100%, all checks 0 failed |
| New tests against a `git archive origin/main` copy | 17 fail on main, as they should. 8 pass on main: they guard behaviour main already has (two-message answer and card, delayed or held issue, controls only on the last message, line breaks only between paragraphs, policy copy). They all pass on the branch. |
| Adversarial probes, 19, through the real engine path | 19/19 pass (see below) |
| `git merge-tree --write-tree origin/main HEAD` | Clean (`63c838e`), no conflicts. The branch is 0 commits behind main. |
| Claude-mode demo_check and llm_smoke | **Not run here**: there is no Anthropic key in this VM. A separate local step runs them. |

### Adversarial probes (scratch copy of HEAD, not committed)

- **Same-minute window:** a policy issued 0, 59 or 60 s after payment gets one combined template. At 61 s or 3,600 s the owner gets `payment_received` then `policy_issued`. Every probe found both texts present.
- **Malformed `paid_at`:** falls back to the two messages without raising.
- **Hindi-speaking owner (`language='hi'`):** gets the two localised messages; no English combined message goes out.
- **Missing or wrong reference:** `_combined_receipt` with no `provider_ref`, or an unknown one, returns None.
- **Policy-message skip:** a `policy_issued` for another policy number, or with no detail, is still sent right after the combined message. Only the announcement's own policy message is skipped.
- **`split_text`:**
  - at 4,095 or 4,096 characters the text stays one piece;
  - at 4,097 characters, or about 12 k, every piece is within 4,096 and keeps every word;
  - one 8 k-character word splits within the limit without a crash.
- **Cards with a list (4 paragraph shapes, including one oversized paragraph):**
  - every message passes `validate`;
  - the last message is the list, within 1,024 characters;
  - no word is lost;
  - there are never more messages than the old packing.
- **Long model answer with `show_options`:** goes out as a `model` text message plus a `system` list card; `stopguard.find` is empty.

## Previous findings, re-checked

1. **Not resolved: the acceptance criterion is still not met.** The probe is `message_count.py`. The demo journey saves 1 message (11 → 10), and that saving comes only from the combined payment+policy template.
   - Round 8 removed the other lever, the answer+card merge. So this ticket bullet is now not delivered at all: "Answer + card in one interactive message where the text fits WhatsApp limits".
   - **The orchestrator or the founder must choose one of two options:**
     - accept a saving of 1, and restate the criterion and the dropped bullet in the ticket; or
     - approve a demo-flow or wording change, with founder sign-off on the demo-script steps.

2. **Resolved: `app/engine/conversation.py` is no longer touched.**
   - The writer took the "remove the hook" option, and `git diff origin/main HEAD -- app/engine/conversation.py` is empty.
   - The flag and the dead code (`lead_with`, `_take_lead`, `_waiting`, `merge_lead`) are gone.
   - `test_the_price_card_keeps_its_system_label_so_the_stop_guard_stays_quiet` sets the old flag and shows that the card stays `system` and the stop guard stays quiet. My probe with a long model answer agrees.
   - The orchestrator should confirm that dropping this part of the ticket was intended (see finding 1).
   - Still open, minor: `app/engine/send.py:208` imports the private `conversation._document_link` (a lazy import inside `_combined_receipt`).

3. **Unchanged; needs sign-off (recommended yes): the RR-26 compliance files are edited outside the list.**
   - Commit `cd253cf` edits `scripts/compliance_pack.py` (+7) and `docs/compliance/template-register.md` (+22), and `docs/**` is do-not-touch.
   - The edit is forced: `test_rr26_compliance_pack.py` needs it, and it passes on the branch.

4. **Unchanged; needs sign-off (recommended yes): the RR-18 Cloud adapter is edited outside the list.**
   - Commit `cfc85ff` edits `app/channel/whatsapp_cloud.py` (+17/−1).
   - The edit is additive and forced: without it, RR-18's template-name test fails and the live channel would refuse the combined message.
   - Both new Cloud templates still need Meta approval before go-live.

Nothing new is outside scope in round 8: the fix touched only `app/engine/cards.py`, `app/engine/send.py`, `app/engine/conversation.py` (reverted to main), `scripts/message_count.py` and `tests/test_rr96_fewer_messages.py`.

## Findings

1. **The acceptance criterion is not met: the demo journey saves 1 message, and the ticket asks for at least 2.** "Answer + card in one message" is now dropped from the change.
   - This blocks the gate until the orchestrator or the founder chooses one of the two options:
     - restate the criterion as a saving of 1 and record the dropped bullet; or
     - approve a demo-flow or wording change, with founder sign-off on the demo-script steps.
   - A writer round cannot clear this.
2. **Sign-off needed on 3 files outside the list** (non-blocking if approved, recommended yes):
   - `scripts/compliance_pack.py` and `docs/compliance/template-register.md` (RR-26);
   - `app/channel/whatsapp_cloud.py` (RR-18).
3. **Minor, non-blocking:** `app/engine/send.py` imports the private `app.engine.conversation._document_link`. A public helper, for example in `app/api/policy` or the policy module, would be cleaner. This can be a follow-up.

Notes N2, N3, N4, N6 and N7 from round 7 still stand as written. I re-checked N3 by probe: a Hindi-speaking owner gets the two localised messages. I re-checked N6: EG deterministic is 100%.

## Doc lines for the orchestrator to add

- KNOWN_ISSUES (orchestrator to add, not this gate):
  - RR-96 saves 1 billable message per instant-issue renewal: the receipt and the policy become one utility template.
  - The answer+card merge was left out, because it labelled the rule-made price card as the model's and tripped the RR-25 stop guard.
  - Owners who chose Hindi or Marathi get no saving, because the combined template has no translation.
- Go-live checklist: get Meta approval for `payment_received_policy_issued_document` and `payment_received_policy_issued`.
