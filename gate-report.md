GATE FAILED

RR-10 `rr-10-known-issues`, gate round 4. Checked head c9d9eb0 against origin/main 8d18e60 (merge base c45c29d). Cloud VM, no key.

## Results

| Check | Result |
|---|---|
| Previous findings list | Empty in the gate prompt. I re-ran the round-3 finding the writer fixed in a7db513/c9d9eb0 (a claims question that reports an event must bring in a person, FR-24). All 6 `CLAIM_WITH_AN_EVENT` cases now hand over with `HANDOFF_CLAIM`, and the claim-on-record case gives the claim-on-record reply. Fixed for those wordings. |
| Diff scope (`git diff origin/main...HEAD --stat`) | `app/ai/simulated.py`, `tests/test_rr10_simulated_plain.py`, `tests/test_rr10_payment_handoff.py`, `tests/golden/offscript_trust.json`. The golden edit removes `model_only: [must_mention]` from the "kya mera NCB chala gaya?" case, so the simulated assistant must now also mention 20%. That is stricter, not weaker, and allowed as a test pinning the old behaviour. Nothing touched in tests/test_hygiene.py, tests/hygiene_hashes.json, docs/demo-script.md, docs/KNOWN_ISSUES.md, scripts/*smoke*, scripts/demo_check.py. Nothing written outside scope. |
| Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 .venv/bin/python -m pytest -q -p no:cacheprovider`) | **6902 passed**, 0 failed, 0 skipped (226 s). The real-Chrome ui_smoke tests ran and passed. |
| tests/test_hygiene.py on its own | 35 passed |
| Simulated demo_check (port 4651, temp DB, throwaway access code) | **15/15 passed**. Server stopped afterwards. |
| New tests on base (`git archive origin/main` copy with the two new test files) | 31 failed, 14 passed. On the branch: 45 passed. The 14 that pass on base are the payment regression test (already fixed on main, as stated) and the guard cases that should behave the same on both (unclear text, out of scope, not-the-policy-end, event with no claims question). |
| Adversarial probes (HTTP path, simulated, price card shown) | 26 probes. 7 event wordings miss the new rule; 3 other observations. See findings. |
| Merge readiness (`git merge-tree --write-tree origin/main HEAD`) | Clean, no conflicts. origin/main has moved 8d18e60 past the merge base; a plain merge is needed. |
| Claude-mode demo_check and llm_smoke | NOT run here (no key in this VM; `HALLEY_ANTHROPIC_API_KEY` is not set). The orchestrator's local key step runs them. |

## Findings

1. **should-fix: a claims question that reports damage in words outside `CLAIM_EVENT` loses the handoff it got on main (FR-24, PRD 4.8).** The fix is a word list, and common ways of describing damage are missing. Each probe below, sent on the price card, got `render.a_person_can_answer`, counted as understood, with `handled_by = assistant` and no `handoff_raised`:
   - "A tree fell on my car, how do I claim?"
   - "how do I claim for a broken windshield"
   - "The windscreen cracked, how do I claim?"
   - "how do I claim, my bumper got smashed"
   - "My car was vandalised, how do I claim"
   - "my car got hit, how do I claim"
   - "how do I claim, I had a mishap on the highway"

   **Regression compared with main:** sending "A tree fell on my car, how do I claim?" then "My car was vandalised, how do I claim" gives `handled_by=operator` on origin/main ("the assistant did not understand twice in a row"; one `handoff_raised`). On the branch it gives `handled_by=assistant` with no handoff. So the plain-question branch takes away the person these owners reached before.

   **Suggested fix (the writer decides):**
   - Widen the event words: `broken|cracked|shattered|smashed`, glass/windshield/windscreen damage, `vandal\w*`, `mishap`, `(tree|pole|wall)\s+fell`, `got\s+hit`, `towed`.
   - Or, more robust: make the `CLAIM_HOW` reply apply only when the message reports nothing about the owner's own car. For example, return None (back to a miss) or raise `HANDOFF_CLAIM` whenever the claims question also has a past-tense report about `my car|my bike|we|I`.
   - Add the probes above as test cases.

## Observations (nit; fix if trivial, else list)

- O1. Hypothetical claims questions now hand over: "How do I claim if there is a fire?", "how will an accident claim affect my ncb", "Does the policy cover theft? how do claims work". This errs on the safe side (a person checks), so it is acceptable. Noting it in case the orchestrator wants the NCB question kept on the NCB note.
- O2. "When does the policy end for my wife's car?" gets the owner's own end date ("Your policy ends on 25 Dec 2026"). The reply is about the wrong car. `POLICY_END` could exclude `for\s+(my\s+)?\w+'?s?\s+car` or anything naming another vehicle.
- O3. "When does my policy end? also how do I claim" gets only the claims reply; the end-date question is dropped. Minor.
- O4 (pre-existing, outside RR-10): Hinglish "mera accident ho gaya, claim kaise karu?" and "gaadi chori ho gayi, claim kaise kare" are a miss on both main and the branch (`CLAIM_PAST` has "accident hua" but not "accident ho gaya"; `CLAIM_HOW` has no "kaise"). A second miss still hands over, so FR-24 is met in the end.

## Doc lines for the orchestrator

None new from this gate. Once finding 1 is fixed, the KNOWN_ISSUES line for item 12 (simulated "didn't follow" on plain questions) should say: a claims question that also reports an event on the owner's car brings in a person (FR-24). A pure how-to-claim question gets "a person can answer" and brings in nobody.
