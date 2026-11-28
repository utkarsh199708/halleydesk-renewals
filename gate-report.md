GATE FAILED

# Cloud gate: RR-107/114/115/116/127 `rr-bug-sim-handoff`, round 9

Tip judged: `8538362` (detached `origin/rr-bug-sim-handoff`), base `origin/main` `10014f4`. Diff: `git diff origin/main...HEAD`.
No Anthropic key in this VM. Only no-key suites were run. **Claude-mode demo_check and llm_smoke were NOT run here**: a separate local step runs them. "Claude mode" below means the scripted-model harness in `tests/test_rr_sim_bugs_handoff.py` (`_claude_turn` with a model that answers in the chat, real `ClaudeAssistant` + `handle_inbound`).

## Results

| Step | Result |
|---|---|
| 1. Diff scope (`--stat`) | `app/ai/simulated.py` (+57/-9), `tests/test_rr_sim_bugs_handoff.py` (+50). Both are in the writer's list. No edits to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/**, scripts/*smoke*, scripts/demo_check.py. |
| Previous findings 1-4 re-probed (sim + Claude harness, states quotes_shown / insurer_chosen / payment_pending) | **All pass** (table below) |
| Previous finding 5 | **Not re-probed**: its text was cut off in the gate prompt ("5. **Low (simulated, new): `" and nothing more). |
| 2. Full no-key pytest | **6964 passed**, 0 failed, 0 errors (240 s). The real-Chrome ui_smoke tests passed too. |
| 2b. `tests/test_hygiene.py` + `tests/test_rr_sim_bugs_handoff.py` alone | 484 passed |
| 3. Simulated demo_check (127.0.0.1:4651, temp DB under /tmp, throwaway access code) | **15/15 passed**. Server stopped afterwards. |
| 4a. Branch test file run on a `git archive origin/main` copy | 56 failed / 393 passed. The new KEEP_AND_CHANGE_THE_BANK and "fix my address" cases fail on main as they should. The new KEEP_THE_BANK and "Does not/Did not" rows pass on main, which is expected: they guard against the round-8 regressions. |
| 4b. Adversarial probes (36 inputs, branch vs main) + HTTP | **2 regressions vs main and 1 low finding** (below) |
| 5. `git merge-tree --write-tree origin/main HEAD` | clean (`55fed30…`), no conflicts |
| Port 4300 | not used |

### Previous findings: re-probe (branch)

| # | Input(s) | Branch now | Verdict |
|---|---|---|---|
| 1 | The 9 "Don't remove the bank's name / Don't cancel my policy, <renewal request>" rows | `policy_change_reason`=None. Simulated: no handoff. ICICI → "To choose ICICI Lombard, tap…" + list. Tata AIG / Bajaj → price + list. Zero dep → zero-dep figures. Payment-link rows → the state's payment answer (better than main, which said "outside what I can answer"). Claude harness: `assistant/None` in every state. | fixed |
| 2 | `…just send the payment link again.`, `…just resend the link please.` | quotes_shown: "To go ahead, open the list…". insurer_chosen: "To create the payment link, tap Confirm and pay…". payment_pending: "Payment happens only on the payment page…". No handoff. Same as main. | fixed |
| 3 | `Don't remove the bank's name, but fix my address.` | Both modes `policy change outside renewal`. Reply "That is a change to the policy itself (an endorsement)…", with no mention of the loan or the bank. | fixed |
| 4 | `Does not … automatically`, `Did not … automatically` | No handoff, `only_asks_about_a_change`=True, "outside what I can answer…" | fixed |

Nothing outside scope was added.

## Findings

