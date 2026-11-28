GATE FAILED

# Gate report: RR-96 fix branch `rr-fix-96-fewer-messages`, round 2

- Gated commit: `d536297` (HEAD of `origin/rr-fix-96-fewer-messages`), on top of base `origin/rr-96-fewer-messages` at `cfc85ff`.
- Fix PR: #84 (draft, base `rr-96-fewer-messages`). Parent PR: #39.
- Gate session: cloud, opus / high, read-only. Nothing was committed to, pushed to or merged into the fix branch, the parent branch or `main`.
- **Not run here:** the Claude-mode demo_check and llm_smoke. This VM has no Anthropic key, and a separate local step runs them. Every suite below ran with `env -u ANTHROPIC_API_KEY`.

## Results

| # | Check | Result |
|---|-------|--------|
| 1 | `git diff origin/rr-96-fewer-messages...HEAD --stat` | 3 files: `app/engine/send.py` (+2/−2), new `tests/test_rr96_cloud.py` (+83), new `tests/test_rr96_fix_followups.py` (+39). All are in the writer's list. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*` or `scripts/demo_check.py`. |
| 1a | Fix-branch commits that touch files outside the list | `bd58396` edited `app/channel/whatsapp_cloud.py` and `tests/test_rr18_cloud_send.py` (RR-18 files). The merge `d536297` then took the parent's copy of both files, so the net diff against the base is zero. Informational only. |
| 2 | Full no-key pytest at HEAD | **6908 passed, 0 failed, 0 skipped** (4 min 41 s). This includes the real-Chrome ui_smoke tests, which ran and passed in this VM. |
| 2a | `tests/test_hygiene.py` on its own | 35 passed |
| 3 | Simulated demo_check (127.0.0.1:4651, temp DB, throwaway access code) | **15/15 passed**. The server was stopped and the temp DB removed. |
| 4a | New tests against base `cfc85ff` (the current parent) | `test_rr96_fix_followups.py`: 2/2 fail on base and pass on HEAD. `test_rr96_cloud.py`: 7/7 pass on base, because the parent's own `cfc85ff` now adds the same Cloud spec. |
| 4b | New tests against `3384d65` (the parent before its Cloud commit) | `test_rr96_cloud.py`: 3 fail (the spec is missing). `test_rr96_fix_followups.py`: 2 fail. `test_rr18_cloud_send.py`: 2 fail. All pass on HEAD. |
| 4c | Adversarial probes (13, run from a temp copy, not committed) | 13/13 passed. Details are below. |
| 5 | `git merge-tree --write-tree origin/main HEAD` (main at `7ccfaa9`, which is 5 commits ahead of the base: RR-134 security nits) | Clean, no conflicts. On the merged tree, the rr96 / rr18 / rr26 / hygiene / security tests give **200 passed**. |
| 6 | `scripts/message_count.py` (simulated) | Demo journey: 11 → **10** outbound messages, and 3 → 2 template messages. The flag-off and flag-on runs are the same. **The saving is 1.** |

### Re-check of each previous finding

1. **Previous finding 1 (criterion of at least 2 fewer messages): still open.** The original probe was re-run in two ways:
   - `message_count.py` reports a saving of 1 with the flag off and with it on.
   - The DB dump of renewal 60 after demo_check shows 10 outbound messages: `renewal_first`, list, text, list, text, buttons, link_button, buttons, `payment_received_policy_issued`, list.

   The fix branch adds no second saving. Neither PR #84's body nor any fix commit message says that no safe second saving exists. The writer's brief asked for that statement, and it is still missing.
2. **Previous finding 2 (not merge-ready against main because of RR-18): resolved, but mostly by the parent branch, not this fix branch.**
   - The parent `rr-96-fewer-messages` now merges main (`3384d65`) and adds `cfc85ff`. That commit gives the combined template its own Cloud spec, with and without the document header, and adds it to `PAYMENT_TEMPLATES`.
   - The same commit changes RR-18's pin `test_over_a_limit_raises_the_limit_error_and_sends_nothing` from 1,025 to 4,097 characters.
   - Original probe: `test_rr18_cloud_send.py` now passes on HEAD and on HEAD merged with current main.
   - The fix branch's own `bd58396` held the same change. It became a no-op when the parent's copy was merged in.
   - The approval part of this finding is still open; see finding 2 below.
- **N-fix (`send.py` uses the public `pdf_link`): still holds.** The new test fails on base and passes on HEAD. Probes 1–3 below cover it.

### Adversarial probes (engine path and real HTTP)

