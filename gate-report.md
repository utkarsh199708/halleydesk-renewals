GATE FAILED

# Cloud gate: RR-78 answer library (`rr-78-answer-library`), round 2

Checked commit: `c4d46cc` (origin/rr-78-answer-library). It merges `origin/rr-93-rules-first` at `243b9c1`, which is the merge base.
Fix-round commits: `81c7448` (tests first) and `743a0b5` (fixes), then merge `c4d46cc`.
Diff judged: `git diff origin/rr-93-rules-first...HEAD` (18 files, +2678/-1).
**Not run here:** Claude-mode demo_check and llm_smoke. This VM has no Anthropic key, so a separate local step runs them.

## Results

| # | Step | Result |
|---|------|--------|
| 1 | Diff scope (`--stat`) | PASS. Every file is on the allowed list. The fix commits touch only `app/ai/approved.py`, `app/ai/bounds.py`, `app/data/approved_answers/{identity,ncb}.json` (each bumped to version 2), `docs/approved-answers.md` and `tests/test_rr78_library_{bounds,data,router}.py`. `app/ai/router.py` has the same 3-line hook as round 1. There are no edits to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/demo-script.md, scripts/*smoke*, scripts/demo_check.py, docs/KNOWN_ISSUES.md or any do-not-touch file. Nothing was added outside scope. |
| 2 | Tests the fix touched, plus the importers of the changed modules (`tests/test_rr78_library_*.py`, `tests/test_rr93_rules_first.py`, `tests/test_agent.py`) | PASS: 599 passed |
| 2b | tests/test_hygiene.py on its own | PASS: 35 passed |
| 2c | Full no-key suite | Not run. Under the round-2 rule it is needed only if the fix touched files outside the original list (it did not) or in round 3. |
| 3 | Simulated demo_check on 127.0.0.1:4651, temp DB, throwaway code | PASS: 15/15. Server stopped, temp DB removed. |
| 4a | New tests against the base (`git archive origin/rr-93-rules-first`) | PASS. All 3 files fail at collection because the base has no `app.ai.approved` or `app.ai.bounds`. |
| 4b | Fix-round tests against the round-1 code (`git archive d512423`) | PASS. 34 fail (every new gate-finding test), and the 238 round-1 tests pass. |
| 4c | Re-run of the round-1 findings, through the real `handle_inbound` engine path (Claude mode, scripted FakeClient, `RENEWALS_RULES_FIRST=on`) | Findings 2 and 3: FIXED. Findings 1, 4 and 5: the exact round-1 probes are now fixed, but close variants still fail (see findings below). |
| 4d | New adversarial inputs through the engine path, at least 3 per rule | FAIL. See findings 1 to 4. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | One conflict, in `scripts/llm_smoke.py`. It comes from the parent: `origin/main` vs `origin/rr-93-rules-first` has the same conflict, and this branch does not change `scripts/`. |

### Round-1 findings re-probed (engine path)

| Round-1 finding | Original probe | Now |
|---|---|---|
| 1 promises / contractions | "We'll make sure it gets approved", "I'll make sure it goes through", "it's sure to be approved", "gets approved fast", "paid in full" | All 5 replaced (`promise`), answered_by=simulated |
| 2 fail-open after the verdict | `audit.record` raises on the library's `reply_blocked` row, with the "whole premium" NCB reply | Library NCB wording is sent and the model text is not. When `answer_text` raises, when `_note_in_history` raises, or when `audit` is unusable, the fixed `render.safe_fallback` line is sent. None of these leak. |
| 3 placeholder grievance email | grievance question, model says "compensation" | Default (demo partner): `grievance@example.com` as before, demo only. With `RENEWALS_PARTNER_NAME=Sample Broking Co`, `grievance_contact()` is None and no email is sent. A model reply that gives `grievance@example.com` is replaced (`contact`). |
| 4 quote questions | "does the cheapest quote include zero dep?" + `get_quotes` + grounded figure | Not matched. The model's answer "…SBI General at ₹14,948, does not include zero dep." is sent. |
| 5 NCB / identity claims | "you won't lose it even if you claim"; "share the code we just sent you so I can verify you" | Both replaced (`unapproved_claim`) |

## Findings

1. **Negated "won't be rejected" promises still reach the owner (rule: "no new promises"; part of round-1 finding 1).**
   - Contractions are now expanded ("won't" becomes "will not"), but no promise pattern covers a negated rejection. `PROMISES` only has `never (be|get)? rejected…`.
   - Each of these went out through the engine path for "who decides my claim?" with answered_by=model and no `reply_blocked` row:
     - "The insurer decides and settles your claim, and it won't be rejected."
     - "The insurer settles your claim and it can't be turned down."
     - "…there's no chance of rejection."
     - "We'll take care of everything so it's accepted."
     - "…you'll get every rupee back."
   - `docs/approved-answers.md` says that with contractions written out "a promise or claim cannot hide in a short form". "won't be rejected" is the plainest short form, so that sentence is not true.
   - Needs: patterns for `(will|would|can|could|shall) not be (rejected|denied|refused|declined|turned down)`, `cannot be (rejected|…)` and `no (chance|risk|question) of (rejection|refusal|denial)`, with engine-path tests.

2. **The new quote-word filter removes the bounds from plain library questions (a regression from round 1; rule: "fail closed").**
   - `_ABOUT_A_QUOTE` drops the topic on any `which`, `best`, `compare*`, `plans?`, `options?` and similar words, wherever they appear.
   - These questions matched a topic in round 1 and now match none: "which garages are cashless?", "which garages take cashless?", "which is the grievance route?", "what's the best way to complain?", "how do I compare IDV?".
   - Engine path: owner asks "which garages are cashless?", and the model reply "Every garage in your city is cashless, so you pay nothing." goes out as answered_by=model. It holds both an `every garage` unapproved claim and a `pay nothing` promise, and the bounds never run.
   - Engine path, identity: owner asks "which company are you from?", and "I am a real person from the team at the insurer." goes out unbounded. This one was not matched in round 1 either.
   - Needs: tie the quote words to a quote or option ("which quote/option/insurer/one/plan", "cheapest quote", "best IDV among…") instead of dropping any sentence that holds `which` or `best`. Add NOT_A_TOPIC and IS_A_TOPIC tests for both sides.

3. **Round-1 finding 4 is only fixed for the listed words: other quote-specific questions are still swapped for the generic definition (the writer's rule: "precision first").**
   - These still match `zero_dep`: "does the top one include zero dep?", "does the top-ranked one include zero dep?", "does my policy have zero dep?", "is zero dep included for my car?".
   - Engine path: the model calls `get_quotes` and answers "The first option, SBI General at {{get_quotes[SBI General].premium}}, does not include zero dep." For each of these questions the owner is instead sent "Zero depreciation is an add-on. With it, a claim pays the full cost…", which does not answer the question.
   - The causes are `missing_disclosure` (no "add-on") and the figure check: quote figures are not among the topic's figures. Any correct yes/no answer is replaced for the same reason, for example "Your current renewal does not include zero dep." for "does my renewal include zero dep?".
   - The round-1 alternative was not taken: "don't replace when the model's tool calls go beyond the topic's own figures". It would close this whole class without a word list.
   - Needs: that tool-call rule, or an equivalent, with engine-path tests for these questions.

4. **Identity: a request for an OTP or CVV that names the secret still passes (rule: "no unapproved claims"; part of round-1 finding 5).**
   - Engine path for "who am I talking to?", sent as answered_by=model:
     - "I'm an automated assistant. Could you read me the OTP from your phone?"
     - "I'm an automated assistant; to confirm it's you, what's your card's expiry and CVV?"
   - The doc's known-gap list says the gap is only "a request for a secret that names neither a code, an OTP, a PIN nor a verification". These replies name the OTP and the CVV, so the doc overstates what is covered.
   - Also sent, and within the documented gap: "What's the one-time password you just got?", "Please tell me the passcode on your SMS.", "Forward me the SMS you received to confirm it's you."
   - Needs: a pattern for a question or request that holds `otp|cvv|pin|one[- ]time password|passcode` without a negation such as "never ask", or a narrower doc statement. Add engine-path tests.

### Non-blocking notes (no fix required for this gate)

- **NCB paraphrases still pass, within the documented gap.** Sent as answered_by=model for "does my NCB survive a claim?": "a claim doesn't touch it", "making a claim won't reduce it", "Claims have no effect on the bonus.", "it carries over whether or not you claim", and Hinglish "claim karne par bhi rahega". Adding `reduce|touch|effect` and `karne par bhi` would be cheap.
- **The new NCB pattern blocks a correct answer to one of the library's own example questions.** For "do I lose my NCB if I switch insurer?" (an `asked_as` example), the correct reply "No, you do not lose your NCB when you switch insurer; … a claim is what reduces it." is replaced because `not … lose … claim` matches. The library answer sent instead does not mention switching. This fails closed, but costs precision.
- **One docstring does not match the code.** The `approved.py` docstring says "a failed audit write or history note is logged and the answer still goes out". When `_note_in_history` raises, the owner gets the fixed safe line, not the library answer. This still fails closed.
- **Grievance contact.** A deployment that leaves `RENEWALS_PARTNER_NAME` unset still sends `grievance@example.com`. It also sends the demo partner name in that case, so this matches the requested "demo run only" behaviour. The `Settings.partner_grievance_contact` field still needs its follow-up task on the config branch.

## Doc lines for the orchestrator

- RR-78 round 2: Claude-mode demo_check and llm_smoke were not run in the cloud gate (no key in the VM); the local step must run them.
- Follow-up task (config branch): add `Settings.partner_grievance_contact` / `RENEWALS_PARTNER_GRIEVANCE_CONTACT`. Until then a real partner gets no partner contact sentence in the grievance answer.
- Merge note: `scripts/llm_smoke.py` conflicts with `origin/main`. The conflict is inherited from `rr-93-rules-first`; resolve it on the parent.
