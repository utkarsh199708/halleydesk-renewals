GATE FAILED

# Gate: RR-96 fix branch `rr-fix-96-fewer-messages` (PR #84 into `rr-96-fewer-messages`, for stuck PR #39), round 1

Checked commit: `0168d62` (one commit on top of the parent `c7b68c1`). Separate cloud session, opus / high, read-only checkout.
No Anthropic key in this VM (`HALLEY_ANTHROPIC_API_KEY` not set). **The Claude-mode demo_check and llm_smoke were NOT run here**; the orchestrator's local key step must run them.

## Results

| # | Check | Result |
|---|-------|--------|
| 1 | Diff scope (`git diff origin/rr-96-fewer-messages...HEAD --stat`) | PASS. 2 files: `app/engine/send.py` (+2/−2) and new `tests/test_rr96_fix_followups.py` (+39). Both are on the allowed list. No edit to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `docs/KNOWN_ISSUES.md`, `docs/PRD.md` or `.claude/**`. |
| 2 | Full no-key pytest on the branch | PASS. 5,739 collected, exit 0, no failures. Real-Chrome UI tests ran and passed: `test_ui_smoke.py` and `test_ui_smoke_tool.py` 21 passed, `test_rr_ui_bugs_console.py` passed, none skipped. |
| 2b | `tests/test_hygiene.py` alone | PASS |
| 3 | Simulated demo_check, port 4651, temp DB, throwaway access code | PASS, **15/15** in 0.5 s. Server stopped. |
| 4a | New tests fail on the base (`git archive origin/rr-96-fewer-messages` plus the new test file) | PASS. Both new tests fail on the base and pass on the branch. |
| 4b | Adversarial probes on the new rule (send.py builds the link with the public `pdf_link`), through the engine and the HTTP path | PASS, 3 of 3: (1) `pdf_link` raises once: the combined message is dropped and `payment_received` then `policy_issued` both go out (R-13 receipt kept). (2) The combined message's `document_url` serves the PDF over HTTP (200, `%PDF`); a tampered token, another policy id and a missing token each get 403. (3) The link matches the path `conversation._document_link` builds for the same policy, and `document_name` is `<policy_number>.pdf`. |
| 4c | Message count (`scripts/message_count.py`) | **FAIL against the acceptance criterion.** Demo journey 11 → 10 (1 fewer message, 1 fewer template), with `RENEWALS_MERGE_ANSWER_CARD` off **and** on. The only answer+card pair in the journey is 467 + 752 chars, over the 1,024 limit, so the merge never fires in the demo. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Textually clean (tree `22cb62f`, no conflicting files). **But pytest on the merged tree: 2 failed, 6,509 passed**; see finding 2. |
| — | Claude-mode demo_check, llm_smoke | NOT RUN here (no key); the separate local step runs them. |

## Findings

1. **Acceptance criterion still not met (blocking, carried over from rounds 1–6).** RR-96 asks for "at least 2 fewer billable messages in the demo journey". The branch saves 1 (11 → 10), from the combined payment+policy template only. This fix branch adds no second saving and does not touch message counts. The writer's brief said: if no safe second saving exists without changing `docs/demo-script.md`, *say so clearly in the report and stop*. PR #84's body has no such statement and says nothing on finding 1.
   - From the journey dump, the remaining outbound messages are: `renewal_first`, list (752 chars), answer text (467), list (752), answer text (403), confirm buttons (365), link button (257), "not paid yet" buttons (226), combined template (428) and rating list (82). The one answer+card pair is 1,220 chars, over 1,024. Every other merge would change what the owner sees or how the steps run.
   - The gate sees no second saving that leaves the demo script and the checks as they are. This still needs the **orchestrator or founder decision** named in the previous rounds: either accept a saving of 1 and restate the criterion, or approve a demo-script change with founder sign-off. A writer round cannot close it.

2. **Not merge-ready against current main (blocking for PR #39; caused by main moving, not by this fix commit).** `origin/main` now includes RR-18 WhatsApp Cloud (PR #67, merged 17:29 UTC, before this fix commit at 17:59 UTC). Git merges cleanly, but on the merged tree `tests/test_rr18_cloud_send.py` fails 2 tests:
   - `test_template_names_are_all_known_to_the_adapter`: `app/channel/whatsapp_cloud.py` `TEMPLATE_SPECS` has no `payment_received_policy_issued`.
     - Effect in production on the Cloud channel: `match_template` refuses the combined message (`ChannelRefused`), and RR-96 falls back to the two templates. That is safe (the receipt still goes), but **RR-96 saves nothing on the real WhatsApp channel** until a Cloud template spec exists and Meta has approved the template.
   - `test_over_a_limit_raises_the_limit_error_and_sends_nothing`: RR-18 pins that a 1,025-char text is refused. RR-96's `limits.validate` change (note N2) now allows plain text up to 4,096 chars (WhatsApp's real text limit). The two tickets disagree; someone who owns both RR-18 and RR-96 has to decide which limit is right.
   - Both fixes are outside this fix branch's file list (`whatsapp_cloud.py` and `test_rr18_cloud_send.py` are RR-18's). The parent branch must merge `origin/main` and reconcile them, with orchestrator approval for those files.

### Notes (not blocking)

- **N-fix (resolved).** The smaller point under the earlier finding 2 is fixed: `send.py` no longer imports `conversation._document_link`. It calls the public `app.api.policy.pdf_link`, and the new tests pin this. Behaviour if signing fails: before, `_document_link` returned None; now the outer `try` in `_combined_receipt` catches the error and falls back to two messages. Probe 1 verified this.
- **Orchestrator decisions to record (from the brief).**
  - Earlier finding 2 (`conversation.py` additive hook, flag off by default) is APPROVED.
  - Earlier finding 3 (generated RR-26 register edits) is APPROVED.
  - Still open from that finding: the flag is read straight from `os.environ` and is not in `app/config.py` or the docs.
- **Still true (unchanged):** N2 (`limits.validate` is a behaviour change, now in conflict with RR-18; see finding 2), N3 (Hindi and Marathi owners get no saving), N4 (the RR-25 stop guard holds the combined template), N6 (RR-84 billing and the EG deterministic suite work with the combined template).
- The ticket's "message-count report before/after committed" exists as `scripts/message_count.py`, which prints before/after when run. No committed report file was found; decide whether the script output counts.

## Doc lines the orchestrator should add

- `docs/KNOWN_ISSUES.md` (orchestrator only): "RR-96: the combined `payment_received_policy_issued` template has no WhatsApp Cloud spec or Meta approval yet. On the Cloud channel it is refused and the receipt and policy go as two templates, so the saving applies only on the simulator."
- `docs/KNOWN_ISSUES.md` (orchestrator only): "RR-96 vs RR-18: plain-text limit, 4,096 (RR-96) vs 1,024 (RR-18 test). Decide which and align `app/channel/limits.py` with `tests/test_rr18_cloud_send.py`."
- In the RR-96 ticket or PR record: "Demo journey saving is 1 message (11 → 10), not 2; awaiting the founder's decision on the criterion or a demo-script change."
