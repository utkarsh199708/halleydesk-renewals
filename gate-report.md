GATE PASSED

# Cloud gate: rr-bug-pay-tokens (RR-101, RR-104, RR-105, RR-125), round 5

- Tip judged: `de83ef4` (detached `origin/rr-bug-pay-tokens`).
- Diff: `git diff origin/main...HEAD` against `origin/main` at `19882b2`. `origin/rr-13-reprice-hold` is already in main, so the branch is no longer stacked.
- Commits since round 4 (`51078da`):
  - `844f516` merges `origin/main` into the branch.
  - `de83ef4` changes `scripts/compliance_pack.py`, regenerates `docs/compliance/template-register.md` and changes `tests/test_rr_pay_bugs_reseed.py`.
  - No product code under `app/` changed in this round, apart from what the main merge brought in. The merge adds 2 lines in `app/security.py`, and they come from main.
- **Claude-mode demo_check and llm_smoke were not run here.** This VM has no Anthropic key. A separate local step runs them. Previous finding 1 is that local step, so it is still open until the local run passes (see below).

## Pass condition

Every check this VM can run passed: the code, the tests, the simulated demo_check and the probes.

This verdict does not clear previous finding 1. The orchestrator must still get a local Claude-mode demo_check of 15/15 and an llm_smoke PASS before merging.

Some edits are outside the writer's file list or on its "Do not touch" list. They are orchestrator decisions, not writer findings (see the last section). If the orchestrator rejects any of them, read this gate as failed for that file.

## Results