Signed link from the combined message, tested over HTTP against the demo_check server:
- The valid link returns 200 `application/pdf`.
- A tampered token returns 403.
- The policy-3 token used on the policy-1 path returns 403.
- A request with no token returns 403.

Engine path, `pdf_link` rule:
1. If `pdf_link` raises, the combined message is not sent, and the fallback sends `payment_received` and then `policy_issued`. The receipt still goes.
2. The combined message's link has the same base as `conversation._document_link`, and its token verifies to the right `policy_id`.
3. Sending the same paid event twice gives exactly one combined message, and no duplicate receipt or policy message.

Cloud spec rule:
1. The combined message matches its Cloud spec word for word at amounts 1, 100,000 and 9,999,999.
2. A combined text with one edit is refused (`ChannelRefused`). Three edits were tried: "recieved", "Ref" and "!".

Cloud limits rule:
1. A plain text of 4,095 characters (non-ASCII) is sent.
2. A plain text of 4,146 characters is refused, and nothing is sent or stored.
3. A buttons body of 1,024 characters is sent.
4. A buttons body of 1,025 characters is refused.

### Orchestrator decisions recorded (from the brief)

- The earlier finding about the `conversation.py` additive hook (`_after_the_assistant`, flag off by default) is **APPROVED**.
- The earlier finding about the generated RR-26 register and script edits is **APPROVED**.
- Still open, not blocking: the flag is read straight from `os.environ`, and it is not in `app/config.py` or the docs.

## Findings

1. **Acceptance criterion not met (blocking, carried over from every earlier round).** RR-96 asks for "at least 2 fewer billable messages in the demo journey". The branch saves 1 (11 → 10) with the flag off or on.
   - This fix branch does not change message counts.
   - The gate still sees no second saving that leaves `docs/demo-script.md` and the checks unchanged. The one answer+card pair is 1,220 characters, which is over the 1,024 interactive limit.
   - The writer was told to state this plainly and stop. Neither PR #84 nor the commits contain that statement.
   - **A writer round cannot close this.** The orchestrator or the founder must choose one of two options:
     - accept a saving of 1 and restate the criterion; or
     - approve a demo-script change, with founder sign-off on the affected steps.
2. **RR-18 files edited on the parent need explicit orchestrator sign-off (needed before PR #39 merges).** Parent commit `cfc85ff` edits two RR-18 files:
   - `app/channel/whatsapp_cloud.py`: a new `payment_received_policy_issued` spec, and an addition to `PAYMENT_TEMPLATES`.
   - `tests/test_rr18_cloud_send.py`: the 1,025-character pin becomes 4,097, plus a new parametrize case.

   Neither file was on RR-96's original list. The previous gate said this needs approval, and someone who owns both RR-18 and RR-96 must choose the plain-text limit: 4,096, which RR-96 sets and is WhatsApp's real text limit, or 1,024, which RR-18 pinned.
   - The code works. Interactive bodies stay at 1,024, and the probes confirm it.
   - Only the ownership and approval decision is open.
   - Separately, the saving reaches the real Cloud channel only after Meta approves the two new templates (`payment_received_policy_issued` and `payment_received_policy_issued_document`). Until then, Cloud refuses the combined message and falls back safely to two messages.

### Notes (not blocking)

- N2, N3, N4 and N6 from earlier rounds are unchanged:
  - `limits.validate` is a behaviour change.
  - Hindi and Marathi owners get no saving.
  - The RR-25 stop guard holds the combined template.
  - RR-84 billing and the EG deterministic suite work with the combined template.
- Behaviour change from N-fix: before, if document signing failed, the combined message went without a document. Now the code falls back to the two separate messages. This is safe: the receipt is always sent, and the probe confirms it.
- The ticket asks for a committed before/after message-count report. It exists only as `scripts/message_count.py`, which prints before/after when run. No report file is committed. The orchestrator should decide whether the script output counts.
- `origin/main` has moved 5 commits (RR-134) beyond the base. It merges cleanly, and the affected tests pass on the merged tree.

## Doc lines the orchestrator may add

- KNOWN_ISSUES (orchestrator only): "RR-96: the combined payment+policy message needs Meta approval of the templates `payment_received_policy_issued` and `payment_received_policy_issued_document` before it saves anything on the WhatsApp Cloud channel. Until then, Cloud sends the two separate templates."
- KNOWN_ISSUES (orchestrator only): "RR-96 / RR-18: plain-text messages may be up to 4,096 characters (WhatsApp text limit). Interactive bodies stay at 1,024."
- The RR-96 ticket or PR #39: record the decision on the acceptance criterion, either a saving of 1 accepted and the criterion restated, or a demo-script change approved by the founder.
