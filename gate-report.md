GATE FAILED

# Gate report: rr-fix-96-fewer-messages, round 3

- Change gated: `origin/rr-fix-96-fewer-messages` at `f6b3257`, diff `origin/rr-96-fewer-messages...HEAD` (base `cfc85ff`).
- Run in a cloud VM with no Anthropic key. **The Claude-mode demo_check and llm_smoke were NOT run here.** The orchestrator's separate local step runs them.

The code is sound: every no-key suite, the demo checks and all 13 probes pass. The gate fails only because of the acceptance criterion in finding 1, which a writer round cannot close.

## Results

| Check | Result |
|---|---|
| 1. Scope (`git diff origin/rr-96-fewer-messages...HEAD --stat`) | OK. Own commits change only `app/engine/send.py` (2 lines, allowed) and `tests/test_rr96_cloud.py` and `tests/test_rr96_fix_followups.py` (new, allowed). The other files in the stat come from merging `origin/main` (RR-134): `docs/KNOWN_ISSUES.md`, `docs/security/*.md` and `tests/test_security_pack_docs.py`. `git diff origin/main HEAD` on those files is empty; it shows only the approved RR-26 register. No edit to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*` or `scripts/demo_check.py`. |
| 2. Full no-key pytest (`env -u ANTHROPIC_API_KEY ... pytest -q -p no:cacheprovider`) | **6912 passed, 0 failed, 0 errors** (5 min 54 s). ui_smoke ran and passed. |
| 2b. `tests/test_hygiene.py` alone | 35 passed |
| 3. Simulated demo_check, flag off (port 4651, temp DB, throwaway code) | **15/15** |
| 3b. Simulated demo_check, `RENEWALS_MERGE_ANSWER_CARD=1` (port 4652) | **15/15**. Rohan's journey sends 10 outbound messages, the same as with the flag off. |
| 3c. Servers stopped | Yes. Both `python -m app` processes were killed; neither `/healthz` answers. |
| 4. New tests run on the base code (`git archive origin/rr-96-fewer-messages`) | `test_the_combined_message_does_not_depend_on_a_private_helper_of_conversation` and `test_send_py_names_no_private_helper_of_conversation` FAIL on the base and pass on the branch. `test_the_demo_journey_saves_one_message_...` (pins 11 → 10) and the 7 tests in `test_rr96_cloud.py` pass on the base too. That is expected: they pin a measurement and the Cloud spec, which the parent already has from `cfc85ff`. They add no new behaviour. |
| 4b. Adversarial probes (13, through the engine, `handle_payment_event`, the Cloud adapter against the mock Graph server, and HTTP `GET /api/policies/{id}/pdf`) | **13/13 pass** (details below) |
| 5. `git merge-tree --write-tree origin/main HEAD` | Clean (tree `d990fd8`), no conflicts. `origin/main` has no commits beyond HEAD. |
| Finding 1 probe (`scripts/message_count.py --json`) | Still open: the demo journey saves 1 message (11 → 10) with the flag off and on |
| Finding 2 probe (the limits on the Cloud channel) | Code correct; the ownership sign-off is still open |

### Adversarial probes (not committed)

**The document link is built with the public `pdf_link`, and fails safe:**
- If `app.api.policy.pdf_link` raises during the combine, the receipt `payment_received` still goes and no combined message is sent. PASS
- If `conversation._document_link` is patched to return `None`, the combined message still carries a signed `/api/policies/…?t=` link. PASS
- The combined message's `document_url` returns a real `%PDF` over HTTP with status 200. A tampered token gets 403. PASS
- A replayed `paid` event sends no second combined message, no `payment_received` and no `policy_issued`. The message count is unchanged. PASS

**Cloud channel limits (finding 2):**
- Plain text of 1,025 and 4,096 characters is sent. 4,097 is refused with `ChannelLimitError`; nothing is posted and nothing is stored. PASS
- `buttons` and `link_button` messages are sent at 1,024 characters. At 1,025 and 4,096 they are refused and nothing is posted. PASS (6 cases)

## Findings

1. **Acceptance criterion not met (blocking, carried over from every earlier round; a writer round cannot close it).** RR-96 asks for "at least 2 fewer billable messages in the demo journey". `scripts/message_count.py --json` still gives the same result with `RENEWALS_MERGE_ANSWER_CARD` off and on:

   | Measure | Value |
   |---|---|
   | `demo_all_outbound_before_rr96` | 11 |
   | `demo_total` | 10 |
   | `demo_saved_messages` | 1 |
   | `demo_saved_by` | `{combined: 1, long_text: 0, merged_answers: 0}` |
   | `demo_answer_card_pairs` | `[1, 0]` |

   - The gate checked the demo DB directly. Message 54 is the answer (467 characters) and message 55 is the price card (752 characters). Together they make 1,220 characters, over the 1,024 interactive limit, so the answer+card merge cannot apply.
   - The writer did what round 2 asked. Commit `f6b3257` and the docstring of the new test both say plainly that no writer fix exists. The test pins the measurement.
   - **The orchestrator or the founder must choose one of two options:**
     - accept a saving of 1 and restate the criterion; or
     - approve a change to `docs/demo-script.md`, with founder sign-off on the affected steps.
2. **RR-18 files edited on the parent still need explicit orchestrator sign-off before PR #39 merges (unchanged).** Parent commit `cfc85ff` edits two RR-18 files:
   - `app/channel/whatsapp_cloud.py`: a new `payment_received_policy_issued` spec (with and without a document), and an addition to `PAYMENT_TEMPLATES`.
   - `tests/test_rr18_cloud_send.py`: the 1,025 pin becomes 4,097, plus a new parametrize case.

   The probes confirm the behaviour is correct. An owner of both RR-18 and RR-96 must choose the plain-text limit: 4,096, which RR-96 sets and is WhatsApp's text limit, or 1,024, which RR-18 pinned. The saving reaches the real Cloud channel only after Meta approves `payment_received_policy_issued` and `payment_received_policy_issued_document`. Until then, Cloud refuses the combined message and the code falls back to two messages.

### Notes (not blocking)

- Orchestrator decisions recorded by the writer's task: the `conversation.py` hook is APPROVED, and the RR-26 register edits are APPROVED. Both are unchanged in this round.
- N2, N3, N4 and N6 from earlier rounds are unchanged:
  - `limits.validate` is a behaviour change.
  - Hindi and Marathi owners get no saving.
  - The RR-25 stop guard holds the combined template.
  - RR-84 billing and the EG deterministic suite work with the combined template.
- The smaller point under finding 2 from round 1 is closed. `send.py` now imports the public `app.api.policy.pdf_link`, not the private `conversation._document_link`. Two tests pin this, and both fail on the base.
- The flag `RENEWALS_MERGE_ANSWER_CARD` is still read straight from `os.environ`; it is not in `app/config.py` or the docs. This carries over from round 1.
- No before/after report file is committed. The figures exist only as output of `scripts/message_count.py`. The orchestrator should decide whether that output meets "message-count report before/after committed".
- The PR #84 body was not updated by the writer; it still says round 2. The finding 1 statement is in commit `f6b3257`.

## Doc lines the orchestrator should add

- `docs/KNOWN_ISSUES.md` (orchestrator only), RR-96: "The demo journey saves 1 billable message (11 → 10, the combined payment+policy template). The answer+card merge does not apply in the demo: the one pair is 1,220 characters, over the 1,024 interactive limit. The ticket's 'at least 2' needs a restated criterion or a founder-approved demo-script change."
- `docs/KNOWN_ISSUES.md`, RR-96/RR-18: "The combined template saves a message on WhatsApp Cloud only after Meta approves `payment_received_policy_issued` and `payment_received_policy_issued_document`. Until then, Cloud falls back to the two separate templates."
- `docs/KNOWN_ISSUES.md`, RR-96: "The combined template has no Hindi or Marathi version, so owners who chose those languages still get two messages."
