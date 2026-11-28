GATE FAILED

# Cloud gate: rr-bug-sim-handoff (RR-107, 114, 115, 116, 127), round 6

- Branch tip judged: `2d1918b` (merge of `origin/main` `690f190` into the branch). The writer's last commit is `dae7d60`.
- The diff judged is `git diff origin/main...HEAD`. Git found two merge bases and used `690f190`.
- **Already on main.** `origin/main` (`22805c4`) is "Merge pull request #38 from utkarsh199708/rr-bug-sim-handoff". It merged `ac40daf`, which has the same `app/ai/*` and `tests/test_rr_sim_bugs_*` content as this tip. `git diff origin/main HEAD -- app/ai tests/test_rr_sim_bugs_*` is empty. Any fix for the finding below has to go on a new branch off main.
- No Anthropic key exists in this VM. Claude-mode `demo_check` and `scripts/llm_smoke.py` were **not run here**. The separate local step runs them.

## Results

| # | Step | Result |
|---|------|--------|
| 0 | Previous finding 1 (Claude-mode demo_check 15/15, llm_smoke PASS) | **Not reproducible here.** It needs a key, so it is left to the local step. Nothing in this VM can show it passes. |
| 1 | `git diff origin/main...HEAD --stat` | 5 files: `app/ai/language.py`, `app/ai/simulated.py`, and the new `tests/test_rr_sim_bugs_{direction,expired_price,handoff}.py`. All are on the allowed list. No edit to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/**`, `scripts/*smoke*` or `scripts/demo_check.py`. Nothing is out of scope. |
| 2 | Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 ... pytest -q -p no:cacheprovider`) | **6408 passed**, 0 failed, 242.6 s. Real-Chrome ui_smoke tests ran inside this and passed. |
| 2b | `tests/test_hygiene.py` on its own | 35 passed |
| 3 | Simulated demo_check (port 4651, temp DB under /tmp, throwaway code) | **15/15 passed**, 0.5 s. The server was stopped afterwards and the temp DB removed. Port 4300 was not used. |
| 4a | New tests on the pre-change base (`git archive 690f190` plus the branch's test files) | direction: 37 failed / 1 passed. expired_price: 8 failed / 2 passed. handoff: 209 failed / 134 passed. The tests fail first as required. |
| 4b | The same tests on the branch | direction 38/38, expired_price 10/10, handoff 343/343 |
| 4c | Adversarial: RR-114/115 pure questions, HTTP path (live server) | 13 of 14 stayed in the chat. **1 was handed off** (finding 1). |
| 4d | Adversarial: RR-114/115 more question wordings, engine path (`SimulatedAssistant.reply`) | **6 of 17 handed off with a removal or change reason** (finding 1). All 6 also hand off on the base, so this is not a regression. The branch fixes 6 other base handoffs ("Can you tell me if…", "Let me know if…", "Would like to know if…", "I want to understand the process of…", "I wish to know if…", and one more). |
| 4e | Adversarial: RR-116 plain requests, HTTP and engine paths | 23 of 23 handed off with a true reason. No offer before "I've asked" (full reply text checked on 4 replies). |
| 4f | Adversarial: RR-107 expired-hold price, engine path, 7 days later | 6 of 6 price answers start with the same expired-link wording (EN and Hinglish). Every figure is supported by a tool call, with no handoff. "what's the premium today?" is an existing "didn't follow" miss and shows no price. With the link still open, nothing says "expired" (2 of 2). |
| 4g | Adversarial: RR-127 `direction_slips` | 14 of 14 correct. Slips found: badhkar, "badh kar", "seedha badhkar", "zyada hokar", %, "Rs.", "rose/went up from…to". No false positive on ghatkar, badhiya, 0→3,548 or "fell from". As the writer documented, nothing in `app/` calls it yet. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean, no conflicts. The result tree `c4f8920…` is the tree of `origin/main`, so merging is a no-op (the work is already on main). |

## Findings

1. **RR-114/RR-115 (simulated mode): a wish for information worded with "love to", "keen on" or "some information" is still handed off, and the console reason says the owner asked for the change.** These are close variants of the tickets' own sentences. Each was handed off by `SimulatedAssistant.reply` on the branch (and on the base). `policy_change_reason` returns None for all of them, so the handoff comes from the `BANK.search` / `OTHER_CHANGE` branch of the reply: `only_a_question` is False because `_INFO_WISH` does not know "love", "keen on knowing" or "information on", and the sentence does not end in "?".
   - `I'd love to know if the bank's name can be removed after renewal.` gives `policy change: remove the bank's name (endorsement)`. This is RR-114's headline sentence with "want" changed to "'d love".
   - `I would love to understand how a bank name removal works.` gives the same reason. Reproduced through HTTP `POST /api/sim/conversations/{id}/inbound`: the owner got "Removing the bank's name … I've asked a member of the … team", and the console shows the handoff.
   - `I'm keen on knowing whether the bank's name can be removed.` gives the same reason.
   - `I'd like some information on bank name removal.` gives the same reason. KNOWN_ISSUES item 24 says "Looking for information on how an address change works" is not a request.
   - `I would love to know whether a refund is possible if I cancel.` gives `policy change outside renewal`.
   - `I would love to understand how a refund works if I cancel.` and `I would love to understand how an address change works.` give `policy change outside renewal`.

   Expected (RR-114/115): these stay in the chat with the fixed "outside what I can answer … nothing has been changed" reply, with no handoff and no removal reason. In Claude mode code does not force a handoff for these (`policy_change_reason` is None). Keeping them out of a model-made handoff in Claude mode is still the RR-115 Claude half. The writer reported that it needs a file outside their list.

   Related miss, lower priority, not a handoff: `I am interested to know whether the address can be changed later.` gets "Sorry, I didn't follow that" on both the branch and the base.

## Lines for the orchestrator to add to docs (not added here)

- KNOWN_ISSUES item 24, if finding 1 is accepted rather than fixed: "In simulated mode a wish for information worded with 'I'd love to know / understand', 'keen on knowing' or 'some information on' ('I'd love to know if the bank's name can be removed after renewal.') is still handed over, with the reason 'policy change: remove the bank's name (endorsement)'."
- KNOWN_ISSUES item 4 / RR-107 PR: Claude-mode `demo_check` and `llm_smoke` for this change were not run in the cloud gate (no key). The local step is the evidence.
- RR-127: `app.ai.language.direction_slips` is built and tested but is not called from the reply check (`app.ai.grounding`, owned by another branch). Until that one-line hook lands, a repeated "badhkar … ₹0" from the model is not caught.
