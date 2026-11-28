GATE FAILED

# Cloud gate, round 2: rr-bug-pay-tokens (RR-101, RR-104, RR-105, RR-125)

Tip checked: `4efbc1d` (detached `origin/rr-bug-pay-tokens`). Base: `origin/rr-13-reprice-hold` `9b552e0`, which is already merged into the tip. Diff judged: `git diff origin/rr-13-reprice-hold...HEAD`.
No-key only (`env -u ANTHROPIC_API_KEY`). **The Claude-mode demo_check and llm_smoke were not run here.** A separate local step runs them.
Every server bound to 127.0.0.1 on port 4651 or 4653, with a temp DB under /tmp and the throwaway access code `gate-throwaway`. All servers were stopped. Port 4300 was never used and does not appear in any server log.

## Results

| Check | Result |
|---|---|
| Previous finding 1 (RR-104): late paid event on a closed renewal, window closed | **Fixed.** A real walk (remind, options, choose, Confirm and pay, Not my car, +2 days, signed `paid` over `POST /api/payments/callback`) gives `200 applied`, `state=closed`, `handled_by=operator`, 0 policies. Exactly one outbound message, template `payment_received_no_policy`, status `sent`, no `send_refused`. A duplicate gives `duplicate` and no message. |
| Previous finding 2 (RR-105): paid event after the 7-day hold | **Partly fixed.** +7d 1s, +8d, +30d, and at the second itself: `applied`, payment `paid`, no policy, a person is brought in (`paid after the hold ended`, audit `paid_after_hold`). At 1 s before the end it still issues. A duplicate changes nothing. A failed attempt followed by a late paid event also issues nothing. New defects on this path: findings 2 and 3. |
| Previous finding 3 (RR-101): a restart re-seeds the data and reuses old links | **Not fixed. Reproduced again** (finding 1). |
| RR-125 | GET on hold gives **200** with "on hold" copy and no `<form>`. POST submit `paid` or `failed` on hold gives 409, "Nothing was charged", payment still `pending`. A paid-while-held link gives the 200 "Already paid" page. |
| Diff stat: files outside the writer's list | `app/engine/conversation.py`, `app/channel/templates.py`, `docs/PRD.md`, `tests/test_channel.py`, `tests/test_review_fixes.py`, `tests/test_verify_fixes.py` (findings 4 and 5). Not touched: `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `docs/KNOWN_ISSUES.md`. |
| Full no-key pytest (run because the fix touched files outside the original list) | **4134 passed**, 0 failed, 95 s. Real-Chrome ui_smoke tests passed too. |
| `tests/test_hygiene.py` alone | 35 passed |
| Simulated demo_check (port 4651) | **15/15 passed** |
| New tests against a `git archive origin/rr-13-reprice-hold` copy | 18 failed, 3 passed. The 3 that pass on the base are guards that should: the last-second-still-issues pair and the on-hold press 409. Every test for a fixed bug fails on the base. |
| Adversarial probes | RR-101: tampered payload gives 400. An old token after a new generation is refused. An old pre-first-reset token **verifies again once the generation file is gone** (finding 1). RR-104: window open, window closed, duplicate, paid while held. RR-105: at the second, +1 s, +3 d, +8 d, +30 d, last second, failed then late, owner wrote inside the window, hand-back afterwards (findings 2 and 3). RR-125: GET, POST paid, POST failed, paid while held. |
| `git merge-tree --write-tree origin/main HEAD` | **Clean**, no conflicts |
| Merge against sibling wave-3 branches (for information) | `tests/test_channel.py` conflicts with `rr-96-fewer-messages`: both add a name to the template-set assertion. `app/channel/templates.py` conflicts with `rr-74-hindi`: both add code at the same place. Conflicts in `app/config.py`, `app/audit.py` and the PRD R-5/R-6 rows come from those branches being behind main, not from this branch. |

## Findings

1. **RR-101: previous finding 3 is not fixed. A restart that re-seeds an empty database still reuses the old pay and PDF links.**
   - The code is unchanged since round 1:
     - `app/main.py::_start_data` still calls `seed.seed_if_empty()` without starting a new generation.
     - The generation lives only in `<db>.link-generation` beside the database.
   - Live repro, done again:
     1. Server on 127.0.0.1:4653 with a fixed throwaway `RENEWALS_SECRET` and var dir X.
     2. Signed `{"payment_id": 1}`. `GET /pay/<token>` gives 200.
     3. Stopped the server. Started a new one with the same secret and an empty var dir Y, which re-seeds.
     4. The same token gives **200**, with the "Tata AIG: payment" page and ₹14,267 from the new book.
   - On Cloud Run the secret comes from Secret Manager and the var dir is lost on every restart or redeploy. This is the deployment path, where the ticket rates it high.
   - Related: if the generation file is removed after a reset, every token of the first generation (made before any reset, signed with the plain link key) verifies again (probe T1).
   - Fix options, as in round 1:
     - Start a new generation whenever an empty book is seeded. This is a 1–2 line hook in `app/main.py` or `app/seed.py` and needs the orchestrator's approval.
     - Keep the generation in the database, so it is lost together with the rows.
     - Bind the token to the row's `created_at`.
   - Test needed: re-seed into an empty DB with the same secret, and a token from the earlier DB is refused.

