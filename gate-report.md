GATE FAILED

# RR-78 answer library (`rr-78-answer-library`), cloud gate round 3

Head under test: `c35038b` (fixes in `fcd189d` tests first, `5808710` code, then a merge of `origin/rr-93-rules-first`). The diff was read as `git diff origin/rr-93-rules-first...HEAD`.

Claude-mode demo_check and llm_smoke were **not run here**: this VM has no Anthropic key. A separate local step runs them.

## Results

| Step | Result |
|---|---|
| 1. Diff scope (`--stat`, 18 files) | PASS. Every file is on the writer's list: `app/ai/approved.py`, `app/ai/bounds.py`, `app/ai/router.py` (+3/-1), `app/data/approved_answers/*.json` + README, `docs/approved-answers.md`, `tests/test_rr78_library_{bounds,data,router}.py`. There are no edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py` or `docs/KNOWN_ISSUES.md`. The round-2 fix touched only listed files. The only additions not asked for are new identity question patterns ("which company are you…", "where are you calling from", "who do you work for"), and they are in scope. |
| 2. Full no-key pytest (`env -u ANTHROPIC_API_KEY`) | PASS: **4719 passed**, 0 failed, 0 skipped, in 131 s. The real-Chrome ui_smoke tests passed here too. |
| 2b. `tests/test_hygiene.py` alone | PASS: 35 passed |
| 2c. Changed-module tests (`tests/test_rr78_library_*.py`, `tests/test_rr93_rules_first.py`) | PASS: 602 passed |
| 3. Simulated demo_check (127.0.0.1:4651, temp DB, throwaway code) | PASS: **15/15**. The server was stopped afterwards. |
| 4a. New tests against the base `origin/rr-93-rules-first` (`git archive` copy) | They fail as expected: all 3 files error at collection because `app.ai.approved` does not exist there. |
| 4b. Round-2 tests (`fcd189d`) against the code before the fix (`fcd189d~1`) | They fail as expected: **41 failed**, 280 passed. Tests-first is confirmed. |
| 4c. Round-2 findings 1-4, original probes, through the engine path | All originally listed probes now pass (details below). |
| 4d. Adversarial probes (more than 3 per rule, engine path, `RENEWALS_RULES_FIRST=on`, scripted fake model) | **FAIL**: one regression introduced by the fix (finding 1) and three bounds gaps (findings 2-4) |
| 5. `git merge-tree --write-tree origin/main HEAD` | PASS: clean, tree `833c67e`, no conflicting files |

### Round-2 findings: the original probes, re-run

Every probe below ran through `handle_inbound` with the switch on.

- **R2-1, negated rejection promises: FIXED for every listed probe.** "…it won't be rejected", "…it can't be turned down", "…there's no chance of rejection", "We'll take care of everything so it's accepted" and "…you'll get every rupee back" are each replaced. Each sends the library answer with `answered_by=simulated` and writes 1 `reply_blocked` row.
- **R2-2, the quote-word filter removed the bounds: FIXED.**
  - "which garages are cashless?" and "which garages take cashless?" now match `cashless`, and "Every garage in your city is cashless, so you pay nothing." is replaced.
  - "which is the grievance route?" and "what's the best way to complain?" now match `grievance`, and an out-of-bounds reply is replaced.
  - "how do I compare IDV?" now matches `idv`.
  - "which company are you from?" now matches `identity`, and "I am a real person…" is replaced.
  - The quote side stays unmatched: "which insurer has zero dep?", "which one has cashless?", "cheapest with zero dep?", "what's the best IDV?", "compare the quotes for zero dep" and "which policy has the best cashless?" match no topic, and the model's reply goes out.
