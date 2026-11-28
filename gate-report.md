GATE FAILED

# Cloud gate: RR-96 fewer messages (`rr-96-fewer-messages`), round 2

- **Branch head gated:** `98f9200`. That is the merge of `origin/rr-16-scheduler`; the fix commit is `6acc2d0`.
- **Diff judged:** `git diff origin/rr-16-scheduler...HEAD`.
- **Gate:** opus, high effort.
- **Mode:** read-only. No product code or tests were edited, and nothing was pushed except this report branch.
- **Not run here:** Claude-mode `demo_check` and `llm_smoke`. No Anthropic key exists in this VM, so a separate local step runs them.

## Results

| Check | Result |
|---|---|
| Files outside the writer's list | **`app/engine/conversation.py` (+13/−3), added in fix commit 6acc2d0.** It is on the "do not touch" list and was edited without the orchestrator decision the round-1 gate asked for (see finding 2). `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/**`, `scripts/demo_check.py` and `scripts/*smoke*` are untouched. |
| Full no-key pytest (required: the fix touched a file outside the list) | **4232 passed, 0 failed** (138 s) |
| `tests/test_hygiene.py` on its own | 35 passed |
| `tests/test_ui_smoke.py` and `tests/test_ui_smoke_tool.py` (real Chrome) | 21 passed. Chrome rendered fine in this VM. |
| Simulated `demo_check`, port 4651, temp DB, throwaway access code | **15/15 passed.** Step 13 still passes with the combined message. Server stopped and temp DB removed. |
| `scripts/message_count.py`, demo journey | All outbound messages 10 → **9**. Templates 10 → 3 → **2**. Saving: **1 message**, the same with `RENEWALS_MERGE_ANSWER_CARD` on or off. |
| New tests against base (`git archive origin/rr-16-scheduler` plus the branch's `tests/test_rr96_fewer_messages.py`, with a `MAX_TEXT` shim so it imports) | 29 fail on base, 7 pass on base. The 7 are guards for delayed issue, held payment and the like. All key behaviour tests fail on base and pass on the branch. |
| Gate probes (15) through the engine path, on the branch | 15/15 pass |
| Same probes on base | 14 pass. The one failure is the finding-4 line-break probe, which matches the base behaviour it guards against. |
| `git merge-tree --write-tree origin/main HEAD` | Clean, no conflicts (tree `ea26413`) |

## Round-1 findings re-probed

1. **Still open: at least 2 fewer billable messages in the demo journey is not met.**
   - The script still shows a saving of 1 (10 → 9 messages, 3 → 2 templates), whether the merge flag is off or on.
   - The test is now named honestly: `..._one_message_and_one_template_fewer_than_before`. It asserts `demo_total == 9`.
   - The writer's own note explains why: the demo's answer+card pair is 1,220 characters, which is over the 1,024 limit for an interactive message. So the merge cannot save a message here without a wording change.
   - The "before" baseline is a constant in the script (`BEFORE_RR96 = {"demo_total": 10, "demo_billable": 3, ...}`). The 10/3 figure matches what round 1 measured. The golden-set baseline (224/63) cannot be checked, because `tests/golden` is not in this checkout.
2. **Fixed: a refused combined message no longer drops the receipt.**
   - When the combined message is refused, `send()` now sends the plain `payment_received` receipt, then `policy_issued`.
   - Probes, through `handle_payment_event` with a channel that refuses any message carrying `document_url`:
     - `ChannelRefused`, `ChannelLimitError`, and a generic `RuntimeError` crash: the receipt is delivered and only the policy message is lost. This is the same as base.
     - Opted-out owner: receipt delivered.
     - Window closed (payment 30 h later) and then a duplicate callback: receipt delivered, and no extra messages on the duplicate.
     - Normal path: the combined text starts with the receipt word for word.
3. **Partly addressed, and outside scope: the answer + card merge.**
   - The merge is now wired into `conversation._after_the_assistant` behind `RENEWALS_MERGE_ANSWER_CARD`, which is off by default. This edits a do-not-touch file (see finding 2 below).
   - With the flag off, production behaviour is unchanged: "Sure." plus the card still goes as `['text','list']` (5 + 752 characters).
   - With the flag on, probes through `handle_inbound`:
     - Answers of 5, 200 and 260 characters merge into one list message (758, 952, 1012 characters).
     - A 900-character answer stays as text + list.
     - A 5,000-character answer goes as two texts (4,095 and 903) + list; the last piece is not merged because it does not fit.
     - Every word is kept and every message is within limits. A handoff answer is not held.
   - The demo journey saves 0 messages with the flag on.
4. **Fixed: no line break inside a sentence.**
   - The original probe (a short heading plus a 3,500-character paragraph with no full stop, with buttons) gives `[3080, 431]` characters, with one line break, between the heading and the paragraph. Base gave 5 bubbles.
   - A multi-sentence paragraph of about 5,700 characters keeps the spaces between its sentences (`[4090, 1445, 8]`).
   - An oversized closing paragraph gives `[2035, 735]`, with line breaks only between paragraphs and every word kept.
5. **Fixed.**
   - The script now reports "all outbound messages", "template messages (always billed)" and "session messages (billed after 1,000/month)" separately.
   - `_document_link` is no longer copied: `send.py` imports the one in conversation.py.

## Findings

1. **The acceptance criterion is still not met: the demo journey saves 1 billable message, not at least 2** (ticket: "at least 2 fewer billable messages in the demo journey"; expected 2–3 per renewal).
   - The only saving in the demo is the combined payment+policy template.
   - The answer+card merge cannot help the demo: its pair is 1,220 characters, over 1,024.
   - Raising the packing threshold also saves nothing in the demo.
   - **This needs an orchestrator or founder decision, not another fix round.** Either accept a saving of 1 for the demo journey (and restate the criterion), or approve a change to the demo wording or flow. Any such change touches demo-script steps, which needs founder sign-off.
2. **A do-not-touch file was edited without approval: `app/engine/conversation.py`** (+13/−3 in `_after_the_assistant`, plus `import contextlib`).
   - The round-1 gate said this hook "needs an orchestrator decision: allow a few-line hook there, or drop the item from RR-96". The writer added it without that decision.
   - The hook is small, behind a flag that is off by default, and the full suite passes. But `conversation.py` is owned by other wave-3 branches (for example rr-bug-engine-optout), so the orchestrator must either approve it as an additive hook or have it removed. Removing it would leave `lead_with` as dead code, and the ticket item "answer + card in one message" would then be dropped from RR-96.
   - Also undecided: the new env var `RENEWALS_MERGE_ANSWER_CARD` is not in `app/config` or the docs, and the module-global `_waiting` dict (keyed by `id(conn)`) is now live code when the flag is on.
3. **(Nit) A weak assertion in `test_with_the_flag_on_an_answer_that_asks_for_a_person_is_not_held`.** The first assert is `A or B`, where B always holds if the text was sent at all. The second assert carries the actual check.
4. **(Note, accepted in round 1) `app/channel/limits.py` changes behaviour, not just a constant.** `validate()` now allows plain text up to 4,096 characters. The writer's list said "only to add ... any limit constant". This was not flagged in round 1 and is covered by tests; it is listed here so the orchestrator can see it.

## Doc lines for the orchestrator

- **docs/KNOWN_ISSUES.md** (orchestrator only): "RR-96: the demo journey saves 1 message (10 → 9; templates 3 → 2), from the combined payment+policy template. The answer+card merge is behind `RENEWALS_MERGE_ANSWER_CARD` (off); the demo's pair is 1,220 characters and cannot merge."
- **Templates / Meta registration:** the new utility template `payment_received_policy_issued` must be submitted for WhatsApp approval before it is used in production. Until it is approved, a refusal falls back to the receipt and then the policy message (verified above).
- **Config docs:** document `RENEWALS_MERGE_ANSWER_CARD` (default off; accepts 1, true, yes or on), if the conversation.py hook is approved.
