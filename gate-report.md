GATE FAILED

# Cloud gate: RR-96 fewer messages (`rr-96-fewer-messages`), round 6

- **Commit gated:** `c7b68c1`.
- **Base:** `origin/main` at `7e22b31`. `rr-16-scheduler` (PR #14) is now merged into main, so the base is main directly.
- **Run:** opus / high, no Anthropic key.
- **Not run here:** Claude-mode demo_check and llm_smoke. A separate local step runs them.

The gate fails for the same reason as round 5. Findings 1, 2 and 3 each need a decision from the orchestrator or the founder, and none has been recorded. A writer round cannot close any of them.

Every technical check is green. That includes the EG deterministic suite (`scripts/eval_run.py`, from RR-88), which is now on main and passes 100% with the flag off and with it on.

## What changed since round 5 (`1cb3e56`)

- **No writer commits.** The one new commit, `c7b68c1`, merges `origin/main` into the branch.
- **The writer's diff is byte-identical to round 5.** I compared `git diff 0b08486...1cb3e56` with `git diff origin/main...HEAD`, ignoring only the `index` lines.
- The merge brings 18 files from main: RR-84 billing (`app/billing/*`, `scripts/usage_report.py`, `docs/billing.md`) and RR-88 eval checks (`tests/eval/*`, `scripts/eval_run.py`, `docs/eval/README.md`). None of them is the writer's work.

## Results

| Check | Result |
|---|---|
| Finding 1 (a saving of at least 2 messages in the demo journey) | **Still open.** Measured on the branch, and on a clean `git archive origin/main` with the branch's script copied in. The demo journey goes from **11 to 10** messages, with the flag off or on. The golden set saves 1 message in 233 with the flag off, and 2 with the flag on. The demo's answer+card pair still does not fit one message (1 pair, 0 fitting). |
| Finding 2 (`app/engine/conversation.py` edited without approval) | **Still open, unchanged.** The edit is still +13/−3 in `_after_the_assistant`, plus `import contextlib`. `RENEWALS_MERGE_ANSWER_CARD` is still read only from `os.environ`; it is not in `app/config.py` or `docs/`. `send.py:219` still imports the private `conversation._document_link`. |
| Finding 3 (`scripts/compliance_pack.py` and `docs/compliance/template-register.md` edited) | **Still open, unchanged** (+7 and +22). No sign-off is recorded. `tests/test_rr26_compliance_pack.py` passes. |
| Diff scope (`git diff origin/main...HEAD`, 16 files) | The same 16 files as round 5. 13 are in the allowed list or are message-count test pins. 3 are outside the list: `conversation.py` (finding 2), `compliance_pack.py` and `template-register.md` (finding 3). Nothing new is out of scope. |
| Protected paths: `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `docs/KNOWN_ISSUES.md`, `scripts/demo_check.py`, `scripts/*smoke*`, `.claude/**`, `web/**`, `app/ai/*`, `app/quotes/*`, `app/payments/*`, `app/db.py`, `app/engine/reminders.py` | Untouched (an empty diff for every path). |
| Full no-key pytest (required: round 6) | **5,737 passed, 0 failed, 0 errors, 0 skipped** (310 s). Nothing was skipped, so the real-Chrome ui_smoke tests ran and passed. |
| `tests/test_hygiene.py` on its own | 35 passed. |
| Touched and dependent files: `test_rr96_fewer_messages`, `test_rr85_self_service`, `test_rr26_compliance_pack`, plus the newly merged `test_rr84_billing`, `test_eval_checks`, `test_eval_run` and `test_eval_report` | 338 passed. |
| EG deterministic checks (`scripts/eval_run.py`, simulated, whole golden set) | **PASS**, every check 100%, with the flag off and with it on. Reports were written to the scratchpad and not committed. |
| Simulated demo_check (127.0.0.1:4651, temp DB, throwaway code) | **15/15 passed.** I stopped the server; the process is gone and the port is free. I deleted the temp DB. |
| New tests against the base (a clean `origin/main` with the branch's test files) | `test_rr96_fewer_messages.py` fails to import, because `MAX_TEXT` is missing on the base. With only that import shimmed, **32 of 40 fail**. The 7 changed existing test files give 16 failed, 228 passed and 51 errors on the base. On the branch, all of them pass. |
| Adversarial probes (21, through the engine, the real send path and billing; in a temporary file that I deleted and did not commit) | **21/21 behave correctly** (details below). |
| `git merge-tree --write-tree origin/main HEAD` | Clean, no conflicts (tree `8675b82`). |

### Message count (measured; the "before" column comes from `origin/main`)

| | Before (`origin/main`) | After, flag off (ships) | After, flag on |
|---|---|---|---|
| Demo journey: all outbound messages | 11 | 10 | 10 |
| Demo journey: templates | 3 | 2 | 2 |
| Demo journey: answer+card pairs / fitting one message | 1 / 0 | 1 / 0 | 1 / 0 |
| Golden set (68 conversations): all outbound messages | 233 | 232 | 231 |
| Golden set: templates | 66 | 65 | 65 |
| Golden set: answer+card pairs / fitting one message | 3 / 1 | 3 / 1 | 2 / 0 (1 merged) |
| **Saving: demo / golden set** | – | **1 / 1** | **1 / 2** |

### Adversarial probes

| Probe | Result |
|---|---|
| Policy issued exactly 60 s after payment | One combined message. Correct (the limit is ≤ 60 s). |
| Policy issued 61 s after payment | `payment_received`, then `policy_issued`. Correct. |
| `issued_at` cannot be read | The two separate messages are sent. Correct. |
| `issued_at` 30 s *before* `paid_at` | The RR-25 stop guard fires ("a policy was issued without a confirmed payment"). The combined message, the receipt and the policy message are all held. Correct, and safe. |
| A `policy_copy` tap right after the combined message | The document is sent again. Correct. |
| A typed "send policy pdf again" right after the combined message | The document is sent again. Correct. |
| A `policy_issued` with a different policy number, right after the combined message | Sent, not skipped. Correct. |
| A `policy_issued` with no detail | Sent. Correct. |
| Owner language Hindi; owner language Marathi | Two messages, no combined message. Correct (this is N3). |
| RR-84 billing (`collect_usage`) after an instant issue | The combined message counts as 1 utility template. Total: utility 2, marketing 0, service 4. This matches the messages table. |
| Flag values `1`, ` TRUE `, `on`, `0`, `off`, empty, `2` | On, on, on, off, off, off, off. Correct. |
| A 6,000-character single sentence; Devanagari text at exactly 4,096 characters | No word is lost, and every piece is within 4,096 characters and passes `validate`. |
| Interactive body of 1,025 characters; text of 4,097 characters | Both are refused by `validate`. |
| `merge_lead` with a 600-character answer and a 500-character card | `None`: it does not fit, so no merge. |
| `merge_lead` with a 400-character answer and a 500-character card | One message of at most 1,024 characters that starts with the answer. |

## Findings

1. **The acceptance criterion is still not met (carried over from rounds 2–5, unchanged).** The ticket asks for "at least 2 fewer billable messages in the demo journey". The demo journey saves 1 (11 → 10), with `RENEWALS_MERGE_ANSWER_CARD` off or on. The only saving is the combined payment+policy template.
   - A writer round cannot fix this. **The orchestrator or the founder must choose one of two options:**
     - accept a saving of 1 and restate the criterion; or
     - approve a change to the demo wording or flow, with founder sign-off on the demo-script steps.

2. **A do-not-touch file is still edited without approval: `app/engine/conversation.py` (carried over, unchanged).** The edit is +13/−3 in `_after_the_assistant`, plus `import contextlib`. It only runs when the flag is on, and the flag is off by default.
   - **The orchestrator must choose one of two options:**
     - approve it as an additive hook; or
     - have it removed and drop "answer + card in one message" from RR-96. Removing it leaves `send.lead_with`, `_take_lead`, `_waiting` and `cards.merge_lead` as dead code.
   - Two smaller points are also still undecided:
     - The flag is read straight from `os.environ`; it is not in `app/config.py` or the docs.
     - `send.py` imports the private `conversation._document_link`.

3. **The RR-26 compliance files are edited outside the file list (carried over, unchanged; needs the orchestrator's sign-off, recommended yes).** Commit `cd253cf` edits `scripts/compliance_pack.py` (+7) and `docs/compliance/template-register.md` (+22). `docs/**` is do-not-touch.
   - The edit is forced: without it, `test_rr26_compliance_pack.py` fails 15 of 23 tests.
   - The register section is generated output.
   - If the orchestrator approves, nothing needs to change. If not, someone who owns RR-26 must add the same lines.

### Notes (not blocking on their own)

- **N2.** `limits.validate` is a behaviour change, not just a new constant (accepted in round 1). It is unchanged.
- **N3.** Owners who chose Hindi or Marathi still get no saving. The combined template has no translation, so RR-96 falls back to the two localised messages. Probes confirm this.
- **N4.** The RR-25 stop guard treats the combined template as a payment template. A probe confirms the guard holds it when the policy is issued before the payment.
- **N6 (new).** The RR-84 billing and RR-88 eval work merged from main both work with the combined template. Billing counts it as one utility template. The EG deterministic suite passes 100% with the flag off and on, which meets the ticket's "EG deterministic checks 100%" criterion for the deterministic part.

## Doc lines the orchestrator should add

- If finding 1 is settled by restating the criterion: add a line to the RR-96 ticket or PR saying "Demo journey saving: 1 message (11 → 10; the combined payment+policy template). Golden set: 1 in 233 with the flag off, 2 with it on."
- If finding 2 is approved: document `RENEWALS_MERGE_ANSWER_CARD` (default off) wherever the environment variables are listed. Today it is not in `app/config.py` or `docs/`.
- If finding 3 is approved: record that the RR-26 register entry for `payment_received_policy_issued` was added by RR-96.
