GATE FAILED

# Cloud gate: rr-bug-sim-handoff (RR-107, 114, 115, 116, 127), round 8

- Branch tip judged: `166a65d` ("RR-114, RR-116: a refused change next to a request for another is handed over for what is asked"). It sits on `d501314`, a merge of `origin/main` `c45c29d`. `git diff origin/main...HEAD` is this one fix commit.
- Base for "regression" below: `origin/main` `c45c29d`, the merge target (it already holds PR #38). `1edc452` (the original pre-change base) is also shown where it matters.
- No Anthropic key exists in this VM. Claude-mode `demo_check` and `scripts/llm_smoke.py` were **not run here**. A separate local step runs them. The Claude-mode results below come from the scripted model the repo's own tests use: `_claude_turn` in `tests/test_rr_sim_bugs_handoff.py`, which goes through `handle_inbound` and `ClaudeAssistant`. Each input was run two ways: the model answers in the chat, or the model hands over with the loan reason.

## Results

| # | Step | Result |
|---|------|--------|
| 0.1 | Previous finding 1, part 1 (simulated: "it" / "its" after a refused removal) | **Fixed.** All 4 inputs are now handed over with `policy change: the loan or the bank's name on the policy`. The reply is "Changing what the policy says about the loan or the bank…". Same on the engine path and over HTTP. |
| 0.2 | Previous finding 1, part 2 (Claude: code forces the refused removal as the reason) | **Fixed.** `policy_change_reason` now gives the loan reason for all 3 inputs. Whether the model answers in the chat or hands over, the row ends `operator` with the loan reason. |
| 0.3 | Previous finding 1, part 3 (Claude: code withdraws the model's correct handoff) | **Fixed.** `only_asks_about_a_change` = `False` for both inputs. The model's handoff stands. Simulated mode hands over with the loan reason. |
| 0.4 | Previous finding 1, part 4 (simulated names the refused removal) | **Fixed.** All 4 "… but update / change / correct the bank's name" inputs are handed over with the loan reason in both modes. No reply says "Removing the bank's name". |
| 0.5 | Previous finding 2 (the 6 new round-7 examples) | **Fixed.** All are handed over with the loan reason in both modes. No price quote, no "didn't follow", no removal reason. This includes "Do not remove the financier, but change it to HDFC Bank." (it was a price quote on main). |
| 1 | `git diff origin/main...HEAD --stat` | 2 files: `app/ai/simulated.py` (+35/−8) and `tests/test_rr_sim_bugs_handoff.py` (+17). Both are in the writer's list. No edit to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/**`, `scripts/*smoke*` or `scripts/demo_check.py`. Nothing is outside scope. |
| 2 | Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 … pytest -q -p no:cacheprovider`), run because this is round 8 | **6918 passed**, 0 failed, 257.6 s. The real-Chrome ui_smoke tests ran inside this run and passed. |
| 2b | `tests/test_hygiene.py` on its own | 35 passed |
| 2c | Files the fix touched, plus `tests/test_simulated.py` and the expired-price tests | `test_rr_sim_bugs_handoff.py` + `test_rr_sim_bugs_expired_price.py` + `test_simulated.py`: 518 passed |
| 3 | Simulated demo_check (port 4651, temp DB under /tmp, throwaway code) | **15/15 passed** in 0.4 s. The server was stopped and the temp DB removed. Port 4300 was not used. |
| 4a | Branch's `tests/test_rr_sim_bugs_handoff.py` against `git archive origin/main` | 52 failed, 351 passed. The 12 new `KEEP_AND_CHANGE_THE_BANK` sim tests all fail on main. Against `1edc452`: 256 failed / 147 passed. The tests fail first, as required. |
| 4b | Adversarial: a refused bank / policy change plus a normal renewal request (engine path, `quotes_shown` / `insurer_chosen` / `payment_pending`, then HTTP) | **Regressions, see finding 1.** Insurer switches, a zero-dep plan change, "update the quote" and payment-link fixes are now handed to a person as a bank-name or policy change. |
| 4c | Adversarial: a refused change plus a payment-link request | **Regression, see finding 2.** "… just send the payment link again" now gets "outside what I can answer". |
| 4d | Adversarial: a refused bank change plus an address fix | **Wrong reason, see finding 3.** |
| 4e | Adversarial: pure questions with the new verbs (fix / replace / edit) and refusal + question | 9 inputs. Each stays in the chat with no handoff in both modes, for example "Can the spelling of the bank's name be fixed later?", "I want to know if the bank's name can be fixed.", "Don't remove the bank's name. Can the spelling be fixed after renewal?" and "If I want to fix the bank's name later, is there a fee?". 1 exception: finding 4. |
| 4f | Adversarial: RR-116 plain requests with the new verbs | "Please fix the bank's name.", "Fix the spelling of my bank's name.", "Amend the bank's name please." and "I want the bank's name fixed on my policy." are handed over with the loan reason in both modes. "Replace the financier with HDFC Bank." is now forced in Claude mode too (on main only the model did it). "Rectify my address on the policy." and "Please edit my address on the policy." get "Sorry, I didn't follow that." This is the same on main and on `1edc452` (pre-existing, not a regression; see the doc lines). |
| 4g | Adversarial: refusals only | "Do not remove the bank's name.", "Please don't remove the bank's name, my loan is still running." and "Don't change anything on the policy, just fix the link please." hand nothing over in either mode. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean, no conflicts (tree `eaa25a5`). |

## Findings

1. **High (regression vs main, both modes): a refused bank or policy change next to an ordinary renewal request now hands the renewal to a person.** Code reads the request as a change to the bank's name or to the policy.

   The cause is the new fallback at `app/ai/simulated.py:565-572`. After `about_bank` and `about_other` fail, any sentence that holds an ask word and a change verb is credited to the topic of the refused clause, which is the loan reason when the refused clause names the bank. The fallback never checks that the request names no topic of its own, such as the insurer, the quote, the add-ons or the payment link. The simulated `_REFUSAL` branch at `:739-746` then forces the handoff before the insurer, price and payment intents run. In Claude mode the same reason makes code force `operator` over a model that answered correctly in the chat.

   | Owner's message | Branch (both modes) | Main |
   |---|---|---|
   | `Don't remove the bank's name, I want to change the insurer to ICICI Lombard.` | handed over (loan reason) | simulated shows "To choose ICICI Lombard, tap 'Choose ICICI Lombard' in the list below." with the list. Claude code leaves the model's chat answer alone. |
   | `Don't remove the bank's name. Please change my insurer to Tata AIG.` | handed over (loan reason) | Tata AIG price + list |
   | `Don't remove the bank's name, but change the insurer to Bajaj Allianz.` | handed over (loan reason) | Bajaj Allianz price + list |
   | `Don't remove the bank's name. I want to change my plan to zero dep.` | handed over (loan reason) | answered with the zero-dep figures |
   | `Please don't remove the bank's name, just update the quote.` | handed over (loan reason) | no handoff |
   | `Don't remove the bank's name, just change the add-ons.` | handed over (loan reason) | no handoff |
   | `Don't remove the bank's name, can you fix the price card, it shows wrong numbers.` | handed over (loan reason) | no handoff |
   | `Don't cancel my policy, just fix the payment link, it's not working.` | handed over (`policy change outside renewal`, reply "That is a change to the policy itself (an endorsement)…") | no handoff in either mode |
   | `Don't cancel my policy, just replace the old payment link with a new one.` | same as the row above | same as the row above |

   More detail:
   - The insurer-switch input does the same at `insurer_chosen`. Over HTTP (`POST /api/sim/conversations/{id}/inbound`, simulated server) the first 2 rows end `handled_by=operator`, and the reply is "Changing what the policy says about the loan or the bank…" followed by "I've asked a member of the … team to help."
   - The last 2 rows come from adding `fix` and `replace` to `_CHANGE_VERB` together with the same fallback.
   - The owner asked to keep the bank's name and to go on with the renewal. Instead, a person takes the conversation and the reason says a change to the loan or the bank's name was asked for. This is the RR-114 failure in another form: code hands over, and names a change the owner did not ask for.
   - Tests to add: the rows above must keep the renewal flow and hand nothing over in both modes.
   - A possible direction (the writer decides): credit a request to the refused topic only when the request names nothing (an "it/its/that" pronoun or "the spelling"), as the code comment says. Do not credit it when the request names an insurer, a price, the quote, an add-on, a plan or the link.

2. **Medium (regression vs main, simulated): a payment-link request after a refused change gets "outside what I can answer".** Inputs: `Don't remove the bank's name, just send the payment link again.` and `Don't remove the bank's name, just resend the link please.`.
   - At `payment_pending`, main answers "Payment happens only on the payment page of the link in this chat…". At `insurer_chosen`, main answers "To create the payment link, tap Confirm and pay on the summary above.".
   - The branch answers "That is outside what I can answer in this renewal chat, and nothing has been changed" in all 3 states (HTTP at `quotes_shown` too). Nothing is handed over.
   - The cause: the fix removed the guard `BANK.search(text) and (BANK.search(live_text) or not live_text.strip())` (old `:720`, now `if BANK.search(text):` at `:747`). A message whose only bank mention is in the refused clause now falls into the bank branch.
   - The owner trying to pay is told the assistant cannot help.

3. **Medium (new wrong reason): `Don't remove the bank's name, but fix my address.` is handed over with the loan / bank's-name reason in both modes.**
   - The owner kept the bank's name and asked for an address fix, so the reason should be `policy change outside renewal`. The reply also talks about "the loan or the bank".
   - Cause: `OTHER_CHANGE` (`simulated.py:140`) does not match "fix my address", so `about_other` is empty and the new refused-topic fallback (`:567-570`) names the refused bank.
   - Main gave no handoff, and in Claude mode it withdrew the model's handoff (`only_asks` = True), which was also wrong. `1edc452` gave the removal reason. The branch now hands over, which is right, but it names the topic the owner refused.

4. **Low (regression vs main, simulated): a question with no "?" that opens with "Does not" / "Did not" is now handed over.**
   - `Does not the insurer remove the bank's name automatically` gets a handoff with `remove the bank's name (endorsement)` and the reply "Removing the bank's name after a loan is closed…".
   - Main and `1edc452` both keep it in the chat with no handoff.
   - Cause: the lookahead `(?:does|do|did)(?!\s+not\b)` at `simulated.py:326` also stops "does not" and "did not" questions from counting as questions. Only "Do not <verb>" instructions were meant.
   - Claude mode is unaffected for this input (the model's answer stands), but `only_asks_about_a_change` is now `False`.
   - Only the "Does not" form was probed. "Did not" goes through the same lookahead.

5. **Low (simulated, new): `Don't remove the bank's name, I'll fix it with the bank myself.` is now handed over with the loan reason.**
   - The owner says they will handle it themselves and asks nothing.
   - Main: "outside what I can answer, nothing has been changed", no handoff. `1edc452` handed it over with the removal reason.
   - Cause: `fix` in `_CHANGE_VERB` means `_is_a_refusal` no longer treats the sentence as a refusal, so the simulated bank branch hands over. `policy_change_reason` is `None`, so Claude-mode code does not force anything here.

## Lines for the orchestrator to add to docs (not added here)

- RR-107 / RR-114–116 PR: Claude-mode `demo_check` and `llm_smoke` were not run in the cloud gate (no key). The local step is the evidence.
- KNOWN_ISSUES item 24 (pre-existing on main and `1edc452`, not caused by this branch): "'Rectify my address on the policy.' and 'Please edit my address on the policy.' get 'Sorry, I didn't follow that.' in simulated mode with no handoff, and Claude-mode code does not force one. `OTHER_CHANGE` does not know 'rectify' / 'edit' / 'fix' for an address. 'I need to know whether the address can be edited after renewal.' also gets 'didn't follow' (no handoff, but no answer either)."
- RR-127: `app.ai.language.direction_slips` is still not called from the reply check (`app.ai.grounding`, owned by another branch). Unchanged from round 7.
