GATE FAILED

# Cloud gate: RR-12 tata fit (`rr-12-tata-fit`), round 5

Head judged: `f5dccd7` (origin/rr-12-tata-fit). The parent branch rr-71-ranking-neutrality is now merged into main (PR #26). The branch has merged origin/main (`78f40b5`), and that commit is the merge base. So `git diff origin/main...HEAD` is exactly the RR-12 change: 10 files, +1288/-5. The branch is 0 commits behind main.

Fix-round commits since round 4:
- `18bb376`, test first: `tests/test_rr12_gate_fixes.py` +13/-1 and `tests/test_rr12_tata_fit.py` +3/-3. The second edit swaps the writer's own sourced-label fixture "published annual report (sample)" for "IRDAI annual report".
- `14541ea`: `app/engine/cards_tata.py` +8/-6. `is_sourced` now rejects any name that holds a placeholder word as a whole word.

After those comes a merge of origin/main only (`f5dccd7`, 39 files from other merged PRs, nothing under `app/ai`). Every file the fix commits touched is on the writer's list. **Nothing was added outside scope this round.**

**Why this fails:** the same single item as rounds 3 and 4. It is a scope decision, not a code defect: the branch still edits `app/ai/*`, and this gate's brief records no approval (finding 1).

Commit `14541ea` now quotes the default it relies on, word for word: "If a fix needs a minimal edit to a file outside your list (a pinned-list test, a one-line hook), you may make it and must list it in your report". The writer says this came from the gate messages of rounds 3 and 4. That text is not in this gate's brief, and I could not find it in the repo, so the gate cannot confirm it. **Every other check passes.**

If the orchestrator confirms that default, or approves the three sites, treat this branch as **passed**, with findings 2-4 as nits. The writer has nothing left to do.

## Results

| Check | Result |
|---|---|
| 1. Files outside the writer's list | `app/ai/tools.py` (+3), `app/ai/binding.py` (+7, in `_rankings`; rr-bug-claims-checks owns the file), `app/ai/render.py` (+2, in `help_choose`). These are byte-identical to rounds 3 and 4 (`git diff 06b40e0 HEAD -- app/ai` is empty), and approval is still not recorded (finding 1). `cards.py` also has the two handoff hooks (`handoff_message`, `lapsed_handoff`) outside the price-card section. Earlier gates accepted those, they are unchanged, and they are needed for item 4. There are no edits to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/** (docs/demo-script.md included), scripts/*smoke*, scripts/demo_check.py, .claude/** or docs/KNOWN_ISSUES.md. `app/engine/registry.py` is not touched |
| 2. Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 .venv/bin/python -m pytest -q -p no:cacheprovider`) | **4802 passed** in 168.4 s, exit 0, no failures, no skips. The real-Chrome ui_smoke tests ran and passed in this VM. The brief did not require the full run this round. I ran it because a 39-file main merge landed after round 4 and `cards_tata` is imported by `cards.py`, `tools.py`, `binding.py` and `templates.py` |
| 2b. tests/test_hygiene.py on its own | 35 passed |
| 2c. tests/test_rr12_tata_fit.py + tests/test_rr12_gate_fixes.py | 95 passed (round 4: 84; +11 new `is_sourced` cases) |
| 3. Simulated demo_check, flag off (port 4651, temp DB under /tmp, throwaway code) | All 15 steps passed |
| 3b. (extra) Simulated demo_check, `RENEWALS_TATA_FIT=on` (port 4652) | All 15 steps passed |
| 3c. Servers stopped | Yes. `run.py` re-execs, so I found both processes per port by their env (`RENEWALS_PORT`), killed them, and checked that 4651 and 4652 are closed. I removed the temp DB dirs |
| 4a. New tests on the base (`git archive origin/main` + the branch's two test files) | Collection error (no `app.engine.cards_tata`), as expected |
| 4b. Round-4 fix tests against the pre-fix code (`18bb376`, which is the test-first commit) | 9 failed, 86 passed. The 9 new "not a source" cases fail: `published annual report (sample)`, `sample figures`, `unknown source`, `placeholder data`, `not available yet`, `n/a 2025`, `TBD 2025`, `test data`, `demo panel`. All pass on HEAD |
| 4c. Adversarial probes (about 50 names through `is_sourced` directly; a panel-edited scratch copy through the real engine `handle_inbound`; a stub-SDK `ClaudeAssistant` through the real assistant path, flag on and off) | See the re-check below |
| 5. `git merge-tree --write-tree origin/main HEAD` (main `78f40b5`) | Clean, no conflicts |
| 5b. merge-tree against origin/rr-bug-claims-checks, rr-bug-sim-handoff, rr-96-fewer-messages, rr-75-grievances, rr-74-hindi, rr-85-owner-self-service, rr-80-premium-segment, rr-bug-pay-tokens, rr-bug-engine-optout, rr-bug-console-js | All clean |
| Claude-mode demo_check and llm_smoke | **NOT run here** (this VM has no Anthropic key). A separate local step runs them |

## Re-check of the round-4 findings

1. **`app/ai/*` edits without recorded approval: NOT RESOLVED. No code change is expected; this needs the orchestrator's decision.** The three sites are unchanged, 12 lines in all:
   - `app/ai/tools.py` `ToolBox.call`
   - `app/ai/binding.py` `_rankings`
   - `app/ai/render.py` `help_choose`

   I re-ran the round-3/4 probe, where the stub model answers "I can't pick for you. HDFC ERGO pays the highest share of claims of all the insurers.":
   - With the flag on, it is not sent. The handoff reason is "the assistant's answer failed the figure check twice".
   - With the flag off, it is sent unchanged.
   - "HDFC ERGO settles the most claims of these insurers." behaves the same way.

   The hooks still work. What is new this round is that the writer has written down the default it relies on (see above). Only the orchestrator can confirm it.
2. **Paraphrased claims rankings pass: UNCHANGED (nit; the regexes belong to rr-bug-claims-checks).** Through the stub-SDK path, these are still sent as written, with the flag on and with it off:
   - "HDFC ERGO is number one on claims paid."
   - "HDFC ERGO is the top insurer for claim settlement."
   - "Tata AIG is worst at paying claims."
   - "SBI General pays more claims than ICICI Lombard."
   - "Tata AIG ranks last for claims paid."
   - New this round: "Tata AIG settles fewer claims than the others."

   These are held, flag on or off:
   - "Tata AIG has the lowest claims paid share here."
   - "HDFC ERGO has the best claim settlement record."
   - "HDFC ERGO has the biggest cashless garage network."
   - "HDFC ERGO ka claim settlement sabse accha hai."

   With the flag on, the tool results carry no figure, so a sentence that gets through is the model's own claim, not a leaked sample figure.
3. **`is_sourced` blocklist: FIXED, using the round-4 finding's own suggested closure** (reject any name that holds a placeholder word as a whole word).
   - All six names reported in round 4 are now not sourced: `sample figures`, `unknown source`, `placeholder data`, `not available yet`, `n/a 2025`, `TBD 2025`. So are `sample-figures`, `Sample_data`, `SAMPLE`, `N/A`, `n.a.`, `internal estimate`, `?`, and a full-width `ｓａｍｐｌｅ`.
   - Real names still count as sourced: `IRDAI`, `IRDAI annual report`, `GI Council`, `Tata AIG public disclosure`, `insurer public disclosure 2025`. Words that only contain a placeholder word do too: `Contest Insurance Review`, `Protest Insurance`, `Demographic survey`, `Tested Insurer Index`.
   - Engine path, using a scratch copy with the panel edited (as_of 2025-03-31):
     - Edits: SBI General `sample figures`, HDFC ERGO `n/a 2025`, Tata AIG `Unknown source`, ICICI Lombard `to be confirmed`, Bajaj Allianz `mock data`.
     - Flag on: across the policy-details card, "which one should I take?", a compare and an add-insurer turn, none of `99.5`, `91.8`, `97.1`, `sample figures`, `n/a 2025` or `Unknown source` appears. In round 4, the same edit printed "HDFC ERGO 99.5% (Source: n/a 2025, 2025)" and Tata AIG's 91.8%.
     - Flag off: the base behaviour is unchanged.

   It is still a word list, not a publisher allowlist, so a small residual remains (finding 3 below).
4. **"No published figure" line only on some phrasings: UNCHANGED (nit).** With the flag on:
   - "Which insurer has the best claims paid?", "which one should I take?" and "kaunsa lena chahiye?" get the `NO_SOURCED_FIGURE` line.
   - "Is Tata AIG bad at paying claims?", "what is the claim settlement ratio of HDFC ERGO?" and "Tata AIG claims paid kitna hai?" get a price line.
   - "which insurer has most cashless garages?", "sabse accha claim settlement kiska hai?" and "which insurer pays claims fastest?" get "didn't follow".

   None of the 10 questions shows `99.5`, `91.8` or "sample figure" with the flag on. Nothing false is said.

## Findings

1. **(Blocking: orchestrator decision; carried from rounds 3 and 4) The branch edits `app/ai/*` against the writer's "Do not touch app/ai/*" rule, and this gate's brief records no approval.**
   - The sites: `app/ai/tools.py` `ToolBox.call` (+3), `app/ai/binding.py` `_rankings` (+7; rr-bug-claims-checks owns the file), `app/ai/render.py` `help_choose` (+2).
   - They are small and clean, unchanged since round 3, and merge-tree is clean against main and every wave-3 branch. They are the only way the tools-side filter can reach the assistant.
   - Commit `14541ea` quotes the orchestrator default the writer relies on: "If a fix needs a minimal edit to a file outside your list (a pinned-list test, a one-line hook), you may make it and must list it in your report". The writer has listed the sites, as that default asks.

   No code change is needed. The orchestrator has two options:
   - (a) Confirm that default, or approve the three sites. Then the branch passes with this report's other results as they stand.
   - (b) Reject the sites. Then round-2 findings 2 and 4 come back.
2. **(Nit, not caused by this change) Paraphrased claims rankings are sent in Claude mode with the flag on or off.** Examples: "number one on claims paid", "top insurer for claim settlement", "worst at paying claims", "pays more claims than", "ranks last for claims paid", "settles fewer claims than the others".
   - The regexes belong to rr-bug-claims-checks.
   - With the flag on, the tools hold no figure.
   - The local Claude-mode run should ask "Which insurer has the best claims paid?" and "Is Tata AIG bad at paying claims?" with `RENEWALS_TATA_FIT=on`.
3. **(Nit, residual; much smaller than round 4) `is_sourced` is a word list, not a publisher allowlist.**
   - Still accepted as sources: `to be confirmed`, `pending`, `mock data`, `illustrative`, `hypothetical`, `made up`, `our guess`, `lorem ipsum`, `T.B.D.`, `source`, `data`, `figure`, `x`, `FY2025`, `Q3`.
   - `T.B.D.` becomes "t b d" and so misses `tbd`, although `n.a.` is caught.
   - Through the engine with the flag on, a panel edited to `mock data` or `to be confirmed` prints "Bajaj Allianz 4,000 (Source: mock data, 2025)" and "ICICI Lombard 5,600 (Source: to be confirmed, 2025)".
   - Nothing in the shipped panel triggers this, since all sources are null.
   - The risk is low: it needs a person to edit the panel with a non-source.
4. **(Nit, unchanged) With the flag on, only the "best claims paid" and "which one" phrasings get the "no published figure" line.** Other claims questions get a price line or "didn't follow". Nothing false is said.

## Notes for the orchestrator (doc lines / compliance)

- **No new owner-facing lines this round.** The fix changes only `PLACEHOLDER_SOURCES` and the whole-word match in `is_sourced`.
- The owner-facing lines under compliance review are unchanged from round 3. All appear only with `RENEWALS_TATA_FIT` on:
  - `cards_tata.STRINGS`: the four-section card headings, the OD-only hero with the TP date, and the CIS placeholder lines.
  - `cards_tata.NO_SOURCED_FIGURE`, en: "I do not have a published claims-paid share or garage count for these insurers, so I can't compare them on that."
  - `cards_tata.NO_SOURCED_FIGURE`, hinglish: "In insurers ke liye mere paas claims-paid share ya garage count ka koi published figure nahi hai, isliye main us par compare nahi kar sakti."
  - `app/channel/templates.py` `HANDOFF_CALL_LINE`: "To talk now, call our 1600 number: 1600-000-0000. (Demo: placeholder number.)"
- One KB line is not behind the flag: "Figures without a source are samples." / "Bina source ke figures sample hain." in `app/data/kb/claims_paid_share.md`. The flag-off demo_check is 15/15.
- docs/demo-script.md is not changed.
- The parent branch rr-71 is merged into main, so when RR-12's PR is opened it should target main directly.
- Possible KNOWN_ISSUES lines, for the orchestrator to add (I did not touch the file):
  - "With RENEWALS_TATA_FIT on, the binding check still lets paraphrased claims rankings through ('number one on claims paid', 'worst at paying claims'). Figures are no longer in the tool results."
  - "is_sourced rejects source names that hold a placeholder word (sample, unknown, n/a, TBD, test, demo, ...). A panel source like 'mock data' or 'to be confirmed' would still print as a source."
