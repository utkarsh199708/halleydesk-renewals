GATE FAILED

# Cloud gate: RR-96 fewer messages (`rr-96-fewer-messages`), round 7

- **Commit gated:** `e1f2d8d`.
- **Base:** `origin/main` at `c45c29d` (the merge base; `rr-16-scheduler` is already in main).
- **Run:** opus / high, no Anthropic key.
- **Not run here:** Claude-mode demo_check and llm_smoke. A separate local step runs them.

The gate fails for the same reason as round 6. Findings 1, 2 and 3 each still need a decision from the orchestrator or the founder, and none has been recorded. This round adds finding 4: one more file outside the list. The edit was forced by a test merged from main, and I recommend approving it.

Every technical check is green.

## What changed since round 6 (`c7b68c1`)

There are two writer commits. The rest are merges of `origin/main`: RR-18, RR-19, RR-20, RR-78, RR-89, RR-97, RR-134, RR-24 pilot report, sim-handoff, CI.

- `1a7e257` changes one line in `scripts/message_count.py`: `TemporaryDirectory(ignore_cleanup_errors=True)`, for Windows. It is in scope.
- `cfc85ff` changes three files:
  - **`app/channel/whatsapp_cloud.py`, +17/−1. This file is outside the list (finding 4).** The edit adds the combined template to `PAYMENT_TEMPLATES`, and adds two Cloud specs to `TEMPLATE_SPECS`: `payment_received_policy_issued_document` and `payment_received_policy_issued`.
  - `tests/test_rr18_cloud_send.py`: two pins. The plain-text limit test goes from 1,025 to 4,097 characters, and the demo-line refusal test now also covers the combined template.
  - One new test in `tests/test_rr96_fewer_messages.py`.
- Apart from those two commits, the writer's diff is byte-identical to round 6. I compared `git diff 7e22b31...c7b68c1` with `git diff origin/main...HEAD`, ignoring `index` lines.

## Results

