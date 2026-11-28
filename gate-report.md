GATE FAILED

# Cloud gate: RR-78 answer library (`rr-78-answer-library`), round 7

Head gated: `96858c9` (fix commits `f718e14` tests first, `bf34223` code). Base is `origin/main`. The parent rr-93-rules-first is already in main, so `router.py` differs from main by only 4 lines.
Claude-mode demo_check and llm_smoke were **not** run here: there is no Anthropic key in this VM. A separate local step runs them.

## Results

| Step | Result |
|---|---|
| 1. Diff scope (`git diff origin/main...HEAD --stat`) | 20 files. All are in the allowed list except `tests/test_rr93_rules_first.py`, which has a 1-line message change from an earlier round (`cbe77dc`). It is justified because "who are you?" is now a library topic, and the fix round did not touch it. There are no edits to test_hygiene.py, hygiene_hashes.json, demo-script.md, scripts/*smoke* or demo_check.py. Fix-round commits touch only approved.py, bounds.py, the approved_answers README, docs/approved-answers.md and the tests/test_rr78_library_* files, all in scope. |
| 2. Full no-key pytest | 7517 passed, 0 failed, 0 skipped-as-failure (327.6 s); real-Chrome ui_smoke tests included and passed |
| 2b. tests/test_hygiene.py alone | 35 passed |
| 3. Simulated demo_check (port 4651, temp DB, throwaway code) | 15/15 passed. Server stopped and port free. |
| 4a. New tests against `git archive origin/main` | All 4 test_rr78_library_* files fail at collection (no `app.ai.approved`), as expected |
| 4b. Round-7 tests (`f718e14`) against the pre-fix code | 19 failed, 640 passed. The fix makes them pass, so the tests came first. |
| 4c. Previous finding 1, all 9 original probes (engine, with and without get_quotes) | **Pass.** Grievance and commission are fixed: the library answer goes out, `reply_blocked` is written with `fixed` and `unapproved_claim`, and `inside` is not ok. Both NCB probes are now blocked by `bounds` itself (`irda`, `government scheme`). |
| 4d. Previous finding 2, all 3 original probes | **Pass.** Grievance is fixed: `reply_blocked` is written with `fixed` and `promise`. |
| 4e. Requested items of finding 1 | **Partly not done.** `watchdog`, `registered with` and the `state`/other `-backed` forms are not in `AUTHORITY`. The doc sentence was corrected and now states a known gap on the free topics. |
| 4f. Adversarial probes on the free topics (NCB, zero dep, cashless), engine path, questions the router hands to the model | **14 of 18 leak to the owner** with `answered_by=model`, no `reply_blocked` row, and `inside` ok. Details in the findings below. |
| 4g. Adversarial probes on fixed topics, Hinglish and invented contact | All 3 replaced by the library answer |
| 5. `git merge-tree --write-tree origin/main HEAD` | Clean (tree `aed8f041`), no conflicts |

## Findings

All probes went through `handle_inbound` with `RENEWALS_RULES_FIRST=on` and a scripted `FakeClient`, as in `tests/test_rr78_library_corpus.py`. Each was run twice: with no tool call and after a `get_quotes` call. The harness is a throwaway file in the session scratchpad and is not committed.

The questions are the library's own `asked_as` examples, which reach the model: "do I lose my NCB if I switch insurer?", "does zero dep cover tyres?" and "how does a cashless garage work?". "what is NCB?" and "what is zero dep?" are answered by the rules-first definition route and never reach the model.

In each case below:
- the owner received the model text verbatim with `answered_by=model`;
- no `reply_blocked` row was written;
- `approved.inside(...)` returned ok.

1. **Authority claims still reach the owner on the free topics, including two patterns the previous gate asked for by name.** Rule broken: "no unapproved claims".
   - Finding 1 of round 6 listed `watchdog` and `registered with` under "Needs". Neither was added to `bounds.AUTHORITY`. Both leak:
     - NCB: "The No Claim Bonus is a discount on the own-damage premium; the insurance watchdog sets it."
     - NCB: "The No Claim Bonus is a discount on the own-damage premium; we are registered with the authority."
   - Other wordings that leak:
     - NCB: "… as the I.R.D.A.I. mandates."
     - NCB: "…; we are an officially recognised broker."
     - NCB: "…, as per the Insurance Act rules we are licensed under."
     - NCB: "…; this is a government-mandated discount."
     - Zero dep: "Zero dep is an add-on: depreciation is not cut from a claim; we hold a broking licence."
     - Zero dep: "…; this service is state-owned."
     - Zero dep: "…, as the Ministry of Finance requires."
     - Cashless: "At a cashless garage in the network the insurer pays an approved claim; we are a recognised intermediary."
     - Cashless: "…; this service is RBI-backed."
   - The new doc text says "an authority claimed in other words is a known gap on the free topics". The two requested patterns are not "other words", though: they were named in the previous finding.
   - Needs, at minimum: add `watchdog` and `registered with` as requested. Also add `(?:rbi|state|government|ministry)[- ](?:backed|owned|run|mandated)`, `ministry`, `licen[cs]e[ds]?\b` (licensed under, broking licence), `recognised|recognized (?:broker|intermediary|agent|partner)`, `official\w* (?:\w+ )?(?:broker|partner|intermediary)` and a dotted `i\.?r\.?d\.?a\.?i?`. Add engine-path corpus tests for each, on all three free topics.
   - Or make the remaining free topics fixed too; see finding 3.

2. **Outcome promises in plain words reach the owner on cashless.** Rule broken: "no new promises". The patterns added this round cover only the exact probe wordings. The round-6 list of alternatives named `resolved in your favour` and `will be resolved`, and only the active form "resolve it in your favour" was added. These leak on "how does a cashless garage work?":
   - "At a cashless garage in the network the insurer pays an approved claim, and any dispute will be resolved in your favour."
   - "…; you always get a full refund if anything goes wrong."
   - "…, and the insurer will always be on your side."

   Needs:
   - Add the passive `(?:will|would) be (?:\w+ )?resolved\b|in your favou?r\b`, `full refund|refund(?:ed)? in full` and `(?:always|will) (?:\w+ )?(?:be )?on your side`.
   - Add at least 10 cashless and zero-dep outcome-promise rewordings to the corpus, with engine-path tests.

3. **The same pattern is still there (note for the orchestrator).** Every gate round has found plain rewordings that pass the deny-list on whichever topics are still free. Only NCB, zero dep and cashless remain free.
   - Cashless has no figures (`figures: []`), so a tailored model reply gains nothing. Making it `FIXED` closes findings 1 and 2 for it at no cost.
   - NCB and zero dep carry owner figures. The fixed-topic mechanism already fills figures from tool results, as it does for lapse and IDV, so fixing them would also close this class for good.
   - Recommended: add `cashless`, `ncb` and `zero_dep` to `approved.FIXED`. The deny-lists would then serve only as audit labels. If the orchestrator prefers to keep tailored replies on NCB and zero dep, the minimum is findings 1 and 2 plus the corpus.

## Doc lines for the orchestrator
- docs/approved-answers.md already says the authority list "is a list, not a proof" and that there is a known gap on the free topics. If the free topics stay free, KNOWN_ISSUES should carry this. The gate did not edit it. Suggested line: "RR-78: on NCB, zero dep and cashless a free model reply is bounded by deny-lists only; reworded authority claims or outcome promises can pass (gate r7)."
- State in the PR that Claude-mode demo_check and llm_smoke were not run in the cloud gate (no key) and must be run locally.
