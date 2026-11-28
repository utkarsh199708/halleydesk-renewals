GATE PASSED

# Cloud gate: RR-12 tata fit (`rr-12-tata-fit`), round 6 re-gate after the PR #37 review (report branch r8)

Commit gated: `4115751` (origin/rr-12-tata-fit). Base: origin/main `97daf13`, which is also the merge base, so the branch is up to date with main and `git diff origin/main...HEAD` holds only RR-12's own changes.

Commits since the last gate (r7, which passed at `a8db4b1`):
- `7c860d3`: a merge of origin/main. It changes none of RR-12's lines.
- `b7b6621`: the tests for the fix, written first.
- `4115751`: the code fix.

The fix answers the two defects of the independent review posted on PR #37. The brief's "PREVIOUS FINDINGS" list came through **empty**. So this gate re-checked:
- the two PR #37 review defects (the reason for this fix round);
- the r7 nits, which the scope approval records as non-blocking.

**Why the gate passes:**
- The fix changes only `app/engine/cards_tata.py` and `app/engine/registry.py` (+8/-6). Both are on the writer's list; `registry.py` is allowed "a few lines".
- The three approved `app/ai/*` sites are byte-identical to r7: +3, +7 and +2, with no other `app/ai` edit.
- Both review defects reproduce on the pre-fix code and are closed on the branch.
- With the flag off, the two taps go to the original handlers, as before.
- Every test, demo and merge check passed.
- What remains are non-blocking nits only.

Claude-mode demo_check and llm_smoke were **not** run here, because this VM has no Anthropic key. A separate local step runs them.

## Results

