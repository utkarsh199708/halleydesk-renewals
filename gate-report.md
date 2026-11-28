GATE FAILED

# Cloud gate: RR-96 fewer messages (`rr-96-fewer-messages`), round 1

Judged: `origin/rr-96-fewer-messages` at 037cbfc, diff `origin/rr-16-scheduler...HEAD`. The base is still at 1f30cdb, so the branch is current with its parent. Gate run on opus / high with no Anthropic key.

**Not run here:** demo_check in Claude mode and llm_smoke, because no key exists in this VM. A separate local step runs them. No EG / golden-set harness exists in this checkout (`tests/golden` is absent), so the EG deterministic part was not run here either.

## Results

| # | Check | Result |
|---|-------|--------|
| 1 | Diff scope (`--stat`) | PASS. 12 files. The app and script files are all on the writer's list. The 6 existing test files were edited only to update pinned message counts and the 1,024 plain-text limit: test_channel, test_e2e_journey, test_engine, test_labels, test_review_fixes, test_rr16_quiet_queue. No edits to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/**, docs/demo-script.md, scripts/demo_check.py or scripts/*smoke*. conversation.py is untouched. |
| 2 | Full no-key pytest | PASS. 3214 collected, all passed, exit 0, none skipped. The real-Chrome ui_smoke tests ran and passed in this VM. |
| 2b | tests/test_hygiene.py alone | PASS (35 passed) |
| 3 | Simulated demo_check, 127.0.0.1:4651, temp DB, throwaway code | PASS 15/15. Steps 6, 9, 12 and 13 pass unchanged. Server stopped. |
| 4a | New tests fail on base | PASS. On a `git archive origin/rr-16-scheduler` copy the new file fails to import (`MAX_TEXT`). With that import shimmed, 19 fail and 5 pass. The 5 that pass are the expected ones: counting-script unit tests, the delayed-issue case and the held-payment case. |
| 4b | Adversarial checks (14 cases, engine path) | 12 pass, 2 fail on the branch (findings 2 and 3). See the list below. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | PASS. Clean, no conflicting files (tree 0f72db9). |
| - | Message count, demo journey (`scripts/message_count.py`, run on base and branch) | Before: 10 outbound, 3 templates. After: 9 outbound, 2 templates. **Only 1 fewer billable message** (finding 1). |

### Message count, before and after (demo journey: Rohan Mehta, the 15 steps of demo_check)

| message | base (rr-16) | branch |
|---|---|---|
| template:renewal_first | 1 | 1 |
| template:payment_received | 1 | 0 |
| template:policy_issued | 1 | 0 |
| template:payment_received_policy_issued | 0 | 1 |
| session:buttons | 2 | 2 |
| session:list | 2 | 2 |
| session:link_button | 1 | 1 |
| session:text | 2 | 2 |
| **all outbound** | **10** | **9** |
| billable (templates, as the script counts them) | 3 | 2 |
| answer + card pairs / fitting one message | 1 / 0 | 1 / 0 |

Golden set: not counted, because `tests/golden` is not in this checkout.

### Adversarial cases tried (branch)

Packing:
- split_text with no spaces at 4096, 4097 and 9000 characters: pass.
- An answer of exactly 4096 characters goes out as one message: pass.
- A card whose last paragraph is over 1,024 characters: pass.
- A card with one long unbroken sentence: words and limits are kept, but see finding 4.

Combined template:
- Policy issued exactly 60 s after payment: combined, pass.
- Issued 61 s after: two messages, pass.
- Issued 30 s before payment (clock skew): combined, pass.
- paid_at is NULL: two messages, pass.
- Duplicate paid event: nothing more is sent, pass.
- Opted-out owner pays: gets the combined message, pass.
- Channel refuses messages that carry a document: FAIL, finding 2.

Answer + card:
- Through the real `handle_inbound` path, a 5-character answer with show_options followed by the 752-character prices card: still 2 messages. FAIL, finding 3.

## Findings

1. **The acceptance criterion "at least 2 fewer billable messages in the demo journey" is not met.**
   - The branch's own script gives 10 → 9 outbound messages and 3 → 2 billable messages: a saving of 1, not 2. The only saving is the combined payment+policy template.
   - The ticket expects 2–3 messages saved per renewal.
   - The new test `test_the_demo_journey_sends_the_combined_message_and_two_fewer_templates_than_before` is misnamed. It asserts `demo_total == 9 and demo_billable == 2`, which is one fewer than before.

2. **Regression: a refused combined message drops the receipt, which is owed whatever else happens (R-13 / FR-61).** The combined message carries the policy document and the Report-a-claim button. If the channel refuses it, there is no fallback to the plain `payment_received` receipt. Only `policy_issued` is then tried on its own.
   - Repro: a channel that refuses any message with a `document_url` (for example, a document upload failure).
   - Base: the receipt is delivered, and only the policy message is refused.
   - Branch: both are refused, and the owner never gets a receipt. `tests/test_gate_adversarial.py::test_receipt_survives_when_document_message_refused` passes on base and fails on the branch.
   - The writer's test `test_if_the_combined_message_is_refused_the_policy_message_still_goes` and the updated `test_a_channel_that_refuses_every_send_cannot_undo_a_payment` encode this behaviour.
   - Fix direction (for the writer): when the combined message is refused, send the plain receipt and then the policy message.

3. **The ticket item "Answer + card in one interactive message" is not delivered in the product path.**
   - `send.lead_with`, `send._take_lead` and `cards.merge_lead` are never called outside the new tests: `grep lead_with app/` finds only the definition.
   - `conversation._after_the_assistant` still sends the answer and then `handlers.show_options` sends the card separately.
   - Repro: a short "Sure." answer with show_options gives `['text', 'list']` (5 + 752 characters, which would fit in one message). The call site is in `app/engine/conversation.py`, which was on the writer's "do not touch" list, so this needs an orchestrator decision: allow a few-line hook there, or drop the item from RR-96.
   - Until then, `lead_with` and the module-global `_waiting` dict (keyed by `id(conn)`) are dead code in production. The writer's report should have flagged this.

4. **(Minor) Packing of long cards adds line breaks inside a sentence.** `_text_pieces` first cuts each paragraph into pieces of at most 1,024 characters (at a sentence end, else a word end), then re-joins the head pieces with `\n` into one message of up to 4,096 characters.
   - A sentence with no full stop in a 3,500-character paragraph shows up as one bubble with 3 line breaks mid-sentence: base sent `[15, 1024, 1024, 1024, 442]` characters, the branch sends `[3090, 442]`.
   - Ordinary multi-sentence paragraphs also lose their spaces between sentences, which become line breaks.
   - Words are kept, but the layout the owner sees changes. Real cards rarely go over 2 messages, so this is low severity.

5. **(Nit) `scripts/message_count.py` counts only templates as "billable".** The ticket says session messages after the first 1,000 a month also cost Rs 0.115, so the "billable" row understates the cost. Reporting all outbound messages next to it would match the ticket better. Also, `_document_link` is copied from conversation.py into send.py.

## Doc lines for the orchestrator

- RR-96 r1 gate FAILED. The demo journey saves 1 billable message (3 → 2 templates, 10 → 9 outbound), not the 2 required.
- The answer+card merge (`send.lead_with`) is unwired because the call site is in conversation.py, which this branch may not touch. Decide whether to allow a hook or descope the item.
- The combined payment+policy template must fall back to the plain receipt when it is refused (R-13 receipt guarantee).
- Claude-mode demo_check and llm_smoke were not run in this gate (no key). EG deterministic checks were not run (no golden harness in this checkout).
