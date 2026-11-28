GATE FAILED

# Cloud gate: RR-107/114/115/116/127 `rr-bug-sim-handoff`, round 10

Tip judged: `a323db6`. Base: `origin/main` `10014f4`, which is an ancestor of the tip. Diff is `git diff origin/main...HEAD`.
No Anthropic key in this VM. Every suite ran with `env -u ANTHROPIC_API_KEY`. The Claude-mode demo_check and llm_smoke were NOT run here; a separate local step runs them. In this report, "Claude mode" means the scripted-model harness (`ClaudeAssistant` with a fake client, through `handle_inbound`).

## Results

| Step | Result |
|---|---|
| 1. Diff scope (`--stat`) | Pass. Only `app/ai/simulated.py` (+56/-10) and `tests/test_rr_sim_bugs_handoff.py` (+81) changed, both on the allowed list. No edit to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/**`, `scripts/*smoke*` or `scripts/demo_check.py`. |
| Round-9 finding 1 (a "fix it" beside a bank question) | Pass. All 6 rows give `policy_change_reason` None and stay `assistant/None` in the Claude harness. Simulated replies match main: rows 1-5 hand over with "question outside renewal…", which is pre-existing; row 6 hands nothing over. |
| Round-9 finding 2 (`_BARE_OBJECT` over the whole clause) | Pass for the 5 listed rows. Each gives None in both modes with no handoff. |
| Round-9 finding 3 (`Do not the insurers remove … automatically`) | Pass. No handoff in either mode. |
| Round-9 "checked and fine" rows | Unchanged. `Can you fix my address?`, `Please amend my nominee.`, `Rectify…` and `Replace…` hand over `policy change outside renewal` in both modes. The how-to and past-tense rows hand nothing over. `Don't change my address, but remove the bank's name.` still hands over the removal. |
| 2. Full no-key pytest | 8472 passed, 6 failed, 2 skipped, 9 xfailed (308 s). The 6 failures are pre-existing: the same 6 fail identically on an `origin/main` copy, and the branch touches nothing they test. They are `tests/drills/test_drills_harness.py::test_run_all_writes_one_report_and_explains_every_failure`, `test_drills_idempotency.py::test_idempotency_known_defect[I8]`, `test_drills_security.py::{test_security_check_passes[S1], test_no_route_answers_without_the_cookie, test_every_failure_is_explained}` and `tests/test_rr44_auth_routes.py::test_every_served_api_route_has_a_minimum_role`. The last one wants a minimum role for `GET /api/console/rm-notifications` and `POST /webhooks/whatsapp`. No ui_smoke test failed. |
| `tests/test_hygiene.py` + `tests/test_rr_sim_bugs_handoff.py` on the branch | 515 passed. |
| 3. Simulated demo_check (127.0.0.1:4651, temp DB, throwaway code) | 15/15 passed. The server was stopped afterwards. |
| 4. New tests against base | On an `origin/main` copy, 56 of 480 tests fail. The failures are the `KEEP_AND_CHANGE_THE_BANK` rows and `Don't remove the bank's name, but fix my address.`, across the rules, simulated and Claude tests. The round-9 regression rows pass on main, as expected: they guard against the branch's own earlier regressions. |
| 4. Adversarial probes (rules, simulated engine, Claude harness, real HTTP) | **Fail**: 4 new regressions vs main, listed below. HTTP confirmed on the simulated server for findings 1-3. |
| 5. `git merge-tree --write-tree origin/main HEAD` | Clean, no conflicts (tree `aa3c453`). |

## Findings

1. **Medium (regression vs main, both modes; HTTP confirmed): a "fix it" about something else, or no request at all, next to a refused bank removal is handed over with the bank's reason.**
   - Cause: the new block at `app/ai/simulated.py:575-583`.
   - `_BARE_OBJECT` (`:537`) now needs the verb before "it", which is right. But "it" there is often a different noun named just before it: the OTP, the page, an error.
   - `refused` is joined across all sentences (`:577`), so a refusal in sentence 1 lends the bank to a "fix it" in sentence 2.
   - A gerund subject ("fixing it is not needed") and "I want to fix it myself" also count.
   - In Claude mode, `agent.py` forces `operator` with this reason over a model that answered in the chat.

   | Owner's message | Branch (rules / simulated / Claude harness) | Main |
   |---|---|---|
   | `Don't remove the bank's name. My OTP is not coming, please fix it.` | loan/bank reason / handed over, "Changing what the policy says about the loan or the bank…" / operator. **HTTP**: renewal 39 `handled_by=operator`, reason `policy change: the loan or the bank's name on the policy` | None / no handoff / assistant |
   | `Don't remove the bank's name, my OTP is not coming, please fix it.` | loan/bank reason in all three | None / no handoff / assistant |
   | `Don't remove the bank's name. I am getting an error, please fix it.` | loan/bank reason in all three | None |
   | `Don't remove the bank's name. The page will not load, please fix it.` | loan/bank reason in all three | None |
   | `Don't remove the bank's name, the OTP failed, please fix it.` | loan/bank reason in all three | None |
   | `Don't remove the bank's name, fixing it is not needed.` | loan/bank reason in all three. **HTTP**: renewal 14 `operator`, loan/bank reason | None |
   | `Don't remove the bank's name, I want to fix it myself with the bank.` | loan/bank reason in all three | None |
   | `Please don't cancel my policy. The website keeps crashing, fix it.` | `policy change outside renewal` / handed over / operator. **HTTP**: renewal 1 `operator`, `policy change outside renewal` | None / handed over as "question outside renewal…" / assistant |

   - These are the round-9 finding 2 shapes again: a person is brought in, for a bank change the owner refused, because of an unrelated or empty request.
   - Contrast: `Don't remove the bank's name. The app shows an error, can you fix it?` and `Please do not cancel my policy, the site is down, fix it.` stay None.
   - A possible direction (the writer decides): credit a bare object only within the sentence that holds the refusal. Do not credit it when that clause or sentence names another subject before the "it" ("X is not coming/failed/won't load…, fix it"). Do not count a gerund subject or "fix it myself".
   - Tests to add: these rows give None and stay `assistant` in the Claude harness, and simulated hands no bank change over.

2. **Medium (regression vs main, simulated; one row both modes; HTTP confirmed): a refusal that uses one of the newly added verbs is not read as a refusal, so the refused change is handed over.**
   - The verbs are fix, edit, replace and rectify.
   - Cause: the new `OTHER_CHANGE` alternative (`:159`) and the `_CHANGE_VERB` additions (`:376`) recognise `fix|amend|alter|rectify|replace|edit`.
   - But `_REFUSAL` (`:446`) is built on `_CHANGE_STEM` (`:443`), which still lacks them. So "Don't fix my address" is a live request, not a refusal.

   | Owner's message | Branch | Main |
   |---|---|---|
   | `Don't fix my address, just send the link.` | simulated hands over `policy change outside renewal`, "That is a change to the policy itself (an endorsement)…" + "I've asked…". **HTTP**: renewal 15 (payment_pending) `operator` | link answered, no handoff |
   | `Don't edit my nominee, just send the link.` | simulated hands over, same reason | link answered |
   | `Don't replace the nominee, show me the prices.` | simulated hands over, same reason. **HTTP**: renewal 48 `operator` | prices shown |
   | `Never fix my address, just send the payment link.` | simulated hands over, same reason | link answered |
   | `Don't rectify my address, I want zero dep.` | rules `policy change outside renewal`; simulated hands over; **Claude harness: code forces operator**. **HTTP**: renewal 2 `operator` | None / no handoff / assistant |

   - This is the refused-change-handed-over failure that RR-114 and round 8 targeted.
   - Direction: give the refusal the same verbs. Use a separate verb list for `_REFUSAL`, not `_CHANGE_STEM`: `_INSTRUCTION_ON_IT` uses `_CHANGE_STEM`, and adding fix/edit there caused round-9 finding 1.
   - Tests to add: these rows hand nothing over, and the link or prices are answered.

3. **Medium (regression vs main, both modes; HTTP confirmed): asking to fix the spelling of the owner's own name, next to a refused bank removal, is handed over as a change to the bank's name.**

   | Owner's message | Branch (all three paths) | Main |
   |---|---|---|
   | `Don't remove the bank's name, but please correct the spelling of my name.` | `policy change: the loan or the bank's name on the policy`, reply "Changing what the policy says about the loan or the bank…". **HTTP**: renewal 19 `operator` with that reason | None / no handoff |
   | `Don't remove the bank's name, please fix the spelling of my surname.` | same | None |

   - Cause: `_BARE_OBJECT` takes "(the) spelling" as the bare object without checking for "of my name/surname" after it.
   - The reason and the reply name the bank the owner kept. This is the round-8 finding 3 shape.
   - Expected: the reason must not name the bank. Either hand over as a change to the owner's name (`policy change outside renewal`) or hand nothing over.

4. **Low (simulated only; the new verbs widen a pre-existing shape): `I will fix my address with the RTO myself.` and `I'll fix my address later myself.` are handed over in simulated with the endorsement reply.**
   - Main did not hand these over ("Sorry, I didn't follow that").
   - `I will change my address with the RTO myself.` is already handed over on main, so the shape is pre-existing; the new `OTHER_CHANGE` verbs extend it to "fix".
   - Claude mode is unaffected (`policy_change_reason` is None). Note it, or keep the new verbs out of statements about what the owner will do.

Pre-existing, not blocking (same on main):
- `Don't edit or remove the bank's name.` and `Doesn't the insurer remove the bank's name automatically` are handed over in simulated with the removal reason.
- The 6 drills and auth-route failures listed in the results table.

Improvements seen (for the record):
- `Don't remove the bank's name, just correct it.` and `… Please correct it.` now hand over with the loan/bank reason in both modes. Main named a removal in Claude mode and missed the request in simulated.
- `Don't remove the bank's name, replace it with HDFC.` and `…, please change it in the summary to HDFC Bank.` now hand over with the loan/bank reason. Main quoted the HDFC ERGO price, or named a removal.
- `Do not touch my address, but remove the bank's name.` is now handed over with the removal reason in both modes. Main missed it.
- Ambiguous, not raised: `Don't cancel my policy, just fix it.` is now handed over with `policy change outside renewal` in both modes (main: no handoff). "It" most likely means the policy.

## Doc lines for the orchestrator
- None for KNOWN_ISSUES from this gate while it fails.
- The 6 drills and auth-route failures (`/api/console/rm-notifications` and `/webhooks/whatsapp` have no minimum role) are on main and need an owner outside this branch.
