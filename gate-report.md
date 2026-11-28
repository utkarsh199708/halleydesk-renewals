GATE PASSED

# Cloud gate: RR-12 tata fit (`rr-12-tata-fit`), round 6 re-gate (report branch r7)

Commit gated: `a8db4b1` (origin/rr-12-tata-fit). Base: origin/main `1df5c7a`, which is also the merge base, so the branch is up to date with main and `git diff origin/main...HEAD` holds only RR-12's own changes.

**No fix commits since the round-6 gate.** The round-6 gate judged `bf4858c`. The only new commit is `a8db4b1`, a merge of origin/main. It touches none of RR-12's lines: for each of the 10 RR-12 files, the +/- lines of `git diff origin/main...HEAD` equal those of the round-6 diff (`19882b2...bf4858c`), byte for byte.

**Why the gate passes:** the only blocking finding (finding 1, the three `app/ai/*` hook sites) is closed by the orchestrator's recorded scope approval of 28 Nov 2026. The three sites on the branch are exactly the approved ones and the approved line counts (+3, +7, +2), unchanged since round 3. There is no other edit under `app/ai/`. Nits 2 to 4 are non-blocking, as the approval records. Every test, demo and merge check passed (see table).

Claude-mode demo_check and llm_smoke were **not** run here, because this VM has no Anthropic key. A separate local step runs them.

## Results

| Step | Result |
|---|---|
| 1. Diff stat vs origin/main | 10 files, +1332 / -5. On the writer's list: `app/engine/cards.py` (+14/-2, hooks in `prices_card`, `comparison_card`, `handoff_message`, `lapsed_handoff`), new `app/engine/cards_tata.py` (+491), `app/channel/templates.py` (+2, the `HANDOFF_CALL_LINE` constant), `app/data/insurer_panel.json` (`_about` only), `app/data/kb/claims_paid_share.md` (+1 sentence, EN and Hinglish), new `tests/test_rr12_tata_fit.py`, new `tests/test_rr12_gate_fixes.py`. Outside the list: `app/ai/tools.py` +3, `app/ai/binding.py` +7, `app/ai/render.py` +2, all three APPROVED by the orchestrator (in scope). `app/engine/registry.py` is not touched. No edit to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/**` (`docs/demo-script.md` and `docs/KNOWN_ISSUES.md` included), `scripts/*smoke*` or `scripts/demo_check.py`. Nothing new outside scope. |
| 2. Full no-key pytest | **5994 passed, 0 failed, 0 skipped** in 295 s (`env -u ANTHROPIC_API_KEY nice -n 10 .venv/bin/python -m pytest -q -p no:cacheprovider`). The real-Chrome ui_smoke tests (`test_ui_smoke.py`, `test_ui_smoke_tool.py`) ran and passed. The full run was required because this is round 5 or later. |
| 2b. `tests/test_hygiene.py` on its own | 35 passed. With both rr12 files: 151 passed. |
| 3. Simulated demo_check (port 4651, temp DB under /tmp, throwaway code), flag off | **15/15 passed** ("All 15 steps passed in 0.7 s"). Server stopped. |
| 3b. Extra: simulated demo_check with `RENEWALS_TATA_FIT=on` (port 4652) | 15/15 passed. Server stopped. No `run.py` process left. |
| 4a. New tests on base (`git archive origin/main` plus the two rr12 test files) | Collection fails with `ImportError: cannot import name 'cards_tata'`, as expected. |
| 4b. Base plus `cards_tata.py` and `templates.py` only (no hooks) | 34 failed, 82 passed: the hook sites (including the three `app/ai` ones) are what the tests check. Adding the hooks: 2 failed (the panel and KB wording tests, whose data files were not copied), 114 passed. Branch: all pass. |
| 4c. Flag off is byte-identical to main | Prices card, comparison card, handoff, lapsed handoff and Hindi handoff for a comprehensive and an own-damage renewal: the output on the branch and on origin/main is byte-identical (`cmp`, 50 lines). |
| 4d. Adversarial probes, engine and assistant paths | See below. |
| 5. `git merge-tree --write-tree origin/main HEAD` | Clean (tree `d729f99`), no conflicting files. Also clean against `rr-96-fewer-messages`, `rr-75-grievances`, `rr-74-hindi`, `rr-85-owner-self-service`, `rr-bug-claims-checks`, `rr-bug-sim-handoff`, `rr-bug-engine-optout`, `rr-bug-console-js`. `rr-80-premium-segment` (`app/v2/importer.py`) and `rr-bug-pay-tokens` (`app/channel/templates.py`, `app/main.py`) conflict, but they conflict the same way with origin/main itself, so RR-12 does not cause it. The `templates.py` conflict is at line 348, away from RR-12's line 86. |

