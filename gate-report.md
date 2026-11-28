GATE FAILED

# Gate RR-13 re-pricing at hold end (`rr-13-reprice-hold`), round 4

Judged at `origin/rr-13-reprice-hold` = `e53560e`. The base for `git diff origin/main...HEAD` is the merge base `6dfafa3`. `origin/main` itself is now at `0fc5910`.

**What changed since round 3.** Round 3 judged `9b552e0`. Since then the branch has one new commit, `e53560e`, a second merge of `origin/main` into the branch.
- The merge is clean: `git show --remerge-diff e53560e` is empty, so nothing was resolved by hand.
- The RR-13 diff is byte-for-byte the round-3 diff: `diff <(git diff 7f878ad...9b552e0) <(git diff origin/main...HEAD)` is empty. It is the same 13 files, +1486/−35.
- The writer made no fix this round, and there are no out-of-scope additions.

**Not run here.** No Anthropic key exists in this VM, so the Claude-mode demo_check and llm_smoke were not run; a separate local step runs them. Every suite below ran with `env -u ANTHROPIC_API_KEY`.

**The only blocking item is still finding 1, and only the orchestrator can clear it.** No code change is needed. Nothing records the orchestrator's approval of the `app/engine/state.py` edit: not the repo, not `origin/main`, and not this round. If the orchestrator confirms the approval, treat this report as a pass, because every other check below passed.

## Results

