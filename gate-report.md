GATE FAILED

# Cloud gate: RR-96 fewer messages (`rr-96-fewer-messages`), round 4

- **Commit gated:** `cf987a2`.
- **Base:** `origin/rr-16-scheduler` at `bcab4ef`. The branch also contains `origin/main` up to `ca9c1b1` (PR #25, golden set). `origin/main` is now at `78f40b5`.
- **Run:** opus / high, no Anthropic key.
- **Not run here:** Claude-mode demo_check and llm_smoke. A separate local step runs them.

The gate fails for the same reason as round 3. Findings 1 and 2 are decisions for the orchestrator or the founder, and nobody has made them yet. Since round 3 the writer added only merge commits (`9c62b44`, `606664f`, `cf987a2`). No RR-96 code changed: the only changes to `send.py` and `conversation.py` since `22c7e72` come from the base branch (RR-25 stopguard, RR-74 language lock).

Every technical check is green. Round 4 adds one new minor finding (3): the counting script's hard-coded baseline is out of date.

## Results

| Check | Result |
|---|---|
| Finding 1 (saving of at least 2 messages in the demo journey) | **Still open.** Reproduced with `scripts/message_count.py` on the branch, and again on a before-tree (rr-16-scheduler merged with main `ca9c1b1`). The demo journey goes from **10 to 9** messages, with the flag off or on. The answer+card pair still does not fit one message (1 pair, 0 fitting). |
| Finding 2 (`app/engine/conversation.py` edited without approval) | **Still open.** The writer's diff against the base is the same +13/−3 hook in `_after_the_assistant` plus `import contextlib`. No approval is recorded. `RENEWALS_MERGE_ANSWER_CARD` is still read from `os.environ` only (not in `app/config.py` or the docs). `send.py` still imports the private `_document_link`. |
| Note N1 (`tests/test_rr83_prompt_files.py` outside the list) | **Resolved.** The base branch now carries the same pin, and the file is no longer in the diff. |
| Note N2 (`limits.validate` behaviour change) | Unchanged. Probed again: text messages are allowed up to 4,096 characters, interactive messages up to 1,024. |
| Diff scope (`git diff origin/rr-16-scheduler...HEAD`, 26 files) | **12 files are the writer's own changes.** The other 14 (`tests/golden/**`, `tests/test_golden_set.py`) are identical to main at `ca9c1b1` and come from merging main. Of the 12, 11 are in the allowed list or are message-count test pins (`test_channel`, `test_e2e_journey`, `test_engine`, `test_labels`, `test_review_fixes`, `test_rr16_quiet_queue`). The 12th is `conversation.py` (finding 2). |
| Protected files (`tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/**`, `docs/demo-script.md`, `scripts/demo_check.py`, `scripts/*smoke*`, `.claude/**`, `web/**`, `app/ai/*`, `app/quotes/*`, `app/payments/*`, `app/db.py`, `app/engine/reminders.py`) | Untouched. |
| Full no-key pytest | **4,624 passed, 0 failed, 0 errors, 0 skipped** (213 s). I ran it because the merged RR-25 and RR-74 code calls into the changed `send.py` and `templates.py`. Nothing was skipped, so the real-Chrome ui_smoke tests ran and passed. |
| `tests/test_hygiene.py` on its own | 35 passed. |
| Simulated demo_check (127.0.0.1:4651, temp DB, throwaway code) | **15/15 passed.** The server was stopped afterwards, and the port and process are gone. |
| New tests against the base (before-tree plus the branch's test files) | `test_rr96_fewer_messages.py` fails to import (`MAX_TEXT` is missing). With only that import shimmed, 26 of 36 fail. The 6 changed existing test files give 14 failed and 51 errors on the base. On the branch everything passes (36/36). |
| Adversarial probes (24 meaningful probes through the engine and the real send path, none committed) | **24/24 behave correctly** (details below). |
| `git merge-tree --write-tree origin/main HEAD` | Clean, no conflicts (tree `6c09822`). |

### Message count (measured; the "before" column is measured on the before-tree, not taken from the script's constant)

| | Before (base + main `ca9c1b1`) | After, flag off (ships) | After, flag on |
|---|---|---|---|
| Demo journey: all outbound messages | 10 | 9 | 9 |
| Demo journey: templates (always billed) | 3 (`renewal_first`, `payment_received`, `policy_issued`) | 2 (`renewal_first`, `payment_received_policy_issued`) | 2 |
| Demo journey: session messages | 7 | 7 | 7 |
| Demo journey: answer+card pairs / fitting one message | 1 / 0 | 1 / 0 | 1 / 0 |
| Golden set (68 conversations): all outbound messages | 232 | 231 | 230 |
| Golden set: templates | 66 | 65 | 65 |
| Golden set: answer+card pairs / fitting one message | 3 / 1 | 3 / 1 | 2 / 0 (1 merged) |
| **Saving: demo / golden set** | – | **1 / 1** | **1 / 2** |

### Adversarial probes

**RR-74 integration (new in round 4: owners who chose Hindi or Marathi).** The combined template has no Hindi or Marathi body, so it renders in English for those owners. The `startswith` guard in `_combined_receipt` catches the mismatch and falls back to two messages.

| Probe | Result |
|---|---|
| Owner picked Hindi (`i18n.set_language`, locked) | Two messages, `payment_received` then `policy_issued`, both in Hindi. No English text reaches the owner. |
| Owner picked Marathi (locked) | Same: two messages, both in Marathi. |
| `language='hi'` set without the lock | Both messages in Hindi. |
| Rendering the combined template for a `hi` row | The text is English and does not start with the Hindi receipt, which is why the guard falls back. |
| `language` set to `en` or `hinglish` | One combined message. |

**RR-25 integration (new in round 4: stop conditions).**
- A `data_incident` pause while the payment completes: nothing goes out. `send_refused` is recorded for the combined template, then for the receipt and for the policy message. Every message owed is still recorded.
- A policy dated 45 s *before* its payment: RR-25 pauses with `policy_without_payment` and holds all three. Round 3 expected one combined message here, but RR-25 now correctly treats this as an inconsistency. This is not an RR-96 defect.

**Minute boundary.** A policy issued at +0 s or +60 s after the payment gives one combined message. At +61 s or +3,600 s, the receipt and the policy go separately.

**Replayed paid callback.** Nothing more is sent after the combined message.

**`merge_lead` boundaries.**

| Card | Merges | Does not merge |
|---|---|---|
| Buttons card | joined length 1,024 (passes `validate`) | 1,025 |
| Plain-text first piece | 4,096 | 4,097 |

**Flag parsing.** `0`, `off`, the empty string and `2` mean off. `" TRUE "` means on.

**Flag on.** After an inbound that shows the prices, `send._waiting` is empty.

## Findings

1. **The acceptance criterion is still not met (carried over from rounds 2 and 3, unchanged).** The ticket asks for "at least 2 fewer billable messages in the demo journey". The demo journey saves 1 (10 → 9), with `RENEWALS_MERGE_ANSWER_CARD` off or on.
   - The only saving is the combined payment+policy template.
   - The demo's answer+card pair is over the 1,024-character limit for interactive messages, so the merge never fires.
   - The higher packing threshold saves nothing in the demo.
   - The golden set saves 1 message in 232 with the flag off, and 2 with the flag on.
   - A writer round cannot fix this. **An orchestrator or the founder must decide:** either accept a saving of 1 and restate the criterion, or approve a change to the demo wording or flow (with founder sign-off on the demo-script steps).

2. **A do-not-touch file is still edited without approval: `app/engine/conversation.py` (carried over, unchanged).** The change is +13/−3 in `_after_the_assistant`, plus `import contextlib`.
   - The hook only runs when `RENEWALS_MERGE_ANSWER_CARD` is on (off by default), it is well tested, and the probes pass.
   - The orchestrator must either approve it as an additive hook, or have it removed and drop "answer + card in one message" from RR-96. Removing it leaves `send.lead_with`, `_take_lead`, `_waiting` and `cards.merge_lead` as dead code.
   - Still undecided:
     - The flag is read straight from `os.environ`; it is not in `app/config.py` or the docs.
     - `send.py` imports the private `conversation._document_link`.

3. **(New, minor) `scripts/message_count.py` prints a wrong, negative golden-set saving.** The "before" figures are a hard-coded constant: `BEFORE_RR96 = {"demo_total": 10, "demo_billable": 3, "golden_total": 224, "golden_billable": 63}`.
   - The golden set now merged from main has 68 conversations. Measured on the before-tree it gives 232 messages / 66 templates.
   - With `--golden`, the script therefore prints `golden set: flag off -7 / -2, flag on -6 / -2`. The real saving is +1 / +1 with the flag off and +2 / +1 with the flag on.
   - The demo constant (10 / 3) still matches the measured baseline.
   - The script's output is the measurement the ticket asks for, so it should measure the baseline itself or be updated whenever the golden set changes. A writer can fix this, but it does not change product behaviour.

### Notes (not blocking on their own)

- **N2. `limits.validate` is a behaviour change**, not just a new constant (accepted in round 1). It is unchanged and probed correct.
- **N3. Owners who chose Hindi or Marathi get no saving.** The combined template has no translation in `app/i18n/templates.py`, so RR-96 falls back to the two localised messages, and the owner reads exactly what the base sends. This is safe, but the saving applies only to English (and `hinglish`) owners. Adding a translation would need `app/i18n/*` (RR-74's files) and native-speaker review. It is outside RR-96's file list.
- **N4. The RR-25 stopguard treats the combined template as a payment template** (through `send.PAYMENT_TEMPLATES`). A pause holds it the same way as the receipt and the policy message.

## Doc lines for the orchestrator to add (only if the decisions above go this way)

- If finding 2 is approved, add to the configuration docs: "`RENEWALS_MERGE_ANSWER_CARD` (default off; 1/true/yes/on): send the assistant's answer and the prices card in one interactive message when the two fit 1,024 characters (RR-96)."
- For `docs/KNOWN_ISSUES.md` (the orchestrator, not this gate): "RR-96: the combined 'payment received and policy issued' message has no Hindi or Marathi body, so owners who chose those languages still get two messages (same words as before)."
