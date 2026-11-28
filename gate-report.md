GATE PASSED

# Cloud gate: rr-bug-sim-handoff, round 5 (RR-107, RR-114, RR-115, RR-116, RR-127)

Tip judged: `6395740` (fix commit `acd1df6`, merged with main). Diff: `git diff origin/main...HEAD`. Base used for comparison:
`git archive origin/main` (`19882b2`). Model of this gate: opus, high effort. Nothing on `rr-bug-sim-handoff` or `main` was changed.

**Not run here:** Claude-mode `demo_check` and `llm_smoke`. This VM has no Anthropic key, so a separate local step runs them.
"Claude mode" below means the real `handle_inbound` engine path with `ClaudeAssistant` and a scripted model, run two ways: the
model answers in the chat (does code force a handoff?), and the model calls `request_person` twice (does code withdraw it?).
"Simulated mode" means `SimulatedAssistant` through `handle_inbound`.

## Results

| Check | Result |
|---|---|
| Files changed (`--stat`) | `app/ai/simulated.py`, `app/ai/language.py`, 3 new `tests/test_rr_sim_bugs_*.py`, and `app/ai/grounding.py`. `grounding.py` is outside the list. Its 6-line edit is from round 3 and has not changed since (note A). The round-5 commit `acd1df6` touched only `simulated.py` and `tests/test_rr_sim_bugs_handoff.py`. Nothing was added outside scope this round. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/**`, `scripts/*smoke*` or `scripts/demo_check.py` |
| Round-4 finding 1 ("I don't want X … so get/have it removed") | **Fixed.** All 6 inputs now get the right reason (removal for the bank ones, "policy change outside renewal" for the address ones). Both modes hand over, and the model's own handoff stands (`operator`). On main, 4 of the 6 were not handed over in simulated mode, and none was forced in Claude mode |
| Round-4 finding 2 ("have a look if/whether … updated") | **Fixed** for both original inputs: `only_asks_about_a_change=True`, and code withdraws a model handoff (`assistant`). The 4 pre-existing inputs are the same on main and branch (note B) |
| Round-4 finding 3 ("don't have … removed", "I'd rather you didn't …") | **Fixed.** All 3 inputs: `policy_change_reason=None` and `only_asks_about_a_change=True`. No handoff in either mode |
| Round-4 finding 4 (pre-existing gaps) | **Fixed**, all 4: <br>• "Does the insurer take the bank off automatically?" is protected in Claude mode. <br>• "Don't touch my address, but remove the bank's name." is forced in both modes. <br>• "I don't want the bank any more so please get it removed." is forced in both modes. <br>• "Please do not have my address changed." is a refusal in both modes |
| Round-4 finding 5 (`grounding.py` scope) | Unchanged, still in the diff (note A) |
| Round-4 finding 6 (pre-existing forced handoffs) | Not in this round's scope. Unchanged (note C) |
| Full no-key suite | **5177 passed**, 0 failed (152 s). The real-Chrome ui_smoke tests are included and passed |
| `tests/test_hygiene.py` on its own | 35 passed |
| Simulated `demo_check` (127.0.0.1:4651, temp DB, throwaway code) | **15/15 passed.** Server stopped (`run.py` and its `python -m app` child). Nothing listens on 4651 or 4300 |
| New tests against `origin/main` | 239 failed, 134 passed across the 3 files. 33 cases use this round's new inputs and fail on main, as they should. The round-5 cases that pass on main are expected: "have a look if/whether …" and "get back to me once …" guard against round 4's own regression |
| Adversarial probes | 85 inputs through both modes, compared with main (see below). No regression: every input that behaves differently from main is now handled correctly |
| `git merge-tree --write-tree origin/main HEAD` | Clean (`c987e14`), no conflicts |

### Adversarial probes (each through `policy_change_reason`, `only_asks_about_a_change`, simulated engine, and both Claude scripts)

- **Refusal joiner rule (`_W_JOIN`).** These are still refusals:
  - "I don't want the bank's name or the address changed." and "I don't want the bank's name removed so please leave it." (main handed the second one over with the removal reason)
  - "I don't want it changed and please leave the bank's name."
  - "We do not want the nominee changed."
  - "Please don't have it removed while the loan is open."
- **Requests across a joiner.** These are handed over in both modes:
  - "We don't want the bank on the policy, then have it taken off."
  - "I don't want my old address, please have it updated."
  - "I don't want the old nominee so have it changed."
  - "My address is wrong, please have it updated."
  - "The nominee is my late father so get it changed."
- **`get`/`have` + `_W_PLAIN`.** "Please have the name of the bank which was my lender removed." and "Please get the bank as well as the loan removed." are now forced (main: not handed over). "I wonder if … have a look when the name gets changed?" and "… get me an update once my address is changed?" stay questions.
- **`but|also|just` openers.** "Renew it, but remove the bank's name.", "Also remove the bank's name." and "Just remove the bank's name." are now forced. None of these questions became a request: "Can I just change my address later?", "Would renewing also cancel my old policy?", "Does renewal just cancel the old one?", "Will renewing also change my address?", "Is it possible to also change my address later?", "Can I renew now but change my address later?", "I just changed my address, is that a problem for renewal?"
- **`take … off` topic.** "Will the insurer take the bank's name off after renewal?" and "Who takes the financier off the policy?" stay questions. "Does it take long to get the bank off?" is now protected (main: not protected). "Can you take the bank off?" is now forced, consistent with "Can you remove the bank's name?".
- **New `OTHER_CHANGE` branch ("address … so/and/please get/have it updated").** These stay questions:
  - "If I move address and have it updated with the RTO, does the policy need a change?"
  - "My address changed and then have it updated at RTO, is that needed for renewal?"
  - "Is my address on the policy, and have it updated recently?"
- **"I'd rather" rule.** "I'd rather they didn't change my address." and "I'd rather you didn't take the bank's name off." are refusals (main handed both over). "I'd rather you didn't remove the bank's name, but change my address." is forced.

## Findings

(none blocking)

## Notes for the orchestrator (non-blocking; for sign-off or KNOWN_ISSUES)

A. **Scope: `app/ai/grounding.py` is edited (carried from rounds 3 and 4).**
   - The edit is 6 lines from `3d8b548`. It imports `direction_slips` from `language.py` and adds a `binding.Problem` for each slip in `verify()` (RR-127).
   - `grounding.py` is on the writer's "Do not touch" list and is owned by `rr-bug-claims-checks`.
   - `merge-tree` is clean.
   - This needs explicit orchestrator sign-off before merge. If it is not accepted, revert that hunk and RR-127 becomes a "report only" item.

B. **Pre-existing, identical on main and branch: a few questions are left to the model in Claude mode** (`only_asks_about_a_change=False`, so a model handoff stands). These are the same forms as round-4 finding 2 with "it" in place of a noun:
   - "I wonder if you can have a look whether it gets removed after renewal?"
   - "I wonder if you could have a look whether it was changed?"
   - "I wonder if you can have a look at whether it can be removed?"
   - "I wonder if you could get back to me once it's removed?"
   - "I wonder if you can get back to me when it is removed?"
   - "I wonder if you could have someone confirm it is removed?"
   - "Please don't have my address updated, it is correct."
   - "I don't want my name and address changed."

   The same forms with "the bank's name" in place of "it" are protected on the branch.

C. **Pre-existing, identical on main and branch: wrong outcome in one mode or both.**
   - **Forced in both modes, though it is a pure question.** "I want to know whether I can also change my address later." (The same sentence without "also" is now protected on the branch. Round-4 note 6's "I want to know if you can remove …" family is unchanged.)
   - **Code withdraws a correct model handoff in Claude mode** (`only_asks_about_a_change=True` for a request with a relative clause):
     - "I wonder if you could have the bank's name that is on the policy removed?"
     - "I wonder if you could have my old address that is on the policy updated?"
   - **Requests that are not forced in Claude mode** (`policy_change_reason=None`):
     - "Get the bank's name that is on my policy removed."
     - "Have the bank's name and the hypothecation removed."
     - "I'd rather you removed the bank's name."
     - "Get my address and phone number updated."
     - "Get the address that is on the policy updated please."

     Simulated mode hands the first three over and not the last two.
   - **Simulated mode hands these refusals over:**
     - "I don't want the bank's name and my address changed." (with the loan reason)
     - "I don't want the bank's name, which is on my policy, removed." (with the removal reason)
     - "I don't want the hypothecation and the bank's name removed yet." (with the removal reason)
     - "Don't have them change my address." (with "policy change outside renewal")

## Doc lines for the orchestrator (not written here; docs/KNOWN_ISSUES.md untouched)

- Item 24 (if accepted as known): code still misreads a few forms, the same on main and branch:
  - "it" questions after "have a look whether" or "get back to me once" are left to the model in Claude mode.
  - Requests with a relative clause or "and" between `get`/`have` and the participle ("Get the bank's name that is on my policy removed") are not forced.
  - "I want to know whether I can also change my address later" is forced.
- RR-127: if the `grounding.py` hook is signed off, note that the direction check runs in `grounding.verify` (`language.direction_slips`).
- Claude-mode `demo_check` and `llm_smoke` for this branch must still be run by the local step (not run in this VM: no key).
