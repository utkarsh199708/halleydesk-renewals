GATE FAILED

# Gate report: `rr-bug-sim-handoff`, round 2 (RR-107, RR-114, RR-115, RR-116, RR-127)

Tip judged: `10410c7` (on top of `05ef754` and `15caf8e`). Diff: `git diff origin/main...HEAD`. Claude-mode demo_check and llm_smoke
were NOT run here, because this VM has no Anthropic key. A separate local step runs them. Claude mode was checked only with a scripted model
through `handle_inbound` + `ClaudeAssistant`, the same way the branch's own tests do.

## Results

| Check | Result |
|---|---|
| Files changed | `app/ai/simulated.py`, `app/ai/language.py`, and the new `tests/test_rr_sim_bugs_{direction,expired_price,handoff}.py`. All are in the writer's list. Nothing protected was touched (`tests/test_hygiene.py`, `hygiene_hashes.json`, docs, `scripts/*`). |
| Full no-key suite (`env -u ANTHROPIC_API_KEY ... pytest -q`) | **4095 passed**, 0 failed (94 s). No ui_smoke failures. |
| `tests/test_hygiene.py` + the branch's 3 new test files | 204 passed |
| The branch's new tests against a `git archive origin/main` copy | 131 failed, 38 passed. The tests fail on base as required. The 38 that pass are "stays as before" cases. |
| Simulated demo_check (127.0.0.1:4651, temp DB, throwaway access code) | **15/15 passed**. The server was stopped and no listener is left on 4650-4699 or 4300. |
| Claude-mode demo_check, llm_smoke | Not run here (no key). This is left to the local step. |
| `git merge-tree --write-tree origin/main HEAD` | Clean (`9e91d90`), no conflicts |

### Round-1 findings re-probed

| # | Round-1 finding | Now |
|---|---|---|
| 1 | Code withdrew the model's correct handoff in Claude mode | **Fixed for the 5 listed inputs.** In Claude mode, the scripted model's handoff stands and code also forces it: `policy_change_reason` is set and `only_asks_about_a_change` is False. Also fixed: "Kindly/Pls/Hi, please remove … later?", "Also please update my address after renewal?", "I was wondering if you could remove the bank's name after renewal." Not fixed: the same "wonder if you could" with a trailing "?" (new finding 2). |
| 2 | RR-116 gaps | **Fixed for all 5 listed inputs**, and for 7 adversarial forms ("Help me get my address changed", "Have the bank's name removed…", "We don't want the bank's name on the policy now", "Don't forget to update my address", "Remember to…", "Make sure you remove…"). The fix brings a regression (new finding 1). |
| 3 | "Wanted to know if…" | **Fixed**: `only_asks_about_a_change` is True, there is no handoff in either mode, and "Just wanted to check whether…later" is also fixed. |
| 4 | RR-127 check not wired in; false positives | **False positives fixed.** "badhiya" and "ghatiya" are no longer flagged. "Rs", "Rs." and "INR" amounts are read. Correct-direction sentences are not flagged, and wrong-direction sentences are caught ("badhkar", "badh kar", "badhke", "ghatkar", "rose from", "%"). **It is still not wired in**: `direction_slips` is called nowhere in `app/` or `scripts/` (new finding 5). |
| 5 | Weak test assertion | **Fixed**: the assertion is now exact (`count("has expired") == 1 and count("Talk to a person") == 1`, and `== render.list_closed("en")`). |
| 6 | "what are the prices" after expiry gives only `list_closed` | Unchanged (pre-existing, outside the ticket). RR-107 itself holds for 8 price forms after expiry, including Hinglish "Bajaj Allianz kitne ka hai?" and "is SBI still ₹14,948?". It does not misfire while the link is open (9 probes). |

Nothing was added outside scope.

## Findings

1. **High (blocking): a regression in both modes. An owner who says to KEEP the bank's name is now handed over by code as asking for its removal.**
   - **Cause.** The new pattern `(i|we) don't want (the|my|our)? bank … (on|in|from|anymore|now|there)` is added to both `BANK_REMOVAL` (`app/ai/simulated.py:279`) and `_ASKS_FOR` (`app/ai/simulated.py:338`). It was meant for "I don't want the bank's name on my policy anymore". It also matches when a removal participle follows the bank.
   - **Inputs.** For all of these, the branch's `policy_change_reason` returns "policy change: remove the bank's name (endorsement)" (base: None):
     - `I don't want the bank's name removed from my policy.`
     - `I don't want the bank's name taken off from my policy.`
     - `We don't want the bank name taken off now.`
     - `I don't want the bank's name changed on the policy.`
     - `I don't want the bank name in the policy changed.`
     - `I do not want the bank removed from the policy.`
     - `We don't want the bank removed now, maybe later.`
     - `I don't want the hypothecation removed from the policy yet.`
     - `My loan is still running so I don't want the bank's name removed from the policy.`
     - `I don't want the bank's name removed now. Can it be removed later?`
   - **Claude mode** (scripted model answers in the chat and requests no person). On base, all 10 end at `handled_by=assistant`. On the branch, all 10 end at `handled_by=operator` with `handoff_reason="policy change: remove the bank's name (endorsement)"`. Code overrides a correct model reply.
   - **Simulated mode.**
     - Two inputs are newly handed over with the removal reason: `I do not want the bank removed from the policy.` and `We don't want the bank removed now, maybe later.` On base, these two got no handoff.
     - The other eight were already handed over with that reason on base. That is a pre-existing simulated bug, now enforced by code in both modes.
   - **Rules broken.** This is exactly RR-114's failure: "the console reason must not say the owner asked for a removal… including against an owner who wrote 'don't remove'". It also breaks item 24.
   - **Needed.** Failing tests in both modes for "don't want the bank('s name) removed / taken off / changed / deleted…". The pattern must not fire when a removal or change participle follows the bank or the bank's name.

