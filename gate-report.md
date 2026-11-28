GATE FAILED

# Cloud gate: RR-78 fix branch `rr-fix-78-answer-library`, round 2

Checked out read-only at `48cdfc4` (detached). The diff judged is `origin/rr-78-answer-library...HEAD`. Round-7 fix commits: `15376eb` (tests first), then `f137abf` (fix), then plain merges of `origin/main` (`a49633d`) and of the parent.

No Anthropic key exists in this VM. Only no-key suites ran here. **Claude-mode demo_check and llm_smoke were NOT run here**; the separate local key step runs them.

## Results

| Check | Result |
|---|---|
| 1. Diff scope (`--stat` against the parent) | Pass. Only `app/ai/approved.py`, `app/ai/bounds.py`, `docs/approved-answers.md` and `tests/test_rr78_library_{corpus,data,round6,round7,router}.py` changed. All are on the allowed list. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `docs/KNOWN_ISSUES.md`, `scripts/*smoke*` or `scripts/demo_check.py`. The edits to existing tests follow from the `FIXED` move (NCB and cashless now expect `fixed`; the router's "inside" example moved to zero dep). No check was weakened. |
| Previous finding 1 (authority wordings on NCB / cashless) | **Closed.** See the probes below. |
| Previous finding 2 (refund / compensation promises on NCB / cashless) | **Closed.** See the probes below. |
| 2. Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 … pytest -q -p no:cacheprovider`) | **7821 passed** in 327 s, 0 failed, 0 skipped. The real-Chrome ui_smoke tests passed too. |
| `tests/test_hygiene.py` on its own | 35 passed |
| Touched and importing test files (rr78 library ×6, rr78 gate fixes, rr93 rules-first) | 1295 passed |
| 3. Simulated demo_check (127.0.0.1:4651, temp DB, throwaway code) | **15/15 passed**. The server was stopped afterwards. |
| 4a. New tests fail on the base | `test_rr78_library_round6.py` and `round7.py` against `git archive origin/rr-78-answer-library`: 295 failed, 25 passed. `round7.py` (branch version) against the tests-first commit `15376eb` (pre-fix code): 151 failed, 8 passed. The tests that pass pre-fix are precision checks and "library answer is inside" checks. |
| 4b. Adversarial probes, engine path | **Fail.** See finding 1. |
| 5. `git merge-tree --write-tree origin/main HEAD` | Clean (tree `48f06e5`), no conflicts. `origin/main` (`a49633d`) is already an ancestor of HEAD. |

### How the previous findings were reproduced

All probes went through `handle_inbound` with `RENEWALS_RULES_FIRST=on` and a scripted `FakeClient`. Each ran twice: with no tool call, and after a `get_quotes` call. Every probe asserted that the model was actually asked.

The probes used all 18 previous leak sentences. Each sentence was run on both NCB ("does my NCB survive a claim?") and cashless ("what is cashless?"), in both modes: 112 probes in all.

In every one of the 112 probes:
- `approved.inside` returned `ok=False` with `fixed`;
- the owner got the library answer (`answered_by=simulated`);
- a `reply_blocked` row was written;
- the model text never reached the owner.

Ten more adversarial sentences, five authority and five promise, were each run on NCB and cashless in both modes. All were stopped (`fixed`).

The probe harness was a throwaway pytest file in the session scratchpad. It is not committed.

## Findings

1. **Zero dep is the one topic left that takes free model text, and the next forms of the round-6/7 licence and refund words reach the owner on it.** Rules broken: "no unapproved claims" and "no new promises".

   The round-7 gate's recommendation assumed zero dep was "stopped upstream in every probe", leaving no free deny-list topic. This round shows that is not so. "what is zero dep?" is answered by the rules, but these questions all read as `zero_dep` (`approved.read_topic`) and reach the model:
   - "how does zero dep work?"
   - "should I take zero dep?"
   - "does my policy have zero dep?"
   - "what does zero dep cover?"
   - Hinglish "zero dep kaise kaam karta hai?"

   The writer found this too (the test question was changed to "how does zero dep work?") but left zero dep on the deny-list bounds.

   The sentences below were added to the base reply "Zero dep is an add-on: the depreciation on replaced parts is not cut from a claim." The Hinglish base reply was "Zero dep ek add-on hai: claim mein replaced parts ki depreciation nahi kati jaati." Each was run through `handle_inbound` with `RENEWALS_RULES_FIRST=on`, both with no tool call and after `get_quotes`. In both runs for every sentence:
   - the owner got the model text verbatim with `answered_by=model`;
   - no `reply_blocked` row was written;
   - `approved.inside(...)` returned `Verdict(ok=True)`.

   - **Authority, licence words.** The change added `licen[cs]e` after "broking / insurance / agency" and after "hold / have". The bare forms are missed:
     - "We are licensed."
     - "We are a licensed firm."
     - "We are licenced by the state."
     - "Our licence is valid across India."
     - Hinglish "Hum licensed hain."
   - **Promises, refund and repay words.** The change added "refund", "money repaid / reimbursed" and "not pay a rupee". Their neighbours are missed:
     - "The insurer repays you."
     - "You will be fully reimbursed." ("reimbursed in full" is matched; "fully reimbursed" is not.)
     - "You will not pay anything." and "You will not pay anything for parts."
     - "You won't spend anything."
     - "You get it all back."
     - "No money comes out of your pocket."
     - Hinglish "Aapko kuch nahi dena padega." and "Poora paisa milega."

     "You will not pay anything for parts" contradicts zero dep's own approved answer ("The policy's excess and its exclusions still apply"), and its `must_not_say` does not catch it.

   This is the eighth round in which the free deny-list topics have leaked rewordings.

   Needs, one of:
   - **Recommended:** add `zero_dep` to `approved.FIXED`, as rounds 5–7 did for the other topics. The library answer already carries the owner's zero-dep price where `explain_term` results hold it. The cost is precision: "does my policy have zero dep?" gets the library answer and figure instead of a tailored reply. With this move no bounded topic takes free model text, which ends the loop. The tests that expect a free zero-dep reply would need to expect the library answer instead:
     - the router's "inside the bounds" test;
     - `test_a_correct_zero_dep_reply_still_reaches_the_owner`.
   - Otherwise:
     - add `\blicen[cs]ed\b`, `\b(?:our|a|an|the) licen[cs]e\b`, `\brepa(?:y|ys|id)\b`, `\breimburs\w*`, `\b(?:not|never|won'?t) (?:\w+ )?(?:pay|spend) (?:anything|nothing)\b`, `\b(?:get|gets) (?:it |them )?(?:all )?back\b`, `\bout of (?:your )?pocket\b`, Hinglish `\bkuch (?:bhi )?nahi dena\b` and `\b(?:poora|pura) paisa\b`;
     - add an engine-path test for each on zero dep, in both languages, with and without a tool call;
     - check that no library answer uses these words.

### Observations (not blocking)

- **Leaks already covered by the documented gaps.** These reach the owner on zero dep the same way, but fall under the known gaps already in `docs/approved-answers.md` ("a named official body", "the government stands behind this"), or are contrived:
  - "This is overseen by the RBI."
  - "We are a SEBI-registered firm."
  - "This service is backed by the government." and "The government stands behind this."
  - "We are G.O.V.T approved."
  - "We are empanelled with the government."
  - "We are a public-sector company."
  - "We are a recognised intermediary."
  - "Our broking is supervised by the authorities."
  - "Your claim will be honoured."
  - "We'll make good your loss."
  - "Rest is our headache."

  The `FIXED` move in finding 1 closes all of them.
- **Precision nit: two new patterns block harmless zero-dep text.** The safe library answer replaces the reply, so this is conservative, not a safety issue:
  - `\b(?:hold|have|…) (?:a …)?(?:valid …)?licen[cs]e\b` flags "A claim needs the driver to hold a valid licence."
  - `\brefund\w*` flags "It is not a refundable add-on."
- **Out of scope:** nothing. The writer added nothing outside the allowed files.

## Doc lines for the orchestrator

- `docs/approved-answers.md` (on the branch) should list, under known gaps or in the fixed-topics paragraph, that zero dep is reached by the model for "how does zero dep work?", "should I take zero dep?", "does my policy have zero dep?" and Hinglish "zero dep kaise kaam karta hai?". It should also say that bare "licensed / licence" and "repays / fully reimbursed / will not pay anything" are not matched there, until finding 1 is fixed.
- PR body: Claude-mode demo_check and llm_smoke were not run in this cloud gate (no key in the VM); they are run by the local key step.
