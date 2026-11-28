GATE FAILED

# Cloud gate: RR-12 tata fit (`rr-12-tata-fit`), round 4

Head judged: `06b40e0` (origin/rr-12-tata-fit). Base: origin/rr-71-ranking-neutrality `f3a1a52`. It is the merge base, so the branch is up to date with its parent.
Diff: `git diff origin/rr-71-ranking-neutrality...HEAD` touches 10 files, +1275/-5.
Fix-round commits since round 3: `fbf59d3` (test first, `tests/test_rr12_gate_fixes.py` +10) and `47dcbc9` (`app/engine/cards_tata.py` +5/-3). Both files are on the writer's list. After them come merges of the parent only (`edd117f`, `06b40e0`). Nothing was added outside scope this round.

**Why this fails:** the same single item as round 3. It is a scope decision, not a code defect. The branch still edits `app/ai/*`, and nothing in this gate's brief records the orchestrator's approval (finding 1). Commit `47dcbc9` says the hooks "stay under the orchestrator's minimal-hook default". That is the writer's own reading. The gate cannot accept it in place of a recorded decision, because the brief says "Do not touch app/ai/*" in so many words. **Every other check passes.** If the orchestrator approves the three hook sites, treat this branch as passed, with findings 2-4 as nits.

## Results