| Step | Result |
|---|---|
| 1. Diff stat | 28 files, +1443/−57. No edit to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*` or `scripts/demo_check.py`. This round adds two out-of-list files: `scripts/compliance_pack.py` and `docs/compliance/template-register.md` (orchestrator decisions below). |
| 2a. Full no-key suite (`env -u ANTHROPIC_API_KEY nice -n 10 .venv/bin/python -m pytest -q -p no:cacheprovider`) | **5137 passed, 0 failed, 0 skipped** in 200 s, including the real-Chrome ui_smoke tests. Run in full because this is round 5. |
| 2b. `tests/test_hygiene.py` on its own | 35 passed |
| 2c. Touched and importing test files (`test_rr_pay_bugs_*`, `test_channel`, `test_engine`, `test_seed`, `test_payments`, `test_review_fixes`, `test_verify_fixes`, `test_rr26_compliance_pack`) | 502 passed |
| 2d. `scripts/compliance_pack.py --check` | exit 0 |
| 3. Simulated demo_check (127.0.0.1:4651, temp DB under /tmp, throwaway access code) | **15/15 passed** |
| 3a. Server after demo_check | Stopped. Nothing answers on 4651 or 4300. No traceback or error in the server log. Temp DB removed. |
| 4a. Branch's new tests against a `git archive origin/main` copy | **34 failed, 11 passed** (45 tests), the same split as round 4. The 11 that pass guard behaviour that must not change. Failed/total per file: closed_paid 3/3, late_paid 10/12, late_paid_chat 4/4, on_hold_page 1/2, reseed 6/7, round4 6/13, tokens 4/4. |
| 4b. Live-HTTP probes against the demo_check server (31) | 30 passed at first. The one failure was a fault in my probe, not in the code; after correcting it, 31/31 behave correctly. Listed below. |
| 4c. In-process engine and HTTP probes (12, in a throwaway copy of HEAD) | 12/12 passed. Listed below. |
| 5. `git merge-tree --write-tree origin/main HEAD` | Clean (exit 0, tree `61b20c9`). No conflicting files. |
| Claude-mode demo_check and llm_smoke | **Not run here** (no key). The separate local step runs them. |

## Previous findings, re-probed

1. **"Key step did not pass": the local Claude-mode demo_check (15/15) and llm_smoke (PASS).** This cannot be re-run in this VM, because there is no Anthropic key.
   - What this gate can show: the simulated demo_check is 15/15, and the full no-key suite passes after the main merge.
   - This round touched nothing under `app/ai/*`.
   - Since round 4, the branch takes in main (`844f516`). It also fixes the main-merge breakage in the compliance pack: without `de83ef4`'s register edits, `tests/test_rr26_compliance_pack.py` fails 15 of 23.
   - **The orchestrator must re-run the local Claude-mode demo_check and llm_smoke on `de83ef4`. Read this finding as closed only when both pass.**

## Adversarial probes

### Live HTTP on the demo_check server

**RR-101: the ticket's own repro.**
- Walk 1: Rohan's payment has id 4. His pay link and PDF link open before the reset.
- Reset, then walk 2: the new payment again has id 4.
- The old pay link now gives GET 400 and POST `paid` 400. Nothing is paid or issued.
- The old PDF link gives 403.
- The new link still opens its own page.

**Tampered tokens.**
- New payload with the old signature: 400.
- New token with `exp` bumped: 400.
- Old payload with the new signature first gave 200. Both walks ran in the same second, so the two payloads were byte-identical and the "graft" was simply the new token. That was a fault in my probe, not in the code.
- Re-run with payloads that differ: the graft gives 400, and the old link gives 400.

**Odd `payment_id` in an unsigned payload.** `2**63`, `10**30`, `true`, `"4"`, `0`, `-1`, `null` and `[4]` all give 400 on GET and on POST. No 500.

**Odd PDF path ids.** `2**64`, `0` and `-5` give 403. `abc` gives 422.

**RR-125: the on-hold page.**
- After an operator takeover, the pay link's GET gives **200** with "This payment is on hold", no `<form` and no "Pay ₹".
- POST with `paid`, `failed` or `bogus` gives 409 with the hold copy. Nothing is issued.
- A pre-reset link to the held row still gives 400, not the hold page.
- After release, the page can be paid again (200).

**The access session survives Reset demo** (200).

### In-process (throwaway copy of HEAD, reusing the branch's fixtures)

**RR-104: a closed renewal, then a late `paid` event.**
- The renewal was closed by `renewed_elsewhere` (new from main), `sold` or `not_my_car`, then the clock moved +3 days so the window was closed.
- Each case sends exactly one `payment_received_no_policy`, with status `sent`. No policy is issued.
- The same signed event delivered 3 times gives one message.
- An owner who opted out (STOP) after closing still gets the template.

**RR-105: the edge of the 7-day hold.**
- A callback 1 s or 60 s before the hold ends issues the policy.
- A callback at the second the hold ends, 1 s after, or 2 days after issues nothing. Each of these records `paid_after_hold`, gives `handled_by=operator` and sends `payment_received_hold_ended`, with no `policy_issued`.
- A late `paid` followed by a `failed` event leaves the payment `paid` with no policy.
- After a late `paid`, operator release issues nothing at the hand-back. The chat's own link then shows "Already paid … price hold had ended" with no Pay button, and a POST issues nothing.

## Findings

None for the writer. Previous finding 1 waits on the local Claude-mode step, described above.

## Orchestrator decisions before merge (not writer findings)

### New this round

- `scripts/compliance_pack.py` (+6): a trigger line and a sample case for each of the two new templates.
- `docs/compliance/template-register.md` (+30, additions only): regenerated by that script. Note that `docs/**` is on the "Do not touch" list.
- Why they are there: main's `tests/test_rr26_compliance_pack.py` requires every template to be in the register. With main's versions of these two files restored on this branch, 15 of 23 tests in that file fail. With the branch's versions, all pass and `--check` exits 0.

### Carried from round 4, still without an approval note

- `app/engine/conversation.py`: about 50 lines for RR-104 and RR-105 (`_on_paid` branches, `_hold_ended_receipt`, `answer_late_paid`, and the late-payer typed-turn branch).
- `app/engine/handlers.py`: 2 lines in `check_again`.
- `app/engine/send.py`: 1 line, two names added to `PAYMENT_TEMPLATES`. RR-96 may collide here.
- `app/channel/templates.py`: two new templates, `payment_received_no_policy` and `payment_received_hold_ended`.
- `app/main.py`: 1 line, the link generation is renewed before an empty book is seeded.
- `app/api/policy.py`: the PDF route's row binding and the `row_id` check.
- Existing tests edited by one line each: `tests/test_engine.py`, `tests/test_seed.py`, `tests/test_payments.py`.
- These already carry "orchestrator approved": `tests/test_channel.py`, `tests/test_review_fixes.py` and `tests/test_verify_fixes.py`.

## Doc lines for the orchestrator to add

These are carried from round 4 and are not yet in `docs/**`:

- **PRD 4.9, RR-105 rule.** A correctly signed `paid` event that arrives at or after `link_expires_at` is recorded as paid. No policy is issued at the expired price. A person is brought in ("paid after the hold ended", audit `paid_after_hold`). The owner gets the `payment_received_hold_ended` template. A person decides whether to honour the payment or refund it.
- **PRD 4.9, RR-104.** A payment confirmed on a closed renewal sends the single `payment_received_no_policy` template, whether the window is open or closed.
- **Security note, RR-101.** Pay and policy-PDF links are bound to a reset generation, a file beside the DB that Reset demo renews. They are also bound to their row's `created_at` or `issued_at`. A pre-reset link answers 400 (pay) or 403 (PDF). The access cookie is not bound to the generation.