2. **Medium: round-1 finding 1 is still open for "wonder if you could…" with a trailing "?" plus "later" or "after renewal".**
   - **Inputs.** For all of these, `only_asks_about_a_change` is True and `policy_change_reason` is None:
     - `I wonder if you could remove the bank's name later?`
     - `I was wondering whether you could remove the bank's name after renewal?`
     - `I wonder whether you can remove the bank's name later?`
     - `I wonder if you can update my address after renewal?`
   - **Effect.** In Claude mode, code withdraws the scripted model's correct `request_person` (`handled_by=assistant`, `handoff_reason=None`). In simulated mode, nothing is handed over.
   - **Not a regression.** Base behaves the same.
   - **Test gap.** Round 1 asked that "wonder" followed by "if you could/can <change verb>" not hide the request. The branch's test only covers the form with no "?" and no "later" (`I wonder if you could remove the bank's name.`).

3. **Low: "Please take the bank's name off after renewal?" is not forced.**
   - **Effect.** `policy_change_reason` is None. Simulated mode hands it over with the reason "question outside renewal: it mentions the loan…" instead of the bank-removal reason. Claude mode leaves it to the model.
   - **Cause.** `_IMPERATIVE`'s `take … off` needs a determiner or noun after "off".
   - **Not a regression.** Base behaves the same.

4. **Low (pre-existing): some wishes to know are still read as requests, and the new `_ASKS_FOR` rule at `simulated.py:331` matches them too.**
   - **Inputs.** For all of these, `policy_change_reason` is set and code forces the handoff, on base and branch alike:
     - `I want to know whether someone can remove the bank's name after renewal.`
     - `I want to know if you can remove the bank's name later.`
     - `I would like to know whether the team could change my address after renewal.`
     - `Can you tell me whether you can remove the bank's name later?`
   - **Why it matters.** The new rule `(if|whether) (you|team|someone…) (could|can…) <verb>` also matches these. A later RR-114-style fix would have to get past this rule too. The orchestrator should decide whether these are questions (item 24) or requests.
   - **Also unchanged and pre-existing.** These are handed over in simulated mode with "question outside renewal…":
     - `Please update me on whether the bank's name can be removed after renewal?`
     - `Please get back to me on whether … later?`
     - `Please have a look: can the bank's name be removed after renewal?`

5. **Low: RR-127 is still not enforced at runtime.** `language.direction_slips` is accurate now but is still dead code in production. Nothing in `app/` or `scripts/` calls it, and no eval or golden set uses it. Wiring it in needs `app/ai/grounding.py`, which is outside this writer's list. The orchestrator should schedule that wiring, or record RR-127 in KNOWN_ISSUES.

6. **Nit: a line of code was swallowed by a comment.**
   - **Where.** In `_INFO_WISH` (`app/ai/simulated.py:388`), the new trailing comment on the "wonder" line, `# "I wonder if you could remove the bank's name" is a request`, runs on into the next alternative: `r"\b(?:just|only|simply)\s+(?:asking|enquiring|inquiring|checking|curious)\b",`. That alternative is now dead.
   - **Effect.** I saw no behaviour loss in 8 probes ("I'm only asking:", "Just asking,", "Simply checking:", "Only enquiring:", "Only checking, … please?", …). Other patterns cover them.
   - **Needed.** Restore the line or delete it on purpose.

## Doc lines for the orchestrator

- KNOWN_ISSUES item 24, for whichever writer owns it. Plain change requests that are still missed, as the writer's own code comments list them: "Need to get my address changed", "Name correction on policy", "Address change on my policy", "Nominee change". Also list finding 3's "Please take the bank's name off after renewal?".
- KNOWN_ISSUES, unless the grounding.py wiring is scheduled: "RR-127: `language.direction_slips` (wrong-direction Hinglish/English verb between two amounts, e.g. '₹3,548 se badhkar ₹0') exists and is unit-tested but is not called by grounding or any eval; a repeat in Claude mode is not caught."
- Round-1 note 6 is pre-existing: at `payment_pending` after expiry, "what are the prices" answers only `render.list_closed` with no "link has expired" wording, and a bare "price?" gets "Sorry, I didn't follow that".
