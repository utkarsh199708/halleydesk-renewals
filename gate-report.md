GATE FAILED

# Cloud gate: rr-bug-sim-handoff (RR-107, 114, 115, 116, 127), round 1

Tip judged: `05ef754` (2 commits on `origin/main` `1edc452`). Diff: `git diff origin/main...HEAD`.
Claude-mode demo_check and llm_smoke were **not run here** (no Anthropic key in this VM). A separate local step runs them.

## Results

| Step | Result |
|---|---|
| 1. Files changed | PASS. Only `app/ai/simulated.py`, `app/ai/language.py`, and new `tests/test_rr_sim_bugs_{handoff,expired_price,direction}.py`. All are on the allowed list. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/**`, `scripts/*smoke*` or `scripts/demo_check.py`. |
| 2. Full no-key pytest | PASS. `4038 passed in 100.04s`, 0 failed, 0 skipped. The real-Chrome ui_smoke tests ran and passed. |
| 2b. `tests/test_hygiene.py` alone | PASS. `35 passed` |
| 3. Simulated demo_check (port 4651, temp DB, throwaway code) | PASS. 15/15 steps. Server stopped afterwards and the port is closed. |
| 4a. New tests against the base (`git archive origin/main` + the branch's 3 new test files) | PASS. `97 failed, 15 passed` on the base. Every key test fails on the base: pure-question, plain-request, Claude-mode, RR-107 expired-price and all direction tests. The 15 that pass on the base are guards that hold either way (link still open, "not said twice", requests next to questions, one comma form). |
| 4b. Adversarial inputs (57 handoff phrasings against the base and the branch, Claude-mode scripted-model engine path, RR-107 price questions, direction_slips) | **FAIL.** See finding 1. The new code now withdraws a correct handoff for real requests that the base let through. |
| 5. `git merge-tree --write-tree origin/main HEAD` | PASS. Clean (`9aabcbd…`). Also clean against `origin/rr-74-hindi` and `origin/rr-bug-claims-checks`, which share the `app/ai` area. |
| Claude-mode demo_check, llm_smoke | NOT RUN (no key). Needed locally because `app/ai/*` changed. |

## Findings

1. **High (blocking): a regression in Claude mode. Code now cancels the model's correct handoff for some real requests.**
   - **Cause.** `_without_the_wish_to_know` deletes "please" when the sentence mentions later or after renewal and ends with "?" (`_LATER` + `_PLEASE`). `_INFO_WISH` also strips "wonder". `only_a_question`'s check `_requests_of_us` then finds no request. `only_asks_about_a_change` returns True, and `agent.py` then calls `withdraw_person(NOT_PASSED_ON)`.
   - **Reproduced through `handle_inbound` with `ClaudeAssistant`.** The scripted model calls `request_person("policy change: remove the bank's name (endorsement)")` and says "I've asked a person…". The branch ends at `handled_by=assistant`, `handoff_reason=None`, and the owner reads "That is outside what I can answer… to ask for one, type 'talk to a person'." On `origin/main` the same 4 inputs end at `handled_by=operator`.
     - `Please remove the bank's name after renewal?`
     - `Please remove the bank's name later?`
     - `Remove the bank's name after renewal, please?`
     - `I wonder if you could remove the bank's name.`
     - Also, at the rules level: `I need to know nothing more, just remove the bank's name.` (base `only_asks_about_a_change` False, branch True).
   - **Rules broken.** Item 24 and RR-116 ("a message that asks for a change is handed over in code") are now broken by code in Claude mode, where before the model's handoff stood. This is the mirror image of RR-114. A "please" or an imperative change verb must not be removed just because the sentence also says "later" or ends with "?". Nor should "wonder" when it is followed by "if you could/can <change verb>".
   - **Needed.** Failing tests for these inputs in both modes. In simulated mode, `policy_change_reason` returns None for all of them on both base and branch, so they are also missed handoffs there.

2. **Medium (not a regression): RR-116 gaps next to the ticket's own examples.** The branch still neither hands over nor understands these:
   - `Help me get the bank's name removed.` (the ticket lists "Help me remove…" and "Get … removed", but not the two together)
   - `Get my address updated on the policy.`
   - `Have my address changed on the policy.`
   - `I don't want the bank's name on my policy anymore.`
   - `Don't forget to remove the bank's name.`

   For all of them `policy_change_reason` is None and `only_asks_about_a_change` is False, so Claude mode leaves it to the model. The writer's code comment says the "get my address changed" forms are a known item-24 miss. If so, KNOWN_ISSUES should list them, including the "get … removed" with "help me" form.

3. **Low: RR-115 gap.** `Wanted to know if the bank's name can be removed.` is not read as a pure question (`only_asks_about_a_change` False). "Want to know" and "I wanted to…" pass, but the bare past tense "Wanted" does not.

4. **Low: RR-127 check is not wired in.** `language.direction_slips` is not called anywhere in `app/` (it is dead code in production). So a repeat of "₹3,548 se badhkar ₹0" is still not caught at runtime or by any eval or golden set; only the unit tests pin it. The writer says wiring it needs a file outside their list (grounding.py, owned by rr-bug-claims-checks). The orchestrator should either schedule that wiring or record RR-127 in KNOWN_ISSUES. The check also has false positives once it is wired:
   - `₹14,948 se badhiya deal ₹13,000` and `₹15,508 se ghatiya ₹20,000` are flagged, because `badh\w*` and `ghat\w*` also match "badhiya" (good) and "ghatiya" (poor).
   - `Rs 3,548 se badhkar Rs 0` is not checked (only `₹` and `%` count as amounts).

5. **Nit: weak test assertion.** `tests/test_rr_sim_bugs_expired_price.py::test_the_other_expired_turns_are_not_said_twice` parses as `(count<=1 and list_closed in text) or ("expired" in text)`, so its first assertion is close to vacuous.

6. **Note (pre-existing, outside the ticket's examples).** At `payment_pending` after the hold expires, `what are the prices` gets only `render.list_closed` ("…that card is closed once a payment link has been sent") with no "link has expired" wording. RR-107 itself is fixed and verified for "how much is SBI General now?", "is HDFC ERGO cheaper?", "tell me the premium for Bajaj Allianz", "which one should I take?" and the Hinglish "SBI General ka price kya hai?". It does not misfire while the link is open.

**RR-115, Claude-mode half.** No file outside the writer's list was needed. `agent.py` already calls `simulated.only_asks_about_a_change`, so the scripted-model tests show code withdrawing a wrong handoff for all 15 pure questions. That same path causes finding 1.

## Doc lines for the orchestrator

- KNOWN_ISSUES item 24 (if finding 2 is accepted as a known miss): "Simulated and Claude-mode code do not read 'Help me get the bank's name removed', 'Get/Have my address updated/changed on the policy', 'I don't want the bank's name on my policy anymore' or 'Don't forget to remove the bank's name' as change requests. Claude mode leaves the handoff to the model."
- KNOWN_ISSUES (RR-127), unless the wiring is scheduled: "`language.direction_slips` exists but is not called by the reply check. A Hinglish direction slip ('₹3,548 se badhkar ₹0') is not caught at runtime. When it is wired, 'badhiya' and 'ghatiya' need excluding."