| Step | Result |
|---|---|
| Previous finding 1 (out-of-scope `app/engine/state.py`) | **Still open, unchanged.** Reproduced: `git diff origin/main...HEAD -- app/engine/state.py` shows the same 3 added lines. They are the `("payment_pending", "reprice") -> "quotes_shown"` row, `ACTORS_FOR["reprice"] = ("owner",)` and `AUDIT_FOR["reprice"] = ("choice_cleared", ("payment_id",))`. `tests/test_state.py` still allows the row as the second extra beyond the PRD table. No approval is recorded anywhere: `git log origin/main --grep` finds no RR-13 or reprice decision, and `docs/` has no decision entry. On `origin/main` the docs still describe the old decision. PRD 4.9 (line 287) and review log item 11 (line 1144) say this move "was not added" and that the way on is a person. KNOWN_ISSUES item 20 (line 32) says the same. |
| Previous observation a (the assistant's typed answer has no old/new figure) | **Unchanged and not blocking.** `app/ai` is untouched, as required. The prices card does state both figures (rule 6 below). |
| Out-of-scope additions this round | **None.** The only new commit is the clean merge of main. |
| 1. Diff scope (`git diff origin/main...HEAD --stat`, 13 files) | Outside the writer's list: only `app/engine/state.py` and `tests/test_state.py` (finding 1). On the list: `app/api/pay.py`, `app/payments/service.py`, `app/quotes/store.py`, `app/engine/handlers.py`, the new `app/engine/reprice.py` and `app/engine/cards_reprice.py`, and the new `tests/test_rr13_{gate,pay_hold,reprice}.py`. The changes to `tests/test_review_fixes.py` and `tests/test_verify_fixes.py` are allowed: those tests pinned the old expired-link line. Untouched: `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, every file in `scripts/`, `docs/KNOWN_ISSUES.md`, `app/ai/*`, `web/**` and `docs/**`. |
| 2. Full no-key pytest on the branch (`e53560e`) | **4157 passed, 0 failed, 0 skipped** (111 s). The real-Chrome tests (`test_ui_smoke.py`, `test_ui_smoke_tool.py`) ran and passed; Chrome rendered in this VM. |
| 2b. `tests/test_hygiene.py` on its own | **35 passed.** |
| 2c. Files the fix touched, plus the ui_smoke files: `test_rr13_{gate,pay_hold,reprice}`, `test_state`, `test_review_fixes`, `test_verify_fixes`, `test_ui_smoke{,_tool}` | **378 passed.** |
| 2d. Full no-key pytest on the merge preview with current `origin/main` (`0fc5910`, tree `d5b8d84`) | **4194 passed, 0 failed** (121 s). The preview was an archive of the merge tree in a scratch directory. No commit was made. |
| 3. Simulated demo_check (127.0.0.1:4651, temp DB under /tmp, throwaway access code) | **15/15 passed** in 0.2 s. The server was stopped afterwards: it was the `python -m app` child that `run.py` starts, and I confirmed it by its `RENEWALS_PORT=4651` environment before killing it. Port 4651 no longer answers. |
| 4a. New tests fail on the base code | On a `git archive origin/main` copy, all 3 `tests/test_rr13_*.py` files fail at collection with `ImportError`: there is no `app.engine.reprice` and no `payments.service.link_refusal`. For a stricter check, I added the branch's two new modules to the base copy and left the base `handlers`, `store`, `pay`, `service` and `state`. `test_rr13_gate.py` and `test_rr13_reprice.py` then gave **22 failed, 4 errors, 8 passed**. On the branch they all pass. |
| 4b. Adversarial probes: my own test file in a scratch copy of the branch, through the real HTTP sim path, with the simulated assistant and a fixed clock | **28/28 rule probes passed** on the branch. The same file on base: 7 fail (re-pricing, the restart from an expired link, the honest figure) and the refusal probes pass, as they already did before. One extra probe (4 forged pay tokens) had a wrong expectation of mine. The branch gives 400/404, the same codes as base, and shows no pay page, so this is not a finding. |
| 5. Merge-readiness (`git merge-tree --write-tree origin/main HEAD`) | **Clean**: tree `d5b8d84`, no conflicting files. |

Adversarial probes, by rule:

1. **Expiry boundary, Choose tap.**
   - At `valid_until − 1 s`, the tap moves to `insurer_chosen`.
   - At exactly `valid_until`, at +1 s and at +30 days, the tap gets "no longer held". The state stays `quotes_shown` and no `insurer_chosen` audit is written.
2. **Expiry boundary, Confirm tap.** I chose at −1 s, then tapped `confirm_pay` at 0 s, +1 s and +1 day. Each time there was no payment row, no move to `payment_pending`, and the reply was the fixed line.
3. **One new set per ended hold, and the expired set is never changed.**
   - One hour after the end, I sent `see_options` ×2, `compare`, `see_all`, a typed "show me the prices again" and "what's the cheapest one now?".
   - The result is exactly 2 quote sets. Set 1 is byte-identical to before. Set 2 records `repriced_from` = set 1 and holds for 7 more days.
   - When set 2's hold also ended, a double tap made exactly one third set, with `repriced_from` = set 2. Set 2 was unchanged.
   - 1 s before the end, `see_options` and `compare` made no new set.
4. **Old, never-offered, forged and other-renewal rows choose nothing.**
   - After re-pricing, I tapped: the old set's SBI row, `q-<new>-NOT_AN_INSURER`, `q-<new+50>-SBI_GENERAL`, `q-x-…`, `q--…`, `q-<new>-SBI_GENERAL-extra`, the lower-case `q-<new>-sbi_general`, renewal B's real row, and a bare `choose:`. Each one left the state at `quotes_shown` with no `insurer_chosen` audit, and none made a new set.
   - A real row of the new set then chose, with `chosen_quote_id` from the new set. A double tap on it wrote one audit.
5. **A payment link of an ended hold stays refused.**
   - The link gave 200 while held. At the end it gave 410 on GET, and `submit` with `paid`, `PAID` or `failed` was refused (400 or 410).
   - Typed "I have paid" and "payment done, please issue the policy" moved nothing.
   - `see_options` then restarted to `quotes_shown` with 2 sets, and the old link stayed 410.
   - A new Choose and Confirm made a new token (200). The old token's `submit outcome=paid` was still 410, both payments stayed `pending`, and the renewal never reached `paid`.
6. **The `reprice` event.**
   - From `due`, `reminded`, `engaged`, `quotes_shown`, `insurer_chosen`, `paid`, `issued` and `closed` it is refused, and the state is unchanged.
   - From `payment_pending` it is refused for the actors `system`, `payment_provider`, `operator` and `assistant`.
7. **A changed price is shown honestly.** I set SBI General's price factor to ×1.03, ×0.90 and ×1.00 after choosing it, then re-priced.
   - The card states the old figure and the new figure, and the difference with "more" or "less".
   - At ×1.00 it says "the same as before".

## Findings

1. **An out-of-scope file was edited, and the approval is not recorded (carried over from rounds 2 and 3, unchanged).**
   - Commit `0d155a9` edits `app/engine/state.py`, which is not on the writer's list. It adds the `("payment_pending", "reprice") -> "quotes_shown"` row, owner only, audited as `choice_cleared` with `payment_id`. It also changes `tests/test_state.py` to allow that row.
   - The change is correct and fully tested.
   - It changes what the owner sees. An expired payment link now offers View policy details, which re-prices, instead of only "Talk to a person". This applies in the chat and on the pay page.
   - PRD 4.9 (line 287), PRD review log item 11 (line 1144) and KNOWN_ISSUES item 20 still describe the earlier decision not to add this move.
   - **To clear it, the orchestrator confirms the approval.** No code change is needed, and every other gate check passes.
   - If the change was not approved, the writer reverts the `state.py` and `test_state.py` hunks and restores the tests from `ec921ce` that patch the row in. That leaves the restart dormant.

Not blocking:

- a. **The assistant's own typed answer after a hold ends has no old/new figure** (unchanged since round 2). The tool results carry no `repriced_from` and no earlier figure; the prices card does carry both. Fixing this needs the `app/ai` tool hook, which is off limits on this branch.

## Doc lines for the orchestrator

These apply only if the `state.py` row is approved. I edited none of these files. Line numbers are as of `origin/main` `0fc5910`.

- `docs/KNOWN_ISSUES.md`, item 20 (line 32): resolved by this branch once it merges. The owner can restart from the chat with View policy details, and the old link stays refused.
- `docs/PRD.md`, state table, the `payment_pending` row (line 782): add `reprice` → `quotes_shown`, owner only, audited as `choice_cleared` with `payment_id` (FR-14).
- `docs/PRD.md` 4.9, the "Payment link whose price hold has ended" row (line 287):
  - Chat line: "The payment link for [amount] to [insurer] has expired, and that price is no longer held. Tap View policy details for today's prices." Buttons: View policy details, Talk to a person.
  - Pay page: "… To renew at today's prices, tap View policy details in the chat."
  - Behaviour column: View policy details re-prices into a new quote set with a new hold, and the old link stays dead.
- `docs/PRD.md`, review log item 11 (line 1144): note that RR-13 added the move from `payment_pending` back to the prices.
- `README.md` line 241 and `docs/PRD.md` line 635 ("an expired tap gets a fixed line"): add "and View policy details re-prices with a new 7-day hold".
- Two follow-ups, out of scope here:
  - The `app/ai` tools should surface `repriced_from` and the earlier figure, so that a typed answer states both the old and the new figure.
  - `rr-74-hindi` will need a `hi` table in `app/engine/cards_reprice.STRINGS`.
