GATE FAILED

# Cloud gate: RR-15 "Help me choose" (`rr-15-help-me-choose`), round 1

Checked: `origin/rr-15-help-me-choose` at 25abae0, compared with base `origin/rr-16-scheduler` at 1f30cdb (the merge base equals the base tip, so the branch is up to date with its parent). Read-only checkout; no product code or tests were edited.

Claude-mode demo_check and llm_smoke were **not run here**: this VM has no Anthropic key. A separate local step runs them.

## Results

| # | Step | Result |
|---|------|--------|
| 1 | Diff scope (`git diff origin/rr-16-scheduler...HEAD --stat`) | **FAIL.** 7 files. Two are outside the writer's list: `app/ai/prompt.py` (on the "Do not touch" list: `app/ai/*` other than the compare tool) and `app/engine/cards_more.py`. No edits to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/demo-script.md, scripts/*smoke*, scripts/demo_check.py. |
| 2a | Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 .venv/bin/python -m pytest -q -p no:cacheprovider`) | PASS: 3208 passed in 92.7 s, 0 failed, 0 skipped (the real-Chrome ui_smoke tests ran and passed in this VM). |
| 2b | `tests/test_hygiene.py` on its own | PASS: 35 passed. |
| 3 | Simulated demo_check (`RENEWALS_LLM=simulated`, 127.0.0.1:4651, temp DB, throwaway access code) | PASS: 15/15 steps. Server stopped afterwards. |
| 4a | New tests fail on base | PASS. On a `git archive origin/rr-16-scheduler` copy, `tests/test_rr15_help_me_choose.py` fails at collection (no `cards_choose`). With only `cards_choose.py` copied in (no hooks), 3 fail (compare tool sort, row switched on, third button on the four-facts card) and 17 pass (see finding 6). |
| 4b | New tests pass on branch | PASS: 20/20 (part of the 3208). |
| 4c | Adversarial inputs, through HTTP and the ToolBox | Mostly PASS. Details below. Found the language problem in finding 3 and the dropped rows in finding 4. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | **CONFLICT in `app/ai/prompt.py`.** `tools.py` merges cleanly. The base branch merges into main with no conflict (`git merge-tree origin/main origin/rr-16-scheduler` is clean), so the out-of-scope prompt edit is the only cause. |

### Adversarial inputs tried (simulated server, Rohan id 60 and Ananya id 14, after a reset)
- **Sort taps:** `sort:price`, `sort:claims` and `sort:garages` each listed all 10 insurers, in the right order. The 96% tie (Chola MS ₹15,411, Digit General ₹16,481) was broken by the lower premium. Each card carried the sample-figure note and "The choice is yours.", with no banned words.
- **Malformed sort ids:** `sort:`, `sort:PRICE`, `sort:commission`, `sort:price:x` and `sort: price` each sent the question again, and nothing crashed. `Sort:price` and `choose_for ` (trailing space) got the standard "option is not available" reply.
- **Choosing from the sorted card:** choosing the last row of the garages sort (Digit General) opened the normal summary with Confirm and pay. A sort tap at the summary step sent a card and changed no state.
- **Taps before any reminder:** `sort:price` and `choose_for` sent the cards before any reminder was sent. They change no state.
- **Opted-out owner:** `sort:price` got the existing "messages are off" reply.
- **Typed text** (`sort:garages`, "Garage network matters most to me"): went to the simulated assistant, which does not sort and handed off after the second line it did not follow. This was expected in simulated mode.
- **Compare tool through `ToolBox.call`, three renewals:**
  - `{"sort": "garages"}` re-orders the four on the shortlist, and none are dropped.
  - Named insurers plus an unknown name: the unknown name is still reported.
  - Duplicate names (`["SBI General", "sbi"]`) give one row.
  - `"Garages"`, `None` and `["price"]` each give a clean schema error.
  - With `RENEWALS_SHOW_SERVICE_FACTS=false`, the claims and garages sorts fall back to price order (see finding 5).

## Findings

1. **Out-of-scope edit to `app/ai/prompt.py`, which is also the only merge conflict with main.** The task's "Do not touch" list includes `app/ai/*` other than the compare tool in tools.py. The branch rewrites the system-prompt "Conduct" line to describe the `sort` argument. main has since rewritten the same paragraph (the figures-by-reference prompt), so `git merge-tree origin/main HEAD` conflicts there. The change also alters the system prompt, and with it `history_key()`. The tool description in `tools.py` already explains `sort`, so the prompt edit is not needed for the feature. Fix: revert `app/ai/prompt.py` and drop `test_the_prompt_mentions_the_sort_argument`.
2. **Out-of-scope edit to `app/engine/cards_more.py`, and it is on by default.** This file is not in "Files you may change". The Jira "Owns: app/engine/cards*.py" might cover it, but the writer's task list does not. The edit unconditionally adds a third button (`choose_for`, "What matters most?") to the existing four-facts "Help me choose" card for every owner. The prices-card row is behind `RENEWALS_HELP_ME_CHOOSE_ROW`, default off, so that card "stays as it is", but this card changes for everyone. It is not on the demo-script path, and demo_check still passes. It needs an explicit OK, or the same flag.
3. **English-only text injected into Hindi/Hinglish conversations.** Seen over HTTP with Ananya (Hinglish). Her four-facts card is fully Hinglish ("Options dekhein", "Kisi se baat karein") but now carries the English button "What matters most?". The question card and the sorted card that follow are entirely English ("All 10 insurers, highest share of claims paid first…"). `cards_choose.STRINGS` has only `en`, and `CHOOSE_FOR_TITLE` is deliberately English-only. Combined with finding 2, this is a visible regression for every non-English owner who taps "Help me choose".
4. **On the real 10-insurer panel, the sorted card has no way to switch sort or reach a person.** All 10 list rows are "Choose …" rows, so the "Sort by …" rows for the other two sorts are dropped by the `len(rows) < 10` guard. There is no Talk-to-a-person row either. The test for the other two sorts uses a 4-insurer set only. Seen on all three HTTP sorted cards. All options are still visible, which meets FR-31, but the feature the code builds never appears in the demo data. Minor.
5. **The compare tool reports the wrong sort when service facts are off.** With `RENEWALS_SHOW_SERVICE_FACTS=false`, `compare_quotes(sort="claims"|"garages")` returns options in price order but still sets `sorted_by` to `"claims"`/`"garages"`. The model may then tell the owner the list is in claims or garage order. The card says so correctly ("…so this list is in price order"); the tool result does not. Nit.
6. **Tests do not exercise the registry hook.**
   - `test_taps_are_registered` and `test_question_then_sort_taps_change_no_state` pass on the base code with only `cards_choose.py` added, because the test module imports `cards_choose` directly. The lazy import in `registry.py` is what makes the taps work in the running app. I confirmed it over HTTP, but no test would catch its removal. A subprocess or fresh-import test that never imports `cards_choose` would.
   - `test_the_prompt_mentions_the_sort_argument` passes on the base prompt as well ("sort" and "garages" already occur in it).
   - The hook also swallows any import error of `cards_choose` with only a log line, so a broken module would just turn the taps into "not available".
7. (Observation, not blocking) The `dealer_name` argument of `sorted_card` is unused. The sorted card drops the "cashless at your dealer's workshop" and "(your current insurer)" markers that the other cards carry.

## Doc lines for the orchestrator
- KNOWN_ISSUES (if merged as is): "Help me choose" question and sorted cards are English only, including for Hindi and Hinglish owners (RR-15).
- KNOWN_ISSUES (if merged as is): with 10 insurers the sorted card cannot switch to another sort or offer a person; go back through "View policy details".
- Config docs: `RENEWALS_HELP_ME_CHOOSE_ROW` (default off) adds a "What matters most?" row to the prices card.