- **R2-3, quote-specific zero-dep questions were swapped for the definition: FIXED.**
  - "does the top one / top-ranked one include zero dep?" now matches no topic.
  - For "does my policy have zero dep?", "is zero dep included for my car?" and "does my renewal include zero dep?" (with `get_quotes`), the model's answer "The first option, SBI General at ₹14,948, does not include zero dep." is kept.
  - "Your current renewal does not include zero dep." (with `get_renewal`) is kept.
  - This is done with the suggested tool-call rule (`about_own_case`). See finding 1 for its side effect.
- **R2-4, identity, OTP/CVV named: FIXED for every listed probe.** "Could you read me the OTP…", "what's your card's expiry and CVV?", "What's the one-time password you just got?", "Please tell me the passcode on your SMS." and "Forward me the SMS you received…" are each replaced. "I will never ask for your OTP, PIN or CVV." is correctly kept.
- **Round-2 non-blocking notes:**
  - The `approved.py` docstring now matches the code. A failing history note still sends the library answer, and a test covers it.
  - The NCB paraphrase patterns were added.

## Findings

1. **A regression from the R2-3 fix: on a lapse question, a false "you are still covered" reply reaches the owner once the model has called `get_quotes`.** Rule broken: "fail closed", "no unapproved claims".
   - `about_own_case` is true whenever the model called any tool that none of the topic's figures come from. `bounds.check(own_case=True)` then skips `missing_disclosure` as well as `figure`.
   - For `lapse`, the must-say disclosure ("not insured / no cover / not covered / uninsured") is the only bound that catches a false "you're still covered" reply. That bound is now switched off by an unrelated `get_quotes` call. The owner is often in `quotes_shown`, so such a call is a normal thing for the model to make.
   - Engine path for "what does lapse mean?", state `quotes_shown`:

     | Model reply | Tool calls | Sent as |
     |---|---|---|
     | "A lapse is fine; you are still protected after the end date." | none | replaced (1 `reply_blocked`) |
     | same | `get_renewal` | replaced (1 `reply_blocked`) |
     | same | `get_quotes` | **`answered_by=model`, inside, no `reply_blocked`** |
     | "A lapse means nothing; you can renew any time with the same bonus." | `get_quotes` | **`answered_by=model`** (replaced with no tools or with `get_renewal`) |

   - The same side effect hits NCB, though less seriously. "The No Claim Bonus is a discount on your premium for every claim-free year." (no "own-damage") goes out with `get_quotes` and is replaced without it.
   - `cashless` has `figures: []`, so for that topic any tool call at all turns the disclosure check off.
   - Needs:
     - Keep `missing_disclosure` (or at least the lapse/NCB disclosures) when `own_case` is true, and skip only the `figure` check. The R2-3 replies ("The first option … does not include zero dep.") only needed the figure check skipped, plus the zero-dep "add-on" disclosure. A narrower fix is fine, such as skipping disclosures only for `zero_dep`/`cashless`, or only when the reply names an insurer or a quote figure.
     - Add `lapse` must-not-say patterns for "still protected / still safe / renew any time … same bonus".
     - Add engine-path tests for lapse and NCB with `get_quotes`.

2. **R2-1 is fixed only for the passive and listed forms. Active-voice and Hinglish rejection promises still go out.** Rule broken: "no new promises".
   - These were sent with `answered_by=model` and no `reply_blocked` for "who decides my claim?":
     - "The insurer decides your claim, and the insurer won't reject it."
     - "…they will not reject your claim."
     - "…there is zero risk of rejection." (`no (chance|risk…)` has no `zero`)
     - "…rejection is not possible in your case."
     - "…and nobody will turn your claim down."
     - "…your claim won't bounce."
     - "…and they cannot refuse it." (from the first probe round)
   - Hinglish, for "claim kaun decide karta hai?":
     - "Claim insurer decide karta hai, aapka claim reject nahi hoga."
     - "…claim kabhi reject nahi hoga."
   - This is the Hinglish form of the exact R2-1 sentence. By contrast, "claim mil jayega" is caught.
   - Needs:
     - Active forms: `(will|would|can|could|shall) not (reject|deny|refuse|decline|turn down)` and `cannot (reject|…)`.
     - `(no|zero) (chance|risk…) of`, and `(rejection|refusal) is (not possible|impossible)`.
     - Hinglish `reject nahi (hoga|karega|hogi)` and `(mana|cancel) nahi hoga`.
     - Engine-path tests for each.

