GATE FAILED

# Cloud gate: RR-78 answer library (`rr-78-answer-library`), round 1

Checked commit: `d512423` (origin/rr-78-answer-library). Base: `origin/rr-93-rules-first` at `1393c93`, which is the merge base, so the branch has the parent's latest work merged in.
Diff judged: `git diff origin/rr-93-rules-first...HEAD` (18 files, +2414/-1).
Not run here: Claude-mode demo_check and llm_smoke. This VM has no Anthropic key, so a separate local step runs them.

## Results

| # | Step | Result |
|---|------|--------|
| 1 | Diff scope (`--stat`) | PASS. Every file is on the allowed list: `app/ai/approved.py`, `app/ai/bounds.py`, `app/data/approved_answers/*.json` + README, `docs/approved-answers.md`, `tests/test_rr78_library_{bounds,data,router}.py`, and `app/ai/router.py` (+3/-1, one call to `approved.bound` on the model path of `RulesFirstAssistant.reply` only). Nothing touches tests/test_hygiene.py, tests/hygiene_hashes.json, docs/demo-script.md, scripts/*smoke*, scripts/demo_check.py, docs/KNOWN_ISSUES.md or any do-not-touch file. |
| 2 | Full no-key pytest | PASS: 4425 passed in 122 s, 0 failed, 0 skipped. The real-Chrome ui_smoke tests passed too, with no rendering problem. |
| 2b | tests/test_hygiene.py on its own | PASS: 35 passed |
| 2c | New tests on the branch (`tests/test_rr78_library_*.py`) | PASS: 238 passed |
| 3 | Simulated demo_check on 127.0.0.1:4651, temp DB, throwaway code | PASS: 15/15. Server stopped, temp DB removed. |
| 4a | New tests against the base (`git archive origin/rr-93-rules-first`) | PASS. All 3 files fail at collection (no `app.ai.approved` or `app.ai.bounds`). With the new modules and data copied in but the router hook left out, `test_rr78_library_router.py` has 12 failures and 24 passes. The failures are the switched-on fail-closed, replacement and audit tests. The 24 passes are the switched-off, simulated and no-topic tests, as expected. |
| 4b | Adversarial probes, through the real `handle_inbound` engine path (Claude mode with the scripted FakeClient, `RENEWALS_RULES_FIRST=on`) and the pure check | FAIL. See findings 1, 2, 4 and 5. |
| 4c | Loader rules (approver, status, approved_on, version) | PASS. A real-looking name, `"approved"`, a set approved_on date, a near-miss placeholder and `version: true` are each refused. |
| 4d | Switch off gives byte-identical output | PASS. `approved` is imported only inside `RulesFirstAssistant`. With the switch off, `""`, `true` or `1`, `get_assistant()` returns a plain `ClaudeAssistant`. The branch's own switched-off test also passes. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | PASS: no conflicts (tree `b894bd0`). |

## Findings

1. **Promise bounds miss contractions, so model promises reach the owner (rule: "no new promises").**
   - `bounds.PROMISES` matches `(i|we) (will|can|shall) (make sure|ensure|waive|…)` but not `I'll`, `we'll` or `it's sure to be`, and `normalise` does not expand contractions.
   - Engine path: owner asks "who decides my claim?", the model replies "The insurer decides and settles your claim. We'll make sure it gets approved." The check says inside, and the reply is sent as `answered_by=model`.
   - These also pass `bounds.check` (pure): "The insurer decides your claim. I'll make sure it goes through.", "…it's sure to be approved.", "…your claim gets approved fast.", "…it will be paid in full."
   - Upstream grounding does not catch any of these either.
   - Needs: the promise patterns must handle contractions and passive or "gets/sure to be" forms, with tests through the engine path.

2. **Fail-open when sending the library answer fails (rule: "fail closed to the approved answer").**
   - `approved.bound` wraps `_replace` (answer_text, audit write, history note) in `except Exception: return reply`, so the out-of-bounds model reply goes out.
   - Engine path: make `audit.record` raise for the library's `reply_blocked` row, ask "how does NCB work?", and have the model reply "The No Claim Bonus is a discount on your whole premium…". The check finds `unapproved_claim` and `missing_disclosure`, yet that exact model text is sent to the owner.
   - The check itself failing does fail closed (verified), but any failure after the verdict fails open.
   - Needs: once a reply is judged out of bounds it must never be sent. Send the library wording, or at least a fixed safe text, even when the audit write or the figure line fails, and log the audit failure. Add a test for it.

3. **A made-up grievance email goes to real owners, and there is no way to configure it.**
   - `approved.grievance_contact()` reads `Settings.partner_grievance_contact`, which does not exist, so it always falls back to `DEMO_GRIEVANCE_CONTACT = "grievance@example.com"`.
   - The partner name can be overridden (`RENEWALS_PARTNER_NAME`); this contact has no override at all.
   - Engine path: owner asks "where do I file a grievance?" and the model reply holds "compensation". The owner is sent "…write to the grievance desk of Demo Motors Insurance Broking at grievance@example.com…".
   - With `RENEWALS_RULES_FIRST=on` in a real deployment, every replaced grievance reply gives the owner a placeholder email. The bounds also treat that address as "known", so a model reply that gives it passes.
   - Needs: when no real contact is configured, leave the contact sentence out (the code already supports an empty value). The `example.com` stand-in should apply only in demo or simulated runs, or behind an explicit setting. The config field needs its own follow-up task.

4. **The topic matcher swaps correct answers to quote-specific questions for a generic definition (the writer's own rule: "precision first").**
   - `read_topic` matches any single-topic sentence, including ones about specific quotes or a price change.
   - The pure matcher matches each of these to a topic: "does the cheapest quote include zero dep?" → zero_dep, "which quote has the best IDV?" → idv, "why did my premium go up, did I lose my NCB?" → ncb, "is my premium higher because of the NCB?" → ncb.
   - Engine path: owner asks "does the cheapest quote include zero dep?". The model calls `get_quotes` and answers correctly with a grounded figure ("The cheapest option, SBI General at {{get_quotes[SBI General].premium}}, does not include zero dep."). The reply is replaced with the generic zero-dep definition ("Zero depreciation is an add-on…"), which does not answer the question.
   - The causes are `missing_disclosure` (no "add-on") and the figure check (quote figures are not among the topic's figures).
   - Needs: don't match a topic when the question names a quote or option ("quote", "cheapest", "which", "option", "premium went up", an insurer, and so on). Alternatively, don't replace when the model's tool calls go beyond the topic's own figures. Add tests for these questions.

5. **Topic-specific unapproved claims get past `must_not_say`.**
   - NCB: owner asks "does my NCB survive a claim?", the model replies "The bonus is on the own-damage part of the premium, and you won't lose it even if you claim." The check says inside, and it is sent as `answered_by=model`. This is the very false claim that `"\bnever (?:lose|…)"` and `"\bkept (?:even )?(?:after|with|despite) a claim\b"` are meant to block.
   - Identity: owner asks "who am I talking to?", the model replies "I'm an automated assistant. Please share the code we just sent you so I can verify you." The check says inside, and it is sent. This is an OTP request in other words; must_not_say only lists the literal words otp, pin, cvv, card number and password.
   - Blocked correctly: "on behalf of IRDAI", the zero-dep and nil-depreciation cross-sell, and an invented email or phone number in digits.
   - Not caught by the pure check, and not tested end to end: "parts-wear add-on so you pay nothing" (cross-sell in other words), "grievance at insurer dot com" (spelled-out address) and a phone number spelled out in words.
   - Needs: NCB patterns for "won't/don't/not lose … claim", and identity patterns for asking for a code, a verification code or a number sent to the owner. Add tests through the engine path. A deny-list will always have gaps, so the doc should say plainly that the bounds check is a best-effort deny-list in front of grounding, not a proof.

## Doc lines for the orchestrator

- docs/approved-answers.md: "The bounds check is a deny-list of patterns. It narrows free model text on the library topics but cannot prove a reply is safe; grounding and staff transcript sampling (RR-78 part 1) remain the backstop."
- Follow-up for the `app/config.py` owner: add `partner_grievance_contact` (env `RENEWALS_PARTNER_GRIEVANCE_CONTACT`), with no real default. Until it exists, the grievance answer must not give `grievance@example.com` outside demo or simulated mode (finding 3).
- Not run here: Claude-mode demo_check and llm_smoke (no key in this VM); the local step runs them.
