GATE FAILED

# RR-14 cover taps, cloud gate round 2

Branch `rr-14-cover-taps` at `059c273`, judged against `origin/rr-13-reprice-hold` (the base is fully merged in). Fix commit: `3d5e07f`. The no-key suites ran in a VM with no Anthropic key. **Claude-mode demo_check and llm_smoke were NOT run here**: a separate local step runs them.

## Results

| Check | Result |
|---|---|
| Round-1 finding 1 (FR-15 switched off) | **Fixed.** `FULL_CARD_ON_CHANGE_COVER = True`. With no monkeypatch, Change cover lists `cover:drop:zero_dep`, `cover:drop:roadside_assistance`, `cover:add:engine_protect`, `cover:add:consumables`, `cover:tp_only` and `talk_to_person`. The taps re-price into new sets and write `cover_changed`. This holds through the engine, the TestClient HTTP path and the live server on 127.0.0.1:4651. |
| Round-1 finding 2 (changed-cover row choosable after going back) | **Fixed.** Original order: prices (set 1), drop zero dep (set 2), `see_options` (set 1 again), Choose set-2 SBI. The tap is refused with "Those prices were for an earlier cover…", and the state stays `quotes_shown` with no chosen quote. These variants also pass: the middle set after two changes is refused while the latest set is accepted; a set-1 row after TP-only is refused; another renewal's row and garbage, empty or unknown ids get "not available" and choose nothing. The writer added a test for this order. |
| Round-1 finding 3 (private rr-13 functions) | Unchanged (nit, non-blocking). `store._price_and_store`, `store._renewal_record`, `reprice._last_card_set` and `handlers._*` are still used. |
| Round-1 finding 4 (registry hook size) | Unchanged (nit). The `pin=` hook in `registry.py` is still 14 lines. `choose:` is still re-registered through import order. |
| Step 1: diff stat, files outside the list | `tests/test_engine_more.py` (+10/−4) is outside the allowed list. See finding 2. No edits to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/demo-script.md, scripts/*smoke* or scripts/demo_check.py. |
| Step 2: full no-key pytest | **3145 passed** in 71 s, with 0 failed and 0 skipped. Nothing failed, including the ui_smoke tests. Run as `env -u ANTHROPIC_API_KEY nice -n 10 .venv/bin/python -m pytest -q -p no:cacheprovider`. |
| tests/test_hygiene.py + test_rr14_cover_taps.py + test_engine_more.py | 81 passed |
| Step 3: simulated demo_check (port 4651) | **15/15 passed.** The server was stopped afterwards, and a throwaway DB under /tmp and a throwaway access code were used. |
| Step 4: new tests fail on base | `tests/test_rr14_cover_taps.py` fails at collection on a `git archive origin/rr-13-reprice-hold` copy, because `cards_cover` does not exist there. So every test fails on base. On the branch, all pass. |
| Step 4: adversarial probes (engine + HTTP + live server) | Rules hold, except for language (finding 1). Cover taps are refused before the card is shown, and these ids are refused after it: `cover:add:ncb_protect`, `cover:add:`, `cover:add:ZERO_DEP`, `cover:add:../zero_dep`, `cover:add:zero_dep;drop`, `cover:tp_only ` (trailing space), and `cover:comprehensive` while not on TP. None of them makes a new set. On TP-only, add-on taps are refused ("Third party only carries no add-ons"). A second `cover:tp_only` gets "already". A second `cover:comprehensive` gets "already" and prices nothing. TP-only gives cover_type `third_party`, no add-ons and NCB 0. Every insurer is ₹4,031, the regulated TP rate. The note names the earlier NCB. Going back to comprehensive makes a new set (q-9, not q-7) at the same ₹29,679. On an expired hold, the tap prices today and says the hold has ended. A change from `insurer_chosen` clears the choice. Taps on a paid renewal or an opted-out owner change nothing. |
| Step 5: `git merge-tree --write-tree origin/main HEAD` | Clean, no conflicting files (tree `fe59d57`). |

## Findings

1. **Medium (blocking): turning the full card on regresses FR-26 for Hinglish owners.** The Change cover card was fully Hinglish before. It is now English.
   - On base (`origin/rr-13-reprice-hold`), a Hinglish owner tapping Change cover gets this card:
     - text: "Aapki current policy mein zero depreciation hai. … Main wahi prices bina iske dikha sakti hoon…"
     - buttons: **Bina zero dep** and **Jaisa hai waisa**
   - On the branch, the same tap gets English:
     - text: "Your prices now are for comprehensive, zero depreciation aur roadside assistance ke saath. Tap a row to add or remove one add-on… Third party only pays for damage to other people…"
     - rows: "Remove zero dep", "Remove roadside help", "Add engine protect", "Add consumables", "Third party only", then "Kisi se baat karein"
   - After a tap, the re-priced Hinglish prices card carries an English line: "You removed zero depreciation. HDFC ERGO (your current insurer) was …".
   - The refusals and the old-row line are English too.
   - Cause: `app/engine/cards_cover.py` `STRINGS` has only `"en"` ("Strings are English; another language falls back to English").
   - The writer's own test pins the fallback: `test_hinglish_owner_gets_the_card_in_english_words_with_the_same_rows`.
   - The edit to `tests/test_engine_more.py::test_hinglish_for_the_other_paths_and_the_core_cards` removed the check on the live Hinglish card. It now asserts the titles of the unused first-build function `cards_more.cover_choice_card("hinglish")`, so the suite no longer sees this regression.
   - PRD FR-26 (P1): "Fixed cards and buttons are also available in Hinglish and follow the owner's last detected language."
   - The rr-13 gate treated English mixed into a Hinglish re-priced card as a finding (tests/test_rr13_gate.py, item 2).
   - Fix inside the allowed files: add a `"hinglish"` table to `cards_cover.STRINGS` for every key. Also add a test that the live Change cover card, the change note and the refusals are Hinglish for a Hinglish owner, with no English sentence. The test should fail on the current branch.
2. **Needs orchestrator ratification: `tests/test_engine_more.py` was edited and is outside the writer's file list.**
   - This is the "option A" resolution of round-1 finding 1. That finding asked for an orchestrator decision, and the brief I received does not record one.
   - Three first-build tests were changed:
     - `test_change_cover_shows_the_two_buttons` now checks the full card on the live tap. It checks the two first-build buttons only on the function.
     - `test_no_zero_dep_on_the_policy_says_nothing_to_change…`: the live Change cover tap now offers `cover:add:zero_dep`. "Nothing to change" is checked only for an old `cover:no_zero_dep` tap.
     - `test_hinglish_for_the_other_paths_and_the_core_cards`: see finding 1. This edit hides a regression.
   - The first two edits match the new behaviour. If the orchestrator accepts the file, the third edit should go back to checking the live card in Hinglish once finding 1 is fixed.
3. **Nit (carried from round 1, finding 3):** reuse of rr-13 through private functions. Non-blocking. A small public wrapper from the rr-13 owner is still worth asking for.
4. **Nit (carried from round 1, finding 4):** the `registry.py` `pin=` hook is 14 lines, and `choose:` depends on import order. Both are covered by a test. The writer should describe both in the report.
5. **Nit (base code, not the writer's file):** the TP-only prices card says "Cover: third party only, insured value ₹7,50,000, …".
   - The insured value pays nothing on third party only, so the figure can mislead.
   - Every row is labelled "(lowest premium)" because all TP premiums are equal.
   - The line comes from `app/engine/cards.py` `prices_card`, which this writer may not touch.

## Doc lines for the orchestrator

- docs/PRD.md FR-15 (line 539) and the scope table (line 637) still describe "one toggle: zero depreciation". Once RR-14 lands, update them to "toggle each add-on (zero dep, roadside assistance, engine protect, consumables) and third party only / back to comprehensive; each change is a new held quote set; after a change only the last card's set can be chosen".
- If the orchestrator ships the cover card in English for Hinglish owners as a known gap rather than fixing finding 1, it needs a KNOWN_ISSUES line saying so. I did not touch that file.
- Not run here: Claude-mode demo_check and llm_smoke. The demo script does not use Change cover. The simulated demo_check passed 15/15.
