GATE FAILED

# Cloud gate: RR-107/114/115/116/127, `rr-bug-sim-handoff`, round 3

The branch was checked out read-only at `7cce389` (`origin/rr-bug-sim-handoff`). The diff judged is `git diff origin/main...HEAD`. The fix commit for this round is `3d8b548`. All runs used no key (`env -u ANTHROPIC_API_KEY`).

**Not run here:** Claude-mode demo_check and llm_smoke. A separate local step runs them. They are required for this branch, because it now changes `grounding.verify`, and every Claude draft goes through that check (see finding 6).

## Results

| Step | Result |
|---|---|
| Diff stat | 6 files. `app/ai/simulated.py` and `app/ai/language.py` are in the writer's list, as are 3 new `tests/test_rr_sim_bugs_*.py` files. **`app/ai/grounding.py` (+5/-1) is outside the list and was on its "Do not touch" list** (finding 6). No edits to tests/test_hygiene.py, hygiene_hashes.json, docs/**, scripts/*smoke*, scripts/demo_check.py or docs/KNOWN_ISSUES.md. |
| Full no-key pytest (round 3) | **4382 passed**, 0 failed, 0 skipped, in 112 s. The real-Chrome ui_smoke tests ran and passed. |
| tests/test_hygiene.py alone | 35 passed |
| Simulated demo_check (127.0.0.1:4651, temp DB, throwaway code) | **15/15 passed**. Server stopped; no listener left on 4650-4699 or 4300. |
| New tests run against `git archive origin/main` | 164 failed, 64 passed. The base passes are expected: they are regression guards, such as the round-3 KEEP_THE_BANK `policy_change_reason`/Claude-mode cases (base was right there) and the "verb goes the right way" negatives. The key tests fail on base as they should. |
| Previous finding 1 (keep the bank's name) | **Fixed.** All 10 inputs end at `handled_by=assistant` in Claude mode with no handoff reason. In simulated mode none is handed over. 6 of 9 adversarial keep-forms are also fine. The 3 that are not are pre-existing (finding 2). |
| Previous finding 2 ("wonder if you could … later?") | **Fixed.** The 4 inputs and 3 variants are handed over in code with the right reason, in both modes. **The fix brings in a new regression (finding 1).** |
| Previous finding 3 ("Please take the bank's name off after renewal?") | **Fixed.** Also fixed: "Please take the bank's name off later?", "Kindly take the bank's name off later?" and "Take the hypothecation off after renewal?". There is a small gap when no "name" follows "bank" (finding 4). |
| Previous finding 4 (wishes to know read as requests) | **Unchanged.** All 7 inputs behave exactly as on base (finding 5). |
| Previous finding 5 (RR-127 dead code) | **Fixed by wiring `direction_slips` into `grounding.verify`.** That file is outside the list (finding 6). The slip is caught. 7 correct-direction and unit-mix probes gave no false positive. |
| Previous finding 6 (alternative swallowed by a comment) | **Fixed.** The `just/only/simply asking…` alternative is live again. 5 probes pass, and "just curious, can the bank's name come off later" is now a pure question (on base it was handed over). |
| RR-107 adversarial (engine path and assistant) | Pass. After the hold ran out, "SBI ka price kitna hai?", "how much would SBI General cost now?", "price of tata aig?", "what's the premium for Bajaj?", "kitne ka hai HDFC?" and "show me the prices" (engine adds the expired card) all carry the expired-link wording. With the hold still live, the price answer does not say "expired". |
| Merge-readiness: `git merge-tree --write-tree origin/main HEAD` | Clean (tree `0356e40`). Also clean against `origin/rr-bug-claims-checks`, which owns grounding.py. |

## Findings

1. **High (blocking): a regression in both modes. `_WONDER_ASK` turns pure questions that start "I wonder if you could get / have …" into requests. Code then hands them over with the removal reason, over a correct model answer.**
   - **Cause.** `_WONDER_ASK` (`app/ai/simulated.py:381-383`) counts `get` and `have` as change verbs. `_is_a_question` (`simulated.py:461`) then returns False for any sentence where they follow "wonder if/whether <you|team|someone> could/can". That includes sentences where "get" or "have" do not ask for the change at all: "have a look", "get back to me", "get me details", "have a word", "have someone explain".
   - **Bank inputs.** Base: `only_asks_about_a_change=True`, `policy_change_reason=None`; Claude mode, scripted model answers in the chat → `handled_by=assistant`. Branch: `policy_change_reason="policy change: remove the bank's name (endorsement)"`, Claude mode → `handled_by=operator` with that reason, and simulated mode hands over with that reason.
     - `I wonder if someone could have a look at whether the bank's name can be removed later?`
     - `I wonder if you can get back to me on whether the bank's name can be removed after renewal?`
     - `I wonder if you could get me details on whether the bank's name can be removed?`
   - **Loan reason.** `I wonder if you can have someone explain whether the bank's name comes off by itself?` Base: question, assistant. Branch: forced to "policy change: the loan or the bank's name…" in both modes.
   - **Address inputs.** For these, `only_asks_about_a_change` goes from True to False, so in Claude mode code no longer protects the question. A model `request_person` now stands (`handled_by=operator`); on base code withdrew it (`assistant`).
     - `I was wondering if you could have a word with the team about whether my address can be changed later?`
     - `I wonder if you can get me an answer: can my address be changed after renewal?`
   - **Rules broken.** This is RR-114's and RR-115's failure (item 24), caused by this round's fix.
   - **Needed.** Failing tests for these forms in both modes. "get" or "have" must count only when the change itself follows (for example "get/have the bank's name removed", "get my address updated"), not "have a look / a word / someone explain" or "get back to me / me details / me an answer".

2. **High (RR-114's own expected result, made worse on this branch): an owner who says "don't take the bank's name off" is handed over by code with the reason "remove the bank's name".**
   - **Inputs.** For these, `policy_change_reason` is set and code forces the handoff in Claude mode over a scripted model that answered in the chat (`handled_by=operator`):
     - `Please don't take the bank's name off.`
     - `I don't want you to take the bank's name off.`
     - `Please do not take the bank's name off the policy, my loan is running.`
   - **Base vs branch.** Base also forced these, with the generic reason "policy change: the loan or the bank's name…". The branch now writes **"policy change: remove the bank's name (endorsement)"**. RR-114 says that reason must not appear "against an owner who wrote 'don't remove'".
   - **Likely cause.** The new `BANK_REMOVAL` pattern `take … bank … off` (`simulated.py:286`). `_REFUSAL` only knows `take \w+ off`, with one word between "take" and "off", so "take the bank's name off" is not read as a refusal.
   - **Same reason, pre-existing.** `Please don't get the bank's name removed.` is forced in Claude mode with the removal reason on base and branch alike.
   - **Simulated mode only (`policy_change_reason=None`, so Claude mode is fine).** These are handed over with the removal reason. Pre-existing on base, except `Don't take the bank's name off my policy.`, whose reason changed from loan to removal on the branch:
     - `Don't take the bank's name off my policy.`
     - `Don't take off the bank's name.`
     - `I don't want them to remove the bank's name.`
     - `I really don't want the bank's name removed.`
     - `I don't want anyone to remove the bank's name.`
     - `I don't want the bank's name on the policy changed or removed.`
   - **Needed.** Tests in both modes for "don't take the bank('s name) off" and "don't want you/them/anyone to remove…". `_REFUSAL` needs to cover `take <up to ~5 words> off`, and a refusal needs to win over `BANK_REMOVAL` and `_ASKS_FOR`.

3. **Low (not a regression): `_KEEP_CHECK` treats "off" anywhere later in the sentence as a participle.**
   - `I don't want the bank's name on my policy anymore since the loan is paid off.` → `policy_change_reason=None` (base same). Simulated mode hands it over with the loan reason; Claude mode leaves it to the model.
   - `I don't want the bank there anymore.` → `policy_change_reason=None` on base and branch, and no handoff in simulated mode.

4. **Low (not a regression): "take the bank off" without "name" is not forced.** For these, `policy_change_reason=None` (base same) and simulated mode hands nothing over. The "bank's name" forms work.
   - `Kindly take the bank off later?`
   - `Please take the bank off later.`
   - `Take the bank off my policy.`

5. **Low (pre-existing, carried over from round-3 finding 4; the orchestrator should decide).**
   - **Forced handoffs on base and branch alike.** For these, `policy_change_reason` is set and code forces the handoff in both modes:
     - `I want to know whether someone can remove the bank's name after renewal.`
     - `I want to know if you can remove the bank's name later.`
     - `I would like to know whether the team could change my address after renewal.`
     - `Can you tell me whether you can remove the bank's name later?`
   - **Simulated mode only.** These are still handed over with "question outside renewal…":
     - `Please update me on whether …`
     - `Please get back to me on whether …`
     - `Please have a look: can …`

6. **Low (scope, needs orchestrator sign-off): `app/ai/grounding.py` was edited.**
   - **Why it matters.** The file is on the writer's "Do not touch" list and is owned by `rr-bug-claims-checks`.
   - **The change.** One import (`direction_slips`) and a 4-line hook in `verify()` that adds a `binding.Problem` for each slip. The writer named it in the `3d8b548` commit message ("one import and one hook, outside the writer's list"), which fits the "few additive hook lines" allowance. Test: `test_the_reply_check_sends_a_draft_back_that_has_the_verb_going_the_wrong_way`.
   - **Merge.** Clean against `origin/main` and `origin/rr-bug-claims-checks`.
   - **Risk.** Because every Claude draft now passes this check, the local step must run llm_smoke and the Claude-mode demo_check before merge. False-positive probes, none flagged:
     - `₹14,948 se badhkar ₹15,508`
     - `NCB 20% se badhkar 25%`
     - `₹1.2 lakh se ghatkar ₹90,000`
     - `9.75 lakh se ghatkar ₹8,50,000`
     - `fell from ₹3,548 to ₹0`
     - `went up from …`
     - `kam hokar`

## Doc lines for the orchestrator

- KNOWN_ISSUES candidates, if not fixed before merge:
  - **Findings 3-5.** These are pre-existing reading gaps in simulated mode, plus the open question of whether "I want to know if you can remove…" is a question or a request.
- **RR-127.** If grounding.py is accepted, it is enforced at run time through `grounding.verify` (`language.direction_slips`). If not, record RR-127 in KNOWN_ISSUES as model-wording only.
- **Local step.** Claude-mode demo_check and llm_smoke are still to run there (`app/ai/grounding.py` and `app/ai/simulated.py` changed).