## Previous findings, re-checked

1. **`app/ai/*` sites: CLOSED by the orchestrator's approval.** `git diff origin/main...HEAD -- app/ai` holds exactly `ToolBox.call` +3 (`cards_tata.for_the_assistant`), `_rankings` +7 (the claims/garage ranking problem when the flag is on and no holder exists) and `help_choose` +2 (the `service_figures_note` line). The +/- lines are byte-identical to the round-6 diff. There is no other `app/ai` edit. Treated as in scope, not a finding.
2. **Paraphrased claims rankings (nit, not caused by this change; non-blocking per the approval). Unchanged.** Stub-client `ClaudeAssistant`, no key: "HDFC ERGO is number one on claims paid." and "Tata AIG is the worst at paying claims." are sent as written, with the flag off and on. With the flag on, the direct forms "HDFC ERGO has the highest share of claims paid, 99.5%." and "SBI General has the largest garage network with 16,000 garages." are blocked and replaced by the grounded summary with the "no published claims-paid share" line. The regexes belong to rr-bug-claims-checks.
3. **`is_sourced` residual (nit; non-blocking per the approval). Unchanged.** `Source: not IRDAI`, `Source: IRDAI (unconfirmed)`, `Source: annual report` and `Source: Ｍock IRDAI` (full-width M) still return True. Through the engine with the flag on, a panel edited to `not IRDAI` or `IRDAI (unconfirmed)` still prints that source. `draft IRDAI`, `estimated IRDAI`, `sample IRDAI`, `IRDAI TBD`, `m o c k IRDAI`, `IRDAI​ mock` (zero-width space) and `IRDAI-style guess` are rejected. The shipped panel has no source, so this needs a person to edit the panel with a doubtful source.
4. **Claims questions with the flag on (nit; non-blocking). Unchanged, nothing false said.** Simulated assistant, flag on: "Which insurer has the best claims paid?" and "which one should I take?" get the "no published claims-paid share or garage count" line. "Is Tata AIG bad at paying claims?", "claim settlement ratio of HDFC ERGO?" and "how many garages does tata aig have?" get a price line. "who pays claims fastest?" and "which has the biggest garage network?" get "didn't follow". No reply shows 99.5 or "sample figure". With the flag off, the sample figure is still shown with its "(sample figure)" note, as before.

## Other probes (no finding)

- Flag parsing: `on`, ` ON `, `1`, `true`, `yes` are on. Empty, `off`, `0` are off. `maybe` and `onn` are off with a warning.
- `for_the_assistant` with the flag off returns the same object. With the flag on, a mixed result keeps a sourced garage figure and its "largest garage network" label, drops the unsourced claims figure, its overall ranking and its label, and adds the note.
- Prices card with the flag on: the four sections appear in order (What you pay, What is covered, What is not covered, How it compares), the option list stays under "What you pay", the CIS line uses the placeholder link, and there is no claims-paid figure, garage count or price factor. The own-damage card opens with the own-damage hero line. With no third-party end date on record, it says so and asks the owner to check.
- Handoff, lapsed handoff and Hindi handoff with the flag on end with the one fixed line "To talk now, call our 1600 number: 1600-000-0000. (Demo: placeholder number.)". With the flag off, none has it. Observation: in Hindi the fixed line stays in English, which matches "one fixed line".

## Findings

(none)

## Doc lines for the orchestrator to add

- KNOWN_ISSUES: "RR-12: with RENEWALS_TATA_FIT on, `cards_tata.is_sourced` accepts a publisher name with a doubting qualifier (for example 'not IRDAI', 'IRDAI (unconfirmed)'), a bare 'annual report' or 'public disclosure', and full-width letters. The shipped panel has no source. Anyone who loads a source into app/data/insurer_panel.json must use the publisher's plain name."
- KNOWN_ISSUES: "Claude mode, flag on or off: paraphrased claims rankings ('number one on claims paid', 'worst at paying claims') are not caught by the binding check (rr-bug-claims-checks owns it)."
- Compliance review, new owner-facing lines (flag on only): the four section headings; the covered/not-covered summary lines; the own-damage hero line with or without the TP date; the CIS line with the placeholder link; the 1600-number handoff line; the "no published claims-paid share or garage count" line; the added KB sentence "Figures without a source are samples." / "Bina source ke figures sample hain." (this sentence shows with the flag off too).
