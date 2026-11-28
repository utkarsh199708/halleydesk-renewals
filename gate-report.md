GATE FAILED

# RR-96 fix gate, round 5: `rr-fix-96-fewer-messages` (stacked on `rr-96-fewer-messages`, PR #39)

Gated at `016df7d` (origin/rr-fix-96-fewer-messages). Diff judged: `git diff origin/rr-96-fewer-messages...HEAD`.
Cloud gate, no Anthropic key in this VM (`HALLEY_ANTHROPIC_API_KEY` is not set either). **The Claude-mode demo_check and llm_smoke were NOT run here.** A separate local step runs them.

**Verdict in short:** the code is clean, and every check below passed. The gate still fails on one thing: the ticket's acceptance criterion (at least 2 fewer billable messages in the demo journey) is not met. A writer round cannot fix that. The orchestrator or the founder has to decide (finding 1).

## What changed since round 4

Since round 4 (`f6b3257`) the fix branch has only plain merges: `caaa4fa`, `b1c3d73` and `016df7d`. They bring in origin/main (PR #89: `.github/workflows/ci.yml` and the UTF-8 reads in `tests/eval/test_providers_guards.py`) and the parent's merge of main (`e1f2d8d`).

- There is no new writer code and no new tests in this round.
- There is no force-push and no rebase.

## Results

| Check | Result |
|---|---|
| 1. Diff vs base (`--stat`) | 3 files: `app/engine/send.py` (+2/−2), `tests/test_rr96_cloud.py` (new), `tests/test_rr96_fix_followups.py` (new). All are inside the allowed list. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*` or `scripts/demo_check.py`. |
| 2a. Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 pytest -q -p no:cacheprovider`) | **6912 passed, 0 failed** (364 s). The real-Chrome ui_smoke tests ran and passed in this VM. |
| 2b. `tests/test_hygiene.py` on its own (together with the two new RR-96 files) | 45 passed |
| 3. Simulated demo_check (port 4651, temp DB, throwaway access code) | **15/15 passed**. Step 13 fetched the policy PDF (2828 bytes). The server was stopped and no `run.py` or `python -m app` child was left running. |
| 4a. New tests against base (`git archive origin/rr-96-fewer-messages` + the branch's two new test files) | `test_rr96_fix_followups.py`: the 2 private-helper tests **fail on base** and pass on the branch (correct). The measurement-pin test passes on both: it pins the figures and is not a regression test. `test_rr96_cloud.py`: all 6 pass on base too, because the parent already took the same Cloud spec and the 4,097 pin (`d536297`). These tests cover the parent's code; they do not test a fix. |
| 4b. Adversarial probes (engine path + HTTP via TestClient) | 3/3 as expected (details below) |
| 5. `git merge-tree --write-tree origin/main HEAD` | Clean, no conflicts (tree `4fc8a0b`). origin/main `c45c29d` is already merged in. |
| Finding 1 re-probe (`scripts/message_count.py`) | Still 11 → 10 (templates 3 → 2), flag off and on. The answer+card pairs are 1 / 0 fitting. **Unchanged.** |
| Finding 2 re-probe (RR-18 files on the parent) | Unchanged. `whatsapp_cloud.py` has the `payment_received_policy_issued` specs (with and without a document) and the entry in `PAYMENT_TEMPLATES`. The `test_rr18_cloud_send.py` pin is 4,097. |
| Claude-mode demo_check, llm_smoke | **Not run** (no key in the VM). They are left to the orchestrator's local key step. |

### Probes (temporary file, deleted, not committed)

1. **`pdf_link` raises inside `_combined_receipt`.** The combined message is dropped, and the owner still gets `payment_received` and then `policy_issued`. The receipt is never lost.
   - Behaviour note: before this change, a failing link made `_document_link` return None, and the combined message could go out without a document. Now the code falls back to two messages. Both outcomes are safe.
2. **The combined message's `document_url` vs `conversation._document_link`.** Both give the same route `/api/policies/{id}/pdf` and both carry a signed `t`.
3. **The combined message's link over HTTP.**
   - The link as sent returns 200 `application/pdf` (`%PDF`).
   - A tampered token returns 403.
   - A different policy id with the same token returns 403.
   - The link with no token returns 403.

## Findings

1. **Blocking: the acceptance criterion is still not met.** This is carried over unchanged from rounds 1–4, and a writer round cannot close it.
   - RR-96 asks for "at least 2 fewer billable messages in the demo journey". The demo journey saves 1 (11 → 10 outbound, 3 → 2 templates), with `RENEWALS_MERGE_ANSWER_CARD` off and on. That one saving is the combined payment+policy template.
   - The only answer+card pair is 467 + 752 = 1,220 characters. That is over the 1,024 limit for one interactive message, so the answer+card merge cannot apply.
   - The writer correctly did not change `docs/demo-script.md`, and did not invent a criterion change. `tests/test_rr96_fix_followups.py` pins the measurement.
   - **The orchestrator or the founder must choose one of two options:**
     - accept a saving of 1 and restate the criterion; or
     - approve a change to `docs/demo-script.md`, with founder sign-off on the affected steps.
2. **Needs orchestrator sign-off before PR #39 merges: the RR-18 files on the parent.** This is unchanged.
   - Parent commit `cfc85ff` edits `app/channel/whatsapp_cloud.py`: it adds the combined template's specs and adds it to `PAYMENT_TEMPLATES`.
   - The same commit edits `tests/test_rr18_cloud_send.py`: the 1,025 pin becomes 4,097.
   - An owner of both RR-18 and RR-96 must confirm the 4,096 plain-text limit.
   - The saving reaches the real Cloud channel only after Meta approves `payment_received_policy_issued` and `payment_received_policy_issued_document`. Until then, Cloud refuses the combined message, and the code falls back to two messages (tested).

### Notes (not blocking)

- **Orchestrator decisions, recorded and unchanged:**
  - The `conversation.py` hook (`_after_the_assistant`, flag off by default) is APPROVED.
  - The RR-26 register and `scripts/compliance_pack.py` edits are APPROVED.
- **Resolved in this fix branch (and still holding):** `send.py` no longer imports the private `conversation._document_link`; it uses the public `app.api.policy.pdf_link`.
- **Still open:**
  - `RENEWALS_MERGE_ANSWER_CARD` is read straight from `os.environ`. It is not in `app/config.py` or the docs.
  - No before/after message-count report file is committed. The figures exist only as `scripts/message_count.py` output and in the pinned test. The orchestrator should decide whether that meets "message-count report before/after committed".
- **Notes from earlier rounds, unchanged:**
  - N2: `limits.validate` is a behaviour change. Plain text may now be 4,096 characters; templates and interactive messages stay at 1,024.
  - N3: owners who chose Hindi or Marathi get no saving.
  - N4: the RR-25 stop guard holds the combined template.
  - N6: RR-84 billing and the EG deterministic suite work with the combined template.
- **`test_rr96_cloud.py` duplicates what is now on the parent.** It passes on base, so it adds coverage of the parent's Cloud spec, not of a fix. Harmless.
- **Nothing was added outside scope in this round.**

## Doc lines for the orchestrator to add

- docs/KNOWN_ISSUES.md (orchestrator only):
  - "RR-96: demo journey saves 1 billable message (11→10), not the 2 of the ticket; answer+card merge cannot apply to the demo's only pair (1,220 > 1,024 chars). Pending founder/orchestrator decision."
  - "RR-96: combined payment+policy Cloud templates (`payment_received_policy_issued`, `payment_received_policy_issued_document`) need Meta approval before the saving reaches the Cloud channel."