2. **RR-105: with the 24-hour window closed, a late payer is told nothing at all.** This is RR-104's symptom on the new path. The ticket says: "The same applies to other handoff lines raised by a payment event outside the window."
   - Repro: real walk to `payment_pending`, clock moved to `link_expires_at` + 1 day with no owner message, then a signed `paid` callback over HTTP.
   - Result: `200 applied`, payment `paid`, handoff raised, and **zero outbound messages**. The standard handoff line is `send_refused` ("The 24-hour window is closed, so only an approved template can be sent."). By design no `payment_received` receipt is sent (`app/engine/conversation.py`, `_on_paid` RR-105 branch).
   - The hold is 7 days, so the window is almost always closed when this happens. The owner's money has moved, and their chat stays silent.
   - This also contradicts PRD 4.3 (line ~95: `payment_received` is sent when the payment provider confirms, always as a template) and message 6 (line ~167).
   - Inside the window (probe P2d) the owner gets only the generic handoff line "I've asked a member of the … team to help …". It does not mention the payment.
   - Expected: one approved template that confirms the payment and its reference and says that no policy was issued because the price hold had ended, the same as the RR-104 fix for the closed case.
   - Test needed: window closed, late paid after the hold, so exactly one template goes out with status `sent` and no `send_refused`.

3. **RR-105: after the hand-back, the chat tells the late payer there is no payment, and gives the wait-a-few-minutes line on an expired hold.**
   - The RR-105 branch leaves the renewal at `payment_pending` with a `paid` payment. That state could not happen before this change.
   - Repro (probe P2): late paid, then the operator releases (`POST /api/console/conversations/{id}/release`, which gives `handled_by=assistant`, state `payment_pending`, 0 policies). The owner then types "I have paid, where is my policy?" and gets `pay.not_seen`:
     > "I checked with the payment provider and I do not see a payment on this link yet. If money has left your account, it usually confirms within a few minutes. Please do not pay twice. I will message you the moment it is confirmed."
   - This is false: the payment is recorded as paid. It is also the exact wording PRD 4.9 forbids once the hold has ended.
   - Cause: `_open_payment` (in `conversation.py` and `handlers.py`) skips `status = 'paid'` rows. It returns None, so the `payment_expired_not_seen` branch is never reached. `check_again` does the same.
   - The console state label also reads "payment link sent, not paid yet".
   - Caution for the fix: do not simply move the renewal to `paid`. `_issue_held_policy` at the hand-back issues a policy for any `paid` renewal without one, which would bring back the expired-price issue.
   - Test needed: late paid, release, then "I have paid" and Check again. Neither says "no payment" or "a few minutes".

4. **`docs/PRD.md` was edited (commit `4791bc9`).**
   - `docs/**` is on the writer's "Do not touch" list, and no orchestrator approval is noted for this edit.
   - The edit also leaves the PRD inconsistent:
     - The "Pay link after the renewal is closed" row (line ~286) still says "the payer gets the receipt (rule R-13) and one plain line … 'A payment of [amount] was confirmed after this renewal was closed …'". After RR-104 the payer gets a single `payment_received_no_policy` template with different wording.
     - The new 4.9 text "no receipt … is sent" contradicts 4.3 and message 6 (see finding 2).
   - The orchestrator should either revert this edit from the branch and record the PRD lines itself, or approve it with those rows fixed.

5. **Edits outside the writer's list need the orchestrator to confirm approval.**
   - `app/engine/conversation.py`: the RR-104 hook is about 5 lines in commit `5fcc0b0`. The RR-105 hook is about 10 lines plus a new reason constant in commit `4791bc9`, and that commit carries no approval note.
   - `app/channel/templates.py`: a new template, from `5fcc0b0`.
   - Edits to existing tests, outside the "NEW `tests/test_rr_pay_bugs_*.py`" rule:
     - `tests/test_channel.py`, one line
     - `tests/test_review_fixes.py`, an expectation changed to the new template
     - `tests/test_verify_fixes.py`, one assertion from 409 to 200
   - The commit messages of `29088ea` and `6cf34a2` say "orchestrator approved". I cannot verify that here.
   - Each change is small, and each follows from the ticket it serves.

## Doc lines for the orchestrator

- `docs/whatsapp-go-live.md` (lines 31, 58, 72) says "the eight templates". It is now nine. `payment_received_no_policy` (utility) must be added to section 5, the templates to submit for approval. If RR-105 gets its own template (finding 2), that one must be added as well.
- PRD 4.3 template table (line ~95): add `payment_received_no_policy`, which is sent when the provider confirms a payment on a closed renewal, always as a template.
- PRD 4.9 "Pay link after the renewal is closed" row: replace the receipt-plus-plain-line wording with the single template text.
- Sibling merge order: `tests/test_channel.py` will conflict with `rr-96-fewer-messages` and `app/channel/templates.py` with `rr-74-hindi`. Both are trivial: keep both additions.
- Reminder: the Claude-mode demo_check and llm_smoke for this branch run in the separate local step. They were not run in this VM.
