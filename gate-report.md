GATE FAILED

# Gate report: RR-96 fix branch `rr-fix-96-fewer-messages`, round 6

- Head checked: `d147de6` (detached, read-only).
- Diff judged: `git diff origin/rr-96-fewer-messages...HEAD`. The parent head is `6e10960`.
- Gate model: opus, high effort. This gate ran in a separate cloud session.
- **Not run here:** the Claude-mode demo_check and llm_smoke. There is no Anthropic key in this VM (`HALLEY_ANTHROPIC_API_KEY` is not set). The orchestrator's local key step must run them.

## What changed since round 5

Parent commit `6e10960` ("Drop the answer+card merge, its flag and its conversation.py hook") landed on `rr-96-fewer-messages`. The fix branch merged it in `d147de6`. That parent commit:
- removed `RENEWALS_MERGE_ANSWER_CARD`, `send.lead_with` and `cards.merge_lead`;
- removed the `conversation.py` hook the orchestrator had approved;
- removed the `merge_answer_card_on` and `demo_answer_card_pairs` keys from `scripts/message_count.py --json`.

The fix branch's own test was not updated for this change, and it now fails (finding 1 below).

## Results

| Check | Result |
|---|---|
| Diff scope (fix vs parent) | `app/engine/send.py` (+2/−2), new `tests/test_rr96_cloud.py`, new `tests/test_rr96_fix_followups.py`. All are inside the allowed list. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py` or `docs/KNOWN_ISSUES.md`. |
| Full no-key pytest | **1 failed, 6895 passed** (384 s). Failure: `tests/test_rr96_fix_followups.py::test_the_demo_journey_saves_one_message_and_its_only_answer_card_pair_does_not_fit` raises `KeyError: 'merge_answer_card_on'`. Nothing was skipped. The ui_smoke tests (`test_ui_smoke.py`, `test_ui_smoke_tool.py`) ran and passed. |
| `tests/test_hygiene.py` alone | 35 passed |
| Simulated demo_check (port 4651, temp DB, throwaway code) | **15/15 passed** (0.7 s). The server was stopped afterwards. |
| New tests against the base (`git archive origin/rr-96-fewer-messages` plus the branch's new test files) | `test_rr96_fix_followups.py`: 3 of 3 fail on the base, as they should. On the branch, 1 of the 3 also fails (finding 1). `test_rr96_cloud.py`: 7 of 7 pass on the base, so it duplicates the parent and fixes nothing (harmless). |
| Adversarial probes of the changed `send.py` link (engine and HTTP path, scratch file outside the repo) | 5 of 5 hold. (1) The combined message's `document_url` serves the PDF over HTTP: 200, `%PDF`, 2,828 bytes. (2) A tampered token, a swapped policy id and a missing token are all refused. (3) When `pdf_link` raises, the code falls back to `payment_received` then `policy_issued`, and the renewal still ends `issued`. (4) The link and `document_name` belong to this renewal's policy. (5) A repeated paid event sends no second combined message and no extra `policy_issued`. |
| Message count (`scripts/message_count.py --json`) | Demo journey: 11 → 10 outbound, 3 → 2 templates. Saved by: combined 1, long_text 0. |
| `git merge-tree --write-tree origin/main HEAD` | Clean, no conflicts (tree `c92e73a`; main at `c45c29d`) |
| Claude-mode demo_check and llm_smoke | Not run (no key in this VM). Left to the orchestrator's local key step. |

## Previous findings, re-probed

1. **Acceptance criterion: still not met (unchanged).** The demo journey saves 1 message (11 → 10), not the ticket's "at least 2". The parent has now dropped the answer+card merge entirely, so the ticket item "Answer + card in one interactive message" is no longer implemented at all.
   - This still needs a decision from the orchestrator or the founder: accept a saving of 1 and restate the criterion, or approve a change to `docs/demo-script.md` with founder sign-off.
   - The writer correctly left `docs/demo-script.md` alone.
2. **RR-18 files on the parent: unchanged, still needs sign-off.**
   - `app/channel/whatsapp_cloud.py` adds the combined template's specs and adds it to `PAYMENT_TEMPLATES`.
   - `tests/test_rr18_cloud_send.py` moves the 1,025 pin to 4,097.
   - Owners must confirm the 4,096 plain-text limit and get Meta approval of `payment_received_policy_issued` and `payment_received_policy_issued_document`.

## Findings

1. **Blocking: a new test on the fix branch fails.** `tests/test_rr96_fix_followups.py:60` reads `result["merge_answer_card_on"]` and `run["demo_answer_card_pairs"]`. Parent commit `6e10960` removed both keys from `scripts/message_count.py`, and the fix branch merged that commit (`d147de6`) without updating the test.
   - **Fix:** drop the `merge_answer_card_on` loop and the `demo_answer_card_pairs` assertion. Keep the pins that still hold: `(11, 10)`, `demo_saved_messages == 1` and `demo_saved_by["combined"] == 1`.
   - Also update the docstring, which still describes a `RENEWALS_MERGE_ANSWER_CARD` switch that no longer exists.
   - Do not weaken the saving pins.
2. **Blocking, carried over: the acceptance criterion is not met.** It is still a saving of 1 against the required 2. A writer round cannot close this; it needs the orchestrator's or the founder's decision (see "Previous findings", item 1).
3. **Needs orchestrator sign-off before PR #39 merges (carried over).** The RR-18 Cloud spec and limit-pin edits on the parent are unchanged (see "Previous findings", item 2).

### Notes (not blocking)

- **The orchestrator decisions are partly moot now.** The approved `conversation.py` hook no longer exists: the parent removed it in `6e10960`, and `git diff origin/main...origin/rr-96-fewer-messages` no longer touches `app/engine/conversation.py`. The `RENEWALS_MERGE_ANSWER_CARD` config note is moot too, because the flag is gone. The approved RR-26 register edits are still present and unchanged.
- **The `send.py` change is fine.** It now uses the public `app.api.policy.pdf_link`. One small behaviour difference: if `pdf_link` raises, the combined message is skipped and the code falls back to the two messages. Before, the combined message could go out without a link. The probe shows the fallback is safe.
- **No before/after report file is committed.** The figures exist only as `scripts/message_count.py` output and as test pins. The orchestrator should decide whether that meets "message-count report before/after committed".
- **Notes from earlier rounds, unchanged:**
  - N2: `limits.validate` lets plain text reach 4,096 characters; messages with buttons, lists or links stay at 1,024.
  - N3: owners who chose Hindi or Marathi get no saving.
  - N4: the RR-25 stop guard holds the combined template.
  - N6: RR-84 billing and the EG deterministic suite work with the combined template.
- **Nothing was added outside scope in this round.**

## Doc lines the orchestrator should add

- RR-96 ticket or PR #39: "The answer+card merge was dropped (parent `6e10960`): it labelled the rule-made price card as the model's and tripped the stop guard. The demo journey saves 1 message (11 → 10) from the combined payment+policy template. The criterion of 2 needs restating, or a founder-approved demo-script change."
