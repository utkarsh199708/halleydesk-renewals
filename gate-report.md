GATE FAILED

# Cloud gate: RR-12 tata fit (`rr-12-tata-fit`), round 3

Head judged: `4d9d2cf` (origin/rr-12-tata-fit). Base: origin/rr-71-ranking-neutrality `f1c32a9` (it is the merge base, so the branch is up to date with its parent).
Diff: `git diff origin/rr-71-ranking-neutrality...HEAD` touches 10 files, +1263/-5.

**Why this fails:** one item blocks, and it is a scope decision, not a code defect. The branch still edits `app/ai/*`, which the writer's rules forbid, and nothing records that the orchestrator approved it (finding 1). Everything else passes. The merge conflicts from round 2 are gone and every product finding from round 2 is fixed. If the orchestrator approves the three `app/ai` hook sites listed below, I see no other blocking issue.

## Results

| Check | Result |
|---|---|
| 1. Files outside the writer's list | `app/ai/tools.py` (+3), `app/ai/binding.py` (+7, in `_rankings`), `app/ai/render.py` (+2, in `help_choose`). No approval recorded (finding 1). No edits to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/** (including docs/demo-script.md), scripts/*smoke*, scripts/demo_check.py, .claude/**, docs/KNOWN_ISSUES.md |
| 2. Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 pytest -q -p no:cacheprovider`) | 4316 collected, exit 0, no failures |
| 2b. tests/test_hygiene.py on its own (with test_ui_smoke.py) | 43 passed. The real-Chrome ui_smoke tests ran and passed in this VM |
| 2c. tests/test_rr12_tata_fit.py + tests/test_rr12_gate_fixes.py + test_hygiene.py | 109 passed |
| 3. Simulated demo_check, flag off (port 4651, temp DB, throwaway code) | 15/15 passed. Server stopped |
| 3b. (extra) Simulated demo_check with `RENEWALS_TATA_FIT=on` (port 4652) | 15/15 passed. Server stopped |
| 4a. New tests on the base (`git archive origin/rr-71-ranking-neutrality` + the branch's test files) | collection error (no `app.engine.cards_tata`), as expected |
| 4b. New tests on base + `cards_tata.py` + `templates.py` only (the hooks left out) | 33 failed / 41 passed. Every hook test fails without its hook: the four-section card, comparison filter, tool filter, binding ranking hook, help_choose line, TP-date and handoff tests |
| 4c. Adversarial probes, real engine/assistant path (stub SDK client for Claude mode) | see the findings re-check below. One non-blocking nit (finding 2) |
| 5. `git merge-tree --write-tree origin/main HEAD` | clean, no conflicts (round 2 conflicted in app/ai/binding.py) |
| 5b. merge-tree against origin/rr-bug-claims-checks, rr-bug-sim-handoff, rr-96, rr-75, rr-74, rr-85, rr-80, rr-bug-pay-tokens, rr-bug-engine-optout, rr-bug-console-js | all clean |
| 5c. Test merge of HEAD + origin/main + origin/rr-bug-claims-checks (local throwaway worktree, not pushed) | auto-merges binding.py. The rr12 tests and hygiene give 109 passed on the merged tree |
| Claude-mode demo_check and llm_smoke | **NOT run here** (no Anthropic key in this VM). A separate local step runs them |

## Re-check of the round-2 findings

1. **Out-of-scope `app/ai` edits / merge conflict.** The conflict part is **fixed**. Commit d7db8ea took back the round-2 `_unsourced` edit to binding.py and the round-2 render.py edit. merge-tree is now clean against main and rr-bug-claims-checks, and the tests pass on a three-way merge. The scope part is **not resolved**. The fix round put three new hooks into `app/ai`:
   - `app/ai/tools.py` `ToolBox.call`: `result = cards_tata.for_the_assistant(result, self.language)` (3 lines). This filters every tool result.
   - `app/ai/binding.py` `_rankings`: when the flag is on and no insurer holds the claims or garage place, the ranking is a problem (7 lines). binding.py belongs to rr-bug-claims-checks.
   - `app/ai/render.py` `help_choose`: appends `service_figures_note` (2 lines).
   Round 2 itself suggested the tools-side filter, but it said that "needs the same scope decision as finding 1". The commits and this branch record no such decision. → Still a finding (finding 1 below).
2. **Claude mode, flag on: a ranking from the sample figures was sent.** **Fixed.**
   - I reran the original probe through `ClaudeAssistant` with a stub client that always answers "I can't pick for you. HDFC ERGO pays the highest share of claims of all the insurers.". With the flag on it is not sent: it is retried, then the reply falls back to the simulated one with handoff_reason "failed the figure check twice". With the flag off it is sent unchanged, as before.
   - With the flag on, all 8 tools (get_renewal, get_quotes, compare_quotes, explain_price_change, explain_term, get_status, show_options, request_person) return no `99.5`, `91.8`, `sample figure`, `highest_claims_paid_overall` or `largest_network_overall`. So the model is never given the sample figures or the ranking read from them.
   - Also blocked with the flag on: "HDFC ERGO settles the most claims…", "Tata AIG has the lowest claims paid share…", "HDFC ERGO pays 99.5% of claims", "Tata AIG settles 91.8% of claims, the lowest here", "HDFC ERGO has the most cashless garages".
   - Paraphrases that pass, with the flag on and with it off alike: "SBI General pays more claims than ICICI Lombard", "HDFC ERGO is number one on claims paid", "HDFC ERGO is the top insurer for claim settlement", "Tata AIG is worst at paying claims". This is a gap in the binding regexes that was already there (flag off behaves the same). It cannot come from sample figures now, because the tools no longer carry them. Non-blocking: finding 2.
3. **`is_sourced` accepts placeholder names.** **Fixed for the names reported.** `n/a`, `-`, `sample figure`, `N.A.`, `Unknown`, `none`, `?`, blank and `sample` are all rejected. Still accepted: `not applicable`, `dummy`, `test`, `estimate`, `xx`, and a bare `Source: 2025`, which is read as a source named "2025". No panel entry has these values, so nothing leaks today. Nit: finding 3.
4. **Simulated claims question.** **Fixed for the reported question.** With the flag on, "Which insurer has the best claims paid?" and "which one should I take?" now include "I do not have a published claims-paid share or garage count for these insurers, so I can't compare them on that.". The Hinglish version is also correct. Other phrasings still get no such line, though nothing false is said: "what is the claim settlement ratio of HDFC ERGO?", "Tata AIG claims paid kitna hai?" and "is tata aig bad at paying claims?" get the price line, and the first also gets the KB note. Nit: finding 4.

## Findings

1. **(Blocking: orchestrator decision) The branch still edits `app/ai/*`, against the writer's "Do not touch app/ai/*" rule, and no approval is recorded.** The three hook sites, 12 lines in all, are listed above. One of them is in `app/ai/binding.py`, which rr-bug-claims-checks owns. Technically they are small and clean. merge-tree is clean against main and all wave-3 branches, and the merged tree passes the RR-12 tests. These hooks are the only way the tools-side fix that round 2 recommended can work. No code change is needed. The orchestrator should either (a) approve these three hook sites, after which this gate's other results stand and the branch can be treated as passed, or (b) reject them. In that case findings 2 and 4 of round 2 come back, since the filter cannot reach the assistant's tool results from the files this branch owns.
2. **(Nit, not caused by this change) The claims/garage ranking check misses paraphrases.** "X is number one on claims paid", "X is the top insurer for claim settlement", "X is worst at paying claims" and "A pays more claims than B" are sent in Claude mode whether the flag is on or off. With the flag on the tools hold no figure, so such a sentence would be the model's own claim, not a sample figure. The regexes belong to rr-bug-claims-checks. The local Claude-mode run should ask "Which insurer has the best claims paid?" and "Is Tata AIG bad at paying claims?" with `RENEWALS_TATA_FIT=on`.
3. **(Nit) `is_sourced` uses a blocklist.** `Source: not applicable, 2025`, `Source: dummy, 2025`, `Source: test, 2025`, `Source: estimate, 2025` and `Source: 2025` (a year where the name should be) all count as sourced. Nothing in the panel today. An allowlist of real publishers, or a rule that the name has at least one letter and is not a year, would close it.
4. **(Nit) With the flag on, only the "best claims paid" / "which one" phrasings get the "no published figure" line.** "what is the claim settlement ratio of HDFC ERGO?", "Tata AIG claims paid kitna hai?" and "is tata aig bad at paying claims?" get a price line instead. Nothing false is said.

## Notes for the orchestrator (doc lines / compliance)

- New owner-facing lines this round, for compliance review. They are in `app/engine/cards_tata.py` `NO_SOURCED_FIGURE` and appear only with `RENEWALS_TATA_FIT` on:
  - en: "I do not have a published claims-paid share or garage count for these insurers, so I can't compare them on that."
  - hinglish: "In insurers ke liye mere paas claims-paid share ya garage count ka koi published figure nahi hai, isliye main us par compare nahi kar sakti."
- The retry instruction added in binding.py goes to the model only, not to the owner: '"<words>" ranks insurers on claims paid or garages, and the tool results hold no claims-paid share or garage count with a named source. Leave it out.'
- The earlier lines (card headings and sections, OD hero, CIS lines, `HANDOFF_CALL_LINE` "To talk now, call our 1600 number: 1600-000-0000. (Demo: placeholder number.)") are unchanged from round 2. All are in `cards_tata.STRINGS` and `app/channel/templates.py`.
- The KB line "Figures without a source are samples." / "Bina source ke figures sample hain." in `app/data/kb/claims_paid_share.md` is not behind the flag: it shows with the flag off too. The file is in the writer's list, and docs/demo-script.md does not use it. The flag-off demo_check is 15/15.
- docs/demo-script.md is not changed.
- Possible KNOWN_ISSUES line, for the orchestrator to add (I did not touch the file): "With RENEWALS_TATA_FIT on, the binding check still lets paraphrased claims rankings through ('number one on claims paid', 'worst at paying claims'); figures are no longer in the tool results."
