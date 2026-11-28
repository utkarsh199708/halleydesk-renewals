GATE PASSED

# Cloud gate: RR-13 re-pricing at hold end (`rr-13-reprice-hold`), round 5

Gated head: `61f92c0` (origin/rr-13-reprice-hold). Base: origin/main `ca9c1b1`, merge-base `0fc5910`. No Anthropic key in this VM, so every run below is a no-key run. **Claude-mode demo_check and llm_smoke were NOT run here.** A separate local step runs them.

## Results

| Check | Result |
|---|---|
| Finding 1 (out-of-scope `app/engine/state.py` row): original probe re-run | **Resolved by revert.** `e9ee5f0` takes the `("payment_pending","reprice")` row out. `git diff origin/main...HEAD -- app/engine/state.py tests/test_state.py tests/test_review_fixes.py tests/test_verify_fixes.py` is empty: all four match main. The tests patch the row in per test (`monkeypatch.setitem`) and pin the dormant default (`test_without_the_state_row_the_restart_is_dormant`, `test_the_reprice_event_is_not_in_the_state_table_of_this_branch`). |
| Expired payment link through HTTP (finding 1 behaviour) | Matches PRD 4.9 line 287 and KNOWN_ISSUES item 20 again. Every tap (`see_options`, `confirm_pay`, `compare`, `see_all`, `change`, an old Choose row) offers only `talk_to_person`. GET, submit-paid and submit-failed on the pay page return 410 with "Talk to a person" and no "View policy details". State stays `payment_pending`, there is 1 payment and no policy. |
| Step 1: diff stat, scope | 16 files. The RR-13 writer's files are all on the allowed list. The out-of-list files (`app/engine/cards_cover.py`, `app/engine/cards_more.py` (+4), `app/engine/registry.py`, `app/quotes/catalog.py`, `app/quotes/cover.py`, `tests/test_engine_more.py`, `tests/test_rr14_cover_taps.py`) all come from **RR-14 PR #28**. The repo owner merged it into this branch on 2026-11-28 14:10 (base `rr-13-reprice-hold`, stacked). These files are byte-identical to RR-14's gated head `23bfc5b` (`git diff 23bfc5b HEAD` on them is empty). The writer added nothing outside scope. The fix round's other changed files (docs/sales, web/js, scripts/whatsapp_cost_model.py, etc.) come from the `origin/main` merge `233949d` and are not in the three-dot diff. |
| Step 1: protected files | No edit to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/demo-script.md, scripts/*smoke*, scripts/demo_check.py, docs/KNOWN_ISSUES.md, web/**, app/ai, app/policy, app/db.py, app/models.py, app/seed.py, app/channel, cards.py, conversation.py, reminders.py |
| Step 2: full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 ... pytest -q -p no:cacheprovider`) | **4218 passed**, 0 failed, 0 skipped (161 s). The real-Chrome ui_smoke tests ran and passed. |
| Step 2: tests/test_hygiene.py on its own | 35 passed |
| Touched / importing test files (test_rr13_reprice, test_rr13_pay_hold, test_rr13_gate, test_state, test_review_fixes, test_verify_fixes, test_rr14_cover_taps, test_engine_more) | 403 passed |
| Step 3: simulated demo_check (port 4651, temp DB, throwaway access code) | **15/15 passed**. Server stopped, temp DB removed. |
| Step 4: new tests against base | On a `git archive origin/main` copy, all three new RR-13 files fail at import (`app.engine.reprice` is missing). With `reprice.py` and `cards_reprice.py` copied in: test_rr13_reprice **15 failed** / 8 passed, test_rr13_gate **8 failed** / 4 passed, test_rr13_pay_hold fails at import (`link_refusal` is missing from base `payments.service`). The tests that pass on base are pins of what must keep working, such as the dormant restart. The reverted pinned files (test_state, test_review_fixes, test_verify_fixes) pass on base: 317 passed. |
| Step 4: adversarial probes (18, through the in-process HTTP app with the controllable clock) | **18/18 pass** (details below) |
| Step 5: `git merge-tree --write-tree origin/main HEAD` | Clean, tree `516a864`, no conflicts |

### Adversarial probes (all pass)

The live server has no HTTP control for the clock, so the hold-end paths ran through FastAPI's TestClient (`/api/sim/conversations/{id}/inbound`, `/api/console/...`, `/pay/...`) with `clock.set_fixed`.

1. **Expiry boundary, choose.** A tap 1 s before `valid_until` is accepted. A tap at exactly `valid_until`, 1 s after and 30 days after gets the fixed line: state is unchanged, nothing is chosen and no set is priced by the refusal.
2. **Expiry boundary, confirm.** A tap 1 s before is accepted with 1 payment. A tap at `valid_until` and 1 µs after gets the fixed line, with 0 payments and state `insurer_chosen`.
3. **Repeated View policy details after the hold ends (2, 3 and 5 taps).** Exactly one new set, with `repriced_from` set to the old id and a future hold. The old `quote_sets` row is byte-for-byte unchanged.
4. **Compare, See all and Help me choose on an old card after the hold ends.** No Choose row of the old set appears.
5. **Taps that must change nothing after re-pricing:**
   - every old-set row
   - a never-offered insurer in the new set
   - an unknown insurer code
   - a nonexistent set id
   - a truncated id, and `choose:` alone
   - another renewal's row
   - a lowercase code

   Each one leaves state `quotes_shown` with nothing chosen. A double tap on a valid new row gives one choice and one `insurer_chosen` audit.
6. **Pay link of an ended hold.** GET, submit-paid and submit-failed all return 410. Chat taps and the typed lines "show me today's prices", "I have paid" and "new link please" change nothing, and the only button offered is `talk_to_person`.
7. **Old and new figure.** SBI price ×1.10 (₹14,948 → ₹15,703): SBI drops off the shortlist and comes back as the extra earlier-choice row, and both figures are stated. ×0.85 (₹14,948 → ₹13,815) and ×1.0 (unchanged): both figures are stated correctly.

## Findings

None blocking.

Not blocking, for the orchestrator:

a. **The assistant's own typed answer after a hold ends has no old/new figure** (carried over from round 2). Fixing it needs the `app/ai` tool hook, which is off limits on this branch. The prices card carries both figures.

b. **The restart from an expired payment link is dormant again** (the writer's choice after round 4). The engine side (`reprice.restart_after_payment`) is complete and tested with the row patched in. Turning it on is the single `state.py` row plus `test_state.py`. That needs the founder's decision, because it reverses PRD review decision 11.

c. **PR #13 now carries RR-14** (PR #28 was merged into `rr-13-reprice-hold`). Merging #13 lands both tickets. The RR-14 content is unchanged from the version its own gate passed (round 3, `23bfc5b`).

## Doc lines the orchestrator should add (docs are off limits to the writer and to this gate)

- PRD 4.9, row "Tap on a price whose hold has ended" (line 292), Outcome column: "View policy details then prices again into a new quote set with a new 7-day hold. The expired set is never reused or changed and its rows stay refused. The card states the earlier and today's figure (RR-13)."
- KNOWN_ISSUES item 20: keep it as written for payment links. Add: "Since RR-13, a choose or confirm tap on an ended hold before a payment link exists re-prices from View policy details. The restart from an expired payment link is built but stays off until the `("payment_pending","reprice")` state row is approved (PRD review decision 11)."
- PRD 9.1: re-pricing after a hold ends is no longer wholly outside the first build. Only the restart from an open payment link still is.
