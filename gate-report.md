GATE PASSED

# Cloud gate: `rr-bug-sim-handoff` round 5 (RR-107, RR-114, RR-115, RR-116, RR-127)

Judged: `origin/rr-bug-sim-handoff` @ `ac40daf` (checked out detached, read-only), diff `git diff origin/main...HEAD`
(merge-base `4d84121`). origin/main tip at gate time: `7e22b31`.

## Results

| # | Check | Result |
|---|-------|--------|
| 0 | Previous findings to re-probe | None listed for this round (the PREVIOUS FINDINGS section was empty), so nothing to re-probe. The tests from earlier rounds (gate rounds 2-5, review of PR 38) are all in the branch's test files and pass. |
| 1 | Files changed (`--stat`) | 5 files: `app/ai/simulated.py`, `app/ai/language.py`, NEW `tests/test_rr_sim_bugs_direction.py`, `tests/test_rr_sim_bugs_expired_price.py`, `tests/test_rr_sim_bugs_handoff.py`. All in the allowed list. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/**`, `scripts/*`, `app/ai/agent.py` or any other file. |
| 2 | Full no-key pytest (branch) | `env -u ANTHROPIC_API_KEY nice -n 10 .venv/bin/python -m pytest -q -p no:cacheprovider`: **5706 passed**, 0 failed, 0 skipped, 175 s. The real-Chrome ui_smoke tests ran and passed. |
| 2b | `tests/test_hygiene.py` on its own | **35 passed** |
| 2c | The branch's new test files | **391 passed** (handoff, expired_price, direction) |
| 2d | Full no-key pytest on the merged tree (`merge-tree` result `90c2c5f` with current main) | **6086 passed**, 0 failed |
| 3 | Simulated demo_check (127.0.0.1:4651, temp DB, throwaway access code) | **15/15 passed**. Server stopped afterwards; nothing left listening on 4650-4699 or 4300. |
| 4a | New tests against a `git archive origin/main` copy | **254 failed, 137 passed**. All key tests fail on main: pure questions (RR-114/115), plain requests (RR-116, sim and Claude), wish-to-keep refusals, the expired-price wording (RR-107, 8 tests), `direction_slips` (RR-127, function absent on main). The ones that pass on main are guard tests (e.g. "open link is not called expired", Claude-mode keep-the-bank where main already left it with the assistant). |
| 4b | Adversarial probes (rules, the simulated engine path, Claude mode with a scripted model, and the real HTTP path) | 99 probes, 97 behave correctly. The 2 that don't are one form that behaves the same on main (see note A). Details below. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean (tree `90c2c5f`), no conflicting files. |
| - | Claude-mode demo_check and llm_smoke | **NOT run here** (no Anthropic key in this VM). A separate local step runs them. `app/ai` changed, so llm_smoke is required there. |

### Adversarial probes (4b)

All of these ran through `policy_change_reason` / `only_asks_about_a_change` and through `SimulatedAssistant.reply` (state `quotes_shown`). The pure questions also ran in Claude mode with a scripted model that hands over twice.

- **A wish for information is not a request (RR-114/115)**: no handoff in either mode for:
  - "I'd like to find out whether the bank's name can be removed after renewal."
  - "Just curious, can the hypothecation be removed after the renewal?"
  - "I need to check if my address can be updated on the policy."
  - "Tell me whether a refund is possible if I cancel."
  - "Kindly let me know if the bank name can be removed later."
  - "I'm trying to understand if the financier's name gets removed after renewal."
  - "Help me understand whether the bank's name can be removed."
  - "Quick question - can I get a refund if I cancel later?"
- **A question followed by a request is still a request**: handed over for:
  - "I want to know if the bank's name can be removed, and if so please remove it." (BANK)
  - "I want to know the price. Also remove the bank's name." (BANK)
  - "I want to know if I can cancel. Cancel my policy." (CHANGE)
- **Plain requests are handed over (RR-116)**, each with "I've asked" and no offer:
  - Bank: "Remove the hypothecation from my policy.", "Please get the financier's name taken off.", "I'd like the bank removed from my policy.", "Can someone take the bank's name off my policy?", "Hypothecation removal please."
  - Change: "I want my address changed.", "We'd like our nominee updated.", "Help me get my address changed.", "Could someone update my address?"
- **Refusals ask for nothing; a request next to a refusal stands**:
  - No handoff: "Never remove the bank's name.", "Please don't cancel my policy.", "Don't remove the bank's name yet.", "No need to change my address."
  - Handed over, and the reason names what was asked for: "Don't update my address but please remove the bank's name." (BANK), "Don't remove the bank's name. Update my address." (CHANGE), "I don't want the bank's name removed, but change my nominee." (CHANGE)
- **No false handoffs**: "Let's change the topic, what is the price of SBI General?" was answered with the price. "I just want to pay, send the link." got the normal choose-first reply.
- **Expired hold (RR-107)**: at `payment_pending` 7 days after the link was made, every one of these opened with the same expired-link wording, and the Hinglish one in Hinglish:
  - "how much is SBI General now?", "SBI General price?", "what's the cheapest one?", "Is Bajaj Allianz cheaper than SBI General?", "price batao SBI General ka" (Hinglish)
  - With a 30-day hold that is still open, "how much is SBI General?" did not say "expired".
- **`direction_slips` (RR-127)**: 11/11 correct.
  - Flagged: "₹3,548 se badh kar ₹0" (spaced), "went up from ₹3,548 to ₹0", "dropped from Rs. 3,548 to Rs. 4,000", "20% se badhkar 0%", "₹15,508 se zyada hokar ₹14,948".
  - Not flagged: "se kam hokar ₹0", "se badhkar ₹4,000", "se ghatkar ₹0", a pair with no verb, "badhiya", "₹14,948 se zyada hokar ₹15,508".
- **Real HTTP path** (`/api/sim/conversations/{id}/inbound` on the 4651 server, Rohan after reset):
  - Stayed with the assistant, no reason: "I want to know if the bank's name can be removed after renewal.", "If I want to cancel later, is there a refund?", "Please don't remove the bank's name. I'm only asking: can it be removed later, after renewal?", "I need to know whether cancelling my policy gives a refund?"
  - `operator` with the right reason: "I want the bank removed." and "Take the bank's name off my policy." (bank reason), "Could the team remove the bank's name, please?" (bank reason), "I'd like my address updated on the policy." (`policy change outside renewal`).

## Findings

(none blocking)

### Non-blocking notes for the orchestrator

A. **Same behaviour on main, not introduced by this branch.** An instruction that starts with "Get" or "Have", has a participle, and ends in "?" is read as a pure question:
   - The forms: "Get the bank's name removed after renewal?", "Get the bank's name removed?", "Have my address changed after renewal?", "Get my address updated?"
   - Simulated mode: `policy_change_reason` returns None and nothing is handed over.
   - Claude mode: `only_asks_about_a_change` is True, so code withdraws the model's correct `request_person`.
   - The cause: `_IMPERATIVE` in `app/ai/simulated.py` covers remove/change/.../take…off but not get/have + participle.
   - The same sentence ending in "." is handed over correctly, and so is "Please get the bank's name removed after renewal?".
   - Origin/main gives the same result on all four (checked against the `git archive origin/main` copy), so it is not a regression. It is a gap next to the RR-116 rule this branch adds.
   - The form is ambiguous: it can mean "[Can I] get … removed?". The orchestrator decides whether to ticket it or list it under KNOWN_ISSUES item 24.

B. **RR-127 is not wired in yet.** `app.ai.language.direction_slips` exists and is tested, but nothing in `app/` calls it. The hook belongs in `app/ai/grounding.py`, which is owned by `rr-bug-claims-checks`. The module docstring says so, and the writer's report should give the one-line hook. Until it is hooked in, a Claude reply with "badhkar … ₹0" is not blocked.

C. **RR-115 Claude-mode half needed no file outside the list.** `app/ai/agent.py` already calls `simulated.only_asks_about_a_change` / `policy_change_reason`, so the fix in `simulated.py` reaches Claude mode. The scripted-model tests (`test_in_claude_mode_*`) show code withdrawing a wrong handoff and forcing a right one.

D. **Claude-mode demo_check and llm_smoke must still run locally before merge**, because `app/ai/*` changed.

## Doc lines for the orchestrator (suggested; this gate did not touch docs/KNOWN_ISSUES.md)

- KNOWN_ISSUES item 24 (if note A is not ticketed): "An instruction that starts with get/have, has a participle and ends in '?' ('Get the bank's name removed?', 'Have my address changed after renewal?') is read as a question. Simulated mode does not hand it over, and in Claude mode code withdraws the model's handoff. The same sentence ending in '.' is handed over."
- KNOWN_ISSUES (RR-127), until the grounding hook lands: "`language.direction_slips` finds a rise/fall verb that goes against its two amounts ('₹3,548 se badhkar ₹0'), but the reply check does not call it yet. The hook in app/ai/grounding.py is pending on the rr-bug-claims-checks branch."
