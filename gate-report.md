GATE PASSED

# Cloud gate: RR-12 tata fit (`rr-12-tata-fit`), round 6 re-gate (report branch r9)

Commit gated: `bf779ee` (origin/rr-12-tata-fit). Base: origin/main `a49633d`, which is also the merge base. So `git diff origin/main...HEAD` holds only RR-12's own changes.

**There are no fix commits since the last gate.** The r8 gate passed at `4115751`. The only new commit is `bf779ee`, a merge of origin/main. It brings in PR #55 (RR-20, v2 pricing and issuance) and PR #19 (RR-78, transcript audit). I checked all 11 RR-12 files: the +/- lines of `git diff origin/main...HEAD` match those of the r8 diff (`97daf13...4115751`) byte for byte, and `git diff 4115751 HEAD` changes none of them.

**The brief's "PREVIOUS FINDINGS" list came through empty**, as it did at r8. So this gate re-checked the following against the r8 report:
- the PR #37 review defects that r8 closed;
- the approved `app/ai` sites;
- the r7 and r8 nits, which are non-blocking.

**Why the gate passes:**
- The three `app/ai/*` sites are exactly the approved ones: `ToolBox.call` +3, `_rankings` +7, `help_choose` +2. There is no other `app/ai` edit.
- Nothing new is outside scope.
- Every test, demo and merge check passed.
- What remains are the known non-blocking nits.

Claude-mode demo_check and llm_smoke were **not** run here, because this VM has no Anthropic key. A separate local step runs them.

## Results

