GATE PASSED

# Cloud gate: rr-bug-pay-tokens (RR-101, RR-104, RR-105, RR-125), round 4

- Tip judged: `51078da` (detached `origin/rr-bug-pay-tokens`).
- Diff: `git diff origin/rr-13-reprice-hold...HEAD`. The base `origin/rr-13-reprice-hold` (`61f92c0`) is fully merged in.
- Fix commits this round:
  - `5241833`: tests only, the new `tests/test_rr_pay_bugs_round4.py`.
  - `38ab522`: code, in `app/api/pay.py`, `app/api/policy.py`, `app/engine/conversation.py` and `app/security.py`. It also reverts `docs/PRD.md` to the base.
- Claude-mode demo_check and llm_smoke were **not run here**: there is no Anthropic key in this VM. A separate local step runs them.

## Pass condition

The pass covers the code and the tests: every check below passed.

Some edits are outside the writer's file list or on its "Do not touch" list. The orchestrator still has to record an approval or a rejection for each of them. They are listed under "Orchestrator decisions before merge" below. They are not writer findings: no code change is asked for. **If the orchestrator rejects any of them, read this gate as failed for that file.**

## Results

| Step | Result |
|---|---|
| 1. Diff stat | 26 files. No edit to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*` or `scripts/demo_check.py`. `docs/PRD.md` is no longer in the diff (reverted in `38ab522`). The out-of-list files are listed under the orchestrator decisions. |
| 2a. Full no-key suite (`env -u ANTHROPIC_API_KEY nice -n 10 .venv/bin/python -m pytest -q -p no:cacheprovider`) | **4265 passed, 0 failed, 0 skipped** in 139 s, including the real-Chrome ui_smoke tests. Run in full because the fix touched files outside the original list. |
| 2b. `tests/test_hygiene.py` on its own | 35 passed |
| 2c. Touched and importing test files (`test_rr_pay_bugs_*`, `test_channel`, `test_engine`, `test_seed`, `test_payments`, `test_review_fixes`, `test_verify_fixes`) | 479 passed |
| 3. Simulated demo_check (127.0.0.1:4651, temp DB under /tmp, throwaway access code) | **15/15 passed**. Server stopped afterwards. Nothing listening on 4651 or 4300. No traceback in the server log. |
| 4a. Branch's new tests against a `git archive origin/rr-13-reprice-hold` copy | 34 failed, 11 passed (45 tests). Per file, failed/total: closed_paid 3/3, late_paid 10/12, late_paid_chat 4/4, on_hold_page 1/2, reseed 6/7, round4 6/13, tokens 4/4. Every test that passes on base guards behaviour that must stay unchanged (for example, an unpaid link past its time still gets 410). |
| 4b. `test_rr_pay_bugs_round4.py` against the pre-fix tip `5241833` | 8 failed, 5 passed. Every test for findings 1, 2 and 3 fails there: the chat link ×3, typed questions ×3, and the huge ids 2**63 and 10**30 (OverflowError). The 5 that pass are guards. On the branch all 13 pass. |
| 4c. Adversarial probes (37, through the app's HTTP routes and engine; listed below) | 37/37 behave correctly |
| 4d. Live-HTTP probes on the demo_check server | Odd ids (2**63, 10**30, `true`, `"4"`, 0, -1) give GET 400 and POST 400 on `/pay/{t}`. A PDF with path id 2**64 gives 403. No 500 and no traceback. |
| 5. `git merge-tree --write-tree origin/main HEAD` | Clean (exit 0), no conflicting files |

## Previous findings, re-probed

1. **The late payer's own chat link said "expired … nothing was charged". Fixed.**
   - Probe: real walk, then a signed late `paid`, then GET and POST of the chat's own `link_button` URL at hold end + 10 min, + 1 h and + 1 day.
   - Result: 200 "Already paid", with "No policy has been issued … because the price hold had ended". No "nothing was charged" and no "has expired".
   - `_load` now skips the expiry check only for a `paid` row. The signature and the row binding are still checked.
   - The guard probes all hold:
     - A flipped signature gives 400.
     - An expired *failed* link still gives 410.
     - A genuine expired token for payment A, with its payload edited to name B's late-paid payment, gives 400.
     - A pre-reset link on a post-reset *paid* row with the same id gives 400, both right after the reset and 30 days later.
     - A late POST with outcome `failed`, `bogus` or `paid` returns the already-paid page. The payment stays `paid` and no policy is issued.
2. **After the hand-back, a typed question was answered "The policy follows in this chat". Fixed.**
   - While `late_paid_payment(...)` is set, every typed turn in `payment_pending` now gets the `payment_received_hold_ended` template, never the assistant.
   - Probed with "where is my policy?", "status?", "kab aayegi policy?", "I have paid", "paisa de diya", "policy kab milegi", "hello", "why no policy?" and "refund please". Each gets exactly that template, with no "policy follows" and no "nothing was charged". No policy is issued.
   - The earlier branches still win, as they should:
     - "I want to talk to a person" raises the handoff (`handled_by=operator`).
     - STOP opts the owner out.
     - While the operator holds the conversation, typed text gets no automatic reply.
   - Taps after the hand-back:
     - Check again gives the template.
     - Confirm and pay, View policy details and Change something give "not available".
     - No second payment is created.
   - Claude mode was not run. The typed path no longer reaches the assistant, so `app/ai/tools.py` facts are not read for these turns.
3. **An unsigned token with a huge id gave HTTP 500. Fixed.**
   - `security.row_id` rejects bool, non-int and anything outside 1..2**63-1 before the lookup. The PDF route checks the path id the same way.
   - Tested in-process with 2**63, 10**30, -1, 0, True, "4", 4.0, [4], {}, None, 2**64 and -(2**63): pay GET and POST give 400. The PDF route with 2**64, 10**40, 0 and -5 gives 403.
   - Malformed tokens (`.`, `a.b.c`, `!!!.x`, a payload that is a JSON list) give 400 or 404.
   - The new test allows 403 *or 422* for the PDF route. 403 is what happens.
4. **`docs/PRD.md` edits. Resolved on the branch.** They were reverted to the base in `38ab522`, so `docs/**` is untouched. The PRD lines the orchestrator should add are below.
5. **Edits outside the file list. Still open, and an orchestrator decision.** No new approval note is in the commits. The fix round added two more out-of-list edits:
   - `app/api/policy.py`: 1 line, the `row_id` check.
   - `app/engine/conversation.py`: net +3 lines. The late-payer branch now covers every typed turn.
   See the next section.

## Orchestrator decisions before merge (not writer findings)

Approve or reject each one. Only `29088ea` (`tests/test_channel.py`, `tests/test_review_fixes.py`) and `6cf34a2` (`tests/test_verify_fixes.py`) carry "orchestrator approved".

- `app/engine/conversation.py` (`app/engine/*` is on the "Do not touch" list):
  - About 50 lines in all for RR-104 and RR-105: `REASON_PAID_AFTER_HOLD`, the RR-104 template in `_on_paid`, the `paid_after_hold` branch, `_hold_ended_receipt`, `answer_late_paid`, and the typed-turn branch in `_before_the_assistant`.
  - Both tickets need it. It is more than "a few additive hook lines".
- `app/engine/handlers.py` (Do not touch): 2 lines in `check_again`.
- `app/engine/send.py` (belongs to rr-96-fewer-messages): 1 line, two names added to `PAYMENT_TEMPLATES`. RR-96 may collide here.
- `app/channel/templates.py` (only RR-96's combined template was allowed): two new templates, `payment_received_no_policy` (RR-104) and `payment_received_hold_ended` (RR-105).
- `app/main.py`: 1 line, `new_link_generation_if_the_book_is_empty()` before `seed_if_empty()` (RR-101 start-up reseed).
- `app/api/policy.py`: the PDF route's row binding and the `row_id` check. The list names `app/policy/pdf.py`, but the ticket's PDF half needs this file.
- Existing tests edited by one line each, with no approval note: `tests/test_engine.py`, `tests/test_seed.py`, `tests/test_payments.py`, and `tests/test_channel.py` in `8173cf3`.

## Findings

(none)

## Minor, not blocking

- **A paid payment's pay link no longer expires.** This applies to every paid payment, not only late ones.
  - It opens the "Already paid" page until the next reset. A reset changes the link generation, so the link then gets 400.
  - Probe: an ordinary paid and issued payment, link opened 30 days later, gave 200 "Already paid … Your policy is in the chat."
  - The page shows the amount, insurer name and provider reference, not the vehicle or registration. The exposure is low, but the change is wider than the late-payer case.
- **A late payer can still open fresh prices.** In `payment_pending` with a late-paid payment, Compare and See all insurers re-price: a new quote set, shown as "held until …" with Choose rows. A Choose tap then answers "not available", so no second payment can be made. The cards could confuse the owner. This is the same class as round-3 finding 3: the new state reaches readers that do not know it.
- **The operator's brief is unchanged.** It still reads "Where the owner is: payment link sent, not paid yet" for a late payer (`_STATE_WORDS`). The reason line, "paid after the hold ended", carries the fact.
- **Every typed turn of a late payer resends the full receipt template.** This is correct but repetitive if the owner keeps typing.
- **Deleting `<db>.link-generation` while keeping the DB invalidates every current link.** It fails closed (see the ops note below).

## Doc lines for the orchestrator to add

- `docs/PRD.md` 4.3, template table (around line 95) and the message list (around line 167):
  - Add `payment_received_no_policy` (utility): "Payment of ₹X received. Reference R. This renewal was closed before the payment was confirmed, so no policy has been issued. A member of the {partner} team will contact you about the payment."
  - Add `payment_received_hold_ended` (utility): the same receipt, with "The price hold had ended before the payment was confirmed, so no policy has been issued." Both go out with the 24-hour window closed and to an opted-out owner, like `payment_received`.
- `docs/PRD.md` 4.9 (RR-105, needs the founder's decision on record):
  - A signed `paid` event at or after `link_expires_at` stands, but issues nothing. The renewal stays `payment_pending`, a handoff "paid after the hold ended" is raised, and the payer gets `payment_received_hold_ended`.
  - The pay link then shows "Already paid … no policy has been issued because the price hold had ended", never "nothing was charged".
  - Every typed turn and Check again repeat that template until a person acts.
- `docs/PRD.md` 4.9 / FR-64 (RR-101):
  - Pay and policy-PDF links are bound to their row's `created_at` and to a link generation. Reset demo, and a start-up on an empty book, start a new generation, so links made before stop working (400 pay / 403 PDF).
  - Links still survive a plain restart.
  - A paid payment's link opens the "Already paid" page with no time limit, until the next reset.
- `docs/PRD.md` (RR-125): the on-hold pay page answers 200 on GET. A Pay press on a page held open from before the hold answers 409.
- Ops notes: `<db>.link-generation` sits next to the database. Deleting it while keeping the database invalidates every current pay and PDF link (fails closed). Deleting the database and restarting creates a new one.
