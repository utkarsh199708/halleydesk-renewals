GATE PASSED

# Cloud gate: RR-15 "Help me choose" (`rr-15-help-me-choose`), round 2

Judged: `git diff origin/rr-16-scheduler...HEAD` at `02b1291` (fix commit `33b7c8b`, then a merge of `origin/rr-16-scheduler`). Read-only checkout. I changed no product code or tests.

**Not run here:** Claude-mode demo_check and llm_smoke. This VM has no Anthropic key, so a separate local step runs them. Everything below ran with `env -u ANTHROPIC_API_KEY`.

## Results

| Check | Result |
|---|---|
| Files changed vs base | `app/ai/tools.py`, `app/engine/cards.py`, `app/engine/cards_choose.py` (new), `app/engine/cards_more.py`, `app/engine/registry.py`, `tests/test_rr15_help_me_choose.py`. `app/ai/prompt.py` no longer differs from base. `cards_more.py` is still outside the file list (see R1-2). No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/`, `scripts/` or `docs/KNOWN_ISSUES.md`. |
| Full no-key pytest (run because the fix touched `prompt.py` and `cards_more.py`, both outside the original list) | **4194 passed**, 0 failed, 136.8 s. The real-Chrome ui_smoke tests passed too. |
| `tests/test_hygiene.py` on its own | 35 passed |
| Simulated demo_check, default flags (port 4651) | **15/15 passed** |
| Simulated demo_check, `RENEWALS_HELP_ME_CHOOSE_ROW=true` (port 4652, extra) | 15/15 passed |
| New tests on base (`git archive origin/rr-16-scheduler` + branch test file) | Collection error: `cards_choose` does not exist on base, so every test fails. |
| New tests on base + `cards_choose.py` only (no hooks) | 6 failed, 17 passed. The failures are: the compare tool sort, the prices-card row, the four-facts button (×2), `sorted_by` with facts off, and the subprocess registry test. So removing the registry hook is now caught. |
| `git merge-tree --write-tree origin/main HEAD` | Clean (tree `0f8e8e0`), no conflicts. The round-1 conflict in `app/ai/prompt.py` is gone. |
| `git merge-tree --write-tree origin/rr-16-scheduler HEAD` | Clean |
| Servers | Both stopped. Temp DBs were under `/tmp/tmp.*`, deleted afterwards. Throwaway access code. Ports 4651 and 4652 only. |

## Round-1 findings, re-probed

1. **Out-of-scope edit to `app/ai/prompt.py`: FIXED.** The edit is reverted: `git diff origin/rr-16-scheduler...HEAD -- app/ai/prompt.py` is empty, so the system prompt and `history_key()` are unchanged. `test_the_prompt_mentions_the_sort_argument` was dropped. The merge with main is now clean.
2. **`cards_more.py` third button on by default: FIXED (by the flag remedy).** The button is now added only when `lang == "en"` and `RENEWALS_HELP_ME_CHOOSE_ROW` is on. Over HTTP with the flag off (default server), the four-facts card is unchanged. With the flag on, Rohan (en) gets `see_options, choose_for, talk_to_person` and Ananya (Hinglish) gets `see_options, talk_to_person`. The file is still outside the writer's file list, but the round-1 remedy ("an explicit OK, or the same flag") is met. New test: `test_four_facts_card_gets_the_third_button_only_with_the_flag_and_english`.
3. **English text in Hinglish chats: FIXED for the default and for the four-facts card. Residual with the flag on (non-blocking, see N1).** With the default flag, no Hinglish owner sees any of the English strings.
4. **No sort-switch rows or person row on the 10-insurer card: FIXED.** All three HTTP sorted cards for Rohan and Ananya now show 7 Choose rows, then the other two `sort:` rows, then `talk_to_person`, in exactly 10 rows. All 10 insurers stay in the card text with their figures. New test: `test_ten_insurers_keep_the_other_sorts_and_the_person_row`. Trade-off: see N2.
5. **`sorted_by` wrong when service facts are off: FIXED.** With `RENEWALS_SHOW_SERVICE_FACTS=false`, `compare_quotes(sort="claims"|"garages")` returns `sorted_by="price"` and options in premium order. With facts on, the order and `sorted_by` match the sort. New test: `test_sorted_by_says_price_when_service_facts_are_off`.
6. **Tests do not exercise the registry hook: FIXED.** `test_taps_register_without_importing_cards_choose` runs in a subprocess and asserts that `cards_choose` is not yet imported. It fails on base + `cards_choose.py` without the hook (confirmed). The non-test prompt check was removed. The hook still catches any import error and only logs it, but this test would now catch a broken module, because `is_registered` would be false.
7. **(Observation) unused `dealer_name`: ADDRESSED.** The parameter was removed. The sorted card still omits the "cashless at your dealer's workshop" and "(your current insurer)" markers. Unchanged, not blocking.

Nothing new was added outside scope in the fix round. Its only out-of-list touches are the `prompt.py` revert (net zero) and the existing `cards_more.py` file, now behind the flag.

## Adversarial probes (HTTP, simulated mode, plus engine and tool)

- **Unknown sort tap ids** `sort:bogus`, `sort:`, `sort:PRICE` (Rohan and Ananya): each re-sends the question card. No crash, no state change.
- **Near-miss tap id** `choose_forx`: the normal "option is not available" card in the owner's language.
- **Compare tool `sort`** = `"bogus"`, `"PRICE"`, `""`, `"price "`, `None`, `7`, `["price"]`: each returns a tool error ("sort must be one of…" or "sort must be text"). No exception.
- **No `sort`**: the result has no `sorted_by` key (unchanged behaviour).
- **Compare tool with a subset** (`["digit","sbi","nonexistent"]`, sort garages, facts off): price order, `sorted_by="price"`, and `unknown_insurers=["nonexistent"]`.
- **10 insurers, one with garage data removed**: that insurer comes last in the garages sort with "no garage figure available". All 10 stay in the text. Every message passes `validate()` for all three sorts.
- **Facts off, garages sort**: 9 Choose rows plus the person row, no sort rows, and "…so this list is in price order".
- **An insurer whose Choose row was dropped** (Digit General, #10 by price): typing "Choose Digit General" adds it to the options list, and tapping `choose:q-6-DIGIT_GENERAL` reaches the Confirm-and-pay summary. It can still be chosen.

## Findings

None blocking.

Non-blocking notes:

- **N1. With the flag on, the prices card is not language-safe.** `cards.option_rows` adds the English row "What matters most?" for every language. With `RENEWALS_HELP_ME_CHOOSE_ROW=true`, Ananya's Hinglish prices card shows it among Hinglish rows ("Ye 4 compare karein", "Kisi se baat karein…"). The question card and sorted card that follow are English: `cards_choose.STRINGS` has only `en`, and `question_card("hindi")` and `question_card("hinglish")` return English. The four-facts card was gated to English but the prices-card row was not, which is inconsistent. The flag is off by default and is off in the demo, so no owner sees this today.
- **N2. On a 10-insurer card, the last 3 Choose rows are dropped.** For the price sort these are Royal Sundaram, ICICI Lombard and Digit General. For Ananya, ICICI Lombard is her current insurer and it has no Choose row on the price or claims card. Every insurer is still listed in the text and can still be chosen (typed name, the earlier prices or "See all" card, or a person). This meets FR-31 "never hiding", but a later change could swap one Choose row for a "See all 10 insurers" row.

## Doc lines for the orchestrator

- docs (feature flags): `RENEWALS_HELP_ME_CHOOSE_ROW` (default off) adds the RR-15 "What matters most?" row to the prices card and, for English owners only, a third button on the "Help me choose" card. The question and sorted cards are English only. Do not turn the flag on for Hindi or Hinglish owners until `cards_choose.STRINGS` has those languages.
- docs (Help me choose): on a 10-insurer panel the sorted card keeps the other two sort rows and "Talk to a person", so it shows Choose rows for the first 7 insurers only. All 10 stay listed in the text, and any of them can still be chosen by typing its name.