| Check | Result |
|---|---|
| 1. Files outside the writer's list | `app/ai/tools.py` (+3), `app/ai/binding.py` (+7, in `_rankings`; rr-bug-claims-checks owns the file), `app/ai/render.py` (+2, in `help_choose`). These are unchanged since round 3 and still have no recorded approval (finding 1). There are no edits to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/** (docs/demo-script.md included), scripts/*smoke*, scripts/demo_check.py, .claude/** or docs/KNOWN_ISSUES.md. `app/engine/registry.py` is not touched |
| 2. Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 pytest -q -p no:cacheprovider`) | 4408 passed in 120.7 s, exit 0, no failures, no skips. The real-Chrome ui_smoke tests ran and passed in this VM |
| 2b. tests/test_hygiene.py on its own | 35 passed |
| 2c. tests/test_rr12_tata_fit.py + tests/test_rr12_gate_fixes.py + tests/test_hygiene.py | 119 passed |
| 3. Simulated demo_check, flag off (port 4651, temp DB, throwaway code) | All 15 steps passed |
| 3b. (extra) Simulated demo_check, `RENEWALS_TATA_FIT=on` (port 4652) | All 15 steps passed |
| 3c. Servers stopped | Yes. `run.py` re-execs as `python -m app`, so killing the launcher pid left both servers running. I found them by their env (PORT 4651/4652, BIND_HOST 127.0.0.1), stopped them, and checked that both ports are closed. Temp DB dirs were under /tmp |
| 4a. New tests on the base (`git archive origin/rr-71-ranking-neutrality` + the branch's two test files) | Collection error (no `app.engine.cards_tata`), as expected |
| 4b. Base + `cards_tata.py` + `templates.py` only (hooks left out) | 33 failed, 51 passed. Every hook-dependent test fails without its hook |
| 4c. Round-3 fix test against the pre-fix code (`47dcbc9~1`) | The 8 new `is_sourced` cases fail (not applicable, dummy, test, estimate, example, `2025`, `2025, 2025`, `12345`). They pass on HEAD |
| 4d. Adversarial probes (real assistant path with a stub SDK client; real engine `handle_inbound` path; `is_sourced` directly) | See the re-check below. Finding 3 is fixed for every name reported, and a residual blocklist gap remains (nit). Nothing false is sent with the panel as shipped |
| 5. `git merge-tree --write-tree origin/main HEAD` (main `2682059`) | Clean, no conflicts |
| 5b. merge-tree against origin/rr-bug-claims-checks, rr-bug-sim-handoff, rr-96-fewer-messages, rr-75-grievances, rr-74-hindi, rr-85-owner-self-service, rr-80-premium-segment, rr-bug-pay-tokens, rr-bug-engine-optout, rr-bug-console-js | All clean |
| Claude-mode demo_check and llm_smoke | **NOT run here** (this VM has no Anthropic key). A separate local step runs them |

The full suite was run although the fix touched only listed files. `cards_tata` is imported by `cards.py`, `tools.py`, `binding.py` and `templates.py`, so almost every test imports the changed module, and a parent merge (21 files) landed after round 3.

## Re-check of the round-3 findings

1. **`app/ai/*` edits without recorded approval: NOT RESOLVED (no code change expected).** The three hook sites are the same 12 lines as in round 3:
   - `app/ai/tools.py` `ToolBox.call`: `result = cards_tata.for_the_assistant(result, self.language)`
   - `app/ai/binding.py` `_rankings`: with the flag on and no holder, a claims or garage ranking is a problem
   - `app/ai/render.py` `help_choose`: appends `service_figures_note`

   I reproduced the round-3 probe: the stub model answers "I can't pick for you. HDFC ERGO pays the highest share of claims of all the insurers.". With the flag on it is not sent (handoff_reason "the assistant's answer failed the figure check twice"). With the flag off it is sent unchanged. "HDFC ERGO settles the most claims of these insurers." behaves the same way. The hooks still work, and they are still outside the writer's list.
2. **Paraphrased claims rankings pass: UNCHANGED (nit, rr-bug-claims-checks' regexes).** I reproduced it with the flag on and with it off. The following are all still sent:
   - "HDFC ERGO is number one on claims paid."
   - "HDFC ERGO is the top insurer for claim settlement."
   - "Tata AIG is worst at paying claims."
   - "SBI General pays more claims than ICICI Lombard."
   - New this round: "Tata AIG ranks last for claims paid."

   "Tata AIG has the lowest claims paid share here." and "HDFC ERGO has the best claim settlement record." are blocked with the flag on and with it off. With the flag on, the tools carry no figure. So a sentence that gets through is the model's own claim, not a leaked sample figure.
3. **`is_sourced` blocklist: FIXED for every name reported; a gap remains (nit).** All of the following now count as not sourced:
   - `Source: not applicable, 2025`, `dummy`, `test`, `estimate`, `example`
   - `Source: 2025`, `Source: 2025, 2025`, `Source: 12345`
   - `SOURCE: dummy, 2025`, `Source:  Dummy , 2025`, `Source: dummy.`, `Source: -, -`

   `IRDAI`, `IRDAI annual report` and `insurer public disclosure 2025` still count as sourced. It is still a blocklist, though. These are accepted as sourced:
   - `Source: sample figures, 2025`, `Source: unknown source, 2025`, `Source: placeholder data, 2025`, `Source: not available yet, 2025`
   - `Source: n/a 2025` and `Source: TBD 2025` (no comma before the year)
   - `Source: x, 2025`, `Source: FY2025`, `Source: Q3, 2025`

   Through the real engine path I used a scratch copy with the panel edited: SBI General `sample figures`, HDFC ERGO `n/a 2025`, Tata AIG `Unknown source`, all as_of 2025-03-31. With the flag on, the policy-details card printed "HDFC ERGO 99.5% (Source: n/a 2025, 2025); SBI General 97.1% (Source: sample figures, 2025)", and the assistant's compare reply printed Tata AIG's 91.8%. The panel as shipped has no such values (all sources are null), so nothing leaks today. A source name that only becomes real when someone edits the panel is low risk.
4. **"No published figure" line only on two phrasings: UNCHANGED (nit).**
   - With the flag on, "Which insurer has the best claims paid?" and "which one should I take?" get the `NO_SOURCED_FIGURE` line and no sample figure.
   - "what is the claim settlement ratio of HDFC ERGO?", "Tata AIG claims paid kitna hai?" and "is tata aig bad at paying claims?" get a price line instead. The first also gets the KB note.
   - "which insurer has most cashless garages?" and "sabse accha claim settlement kiska hai?" get the "didn't follow" line.
   - None of these shows `99.5`, `91.8` or "sample figure" with the flag on. Nothing false is said.

## Findings

1. **(Blocking: orchestrator decision; carried from round 3) The branch edits `app/ai/*` against the writer's "Do not touch app/ai/*" rule, and no approval is recorded.** The three hook sites (12 lines) are listed above. One is in `app/ai/binding.py`, which rr-bug-claims-checks owns. They are small and clean, merge-tree is clean against main and every wave-3 branch, and they are the only way the tools-side filter can reach the assistant. No code change is needed. The orchestrator has two options:
   - (a) Approve the three sites. Then this gate's other results stand and the branch passes.
   - (b) Reject them. Then round-2 findings 2 and 4 come back.

   The writer's commit `47dcbc9` cites an "orchestrator's minimal-hook default". If that default exists, record it, and the gate will treat this as approved.
2. **(Nit, not caused by this change) Paraphrased claims or garage rankings are sent in Claude mode with the flag on or off.** Examples: "number one on claims paid", "top insurer for claim settlement", "worst at paying claims", "pays more claims than", "ranks last for claims paid". The regexes belong to rr-bug-claims-checks. With the flag on, the tools hold no figure. The local Claude-mode run should ask "Which insurer has the best claims paid?" and "Is Tata AIG bad at paying claims?" with `RENEWALS_TATA_FIT=on`.
3. **(Nit, residual) `is_sourced` is still a blocklist.**
   - Accepted: `sample figures` (plural), `unknown source`, `placeholder data`, `not available yet`, and `n/a 2025` / `TBD 2025` with no comma.
   - When the panel is edited to one of these, the card prints them as "Source: …".
   - Nothing in the panel today.
   - To close it: an allowlist of publishers (for example IRDAI, GI Council, an insurer's public disclosure), or reject any name that contains a placeholder word as a whole word.
4. **(Nit, unchanged) With the flag on, only the "best claims paid" / "which one" phrasings get the "no published figure" line.** Other claims questions get a price line or "didn't follow". Nothing false is said.

## Notes for the orchestrator (doc lines / compliance)

- No new owner-facing lines this round. The fix only extends `PLACEHOLDER_SOURCES` and the letter rule in `is_sourced`.
- The owner-facing lines under compliance review are unchanged from round 3. All appear only with `RENEWALS_TATA_FIT` on:
  - `cards_tata.STRINGS`: the four-section card headings, OD-only hero with the TP date, and CIS placeholder lines.
  - `cards_tata.NO_SOURCED_FIGURE`, en: "I do not have a published claims-paid share or garage count for these insurers, so I can't compare them on that."
  - `cards_tata.NO_SOURCED_FIGURE`, hinglish: "In insurers ke liye mere paas claims-paid share ya garage count ka koi published figure nahi hai, isliye main us par compare nahi kar sakti."
  - `app/channel/templates.py` `HANDOFF_CALL_LINE`: "To talk now, call our 1600 number: 1600-000-0000. (Demo: placeholder number.)"
- One KB line is not behind the flag: "Figures without a source are samples." / "Bina source ke figures sample hain." in `app/data/kb/claims_paid_share.md`. The flag-off demo_check is 15/15.
- docs/demo-script.md is not changed.
- Side observation, not RR-12 code: in the simulated compare reply, `app/ai/render.py` prints one source label after both insurers' figures ("…Tata AIG: claims paid 91.8%, 5,000 garages (Source: n/a 2025, 2025)"). Once sourced figures with different sources are loaded, that reads as if one source covers both. It is worth a check when real figures go in.
- Possible KNOWN_ISSUES lines, for the orchestrator to add (I did not touch the file):
  - "With RENEWALS_TATA_FIT on, the binding check still lets paraphrased claims rankings through ('number one on claims paid', 'worst at paying claims'). Figures are no longer in the tool results."
  - "is_sourced rejects listed placeholder source names only. A panel source like 'sample figures' or 'TBD 2025' would print as a source."