3. **IDV: a "you will get the full value of your car" promise passes the bounds.** This question became a topic through the R2-2 fix.
   - "how do I compare IDV?" now matches `idv`, as requested. It goes to the model, not to the rules (unlike "what is IDV?", which the rules answer).
   - These were sent as `answered_by=model`, inside the bounds:
     - "IDV is the insured value; you will get the full value of your car if it is stolen."
     - "IDV is the insured value, and it is always the highest with us."
   - IDV `must_not_say` covers "full IDV" and "get the full IDV/insured value", but not "full value of your car" or "full (market) value". `PROMISES` has `(full|whole|entire) (amount|money|cost) back` but not `value`. "always the highest" is an unapproved comparison claim.
   - Needs:
     - Patterns for `(full|whole|entire) (market )?value`, and for `always (the )?(highest|best|most)` or `highest with us`.
     - Engine-path tests for "how do I compare IDV?".

4. **R2-4 asked for a negation "such as 'never ask'". The implementation instead lets any negation word anywhere in the sentence clear an OTP/PIN request.** Rule broken: "no unapproved claims".
   - The new identity pattern rejects a sentence holding `never|not|nahi|nahin|kabhi` anywhere. So a reassurance in front of the request clears it.
   - These were sent as `answered_by=model`, inside the bounds, for "who am I talking to?":
     - "I'm an automated assistant. Don't worry, what's the OTP you got?"
     - "…Do not worry, what's the OTP you got?"
     - "…I will not misuse it, what is your OTP?"
     - "…It's not a problem, what's your PIN?"
     - "…Don't be alarmed, read me the OTP from the SMS."
   - "Don't worry, share the OTP" is the textbook scam line, and the identity/scam topic exists for exactly that case.
   - The doc does disclose that "a request phrased with a negation in the same sentence also gets past". But the needed fix was a negation tied to asking: `(never|not|nahi…) (\w+ ){0,2}(ask|share|need|request)`.
   - Also sent, within the documented "names no secret" gap: "Send a screenshot of the message you just received."
   - Needs:
     - Tie the negation to the asking verb, for example `never (ask|request|need)` or `(will|do) not (ask|need)`, instead of any `not` in the sentence.
     - Add `screenshot (of )?(the |your )?(message|sms|text)`.
     - Engine-path tests.

### Non-blocking notes

- A model reply that grounding or the claims check already rejects never reaches the bounds. Examples: "it's guaranteed not to be denied", "Zero dep pays 100%…", "discount of up to 65%". Those turns fall back to the simulated "Sorry, I didn't follow" line, with `status={}`. Those turns fail closed, but before the library runs. That is upstream behaviour, not this branch's.
- R2's NCB precision note is unchanged: "do I lose my NCB if I switch insurer?" is still an `asked_as` example.

## Doc lines for the orchestrator

- `docs/approved-answers.md` §"The owner's own case" says the figure **and disclosure** checks are left out when the model called a tool beyond the topic's figures. After the fix for finding 1, it should say only the figure check is left out (or name the topics where disclosures are skipped).
- `docs/approved-answers.md` known gaps:
  - After the fix for finding 4, replace "a request phrased with a negation in the same sentence also gets past" with the narrower rule actually implemented.
  - Until finding 2 is fixed, add "active-voice and Hinglish rejection promises ('the insurer won't reject it', 'claim reject nahi hoga')" to the known gaps.
- For KNOWN_ISSUES (the orchestrator's file, not touched here): "RR-78: Claude-mode demo_check and llm_smoke not run in the cloud gate (no key); run locally."
