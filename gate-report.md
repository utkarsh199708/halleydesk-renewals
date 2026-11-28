GATE FAILED

# Gate report: rr-fix-96-fewer-messages, round 4

- **Commit gated:** `origin/rr-fix-96-fewer-messages` at `caaa4fa`.
- **Diff judged:** `git diff origin/rr-96-fewer-messages...HEAD`.
- **Fix PR:** #84 (draft, into `rr-96-fewer-messages`). The parent PR is #39.
- **Run:** cloud VM, opus / high, read-only. Every suite ran with `env -u ANTHROPIC_API_KEY`.
- **Not run here:** the Claude-mode demo_check and llm_smoke. `HALLEY_ANTHROPIC_API_KEY` is not set in this VM, so the orchestrator's separate local step must run them.

The code is sound. Every no-key suite passes, both demo_check runs pass 15/15, and all 13 probes pass. The gate fails only on finding 1, the acceptance criterion. A writer round cannot close it.

## What changed since round 3 (`f6b3257`)

- **No writer code changed.** The only new commit, `caaa4fa`, merges the parent's merge of `origin/main` (`399cdc8`). `git diff f6b3257 caaa4fa` is empty, so the tree is byte-identical to the tree gated in round 3.
- **The parent and main have moved again since the fix branch was pushed.**
  - `origin/rr-96-fewer-messages` is now at `e1f2d8d`.
  - `origin/main` is now at `c45c29d` (PR #89, ops CI concurrency).
  - Both bring only `.github/workflows/ci.yml` and `tests/eval/test_providers_guards.py` (UTF-8 reads). HEAD does not contain them yet.
  - This is for information only. It does not conflict with the fix branch (see check 5).

## Results

| # | Check | Result |
|---|---|---|
| 1 | Scope (`git diff origin/rr-96-fewer-messages...HEAD --stat`) | OK. 3 files, all on the writer's list: `app/engine/send.py` (+2/−2), new `tests/test_rr96_cloud.py` (+83), new `tests/test_rr96_fix_followups.py` (+70). Nothing was added outside scope this round. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `docs/PRD.md`, `docs/KNOWN_ISSUES.md`, `scripts/*smoke*`, `scripts/demo_check.py` or `.claude/**`. |
| 2 | Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 .venv/bin/python -m pytest -q -p no:cacheprovider`) | **6912 passed, 0 failed, 0 errors, 0 skipped** (4 min 28 s). The real-Chrome ui_smoke tests ran and passed in this VM. |
| 2b | `tests/test_hygiene.py` on its own | 35 passed |
| 3 | Simulated demo_check, flag off (127.0.0.1:4651, temp DB under /tmp, throwaway access code) | **15/15 passed** (0.4 s) |
| 3b | Simulated demo_check, `RENEWALS_MERGE_ANSWER_CARD=1` (127.0.0.1:4652) | **15/15 passed** |
| 3c | Servers stopped | Yes, after a second step. `run.py` leaves a child `python -m app` running after the parent is killed. Both children were killed, neither `/healthz` answers any more, and the temp DBs were removed. |
| 4a | New tests against the base (`git archive origin/rr-96-fewer-messages` plus the branch's two new test files) | 2 failed, 8 passed. The two that fail on the base and pass on the branch are `test_the_combined_message_does_not_depend_on_a_private_helper_of_conversation` and `test_send_py_names_no_private_helper_of_conversation`. The 7 Cloud tests and the 11→10 measurement pin also pass on the base, which is expected: they pin behaviour the parent already has. |
| 4b | Adversarial probes (scratch copy only, not committed), through the engine, `handle_payment_event` and HTTP `GET /api/policies/{id}/pdf` | **13/13 pass.** See the list below. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean, no conflicting files (tree `4fc8a0b`). The parent (`e1f2d8d`) merged with HEAD gives the same tree. On that merged tree, the rr96, rr18 Cloud, rr26, provider-guard, hygiene, engine and e2e tests gave **271 passed**. |
| — | Finding 1 probe (`scripts/message_count.py --json`, simulated, flag 0 and flag 1) | **Still open.** See finding 1. |
| — | Claude-mode demo_check and llm_smoke | **NOT RUN here** (no key). The separate local step runs them. |

### Probes

**The rule this fix adds: `send.py` builds the document link with the public `app.api.policy.pdf_link`.**

1. `pdf_link` raises on its first call. The combined message is dropped, and `payment_received` then `policy_issued` both go out. The receipt is never lost.
2. `pdf_link` returns an odd 3,000-character string. Exactly one receipt goes out, either the combined message or `payment_received`. Nothing is lost and nothing is duplicated.
3. The combined message's `document_url` serves the PDF over HTTP: 200, and the body starts with `%PDF`. A tampered token, another policy id, and a request with no token are each refused (403, or 404 for the other id).
4. The link path equals the one `conversation._document_link` builds for the same policy. `document_name` is `<policy_number>.pdf`. No separate `policy_issued` follows the combined message.

**Re-check of previous finding 2: channel limits.** Each of these passed:

5. Text of 4,096 characters: allowed.
6. Text of 4,097 characters: refused.
7. Buttons with a 1,024-character body: allowed.
8. Buttons with a 1,025-character body: refused.
9. A template (`kind="template"`) of 1,024 characters: allowed.
10. A template of 1,025 characters: refused.
11. `tests/test_rr96_cloud.py` on the Cloud adapter: a 4,096-character text goes out as one Cloud text.
12. On the Cloud adapter: a 4,097-character text is refused and nothing is posted.
13. On the Cloud adapter: an interactive message with a 1,025-character body is refused.

## Previous findings, re-probed

1. **The acceptance criterion is still not met. Reproduced; unchanged.** `scripts/message_count.py --json` gives the same figures with `RENEWALS_MERGE_ANSWER_CARD=0` and `=1`:

   | Measure | Value |
   |---|---|
   | `demo_all_outbound_before_rr96` | 11 |
   | `demo_total` | 10 |
   | `demo_saved_messages` | 1 |
   | `demo_saved_by` | `{combined: 1, long_text: 0, merged_answers: 0}` |
   | `demo_answer_card_pairs` | `[1, 0]` |
   | `demo_templates_before_rr96` → `demo_billable` | 3 → 2 |

2. **The RR-18 sign-off is unchanged.** The behaviour is correct (probes 5 to 13). Nobody has recorded an owner decision yet.

## Findings

1. **Blocking: the acceptance criterion is not met.** This is carried over from every earlier round, and a writer round cannot close it.
   - RR-96 asks for "at least 2 fewer billable messages in the demo journey". The demo journey saves 1 (11 → 10 outbound, 3 → 2 templates), with the flag off and on.
   - The only answer+card pair in the journey is 467 + 752 = 1,220 characters. That is over the 1,024 limit for one interactive message, so the merge cannot apply.
   - The writer stated this plainly in commit `f6b3257` and in a test that pins the figures. Per the brief, the writer did not change `docs/demo-script.md`, and did not invent a criterion change.
   - **The orchestrator or the founder must choose one of two options:**
     - accept a saving of 1 and restate the criterion; or
     - approve a change to `docs/demo-script.md`, with founder sign-off on the affected steps.
2. **Needs orchestrator sign-off before PR #39 merges: the RR-18 files on the parent.** This is unchanged.
   - Parent commit `cfc85ff` edits `app/channel/whatsapp_cloud.py`: it adds the `payment_received_policy_issued` spec, with and without a document, and adds it to `PAYMENT_TEMPLATES`.
   - The same commit edits `tests/test_rr18_cloud_send.py`: the 1,025 pin becomes 4,097.
   - An owner of both RR-18 and RR-96 must confirm the 4,096 plain-text limit.
   - The saving reaches the real Cloud channel only after Meta approves `payment_received_policy_issued` and `payment_received_policy_issued_document`. Until then, Cloud refuses the combined message and the code falls back to two messages.

### Notes (not blocking)

- These orchestrator decisions are recorded and unchanged:
  - The `conversation.py` hook (`_after_the_assistant`, flag off by default) is APPROVED.
  - The RR-26 register and `scripts/compliance_pack.py` edits are APPROVED.
- These notes from earlier rounds are unchanged:
  - N2: `limits.validate` is a behaviour change. Plain text may now be 4,096 characters; templates and interactive messages stay at 1,024.
  - N3: owners who chose Hindi or Marathi get no saving.
  - N4: the RR-25 stop guard holds the combined template.
  - N6: RR-84 billing and the EG deterministic suite work with the combined template.
- `RENEWALS_MERGE_ANSWER_CARD` is still read straight from `os.environ`. It is not in `app/config.py` or the docs.
- No before/after report file is committed. The figures exist only as `scripts/message_count.py` output. The orchestrator should decide whether that meets "message-count report before/after committed".
- The PR #84 body still says "Gate: FAILED (cloud) round 3 at f6b3257". It has no statement on finding 1; that statement is only in commit `f6b3257`.
- The parent and main have moved (CI-only, `c45c29d` / `e1f2d8d`). The fix branch merges them cleanly. It needs a plain merge before it lands.
- `run.py` leaves its `python -m app` child running when the parent is killed. Gate and demo scripts should stop the child too.

## Doc lines for the orchestrator to add

- To PR #84 and PR #39: "RR-96 saves 1 billable message in the demo journey (11 → 10; templates 3 → 2), from the combined payment+policy template. The answer+card merge cannot apply in the demo (467 + 752 = 1,220 characters > 1,024). The criterion of 2 needs an orchestrator or founder decision: restate it to 1, or approve a demo-script change."
- If the founder accepts 1: restate the RR-96 acceptance as "at least 1 fewer billable message in the demo journey; up to 2 elsewhere when the answer+card merge fits".
