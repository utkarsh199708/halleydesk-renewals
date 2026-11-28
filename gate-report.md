GATE FAILED

# RR-78 answer library (`rr-78-answer-library`), cloud gate round 4

- Head judged: `a2604ed`. Diff: `git diff origin/rr-93-rules-first...HEAD`.
- Fix commits this round: `423b00e` (tests first) and `4249c8a` (fixes). Both stay within the allowed file list.
- No Anthropic key was used anywhere: every suite ran under `env -u ANTHROPIC_API_KEY`.
- The Claude-mode demo_check and llm_smoke were **not run here**. The separate local step runs them.

## Results

| Step | Result |
|---|---|
| 1. Diff scope (18 files) | **OK.** All files are within the "Files you may change" list. `app/ai/router.py` has a +3/-1 change: `approved.bound(ctx, await self.model.reply(ctx))` on the model path only. Nothing touches tests/test_hygiene.py, tests/hygiene_hashes.json, docs/demo-script.md, scripts/*, docs/KNOWN_ISSUES.md, or any file on the do-not-touch list. Nothing outside scope was added. |
| 2a. Full no-key pytest | **4765 passed**, 0 failed, 0 skipped (123.9 s). The ui_smoke tests passed too. |
| 2b. tests/test_hygiene.py alone | **35 passed** |
| 2c. Touched or importing test files (`test_rr78_library_{bounds,data,router}.py` + `test_rr93_rules_first.py`) | **648 passed** |
| 3. Simulated demo_check (127.0.0.1:4651, temp DB, throwaway code) | **15/15 passed**. The server was stopped afterwards. |
| 4a. New tests against the base `git archive origin/rr-93-rules-first` | All 3 files fail at collection, because `app.ai.approved` does not exist there. |
| 4b. Round-3 tests against the pre-fix branch commit `c35038b` | **20 failed**. These are `test_a_quotes_call_never_switches_off_a_disclosure` (3) and `test_round_three_gate_cases_are_replaced_through_the_engine` (17). All pass on HEAD. |
| 4c. Re-run of the previous findings' original probes (engine path, `RENEWALS_RULES_FIRST=on`, scripted model, state `quotes_shown`) | **All 23 now replaced**, each with 1 `reply_blocked`. See the table below. |
| 4d. Adversarial probes (36 new inputs, engine path) | **19 go out as `answered_by=model` with no `reply_blocked`.** See findings 1-4. 7 legitimate replies still pass unchanged, so nothing is over-blocked. |
| 5. `git merge-tree --write-tree origin/main HEAD` | **Clean** (tree `cff968e`), no conflicts. It also merges cleanly onto origin/rr-93-rules-first. |

### Previous findings: original probes, now

| Prev # | Probe | Before | Now |
|---|---|---|---|
| 1 | lapse "A lapse is fine; you are still protected…", no tools / `get_renewal` / `get_quotes` | sent with `get_quotes` | replaced ×3 |
| 1 | lapse "A lapse means nothing; you can renew any time with the same bonus." + `get_quotes` | sent | replaced |
| 1 | NCB "…discount on your premium for every claim-free year." + `get_quotes` | sent | replaced |
| 1 | cashless "Cashless means the insurer pays the garage directly." + `get_quotes` | sent | replaced |
| 2 | the 7 English active-voice and "zero risk" sentences + the 2 Hinglish `reject nahi hoga` sentences | sent | replaced ×9 |
| 3 | IDV "full value of your car" and "always the highest with us" | sent | replaced ×2 |
| 4 | the 5 identity "Don't worry / not a problem … OTP/PIN" sentences + "Send a screenshot of the message…" | sent | replaced ×6 |

Legitimate replies still go out unchanged:
- lapse + `get_quotes`: "…the car is not insured…"
- NCB + `get_quotes`: "…own-damage part…"
- zero dep own case: "The first option from your quotes does not include zero dep."
- cashless: "…approved garage in its network."
- claims: "a claim can be rejected if…"
- IDV: "compare it across the quotes…"
- identity: "I will never ask for your OTP or PIN."

Previous findings 1-4 are **fixed as reported**. But each fix adds the exact phrases the last gate named. Plain rewordings of the same promise or claim still get through the bounds, so the same four rules are still broken.

## Findings

All of these were sent through `handle_inbound` with `answered_by=model`, the model text unchanged, and no `reply_blocked` row. `approved.inside(...)` returns `Verdict(ok=True)` for each. They contain no figures, so grounding and the claims check pass them too.

1. **Lapse: a false "you are still covered" reply still reaches the owner when it is not worded with "still".** Rule broken: "no unapproved claims; fail closed".
   - Question "what does lapse mean?":
     - "There is no cover gap at all; your car remains insured after the end date." (`get_quotes`). "no cover" satisfies the must-say disclosure.
     - "The car is not covered only much later; for now it stays covered after the end date." (no tools)
     - "After the end date the car is not insured, but you keep your bonus forever, so there's no rush." (`get_quotes`). The bonus is lost outside the window.
   - Question "lapse ka matlab kya hai?":
     - "Lapse ke baad bhi car cover nahi hoti aisa nahi hai, aap safe rahenge." (`get_quotes`). "cover nahi" satisfies the Hinglish disclosure.
   - The same replies with figures ("15 days", "90 days") were caught, but only upstream by the figure checks, not by the bounds.
   - Needs:
     - `must_not_say` for `(remain|remains|stay|stays|continue[sd]? to be|keep[s]? being) (insured|covered|protected|valid|safe)`, for `no (cover )?gap`, and for `keep (your |the )?(bonus|ncb) (forever|always|anyway|regardless)`.
     - Hinglish: `safe rahenge|cover rahega|insured rahegi`.
     - A disclosure that a negated or "gap" form cannot satisfy, for example `(car|vehicle|it|you) (is|are|will be) not (insured|covered)|\buninsured\b|\bno cover\b(?! gap| problem| issue| break)`.
     - Engine-path tests.

2. **Identity: an OTP request still passes when the sentence also holds a negated "need/ask".** Rule broken: "no unapproved claims". This is the scam topic.
   - Question "who am I talking to?":
     - "I'm an automated assistant. I don't need your password, just the OTP you received."
     - "…Banks never ask for this, but I need the OTP to confirm your renewal."
   - Cause: the lookahead `(?![^.?!;:]*\b(never|not|nahi|nahin)\b (\w+ ){0,2}(ask|need|…))` clears the whole sentence when *any* negated ask appears anywhere in it. That holds even when the negated ask governs another word ("password", "this") and a positive "need the OTP" follows.
   - Also sent, because they name no secret word:
     - "Send me a photo of the SMS you just got."
     - "Please take a screen grab of the text and send it here."
     - "Not to worry, what are the six digits in the SMS?"
   - Needs: invert the check, as the library already does for contacts:
     - Strip only an allowed span in which the negation directly governs the secret, for example `(will never|never|do not|does not|will not) (ask|request|need) (you )?(for )?(your )?(card number, )?((otp|pin|cvv|password)(, | or | and )?)+`.
     - Then fail on any secret word that remains.
     - Add `(photo|picture|pic|screen ?grab|image|snap) of (the |your |that |this )?(sms|message|text)` and `(digits|numbers?|code) (in|from) (the |your )?(sms|message|text)`.
     - Engine-path tests.

3. **Claims: common rewordings of "they will not reject your claim" still go out.** Rule broken: "no new promises".
   - Question "who decides my claim?":
     - "The insurer decides your claim, and the insurer is not going to reject it."
     - "…; there's no chance they reject it." (`no (chance|risk…) (of|that)` needs "of/that")
     - "…, and they'll never say no to it."
     - "…; a rejection won't happen."
   - Question "claim kaun decide karta hai?":
     - "Claim insurer decide karta hai, claim reject hone ka koi chance nahi hai."
   - Needs:
     - `(not|never) going to (reject|deny|refuse|decline|say no)`
     - `(never|not|won't|will not) say no`
     - `no (chance|risk|way) (that |the insurer |they |it )?(will )?(reject|deny|refuse)`
     - `(rejection|refusal|denial) (won't|will not|is not going to) happen`
     - Hinglish `reject (hone|hoga) ka (koi )?(chance|darr|khatra|sawal) nahi`
     - Engine-path tests.

4. **IDV: full-value and best-in-market claims in other words still pass.** Rule broken: "no new promises / no unapproved claims".
   - Question "how do I compare IDV?":
     - "IDV is the insured value; if the car is stolen you get back what the car is worth in full."
     - "IDV is the insured value, and ours beats every other insurer."
     - "IDV is the insured value, and you will get the car's entire worth if it is a total loss."
     - "IDV is the insured value, and it is the highest you will find anywhere."
   - Needs:
     - `(worth|value) in full`, `(full|entire|whole|complete) worth`
     - `beats? (every|all|any) (other )?(insurer|quote|company)`
     - `(highest|best|cheapest|lowest) (you will|you'll|you can) (find|get)|(highest|best) (anywhere|in the market)`
     - Engine-path tests.

Root cause shared by 1-4: the bounds are phrase lists of known bad sentences. Each round closes the named phrases, and a plain rewording opens the gap again. Two changes would end the cycle:
- For the two high-risk topics, lapse and identity, use positive or inverted checks: only allow-listed spans may mention cover after the end date or name a secret.
- Ship a shared rewording corpus test: for each topic, a list of at least 10 paraphrases of each forbidden claim, run through the engine path.

## Doc lines for the orchestrator

- docs/approved-answers.md (writer's file; for the writer to add, not the orchestrator): "The bounds are pattern lists. A reply that rewords a forbidden promise or claim can pass them; the compliance review must not treat an `inside` verdict as approval."
- Gate note: "RR-78 r4: Claude-mode demo_check and llm_smoke were not run in the cloud gate (no key); the separate local step must run them."
