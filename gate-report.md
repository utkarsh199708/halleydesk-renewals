GATE FAILED

# Gate RR-13 re-pricing at hold end (`rr-13-reprice-hold`), round 3

Judged at `origin/rr-13-reprice-hold` = `9b552e0`. The base for `git diff origin/main...HEAD` is the merge base `7f878ad`. `origin/main` itself is now at `17aea88`.

Since round 2 (`0d155a9`), the branch has one new commit: `9b552e0`, a merge of `origin/main` into the branch. The merge is clean: `git show --remerge-diff` is empty, so there is no hand conflict resolution. The merge brought in no change of the writer's own. The RR-13 diff against main is byte-for-byte the round-2 diff: the same 13 files.

Not run here: no Anthropic key exists in this VM, so the Claude-mode demo_check and llm_smoke were not run. A separate local step runs them. Every suite below ran with `env -u ANTHROPIC_API_KEY`.

**The one blocking item is still finding 1, and only the orchestrator can clear it.** No code change is needed. Nothing in the repo or in this round records the orchestrator's approval of the `app/engine/state.py` edit. The commit message and test comments say it was approved, but I cannot check that from here. If the orchestrator confirms the approval, treat this report as a pass: every other check below passed.

## Results

| Step | Result |
|---|---|
| Previous finding 1 (out-of-scope `app/engine/state.py`) | **Still open, unchanged.** `git diff origin/main...HEAD -- app/engine/state.py` shows the same +3 lines: the `("payment_pending", "reprice") -> "quotes_shown"` row, `ACTORS_FOR["reprice"] = ("owner",)` and `AUDIT_FOR["reprice"] = ("choice_cleared", ("payment_id",))`. `tests/test_state.py` still allows the row as the second extra beyond the PRD table. `git grep "approved by the orchestrator"` finds no record outside the commit message, and `docs/` has no decision entry. In fact, PRD 4.9 (line 287), the PRD review log item 11 (line 1144) and KNOWN_ISSUES item 20 still say this move "was not added" and that the way on is a person. So the code and the docs disagree until the orchestrator decides. |
| Previous observation a (the assistant's typed answer has no old/new figure) | **Unchanged and not blocking.** The branch does not touch `app/ai`, as required, and `app/ai/tools.py` has no `repriced_from` or earlier-figure field. The card path does show both figures (see the probes below). |
| Out-of-scope additions this round | **None.** The only new commit is the clean merge of main. |
| 1. Diff scope (`git diff origin/main...HEAD --stat`, 13 files, +1486/−35) | Only `app/engine/state.py` and its test `tests/test_state.py` are outside the writer's list (finding 1). The other changed files are on the list: `app/api/pay.py`, `app/payments/service.py`, `app/quotes/store.py`, `app/engine/handlers.py`, the new `app/engine/reprice.py` and `app/engine/cards_reprice.py`, and the new `tests/test_rr13_{gate,pay_hold,reprice}.py`. The edits to `tests/test_review_fixes.py` and `tests/test_verify_fixes.py` are allowed edits to tests that pinned the old expired-link line. Nothing changed in `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/` (any file), `docs/KNOWN_ISSUES.md`, `app/ai/*`, `web/**` or `docs/**`. |
| 2. Full no-key pytest on the branch (`9b552e0`) | **4112 passed, 0 failed, 0 skipped** (132 s). The real-Chrome tests (`test_ui_smoke.py`, `test_ui_smoke_tool.py`) ran and passed as part of that count. |
| 2b. `tests/test_hygiene.py` on its own | **35 passed.** |
| 2c. Full no-key pytest on the merge preview with current `origin/main` (`17aea88`, which includes RR-83 and RR-99's new path and price scans) | **4128 passed, 0 failed, 0 skipped** (128 s). The preview was a local, unpushed commit in a temporary worktree, removed afterwards. |
| 3. Simulated demo_check (127.0.0.1:4651, temp DB under /tmp, throwaway access code) | **15/15 passed** in 0.3 s. The server was stopped afterwards and port 4651 is free. |
| 4a. New tests fail on the base code | On a `git archive origin/main` copy, all 3 `tests/test_rr13_*.py` files fail at collection (`ImportError`: no `app.engine.reprice`, no `payments.service.link_refusal`). For a stricter check, I added the branch's two new modules to the base copy and left the base `handlers`, `store`, `pay`, `service` and `state`. `test_rr13_reprice.py` and `test_rr13_gate.py` then gave **22 failed, 4 errors, 8 passed**. The ones that fail include the boundary, double tap, old/new figure, lower price, Compare/See all, restart row, Hinglish card, confirm race and restart-from-chat tests. On the branch, all pass. |
| 4b. Adversarial probes (my own test file outside the repo, real HTTP sim path, simulated assistant, fixed clock) | **23/23 passed.** Details below. |
| 5. Merge-readiness (`git merge-tree --write-tree origin/main HEAD`) | **Clean**: tree `d703388`, no conflicting files. |

Adversarial probes, by rule:

- **Expiry boundary.** A Choose tap at `valid_until − 1 s` moves to `insurer_chosen`. At exactly `valid_until`, and at +1 s, the tap gets "no longer held", the state stays `quotes_shown`, and no `insurer_chosen` audit is written.
- **One new set per ended hold; the expired set is never changed.** One hour after the end I sent `see_options` ×2, `compare`, `see_all` and a typed "show me the prices again". The result is exactly 2 quote sets. Row 1 is byte-identical to before, and set 2 records `repriced_from = 1`. 1 s before the end of a payment hold, `see_options` does not restart: the state stays `payment_pending` and there is 1 set.
- **Old, never-offered and forged rows are refused.** After re-pricing, these taps all leave the state at `quotes_shown` with no `insurer_chosen` audit: the old `q-1` row, `q-<new>-NOT_AN_INSURER`, `q-<new+50>-SBI_GENERAL` (no such set), the malformed `q-x-SBI_GENERAL`, and renewal B tapping renewal A's held row. A real row of the new set still moves to `insurer_chosen`.
- **A payment link of an ended hold stays refused.** The link returns 200 while held, then 410 one day after the end, and `POST /submit outcome=paid` returns 410. `see_options` then restarts to `quotes_shown`. After the restart, the old link still returns 410 on both GET and submit. A new Choose and Confirm make a new link (200) while the old one stays 410. A typed "I have paid" moves nothing, and the renewal never reaches `paid` or `issued`.
- **The `reprice` event.** It is allowed only from `payment_pending`; it is refused from `due`, `reminded`, `engaged`, `quotes_shown`, `insurer_chosen`, `paid`, `issued` and `closed`. Its actor is owner only: `system`, `payment_provider`, `operator` and `assistant` are not allowed.
- **A changed price is shown honestly.** I set the chosen insurer's rate factor to ×1.03, ×0.90 and ×1.00 and tapped View policy details. The cards say:
  - ×1.03: "SBI General, your earlier choice, was ₹14,948 and is ₹15,175 today: ₹227 more."
  - ×0.90: "… was ₹14,948 and is ₹14,193 today: ₹755 less."
  - ×1.00: "… is ₹14,948 today, the same as before."

  Each card also states that the old hold ended ("held until 10:00 am on 2 Dec 2026 have ended") and gives the new hold ("held until 12:00 pm on 9 Dec 2026").

## Findings

1. **An out-of-scope file was edited, and the approval is not recorded (carried over from round 2, unchanged).** The fix commit `0d155a9` edits `app/engine/state.py`, which is not on the writer's list. It adds the `("payment_pending", "reprice") -> "quotes_shown"` row, owner only, audited as `choice_cleared`, and changes `tests/test_state.py` to allow that row.
   - The change is correct and fully tested. It changes owner-facing behaviour: an expired payment link now offers View policy details, which re-prices, instead of only "Talk to a person", in the chat and on the pay page.
   - The PRD (4.9, review log item 11) and KNOWN_ISSUES item 20 still describe the old decision not to add this move.
   - **To clear it, the orchestrator confirms the approval.** No code change is needed, and every other gate check passes. If the change was not approved, the writer reverts the `state.py` and `test_state.py` hunks and restores the row-patched tests from `ec921ce`, which leaves the restart dormant.

Not blocking:

- a. **The assistant's own typed answer after a hold ends has no old/new figure** (unchanged from round 2). The tool results carry no `repriced_from` or earlier figure. The prices card does carry both. Fixing this needs the `app/ai` tool hook, which is off limits on this branch.

## Doc lines for the orchestrator

These apply only if the `state.py` row is approved. I edited none of these files.
- `docs/KNOWN_ISSUES.md` item 20: resolved by this branch once merged. The owner can restart from the chat with View policy details, and the old link stays refused.
- `docs/PRD.md`, state table (around line 651): add `payment_pending --reprice (owner)--> quotes_shown`, audited as `choice_cleared` with `payment_id` (FR-14).
- `docs/PRD.md` 4.9 (line 287), the "Payment link whose price hold has ended" row:
  - Chat line: "The payment link for [amount] to [insurer] has expired, and that price is no longer held. Tap View policy details for today's prices." Buttons: View policy details, Talk to a person.
  - Pay page: "… To renew at today's prices, tap View policy details in the chat."
  - Behaviour column: View policy details re-prices into a new quote set with a new hold; the old link stays dead.
- `docs/PRD.md` review log item 11 (line 1144): note that RR-13 added the move from `payment_pending` back to the prices.
- `README.md` line 241 and `docs/PRD.md` line 635 ("an expired tap gets a fixed line"): add "and View policy details re-prices with a new 7-day hold".
- Follow-up, out of scope here: `app/ai` tools should surface `repriced_from` and the earlier figure, so a typed answer states the old and the new figure. Separately, `rr-74-hindi` will need a `hi` table in `app/engine/cards_reprice.STRINGS`.