| Check | Result |
|---|---|
| Finding 1 (a saving of at least 2 messages in the demo journey) | **Still open.** I re-ran `scripts/message_count.py --golden` on the branch, and on a clean `git archive origin/main` with the branch's script copied in. The demo journey goes from **11 to 10** messages, with the flag off or on. The golden set goes from 233 to 232 with the flag off, and to 231 with the flag on. The demo's answer+card pair still does not fit in one message (1 pair, 0 that fit). |
| Finding 2 (`app/engine/conversation.py` edited without approval) | **Still open, unchanged.** The edit is still +13/−3 in `_after_the_assistant`, plus `import contextlib`. `RENEWALS_MERGE_ANSWER_CARD` is still read only from `os.environ` (`send.py:54`), and is in neither `app/config.py` nor `docs/`. `send.py:219` still imports the private `conversation._document_link`. |
| Finding 3 (`scripts/compliance_pack.py` and `docs/compliance/template-register.md` edited) | **Still open, unchanged** (+7 and +22). No sign-off is recorded. `tests/test_rr26_compliance_pack.py` passes. |
| Diff scope (`git diff origin/main...HEAD`, 18 files) | 14 files are in the allowed list or are message-count test pins. `test_rr18_cloud_send.py` is a new pin, justified (see finding 4). 4 files are outside the list: `conversation.py` (finding 2), `compliance_pack.py` and `template-register.md` (finding 3), and `whatsapp_cloud.py` (finding 4, new). |
| Protected paths: `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `docs/KNOWN_ISSUES.md`, `scripts/demo_check.py`, `scripts/*smoke*`, `.claude/**`, `web/**`, `app/ai/*`, `app/quotes/*`, `app/payments/*`, `app/db.py`, `app/engine/reminders.py` | Untouched; each one has an empty diff. |
| Full no-key pytest (required this round, and a new out-of-list file was touched) | **6,902 passed, 0 failed, 0 errors, 0 skipped** (339 s). Nothing was skipped, so the real-Chrome ui_smoke tests ran and passed. |
| `tests/test_hygiene.py` on its own | 35 passed. |
| Touched and dependent test files: every test that imports `send`, `cards`, `limits`, `templates`, `whatsapp_cloud`, `message_count` or `compliance_pack` (30 files), plus `test_rr18_cloud_webhook`, `test_rr18_gate_fixes` and `test_rr26_compliance_pack` | 2,228 passed. |
| EG deterministic checks (`scripts/eval_run.py`, simulated, whole golden set) | **PASS** with the flag off and with it on; every check passed. The reports went to the scratchpad and are not committed. |
| Simulated demo_check (127.0.0.1:4651, temp DB, throwaway code) | **15/15 passed.** The server is stopped (no process, port free) and the temp DB is deleted. |
| New tests against the base (clean `origin/main` plus the branch's test files) | `test_rr96_fewer_messages.py` fails to import on the base, because `MAX_TEXT` is missing there. With only that name shimmed, **30 of 41 fail**, including the new Cloud adapter test. The 8 changed existing test files give 17 failed, 277 passed and 51 errors on the base. All of them pass on the branch. |
| Is the `whatsapp_cloud.py` edit forced? | **Yes.** I took HEAD with only `whatsapp_cloud.py` put back to main's version. `test_rr18_cloud_send.py::test_template_names_are_all_known_to_the_adapter` (from RR-18, now on main) then fails, because `payment_received_policy_issued` is not known to the adapter. |
| Adversarial probes on the new Cloud specs (13, through `WhatsAppCloudChannel.send` against `MockCloudServer`, plus `match_template` and `build_template_submission`; in a scratch copy, not committed) | **12 behave correctly. The 13th is a pre-existing RR-18 behaviour (note N7).** Details below. |
| Earlier probes (rounds 1–6: the 60 s and 61 s issue timing, unreadable `issued_at`, issued before paid, policy copy after the combined message, Hindi and Marathi, billing, flag values, limits) | The code under these probes is unchanged since round 6, and every test pinning them passes. |
| `git merge-tree --write-tree origin/main HEAD` | Clean, no conflicts (tree `0ad48a3`). |

### Message count (measured; "before" is `origin/main`)

| | Before (`origin/main`) | After, flag off (ships) | After, flag on |
|---|---|---|---|
| Demo journey: all outbound messages | 11 | 10 | 10 |
| Demo journey: templates | 3 | 2 | 2 |
| Demo journey: answer+card pairs / pairs that fit one message | 1 / 0 | 1 / 0 | 1 / 0 |
| Golden set (68 conversations): all outbound messages | 233 | 232 | 231 |
| Golden set: templates | 66 | 65 | 65 |
| **Saving: demo / golden set** | – | **1 / 1** | **1 / 2** |

### Adversarial probes on the Cloud adapter addition

| Probe | Result |
|---|---|
| A real Cloud send of the combined message: demo lines removed, document attached, amount ₹1,23,456, policy number `SBI/MOT.2026+(77)*` | One POST, template `payment_received_policy_issued_document`. It has a document header, 7 body values (`₹1,23,456`, and the policy number exact) and a `report_claim` quick reply. Correct. |
| The same with no document | One POST, template `payment_received_policy_issued`. Correct. |
| A sentence appended ("Also buy our add-on today.") | Refused, nothing posted. Correct. |
| The receipt line removed | Refused. Correct. |
| A newline and "Renewed through Evil" injected into the policy number | Refused. Correct. |
| Owner opted out, payment `paid` | The combined template still goes (the PRD 4.8 payment exception). Correct. |
| Owner opted out, payment only `pending` | Refused, nothing posted. Correct. |
| The demo lines left in (all three payment templates) | Refused (the test pin). Correct. |
| `build_template_submission` for both Cloud names | Category UTILITY, 7 example values, `{{7}}` is the highest placeholder. Correct. |
| The wording of the combined spec, compared with the two separate specs | Exactly `payment_received` + "\n" + `policy_issued`, with the placeholders renumbered. Correct; no wording changes. |
| The text says "The policy document is attached." but no document is given | Matches the plain variant. The sentence is absorbed into the end-date value (`25 Dec 2027. The policy document is attached`). **Pre-existing:** `policy_issued` on main does exactly the same. See note N7. |

## Findings

1. **The acceptance criterion is still not met (carried over from rounds 2–6, unchanged).** The ticket asks for "at least 2 fewer billable messages in the demo journey". The demo journey saves 1 message (11 → 10), with `RENEWALS_MERGE_ANSWER_CARD` off or on. The only saving comes from the combined payment+policy template.
   - A writer round cannot fix this. **The orchestrator or the founder must choose one of two options:**
     - accept a saving of 1 and restate the criterion; or
     - approve a change to the demo wording or flow, with founder sign-off on the demo-script steps.

2. **A do-not-touch file is still edited without approval: `app/engine/conversation.py` (carried over, unchanged).** The edit is +13/−3 in `_after_the_assistant`, plus `import contextlib`. It runs only when the flag is on, and the flag is off by default.
   - **The orchestrator must choose one of two options:**
     - approve it as an additive hook; or
     - have it removed and drop "answer + card in one message" from RR-96. Removing it leaves `send.lead_with`, `_take_lead`, `_waiting` and `cards.merge_lead` as dead code.
   - Two smaller points are also still undecided:
     - The flag is read straight from `os.environ`; it is not in `app/config.py` or the docs.
     - `send.py` imports the private `conversation._document_link`.

3. **The RR-26 compliance files are edited outside the file list (carried over, unchanged; needs the orchestrator's sign-off, recommended yes).** Commit `cd253cf` edits `scripts/compliance_pack.py` (+7) and `docs/compliance/template-register.md` (+22), and `docs/**` is do-not-touch.
   - The edit is forced: without it, `test_rr26_compliance_pack.py` fails.
   - The register section is generated output.

4. **New: the RR-18 Cloud adapter is edited outside the file list (needs the orchestrator's sign-off, recommended yes).** Commit `cfc85ff` edits `app/channel/whatsapp_cloud.py` (+17/−1).
   - What it adds:
     - the combined template in `PAYMENT_TEMPLATES`, so it gets the same opt-out exception as the receipt and the policy message;
     - two Cloud specs whose wording is the two existing approved specs joined by a line break.
   - It is forced. Without it, RR-18's `test_template_names_are_all_known_to_the_adapter`, now merged from main, fails. Without it, a real Cloud send would also refuse the combined message, so the saving would be lost on the live channel.
   - The edit is additive. The probes show it sends correctly and refuses tampered text. Both new Cloud templates still need Meta approval before go-live, like every other template.
   - If the orchestrator approves, nothing needs to change. If not, an RR-18 owner must add the same lines.

### Notes (not blocking on their own)

- **N2.** `limits.validate` is a behaviour change, not just a new constant: plain text may now be 4,096 characters (accepted in round 1). It is unchanged. The RR-18 pin now follows it.
- **N3.** Owners who chose Hindi or Marathi still get no saving: the combined template has no translation, so RR-96 falls back to the two localised messages.
- **N4.** The RR-25 stop guard treats the combined template as a payment template, and holds it when the policy is issued before the payment.
- **N6.** RR-84 billing counts the combined template as one utility template. The EG deterministic suite passes 100% with the flag off and on.
- **N7 (new, pre-existing in RR-18, not this writer's).** In `whatsapp_cloud.match_template`, the last date placeholder matches any text. So a message whose text says "The policy document is attached." but carries no document matches the no-document spec. The sentence is then sent inside the end-date value. `policy_issued` on main does the same, and the combined spec inherits it. The engine never builds such a message (the document and the sentence go together in `templates.py`), so this is hardening for the RR-18 owner, not an RR-96 finding.

## Doc lines the orchestrator should add (if the decisions above are taken)

- In the RR-96 PR description, record the decisions on findings 1–4.
  - For finding 1 the line could be: "RR-96 saves 1 billable template per renewal in the demo journey (11 → 10). The criterion was restated to ≥ 1 on <date> by <who>."
- In the go-live note (RR-18): "Submit `payment_received_policy_issued_document` and `payment_received_policy_issued` (UTILITY) for Meta approval alongside `payment_received` and `policy_issued`."
- If `RENEWALS_MERGE_ANSWER_CARD` stays, add it to the settings docs: off by default; 1/true/yes/on merges the assistant's last answer piece into the prices card when it fits in 1,024 characters.
- For the RR-18 owner, from N7: anchor the last placeholder of the document spec, so that a text which mentions the attachment cannot match the no-document spec.