| Step | Result |
|---|---|
| 1. Diff stat vs origin/main | 11 files, +1521 / -11. **On the writer's list:** `app/engine/cards.py` (+14/-2, the same lines as r7), new `app/engine/cards_tata.py` (+561), `app/engine/registry.py` (+8/-6, new this round: `dispatch` passes the handler it found through `cards_tata.tap_handler`), `app/channel/templates.py` (+2), `app/data/insurer_panel.json` (`_about` only), `app/data/kb/claims_paid_share.md` (+2/-2), new `tests/test_rr12_tata_fit.py`, new `tests/test_rr12_gate_fixes.py`. **Outside the list but APPROVED:** `app/ai/tools.py` +3, `app/ai/binding.py` +7, `app/ai/render.py` +2. Their +/- lines are byte-identical to the r7 diff (`1df5c7a...a8db4b1`). **Untouched:** `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/**` (including `docs/demo-script.md` and `docs/KNOWN_ISSUES.md`), `scripts/*smoke*`, `scripts/demo_check.py` and `.claude/**`. Nothing new outside scope. |
| 2. Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 .venv/bin/python -m pytest -q -p no:cacheprovider`) | **6594 passed, 0 failed, 0 skipped** in 268 s. The real-Chrome ui_smoke tests (`test_ui_smoke.py`, `test_ui_smoke_tool.py`) ran and passed. The full run was required because this is round 5 or later. |
| 2b. `tests/test_hygiene.py` on its own | 35 passed. Both rr12 files: 127 passed (116 at r7, plus 11 new). |
| 3. Simulated demo_check, flag off (port 4651, temp DB under /tmp, throwaway access code) | **15/15 passed** ("All 15 steps passed in 0.5 s"). Server stopped. |
| 3b. Extra: simulated demo_check with `RENEWALS_TATA_FIT=on` (port 4652) | 15/15 passed. Server stopped. No `run.py` process was left. |
| 4a. Branch tests on base (`git archive origin/main` plus both rr12 test files) | Collection fails with `ImportError` (`cards_tata` is missing), as expected. |
| 4b. Branch tests on the pre-fix code (`git archive 7c860d3` plus both rr12 test files from HEAD) | **8 failed, 119 passed.** All 8 new flag-on tests fail: help_me_choose, sort:claims, sort:garages, the tap hook, `sourced_quote_set`, the tool sort (claims and garages) and the tool filter. The 3 new flag-off tests pass on both, as they should: they pin the unchanged behaviour. On the branch, all 127 pass. |
| 4c. Adversarial probes, engine and ToolBox paths | 23 probes, plus 8 simulated-assistant probes. No sample figure leaked. Details below. |
| 5. `git merge-tree --write-tree origin/main HEAD` | Clean (tree `a8a41f3`), no conflicting files. Also clean against `rr-71-ranking-neutrality`, `rr-129-renewed-elsewhere` and `rr-91-ci-gate`. |

## Previous findings, re-checked

The defects come from the independent review on PR #37 at `a8db4b1`, which is what drove this fix round.

1. **With the flag on, "Help me choose" (and RR-15 sort:claims / sort:garages) showed the owner sample figures. CLOSED.**
   - **Reproduced on the pre-fix code.** The branch tests fail there, as shown in 4b.
   - **On the branch, flag on:**
     - The flow is Rohan's renewal, then the reminder, `see_options` and `help_me_choose`.
     - The card keeps the lowest premium, the cashless workshop list and the current insurer.
     - It has no claims line, no `99.5` and no "sample figure" or "(Demo: ... samples ...)" line.
   - **`sort:claims` and `sort:garages`** (with `RENEWALS_HELP_ME_CHOOSE_ROW=on`):
     - All ten insurers are listed in price order, with no `91.8` or `16,000`.
     - The card says "Claims and garage figures are not shown here, so this list is in price order."
   - **Adversarial tap ids**, all with no leak: `sort:CLAIMS`, `sort:claims ` (trailing space), `sort:`, `sort:claimsx`, `sort:claims:garages` and `choose_for`. Each of these gets the question card.
   - **Other paths, no leak:** list and button kinds, the Hindi run, and `sort:price`.
   - **A panel with one sourced claims figure** (Digit General, "Source: IRDAI annual report, 2025"):
     - sort:claims puts that one first ("claims paid 96%") and lists the other nine as "no claims-paid figure available" in price order.
     - Help me choose shows "Highest share of claims paid: Digit General, 96% (Source: IRDAI annual report, 2025)."
     - No unsourced figure is shown.
   - **The replacement handlers** (`_help_me_choose`, `_sorted_answer`) copy the original guards line for line: `_is_open`, `_hand_off_if_lapsed` / `_ready`, the unknown-sort question card and `_current_view`. They change no state.
   - **Flag off:** `registry.dispatch` returns the original handler objects (tested with `is`).
   - **No direct callers:** every tap reaches the handlers through `registry.dispatch` (conversation.py:487). Nothing in `app/` calls `handlers_more.help_me_choose` or `cards_choose.answer` directly.
2. **With the flag on, `compare_quotes(sort="claims"\|"garages")` gave the assistant an order read from sample figures. CLOSED.**
   - **Flag on, `sort=claims` and `sort=garages`:**
     - The result is `sorted_by: "price"`, with the options in premium order: SBI 14,948, Bajaj 15,102, New India 15,256, HDFC 15,508.
     - `service_figures_hidden` is True, and there is no `claims_paid` or `garages` key.
     - With the flag off, the result is still in claims order (HDFC first), as before.
   - **Adversarial inputs:**
     - Four named insurers with `sort=claims`: in price order.
     - A named insurer plus an unknown one: no crash, price order.
     - `sort="Claims"` and `sort="claims_paid"`: the existing validation error, flag on or off.
     - `sort="price"`: unchanged.
   - **The other eight tools** with the flag on (`get_quotes`, `show_options`, `get_renewal`, `explain_price_change` and the rest): no sample value.
   - **Simulated assistant, flag on:** "Claim service matters most to me, which one?", "Which insurer pays the most claims?", "sort them by claims paid", "which has the biggest garage network?", "help me choose" and "Tata AIG claims paid is 91.8% right?" all came back with no 99.5, 91.8, 16,000 or "sample figure". "help me choose" gets the "no published claims-paid share or garage count" line.
3. **r7 nit: paraphrased claims rankings in Claude mode (non-blocking; owned by rr-bug-claims-checks). Unchanged.** The `binding.py` hook is byte-identical to r7.
4. **r7 nit: `is_sourced` residual (non-blocking). Unchanged.**
   - `is_sourced` is unchanged since `7c860d3`.
   - These still return True: `Source: not IRDAI`, `Source: IRDAI (unconfirmed)`, `Source: annual report` and `Source: Ｍock IRDAI`.
   - New examples this round, which also return True: `Source: IRDAI, sample` and `Source: IRDAI annual report, 2025 (sample)`. The cause: the text after the last comma is dropped as the "year" before the check.
   - The shipped panel has no source, so none of this is reachable without a person editing `app/data/insurer_panel.json`.
5. **r7 nit: claims questions with the flag on get a price line or "didn't follow" (non-blocking). Unchanged, nothing false said** (see the simulated probes in item 2).

## Findings

(none blocking)

Non-blocking observations for the orchestrator:
- a. **Contradictory heading, flag on.** sort:claims opens "All 10 insurers, highest share of claims paid first." and the next lines are a price-ordered list followed by "...so this list is in price order." This wording is RR-15's (`cards_choose`, not on the writer's list). It is byte-identical to what `RENEWALS_SHOW_SERVICE_FACTS=off` already shows on main, so RR-12 did not introduce it. It is worth a follow-up on `cards_choose` (a price heading when the facts are hidden).
- b. **No source label in the sorted card.** With a sourced figure, the sorted card prints "claims paid 96%" without its source label, while Help me choose prints the label. This is RR-15's line format, reachable only with an edited panel.
- c. **Warning on every tap.** `registry.dispatch` now calls `cards_tata.enabled()` on every tap. With an invalid flag value (for example `maybe`), that logs the "is not a yes or no" warning once per tap. This is harmless.

## Doc lines for the orchestrator to add

- KNOWN_ISSUES (kept from r7, extended): "RR-12: with RENEWALS_TATA_FIT on, `cards_tata.is_sourced` accepts:
  - a publisher name with a doubting qualifier ('not IRDAI', 'IRDAI (unconfirmed)');
  - a bare 'annual report' or 'public disclosure';
  - full-width letters;
  - a placeholder after the last comma ('IRDAI, sample', 'IRDAI annual report, 2025 (sample)').

  The shipped panel has no source. Anyone who loads a source into app/data/insurer_panel.json must use the publisher's plain name and the form 'Source: <publisher>, <year>'."
- KNOWN_ISSUES (kept from r7): "Claude mode, flag on or off: paraphrased claims rankings ('number one on claims paid', 'worst at paying claims') are not caught by the binding check (rr-bug-claims-checks owns it)."
- KNOWN_ISSUES (from the PR #37 review nit 1): "RR-12: the Tata-fit card headings and the 1600-number line are English on Hinglish and Hindi renewals."
- KNOWN_ISSUES (new, RR-15): "When claims and garage figures are hidden (RENEWALS_SHOW_SERVICE_FACTS off, or RENEWALS_TATA_FIT on), the sort:claims / sort:garages card still opens with the 'highest share of claims paid first' / 'largest garage network first' heading over a price-ordered list."
- Compliance review: the fix adds **no new owner-facing line**. Help me choose and the sorted card use existing RR-15 wording, including "Claims and garage figures are not shown here, so this list is in price order." The flag-on owner-facing lines from r7 are unchanged:
  - the four section headings;
  - the covered and not-covered summaries;
  - the own-damage hero line, with or without the TP date (including "third-party cover is required by law to drive");
  - the CIS placeholder line;
  - `HANDOFF_CALL_LINE`;
  - the "no published claims-paid share or garage count" line;
  - the KB sentence "Figures without a source are samples." / "Bina source ke figures sample hain.", which shows with the flag off too.
- Not run here: Claude-mode demo_check and llm_smoke (no key in this VM; the separate local step covers them). That local run should include `RENEWALS_TATA_FIT=on` with "Claim service matters most to me" to confirm that the model does not state a claims order.
