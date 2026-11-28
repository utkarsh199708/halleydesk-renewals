GATE FAILED

# Cloud gate: RR-12 tata fit (`rr-12-tata-fit`), round 6

Commit gated: `bf4858c` (origin/rr-12-tata-fit). Base: origin/main `19882b2`, which is also the merge base, so the branch is up to date with main. rr-71 has merged into main, so `git diff origin/main...HEAD` now holds only RR-12's own changes.

Fix commits since round 5: `b88e775` (tests first) and `c287eaf` (code). After them comes merge `bf4858c` of origin/main, which changes no RR-12 file.

**Why the gate fails:** only finding 1, the orchestrator decision carried from rounds 3 to 5. The brief again records no approval for the three `app/ai/*` sites. Nothing else blocks. Every test, demo and merge check passed. If the orchestrator confirms option (a), the branch passes as it stands, with no code change.

Claude-mode demo_check and llm_smoke were **not** run here, because this VM has no Anthropic key. A separate local step runs them.

## Results

| Step | Result |
|---|---|
| 1. Diff stat vs origin/main | 10 files. 7 are on the writer's list: `cards.py`, new `cards_tata.py`, `templates.py` (+2, handoff line), `insurer_panel.json` (`_about` only), `kb/claims_paid_share.md`, new `tests/test_rr12_tata_fit.py`, new `tests/test_rr12_gate_fixes.py`. 3 are outside it: `app/ai/tools.py` +3, `app/ai/binding.py` +7, `app/ai/render.py` +2 (finding 1). These three are unchanged since round 3. No edit to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/**` (`docs/demo-script.md` included), `scripts/*smoke*`, `scripts/demo_check.py` or `docs/KNOWN_ISSUES.md`. The round-6 fix (`c287eaf`) touched only `cards_tata.py` and the panel `_about`, both on the list. Nothing outside scope was added this round. |
| 2. Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 .venv/bin/python -m pytest -q -p no:cacheprovider`) | **5206 passed, 0 failed, 0 skipped** in 178 s. The real-Chrome ui_smoke tests ran and passed. The full run was required because this is round 6. |
| 2b. `tests/test_hygiene.py` on its own, plus both rr12 files | 151 passed |
| 3. Simulated demo_check (port 4651, temp DB, throwaway code), flag unset | **15/15 passed**. Server stopped. |
| 3b. Extra check: simulated demo_check with `RENEWALS_TATA_FIT=on` (port 4652) | 15/15 passed. Server stopped. |
| 4a. New tests on base (`git archive origin/main` plus the two rr12 test files) | Both fail at collection with `ImportError: cannot import name 'cards_tata'`, as expected. |
| 4b. Round-5 tests on the pre-fix code (HEAD tree with `cards_tata.py` and the panel taken from `c287eaf^`) | 19 failed and 69 passed. All 18 new `is_sourced` cases fail, and so does the engine test `test_a_non_source_on_the_panel_is_not_printed_through_the_engine`. All of them pass on the branch. |
| 4c. Adversarial probes (engine path and stub-client Claude path, no key) | See the re-checked findings and finding 3 below. |
| 5. `git merge-tree --write-tree origin/main HEAD` | Clean (tree `eafef4a`), no conflicting files. Also clean against `rr-96-fewer-messages`, `rr-75-grievances`, `rr-74-hindi`, `rr-85-owner-self-service`, `rr-80-premium-segment`, `rr-bug-claims-checks`, `rr-bug-sim-handoff`, `rr-bug-pay-tokens`, `rr-bug-engine-optout` (and its `claude/` branch), `rr-bug-console-js` and `rr-71-ranking-neutrality`. |

## Round-5 findings, re-checked

1. **`app/ai/*` sites. Still open: the orchestrator must decide.** The three sites are byte-for-byte the same as in rounds 3 to 5: `tools.py` `ToolBox.call` +3, `binding.py` `_rankings` +7, `render.py` `help_choose` +2. Merge-tree is clean against main and every wave-3 branch. `c287eaf` restates the writer's reliance on the orchestrator default for minimal hooks.
2. **Paraphrased claims rankings (nit, not caused by this change). Unchanged, as expected.** I re-ran the six phrasings through `ClaudeAssistant` with a stub client and no key, flag off and on. All 12 drafts are still sent as written. The regexes belong to rr-bug-claims-checks. With the flag on, the tools still hold no figure. The local Claude-mode run should still ask "Which insurer has the best claims paid?" and "Is Tata AIG bad at paying claims?" with `RENEWALS_TATA_FIT=on`.
3. **`is_sourced` word list (nit). Fixed as asked.**
   - All 15 listed non-sources are now rejected: `to be confirmed`, `pending`, `mock data`, `illustrative`, `hypothetical`, `made up`, `our guess`, `lorem ipsum`, `T.B.D.`, `source`, `data`, `figure`, `x`, `FY2025`, `Q3`.
   - `T.B.D.` now reads as `tbd`.
   - Through the engine with the flag on, a panel edited to `mock data` or `to be confirmed` prints neither the source nor the figure.
   - `is_sourced` now also requires a publisher from an allowlist: IRDAI, the GI Council, a public disclosure or an annual report.
   - A smaller residual remains; see new finding 3.
4. **Claims questions with the flag on (nit). Unchanged, nothing false said.** Flag on, simulated assistant:
   - "best claims paid" and "which one" get the "no published claims-paid share" line.
   - "Is Tata AIG bad at paying claims?", "claim settlement ratio of HDFC ERGO?" and "how many garages does tata aig have?" get a price line. The second also gets the KB definition, which now ends "Figures without a source are samples."
   - "who pays claims fastest?" gets "didn't follow".
   - None of these replies shows 99.5 or "sample figure".

## Findings

1. **(Blocking: orchestrator decision; carried from rounds 3 to 5) The branch edits `app/ai/*` against the writer's "Do not touch app/ai/*" rule, and this gate's brief records no approval.**
   - The sites: `app/ai/tools.py` `ToolBox.call` (+3), `app/ai/binding.py` `_rankings` (+7; rr-bug-claims-checks owns the file), `app/ai/render.py` `help_choose` (+2).
   - They are small, clean and unchanged, and merge-tree is clean against every branch listed above. They are the only way the tools-side filter can reach the assistant.
   - No code change is needed. The orchestrator has two options:
     - (a) Confirm the default quoted in `14541ea` ("a minimal edit to a file outside your list (a pinned-list test, a one-line hook), you may make it and must list it in your report"), or approve the three sites. The branch then passes with the results above.
     - (b) Reject the sites. Round-2 findings 2 and 4 then come back.
2. **(Nit, not caused by this change) Paraphrased claims rankings are sent in Claude mode with the flag on or off.** Examples: "number one on claims paid", "top insurer for claim settlement", "worst at paying claims", "pays more claims than", "ranks last for claims paid", "settles fewer claims than the others". This is the same as round 5 and belongs to rr-bug-claims-checks. Run the local Claude-mode check described above.
3. **(Nit, residual; smaller than round 5) `is_sourced` accepts a publisher name that carries a doubting qualifier, a bare document type, and full-width letters.**
   - Each of these returns True:
     - `Source: not IRDAI`
     - `Source: IRDAI (unconfirmed)`
     - `Source: unverified IRDAI figure`
     - `Source: approx. per IRDAI annual report`
     - `Source: annual report` and `Source: public disclosure` (neither says whose)
     - `Source: Ｍock IRDAI` (full-width M; there is no NFKC normalisation, while `M.O.C.K. IRDAI` is caught)
   - Through the engine with the flag on, a panel edited to `not IRDAI`, `IRDAI (unconfirmed)` or `annual report` prints, for example, "HDFC ERGO 99.5% (Source: not IRDAI, 2025)" in both the prices card and the comparison card.
   - The risk is low. It needs a person to edit `app/data/insurer_panel.json` with a doubtful source, and every source in the shipped panel is null.
   - These are correctly rejected: `IRDAI annual report, 2025 (sample)`, `IRDAI, sample`, `IRDAI​ mock`, `S A M P L E IRDAI`, `IRDAI-style guess`, and the made-up `IRDAIish blog`.
   - `Insurance Information Bureau`, a real publisher, is rejected. That is a conservative miss and acceptable.
   - The suffix case is not reachable, because `pricing.py` builds the year from `str(as_of)[:4]`.
4. **(Nit, unchanged) With the flag on, only the "best claims paid" and "which one" phrasings get the "no published figure" line.** Other claims questions get a price line or "didn't follow". Nothing false is said.

## Compliance and doc lines for the orchestrator

- The round-6 fix adds no new owner-facing line. The only new text is the developer `_about` note in `app/data/insurer_panel.json`. The owner-facing lines listed in earlier rounds are unchanged, including `HANDOFF_CALL_LINE` ("To talk now, call our 1600 number: 1600-000-0000. (Demo: placeholder number.)"), the KB sentence "Figures without a source are samples." / "Bina source ke figures sample hain." and `NO_SOURCED_FIGURE`.
- Suggested KNOWN_ISSUES lines (the orchestrator adds these; this gate did not touch the file):
  - "RR-12: with RENEWALS_TATA_FIT on, a panel figure is shown only when its source names IRDAI, the GI Council, a public disclosure or an annual report and holds no placeholder word. This is a word check, not a check of the publication. Whoever loads a source must check it."
  - "Paraphrased claims rankings ('number one on claims paid', 'pays more claims than') are not caught by the binding check in Claude mode (rr-bug-claims-checks)."
- Not run here: Claude-mode demo_check and llm_smoke (no key in this VM; the separate local step covers them).