| Step | Result |
|---|---|
| 1. Diff stat vs origin/main | 11 files, +1521 / -11, the same as r8. **On the writer's list:** `app/engine/cards.py` +14/-2, new `app/engine/cards_tata.py` +561, `app/engine/registry.py` +8/-6, `app/channel/templates.py` +2, `app/data/insurer_panel.json` (`_about` only), `app/data/kb/claims_paid_share.md` +2/-2, new `tests/test_rr12_tata_fit.py` and new `tests/test_rr12_gate_fixes.py`. **Outside the list but APPROVED:** `app/ai/tools.py` +3, `app/ai/binding.py` +7, `app/ai/render.py` +2. **Untouched:** `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/**` (including `docs/demo-script.md` and `docs/KNOWN_ISSUES.md`), `scripts/*smoke*`, `scripts/demo_check.py` and `.claude/**`. |
| 2. Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 .venv/bin/python -m pytest -q -p no:cacheprovider`) | **6982 passed, 0 failed, 0 skipped** in 269 s. The real-Chrome ui_smoke tests ran and passed. The full run was required because this is round 5 or later. |
| 2b. `tests/test_hygiene.py` on its own | 35 passed. Both rr12 test files: 127 passed. |
| 3. Simulated demo_check, flag off (port 4651, temp DB under /tmp, throwaway access code) | **15/15 passed** ("All 15 steps passed in 0.5 s"). Server stopped. |
| 3b. Extra: simulated demo_check with `RENEWALS_TATA_FIT=on` (port 4652) | 15/15 passed. Server stopped. No `run.py` process was left. |
| 4a. Branch tests on base (`git archive origin/main` plus both rr12 test files) | Collection fails with `ImportError` (`cards_tata` is missing), as expected. |
| 4b. Branch tests on the pre-fix code (`git archive 7c860d3` plus both rr12 test files) | 8 failed, 119 passed: the same 8 PR #37 tests as at r8. On the branch, all 127 pass. |
| 4c. Adversarial probes (28, through the engine taps, `ToolBox.call` and the card builders) | 28/28 behave as intended; details below. |
| 5. `git merge-tree --write-tree origin/main HEAD` | Clean (tree `20884db`), no conflicting files. Also clean against `rr-71-ranking-neutrality`, `rr-129-renewed-elsewhere` and `rr-91-ci-gate`. |

## Previous findings, re-checked

1. **The `app/ai/*` hook sites: in scope, by the orchestrator's approval.** The +/- lines of `git diff origin/main...HEAD -- app/ai` are exactly:
   - `ToolBox.call` +3 (`cards_tata.for_the_assistant`);
   - `_rankings` +7;
   - `help_choose` +2.

   They are byte-identical to r7 and r8. Note: `git diff 06b40e0 HEAD -- app/ai` is no longer a usable check, because main itself has since changed `app/ai`. The RR-12 lines are unchanged.
2. **PR #37 defect: "Help me choose" and the claims or garage sort showed sample figures. Still CLOSED.**
   - Engine taps tried with the flag on (`yes`): `help_me_choose`, `sort:claims`, `sort:garages`, `sort:Claims`, and `sort:claims` followed by a zero-width space.
   - None of them shows 99.5, 91.8, 16,000, "sample figure" or a price factor.
3. **PR #37 defect: the tool sort on sample figures. Still CLOSED.** With the flag set to ` ON `:
   - `get_quotes` gives the assistant no sample value (no 99.5 / 0.995, 91.8 / 0.918, 16000 or "sample figure");
   - so do `compare_quotes(sort="claims")` with two named insurers and `compare_quotes(sort="garages")` with none.
4. **r7/r8 nits (non-blocking). Unchanged.** The code is unchanged, so these still stand:
   - the `is_sourced` residuals ("not IRDAI", "IRDAI, sample" and the others in the r8 list);
   - paraphrased claims rankings in Claude mode (owned by rr-bug-claims-checks);
   - claims questions with the flag on;
   - the RR-15 heading over a price-ordered list.

## New probes this round (no finding)

- **v2 quote set (new on main):** I built a v2-priced QuoteSet from the recorded v2 fixture through `V2PricingClient`, with outcome "priced".
  - Flag on: the price card has the four sections in order.
  - Flag on: neither the price card nor the comparison card shows a sample figure or a price factor.
  - Flag off: the comparison card still shows "sample figure", and the price card has no Tata-fit sections.
  - `sourced_quote_set` clears every unsourced figure, keeps `v2_quote_ref` on each quote, and leaves the original quote set unchanged.
  - The engine is not wired to v2 yet (startup refuses `RENEWALS_PRICE_SOURCE` other than `demo`), so the only way to reach this is a direct call.
- **`is_sourced` label variants:**
  - Rejected: `SAMPLE FIGURE`, ` sample figure `, `Source: , 2025`, `Source: mock, 2025` and `Sample: IRDAI, 2025`.
  - Accepted: `source: IRDAI annual report, 2025` and `Source:IRDAI`.
- **Engine `see_options` with flag `1`:** the four-section card is sent, with no sample figure.
- **Own-damage hero line, odd `tp_expiry_date` values:**
  - `2027-13-45`, `30/06/2027` and `2027-06-30T00:00:00` give "I do not have its end date on record; please check it". Nothing is guessed and nothing crashes.
  - An integer `20270630` is read as 30 Jun 2027, which is correct.
  - Empty or `None` falls back to the date worked out from registration (11 Dec 2028).
  - A car registered on 29 Feb 2024 gets 28 Feb 2027.
- **Handoff line, flag `true`:**
  - The handoff, the paused-pay-link handoff, the lapsed handoff and the Hindi handoff all end with "To talk now, call our 1600 number: 1600-000-0000. (Demo: placeholder number.)".
  - With the flag `off`, `0`, `no`, empty, `maybe` or `onn`, none has the line.

## Findings

(none)

## Doc lines for the orchestrator to add

- Keep the r8 doc lines unchanged:
  - the KNOWN_ISSUES lines on `is_sourced` residuals, paraphrased claims rankings, English Tata-fit headings on Hinglish and Hindi renewals, and the RR-15 sort heading;
  - the compliance list of new owner-facing lines.
- This round adds **no new owner-facing line**.
- KNOWN_ISSUES (optional, RR-20 and RR-12): "When the engine is wired to v2.0 prices, re-run the RR-12 flag-on checks on a v2-priced quote set. Today they pass only through a direct call, because the engine still refuses a non-demo price source."
- Not run here: Claude-mode demo_check and llm_smoke (no key in this VM; the separate local step covers them).