1. **High (regression vs main, Claude mode): a question about the bank's name, next to a request to fix something else with "fix it" or "fix that", makes code hand over with the bank-removal reason.**
   - Cause: `_INSTRUCTION_ON_IT` (`app/ai/simulated.py:538`) now also matches `fix\w*|edit\w*`.
   - The fallback at `:584-590` credits any "fix it" in an asking sentence to the bank whenever `BANK` appears anywhere in the message, including in a separate question sentence. `BANK_REMOVAL` on `asked_for` then picks "removed" out of the question.
   - `agent.py` forces `operator` with that reason over a model that answered in the chat.

   | Owner's message | Branch `policy_change_reason` / Claude harness | Main |
   |---|---|---|
   | `The link is broken, please fix it. Is the bank's name removed automatically after renewal?` | `remove the bank's name (endorsement)` / operator | None / assistant |
   | `Can the bank's name be removed later? The link does not open, please fix that.` | `remove the bank's name (endorsement)` / operator | None / assistant |
   | `Is the bank's name removed after renewal? Also my payment link is broken, fix it please.` | `remove the bank's name (endorsement)` | None |
   | `Will the bank's name come off after renewal? And the price card looks wrong, please fix it.` | `the loan or the bank's name on the policy` / operator | None / assistant |
   | `Does the bank's name come off by itself after renewal? Please edit it on the summary, my car number is wrong.` | `the loan or the bank's name on the policy` | None |
   | `Don't cancel my policy, please fix this, I am confused.` | `policy change outside renewal` / operator (simulated also hands over with "That is a change to the policy itself…") | None / assistant, simulated no handoff |

   - Causation was checked. With the round-8 `_INSTRUCTION_ON_IT` (no `fix|edit`), all of the first 5 rows return None.
   - Simulated replies to rows 1-5 match main: both hand over with "question outside renewal…", which is pre-existing.
   - This is the RR-114 failure again: code hands over a pure question about the bank's name and names a removal the owner did not ask for.
   - Tests to add: these rows give `policy_change_reason` None and stay `assistant` in the Claude harness.

2. **Medium (regression vs main, both modes): the new "names nothing" fallback credits an unrelated request, or no request at all, to the refused bank.**
   - Cause: `_BARE_OBJECT` (`:537`, used at `:576`) searches the whole live clause. Any "it/that/this/details" counts, even when it is not the object of the change verb ("it is wrong", "about it"). Every object missing from `_RENEWAL_PART` then falls to `HANDOFF_LOAN`.

   | Owner's message | Branch (both modes) | Main |
   |---|---|---|
   | `Don't remove the bank's name, I want to change my mind about it.` | handed over, `the loan or the bank's name on the policy`. Reply "Changing what the policy says about the loan or the bank…" + "I've asked a member of the … team". **HTTP confirmed** on the simulated server: renewal 19 ended `handled_by=operator`. | no handoff |
   | `Don't remove the bank's name, please change my email, it is wrong.` | handed over, loan/bank reason | no handoff |
   | `Don't remove the bank's name, change the vehicle colour, it is wrong.` | handed over, loan/bank reason | no handoff |
   | `Don't remove the bank's name, just fix the registration number, it is wrong.` | handed over, loan/bank reason | no handoff (`only_asks`=True) |
   | `Don't remove the bank's name, just fix the details.` | handed over, loan/bank reason | no handoff |

   - The first row asks for nothing, yet a person is brought in for a bank change the owner just refused.
   - The other rows ask about something else: email, colour or RC number. The reason and reply name the bank the owner kept, which is the round-8 finding 3 shape.
   - Causation was checked. With `_BARE_OBJECT` disabled, all 5 rows return None.
   - A possible direction (the writer decides): count a bare object only when it is the direct object of the change verb (`<verb> (it|its|that|this|them|the spelling|the details)`), and not when it is the subject of a later clause ("it is wrong") or follows "about". Apply the same tightening to finding 1: a "fix it" in one sentence should not take a topic from a separate question sentence.

3. **Low (simulated, new): `Do not the insurers remove the bank's name automatically` (no "?") is now handed over with `remove the bank's name (endorsement)`.**
   - Main kept it in the chat (`only_asks`=True). The cause is the `do(?!\s+not\b)` lookahead at `:328`, which round 8 asked for to cover "Do not remove…" instructions.
   - The phrasing is rare. Claude mode is unaffected (`policy_change_reason` is None). Note it, or let the lookahead require a change verb right after "do not".

Pre-existing, not blocking (same on main):
- `Don't edit or remove the bank's name.` is handed over in simulated with the removal reason.
- `Doesn't the insurer remove the bank's name automatically` is handed over in simulated.

Checked and fine: `Can you fix my address?`, `Please amend my nominee.`, `Rectify my address on the policy.` and `Replace the old address on my policy please.` are now handed over with `policy change outside renewal` in both modes (RR-116 direction). `How do I fix my address…?`, `I want to know how to fix my address…` and `I fixed my address with the RTO already.` hand nothing over. `Don't change my address, but remove the bank's name.` still hands over the removal.

## Doc lines for the orchestrator
- None for docs/KNOWN_ISSUES.md from this round. Claude-mode demo_check and llm_smoke still need the separate local run.
