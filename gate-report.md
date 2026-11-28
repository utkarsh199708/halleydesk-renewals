GATE PASSED

# Cloud gate: RR-12 tata fit (`rr-12-tata-fit`), round 6 re-gate (report branch r10)

Commit gated: `0a557a5` (origin/rr-12-tata-fit). Base: origin/main `c45c29d`, which is also the merge base. So `git diff origin/main...HEAD` holds only RR-12's own changes.

**Commits since the last gate.** The r9 gate passed at `bf779ee`. Three commits came after it:
- `597583e`: a merge of origin/main.
- `8ce10b7`: "RR-12 CI (windows)". It changes `tests/eval/test_providers_guards.py` (+3/-3), adding `encoding="utf-8"` to three `read_text()` calls.
- `0a557a5`: a merge of origin/main (PR #89).

**About `8ce10b7`.** `tests/eval/test_providers_guards.py` is outside the writer's list. But main made the same fix in `12d2d71`: `git diff 12d2d71 8ce10b7 -- tests/eval/test_providers_guards.py` is empty. After the merge, `git diff origin/main HEAD -- tests/eval/test_providers_guards.py` is empty too. So the file is **not** in `git diff origin/main...HEAD`, and the PR would not change it. The standing default allows a minimal edit to a pinned test, and the writer listed it in the commit message. **Not a finding.**

**The RR-12 lines are unchanged.** The +/- lines of `git diff origin/main...HEAD` are byte-identical to those of the r9 diff (`a49633d...bf779ee`), checked with `cmp`. `git diff bf779ee HEAD` changes none of the 11 RR-12 files.

**The brief's "PREVIOUS FINDINGS" list came through empty**, as it did at r8 and r9. So this gate re-checked the following against the r9 report:
- the approved `app/ai` sites;
- the PR #37 defects that r8 closed;
- the known non-blocking nits.

Claude-mode demo_check and llm_smoke were **not** run here, because this VM has no Anthropic key. A separate local step runs them.

## Results

| Step | Result |
|---|---|
| 1. Diff stat vs origin/main | 11 files, +1521 / -11, the same as r8 and r9. **On the writer's list:** `app/engine/cards.py` +14/-2, new `app/engine/cards_tata.py` +561, `app/engine/registry.py` +8/-6, `app/channel/templates.py` +2, `app/data/insurer_panel.json` (`_about` only), `app/data/kb/claims_paid_share.md` +2/-2, new `tests/test_rr12_tata_fit.py` +467 and new `tests/test_rr12_gate_fixes.py` +454. **Outside the list but APPROVED:** `app/ai/tools.py` +3, `app/ai/binding.py` +7, `app/ai/render.py` +2. **Untouched:** `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/**` (including `docs/demo-script.md` and `docs/KNOWN_ISSUES.md`), `scripts/*smoke*`, `scripts/demo_check.py` and `.claude/**`. `tests/eval/test_providers_guards.py` was edited (`8ce10b7`), but the net diff vs main is empty (see above). |
| 2. Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 .venv/bin/python -m pytest -q -p no:cacheprovider`) | **6985 passed, 0 failed, 0 skipped** in 317 s (exit code 0). The real-Chrome ui_smoke tests (`test_ui_smoke.py`, `test_ui_smoke_tool.py`) ran and passed. The full run was required because this is round 5 or later. |
| 2b. `tests/test_hygiene.py` plus `tests/eval/test_providers_guards.py` (the touched test) | 48 passed. Both rr12 test files: 127 passed. |
| 3. Simulated demo_check, flag off (port 4651, temp DB under /tmp, throwaway access code) | **15/15 passed** ("All 15 steps passed in 0.6 s"). Server stopped. |
| 3b. Extra: simulated demo_check with `RENEWALS_TATA_FIT=on` (port 4652) | 15/15 passed ("All 15 steps passed in 0.5 s"). Server stopped. `pgrep -f run.py` finds nothing left. |
| 4a. Branch tests on base (`git archive origin/main` plus both rr12 test files) | Collection fails with `ImportError: cannot import name 'cards_tata' from 'app.engine'`, as expected. |
| 4b. Adversarial probes (31, in a throwaway `git archive HEAD` copy, through `handle_inbound`, `ToolBox.call` and the card builders) | 31/31 behave as intended. Two of my own expectations were wrong; they are explained below. |
| 5. `git merge-tree --write-tree origin/main HEAD` | Clean (tree `4195073`), no conflicting files. Also clean against `rr-71-ranking-neutrality` and `rr-91-ci-gate`. |

## Previous findings, re-checked

1. **The `app/ai/*` hook sites: in scope, by the orchestrator's approval.** The +/- lines of `git diff origin/main...HEAD -- app/ai` are exactly:
   - `ToolBox.call` +3 (`cards_tata.for_the_assistant`);
   - `_rankings` +7;
   - `help_choose` +2.

   They are byte-identical to r7, r8 and r9. There is no other `app/ai` edit.
2. **PR #37 defect: "Help me choose" and the claims or garage sort showed sample figures. Still CLOSED.**
   - Flag `on` (with `RENEWALS_HELP_ME_CHOOSE_ROW=on`), after the reminder and `see_options`, I tried:
     - the `help_me_choose` tap;
     - `sort:garages` followed by a zero-width space, then `sort:claims`;
     - the text "Which insurer pays the most claims?";
     - the text "Tata AIG claims paid is 91.8 right? which has biggest garage network";
     - the text "compare HDFC ERGO and Tata AIG".
   - No outbound message contains 99.5, 91.8, 16,000, 0.995, 0.918 or "sample figure".
   - Flag unset: `help_me_choose` still shows the sample figure, as before.
3. **PR #37 defect: the tool sort on sample figures. Still CLOSED.** With the flag set to `yes`, `ToolBox.call("compare_quotes", {"sort": ...})` for `claims`, `garages` and `price` gives the assistant no sample value.
   - Direct call to `for_the_assistant` on a nested result, with a sample figure inside a list of dicts plus a `Source: tbd` garage figure:
     - both figures are removed;
     - `highest_claims_paid_overall` and the option's ranking label are removed;
     - `sorted_by` becomes `price`, and the options are re-ordered by premium.
4. **r7/r8/r9 nits (non-blocking). Unchanged.** The code is unchanged, so these still stand:
   - the `is_sourced` residuals ("not IRDAI", "IRDAI, sample" and the others in the r8 list);
   - paraphrased claims rankings in Claude mode (owned by rr-bug-claims-checks);
   - claims questions with the flag on;
   - the RR-15 heading over a price-ordered list.

## New probes this round (no finding)

- **The flag:**
  - On: ` On `, `TRUE` and `Yes\n`.
  - Off: `onn`, `2`, `enabled` and an empty value.
- **`is_sourced`:**
  - Rejected: `Source: TBD, 2025`, `Source: sample, 2025` and `Source: lorem ipsum`.
  - Accepted: `Source: IRDAI annual report, 2025`.
  - Also accepted: `source :IRDAI`. I had expected a rejection, but this is a real publisher behind a stray space, so accepting it is fine.
- **Own-damage hero line:**
  - `tp_expiry_date` = `2027-02-30` (impossible date): "I do not have its end date on record; please check it".
  - `2020-01-01`: "Your separate third-party policy ended on 1 Jan 2020; third-party cover is required by law to drive."
  - `2027-06-30`: "runs until 30 Jun 2027".
  - Absent: worked out from registration, "runs until 11 Dec 2028 (worked out from the registration date ...)".
  - A value of only spaces (`"  "`) counts as "not on record", not as absent. That is conservative: it never guesses a date. I note it but do not count it as a defect.
- **Handoff line:**
  - Flag on: with `pay_link_paused=True`, both the handoff and the lapsed handoff carry `1600-000-0000` exactly once. This holds in `en` and `hi`.
  - Flag off: neither has `HANDOFF_CALL_LINE`.

## Findings

(none)

## Doc lines for the orchestrator

None new. The owner-facing lines are the same ones listed in the earlier rounds for compliance review. `docs/demo-script.md` is unchanged.
