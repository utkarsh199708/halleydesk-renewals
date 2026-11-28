GATE FAILED

# Cloud gate: rr-bug-sim-handoff, round 4 (RR-107, RR-114, RR-115, RR-116, RR-127)

Tip judged: `93c9b22` (fix commit `52a70cd`, merged with main). Diff: `git diff origin/main...HEAD`. Base used for comparison:
`git archive origin/main` (`78f40b5`). Model of this gate: opus, high effort. Nothing on `rr-bug-sim-handoff` or `main` was changed.

Not run here: Claude-mode `demo_check` and `llm_smoke`. This VM has no Anthropic key, so a separate local step runs them.
"Claude mode" below means the real `handle_inbound` engine path with `ClaudeAssistant` and a scripted model (the same harness as
`tests/test_rr_sim_bugs_handoff.py`). "Simulated mode" means `SimulatedAssistant` through `reply()` and through `handle_inbound`.

## Results

| Check | Result |
|---|---|
| Files changed (`--stat`) | `app/ai/simulated.py`, `app/ai/language.py`, 3 new `tests/test_rr_sim_bugs_*.py`, and `app/ai/grounding.py` (outside the list; from round 3, unchanged since; see finding 5). Round-4 commit `52a70cd` touched only `simulated.py` and `test_rr_sim_bugs_handoff.py`. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/**`, `scripts/*smoke*`, `scripts/demo_check.py`. |
| Round-3 finding 1 (`get`/`have` after "wonder if") | **Fixed** for all 6 original inputs in both modes. A new form of the same failure: see finding 2 |
| Round-3 finding 2 ("don't take the bank's name off") | **Fixed** for all 3 primary inputs, "don't get … removed" and all 6 simulated-only inputs. Not fixed for "don't **have** … removed": see finding 3 |
| Round-3 finding 3 (`off` in "paid off") | **Fixed**: both inputs are handed over with the removal reason in both modes |
| Round-3 finding 4 ("take the bank off") | **Fixed**: all 3 inputs, plus "Take the financier off…" and "Please take off the bank from the policy." |
| Round-3 finding 5 (pre-existing forced handoffs) | Unchanged on base and branch (orchestrator's decision): see finding 6 |
| Round-3 finding 6 (`grounding.py` scope) | Still in the diff, unchanged: see finding 5 |
| Changed-module tests (`test_rr_sim_bugs_*`, `test_simulated`, `test_grounding`, `test_language`) | 523 passed |
| `tests/test_hygiene.py` on its own | 35 passed |
| Full no-key suite | **4706 passed**, 0 failed, 0 skipped (141 s), real-Chrome ui_smoke tests included |
| Simulated `demo_check` (127.0.0.1:4673, temp DB, throwaway code) | **15/15 passed**. Server stopped. Nothing listens on 4673 or 4300 |
| New tests against `origin/main` | 209 failed, 99 passed. Of the round-4 additions, the refusal, "take the bank off" and "wonder if you could get/have … removed" cases fail on main. The ones that pass on main are expected: they guard against round 3's own regression |
| Adversarial probes | 75 inputs through both modes, compared with main. Two regressions (findings 1 and 2) |
| `git merge-tree --write-tree origin/main HEAD` | Clean (`a439709`), no conflicts |

## Findings

1. **High (blocking): a regression in both modes. Real requests worded "I don't want X … so get/have it removed/changed" are now read as refusals. In Claude mode code then withdraws the model's correct handoff.**
   - **Inputs.** For each of these, the branch gives `policy_change_reason=None` and `only_asks_about_a_change=True`:
     - `I don't want the bank's name on it so get it removed.`
     - `I don't want the bank on the policy so get it taken off.`
     - `We don't want the financier on it now so have it removed.`
     - `I don't want my old address so have it changed please.`
     - `I don't want the old address there so get it updated.`
     - `I don't want this address on it so get it changed.`
   - **Claude mode.** The scripted model calls `request_person` twice. Code withdraws it: `handled_by=assistant`, and the owner gets "a person can answer". On main the model's handoff stands (`operator`).
   - **Simulated mode.** No handoff. The engine path replies "That is outside what I can answer in this renewal chat…". On main, the first and third inputs were handed over with the removal reason.
   - **Rules broken.** RR-116 says a plain request is handed over in code. The branch's own rule says code must not withdraw the model's correct handoff (`test_in_claude_mode_the_models_own_handoff_for_a_plain_request_stands`).
   - **Likely cause.** The `_REFUSAL` branch `(i|we) don't want (?:[\w'’]+\s+){1,8}? <participle>` (`app/ai/simulated.py` ~433-437). It spans "the bank's name on it so get it", so the request's own participle ("removed", "changed") reads as the thing the owner wants to keep. `_is_a_refusal` then blanks the whole sentence, and `_is_a_question` now checks refusal first (~474), so it wins over everything.
   - **Comma vs no comma.** With a comma (`I don't want the bank's name on my policy, get it removed.`) the branch hands over correctly in both modes.
   - **Needed.** Failing tests in both modes for these forms. The words between "want" and the participle must not cross a clause joiner (`so`, `and`, `then`, `please`, `get`/`have` + `it`) or a second verb.

2. **High (blocking): a regression of the same kind as round-3 finding 1, in Claude mode. `_WONDER_ASK` now matches "have a look" when a participle appears up to 6 words later in the question clause.**
   - **Inputs.** Each is a question on main (`only_asks_about_a_change=True`, code withdraws a model handoff → `assistant`). On the branch it is `False`, so a model `request_person` stands (`handled_by=operator`):
     - `I wonder if someone could have a look if my address is updated already?`
     - `I wonder if you could have a look whether the name was changed?`
   - **Simulated mode.** Not affected: no handoff on either side. The branch's engine reply is "Sorry, I didn't follow that…".
   - **Cause.** `(?:get|have)\s+(?:[\w'’]+\s+){0,6}?{_PARTICIPLE}` in `_WONDER_ASK` and in `_ASKS_FOR`'s wonder branch (`simulated.py` ~348-349, ~388-391). "a look if my address is" or "a look whether the name was" is 5-6 plain words, so "updated" or "changed" is taken as the thing to get done. The round-3 fix narrowed the window but did not stop it at "if"/"whether".
   - **Pre-existing on main, same class.** These stay `False` on base and branch: `I wonder if you can have a look whether it gets removed after renewal?`, `I wonder if you can have a look at whether it can be removed?`, `I wonder if you could get back to me once it's removed?`, `I wonder if you could have someone confirm it is removed?`.
   - **Needed.** Tests for these. The words between `get`/`have` and the participle must not include `if`, `whether`, `when`, `once`, or a finite verb (`is`, `was`, `gets`, `can be`).

3. **Medium (pre-existing on main; it is RR-114's expected result, and round-3 finding 2 asked for it): "Please don't have the bank's name removed." is forced in Claude mode with the removal reason.**
   - **Claude mode.** `policy_change_reason="policy change: remove the bank's name (endorsement)"`, so code hands over (`operator`) when the model answered in the chat.
   - **Simulated mode.** It is handed over with that reason too: "Removing the bank's name … I've asked a member of the … team to help."
   - **Why the fix missed it.** The round-4 `_REFUSAL` covers `don't get … <participle>`, not `don't have …`.
   - **Same gap, simulated mode only** (`policy_change_reason=None`, so Claude mode is fine; base and branch alike):
     - `Don't have the bank's name taken off.` (handed over with the removal reason)
     - `I'd rather you didn't remove the bank's name.` (handed over with the removal reason)
   - **Fixed on the branch.** `I don't want you to have the bank's name removed.` was forced on main; it is no longer forced.

4. **Low (pre-existing on main): a few questions and requests are still left to the model in Claude mode.**
   - **Questions.** `Does the insurer take the bank off automatically?` gives `only_asks_about_a_change=False` on base and branch, so a model handoff stands.
   - **Request.** `Don't touch my address, but remove the bank's name.` gives `policy_change_reason=None`. Simulated mode hands it over; Claude mode does not force it.
   - **Request, both modes.** `I don't want the bank any more so please get it removed.` gives `policy_change_reason=None` on base and branch. Neither mode hands it over in code.
   - **Refusal, Claude mode.** `Please do not have my address changed.` gives `only_asks_about_a_change=False` on base and branch, so a model `request_person` stands (`operator`). Simulated mode hands nothing over.

5. **Low (scope, needs orchestrator sign-off, carried from round 3): `app/ai/grounding.py` is edited.**
   - **The edit.** 6 lines from round 3 (`3d8b548`): it imports `direction_slips` from `language.py` and adds a `binding.Problem` per slip in `verify()` for RR-127.
   - **Why it matters.** `grounding.py` is on the writer's "Do not touch" list and is owned by `rr-bug-claims-checks`. `merge-tree` against current main is clean.

6. **Low (pre-existing, unchanged; orchestrator to decide, carried from round 3 finding 5).**
   - **Forced in both modes** with a reason on base and branch alike:
     - `I want to know whether someone can remove the bank's name after renewal.`
     - `I want to know if you can remove the bank's name later.`
     - `I would like to know whether the team could change my address after renewal.`
     - `Can you tell me whether you can remove the bank's name later?`
     - `Please update me on whether the bank's name can be removed.`
     - `Please get back to me on whether the bank's name can be removed.`
   - **Simulated mode only.** `Please have a look: can the bank's name be removed later?` is still handed over with "question outside renewal…".

## Doc lines for the orchestrator (not written here; docs/KNOWN_ISSUES.md untouched)

- Item 24: if findings 3, 4 or 6 are accepted as known, list them. "Please don't have the bank's name removed" is still handed
  over with the removal reason (simulated and Claude). "Does the insurer take the bank off automatically?" is not protected by code
  in Claude mode. "I want to know if you can remove …" and "Please update me on whether …" are forced handoffs.
- If `grounding.py`'s RR-127 hook is signed off, note in the RR-127 entry that the direction check runs in `grounding.verify`.
