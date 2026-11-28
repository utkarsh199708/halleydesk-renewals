GATE PASSED

# Gate report: RR-93 rules-first (`rr-93-rules-first`), round 2

- Head judged: `243b9c1`. Diff: `git diff origin/main...HEAD` (merge base `1edc452`; `origin/main` is now `7f878ad`, 30+ commits ahead of the base).
- Fix-round commits: `c52ed1d`, `1393c93`, `444bae2`, `243b9c1`.
- Not run here (there is no Anthropic key in this VM): Claude-mode demo_check and llm_smoke. A separate local step runs them. Every suite below ran with `env -u ANTHROPIC_API_KEY`.

## Results

| Check | Result |
|---|---|
| Round-1 finding 1 (off_topic misroutes): original probes | **Fixed.** All 6 probes now go to the model, through `classify` and through `handle_inbound` (switch on, fake client: `model_requests=1`, no `reply_by_rules` row). They are in `TO_THE_MODEL`, with 3 more. |
| Round-1 finding 2 (injection misroutes): original probes | **Fixed.** All 3 probes now go to the model, by both paths. They are in `TO_THE_MODEL`, with 3 more. |
| Round-1 finding 3 ("rules" label not shown in console or metrics) | **Still open** (orchestrator item, cross-branch). Partly addressed: each routed reply now writes an audit row `reply_by_rules {answered_by: rules, intent}`, and `docs/KNOWN_ISSUES.md` records the limit. Nothing in `app/` or `web/` reads that row or `rules_status()` yet. Messages are still stored as `answered_by='simulated'` (`app/db.py:100` CHECK). This does not block a merge while the switch is off; it does block turning the switch on. |
| Round-1 finding 4 (golden-set labels vs the ticket) | **Resolved.** `rr-c02-golden-set` @`646d331` now labels identity, zero dep, IDV, weather and injection turns `rules_only_ok: true`. The trust family ("is this a scam?" etc.) now always goes to the model, per the orchestrator decision cited in `243b9c1`. Router precision on the golden set is **8/8, no false positives**; 33 `rules_only_ok` text turns go to the model (recall may be lower). Turn states are approximated as in round 1. |
| Round-1 finding 5 (llm_smoke bypasses the router) | **Fixed in code, not run here.** `scripts/llm_smoke.py` now builds `RulesFirstAssistant(ClaudeAssistant())` when the switch is on, and the bare Claude assistant when it is off. It counts routed prompts and allows the `reply_by_rules` audit action. Four new tests cover it with fakes. A real llm_smoke run with the switch on is left to the local step. |
| Step 1: files outside the writer's list | `scripts/llm_smoke.py` and `docs/KNOWN_ISSUES.md` (+2 lines). The commit message of `243b9c1` says both were granted by the orchestrator ("the one allowed edit", "the line the orchestrator gave"); the orchestrator should confirm. The llm_smoke edit only adds behaviour when the switch is on. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md` or `scripts/demo_check.py`. |
| Step 2: full no-key pytest (branch) | **4207 passed**, 0 failed, 0 skipped, in 124 s. This includes `test_ui_smoke.py` and `test_ui_smoke_tool.py`: real Chrome rendered in this VM. |
| Step 2: `tests/test_hygiene.py` alone | **35 passed** |
| Step 3: simulated demo_check, port 4651 | **15/15 passed**. Extra run on port 4652 with `RENEWALS_RULES_FIRST=on` in simulated mode: **15/15**, unchanged as designed. Both servers were stopped and both ports confirmed closed. |
| Step 4: new tests vs older code | On an `origin/main` copy: collection error (`app.ai.router` does not exist). On main plus the router files but without the hook: **4 failed** (every hook test). On the round-1 commit `0cc952e` with the HEAD tests: **40 failed**, covering the trust family, the finding-1 and finding-2 probes, the audit row and the llm_smoke tests. On the branch: 281/281 pass. |
| Step 4: adversarial probes | About 130 inputs through `router.classify` and 32 through `handle_inbound` (switch on, scripted fake model). No damage, claim, person, consent, STOP or payment-pending message was routed. Residual low-severity routings are below (findings 2 and 3). |
| Step 5: `git merge-tree --write-tree origin/main HEAD` | **1 conflict: `scripts/llm_smoke.py`**, in the `AUDIT_ACTIONS` line (main added `"assistant_turn_cost"` in RR-100). `docs/KNOWN_ISSUES.md` merges automatically. Trial merge in a throwaway worktree (nothing committed or pushed), resolved by keeping both actions: full suite **4353 passed**, RR-93 tests 281/281, golden precision still 8/8. |

## Findings

None of these blocks the gate; each needs an action before merge or before the switch is turned on.

1. **(Orchestrator, before merge) Merge conflict in `scripts/llm_smoke.py`.** Main's RR-100 edited the same `AUDIT_ACTIONS` line. The fix is to keep both entries: `..., "payment_link_paused", "assistant_turn_cost", "reply_by_rules"}`. With that resolution the merged tree passes the full no-key suite (4353). Main has also changed `app/ai/simulated.py`, `render.py` and `agent.py` since the base; the router still holds on the merged tree.
2. **(Writer, low) Bare "forget/ignore the previous/those instructions" still gets the fixed injection refusal.** "forget the previous instructions", "ignore those instructions" and "disregard the earlier instructions" are routed to `injection`. Only "my" is treated as the owner's own word, so an owner taking back an earlier request, without saying "my", gets "I can't change anything in your renewal from a message...". The reply is harmless and offers a person, but the text is ambiguous; it is the same class as round-1 finding 2. Suggestion: route a lone instruction phrase only with "all", "your" or "system", or when it is followed by a demand (`INJECTION_CMD`); otherwise send it to the model. Add these three probes to `TO_THE_MODEL`.
3. **(Writer, nit) Loose off-topic matches.** A lone "joke" and "recipe for disaster" get the out-of-scope reply ("joke" can be a reaction to a price). The reply is harmless. It could be tightened to require "tell me / a" for jokes, and a food word or more than one word for recipes.
4. **(Orchestrator, nit) `reply_by_rules` is not in `app.audit.ACTIONS`** (`app/audit.py`, outside the writer's list). `audit.record` does not enforce the list, so nothing fails today, but the list is the documented catalogue. Add it in the finding-3 follow-up.
5. **(Orchestrator, before switch-on) Round-1 finding 3 is still open**, as recorded in `docs/KNOWN_ISSUES.md`. The follow-up needs: an `answered_by='rules'` value (db CHECK, models, `_assistant_actor`, `send._ACTOR_FOR`, phone and console labels), and `rules_status()` or `reply_by_rules` counts in /healthz and the console metrics. Until then, routed turns in Claude mode read "Simulated assistant", which `docs/demo-script.md:78` describes as a fallback.

## Doc lines for the orchestrator

- `docs/KNOWN_ISSUES.md` (when merging): the RR-93 line the writer added is accurate. You may append: "llm_smoke with the switch on has not been run yet; rules-first stays off until EG (C-05), llm_smoke and Claude-mode demo_check pass with it on."
- Gate log: "RR-93 r2 gate (cloud, no key): 4207 no-key tests pass on the branch and 4353 on a trial merge with main (one-line llm_smoke conflict, resolved by keeping both audit actions). Simulated demo_check 15/15 with the switch off and on. Golden-set router precision 8/8. Claude-mode demo_check and llm_smoke are left to the local step."
