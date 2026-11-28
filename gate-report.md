GATE FAILED

# Cloud gate: rr-bug-console-js (RR-118, RR-121, RR-122, RR-126), round 1

Tip judged: `7cb55ba` (origin/rr-bug-console-js). Base: origin/main. The parent `rr-17-console-bulk` is already merged into main (PR #16) and the branch has merged main, so the diff against main holds only this writer's work.
Claude-mode demo_check and llm_smoke were **not** run here (this VM has no Anthropic key); a separate local step runs them.

## Results

| Step | Result |
|---|---|
| 1. Files changed (`git diff origin/main...HEAD --stat`) | 5 files: `app/api/console.py` (+1, additive `taken_over` in detail), `tests/test_rr_ui_bugs_console.py` (new), `web/js/console-detail.js`, `web/js/console.js`, `web/js/phone.js`. All inside the allowed list. No edit to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/**, scripts/*smoke*, scripts/demo_check.py. OK |
| 2. Full no-key pytest | `4043 passed in 120.31s`, 0 failed, 0 skipped (the real-Chrome ui_smoke tests ran and passed). OK |
| 2b. tests/test_hygiene.py alone | `35 passed`. OK |
| 3. Simulated demo_check (127.0.0.1:4651, temp DB, throwaway code) | **15/15 passed**. OK |
| 4a. New tests vs base | All 7 tests in `tests/test_rr_ui_bugs_console.py` fail on a `git archive origin/main` copy and pass on the branch. OK, but they are static/regex checks (see finding 1) |
| 4b. Real-Chrome walk, branch vs main (Playwright, 1280x800, ports 4651/4652) | RR-118 fixed; RR-122(a) fixed; RR-121 fixed for normal polls, not for slow polls; **RR-126 not fixed**; RR-122(b) unchanged in the detail panel. Details below |
| 5. `git merge-tree --write-tree origin/main HEAD` | Clean (tree `cf4e704`), no conflicts. OK |
| Port 4300 | Not used. Both gate servers stopped |

### Walk measurements (same script on the branch and on main)

| Check | main | branch |
|---|---|---|
| RR-118: queue row 0.5 s / 3.5 s after **Take over** in the row | "Waiting for a person / Take over Open" (bug reproduced) | "A team member / Open" at 0.5 s and after closing the panel. Fixed |
| RR-122(a): Take over in the detail panel after an automatic handoff | 0 buttons | 1 button; pressing it shows "You have the conversation…", hides the button and flips the queue row; after Hand back the button returns (assistant holds). Fixed |
| RR-122(b): Isha, book row **Send reminder** | "Refused: Opted out" under the button | same (already worked on main; this is the path the script names) |
| RR-122(b): Isha, detail panel **Send reminder** | note at top of panel | note "Not sent: Opted out." at y = -525 px (out of view) while the button is at y = 508 px. Unchanged |
| RR-121: strip clock, 40 s, normal polls | gaps 461–2000 ms, 8 gaps > 1.3 s (bug reproduced) | gaps 754–1246 ms, every step +1 s. Fixed |
| RR-121: 40 s with some summary polls delayed 0.3–1.8 s | steps +3/−1/−2 | steps +3, −2, +2, −2, +2, −2, +2: the clock still jumps forward and runs backwards |
| RR-126: phone, reply pending (inbound delayed 6 s), type second question, press **Enter** | text kept, no notice | text kept, **no notice** (identical to main) |
| RR-126: same, but `form.requestSubmit()` from script | no notice | notice "A reply is still arriving…" shown, then cleared when the reply lands |

No page errors or console errors in any walk.

## Findings

1. **RR-126 is not fixed in a real browser (blocking).** `setBusy(true)` sets `el.send.disabled = true` (`web/js/phone.js:521`), and the Send button is the form's only submit button. Per the HTML spec a form whose default button is disabled does not do implicit submission, so pressing Enter in `#composer-input` fires no `submit` event and the new `state.sending` branch in the submit handler (`web/js/phone.js:651-655`) never runs. Measured in Chromium: with a reply pending, Enter leaves the text in the box and shows no notice, exactly as on main; the notice only appears when the submit event is forced with `requestSubmit()`. Clicking the greyed Send does nothing either. The new test `test_rr126_busy_enter_gives_a_cue_and_keeps_text` is a regex over the source and passes on code that does nothing for the user. The fix needs the cue on the real keypress (for example, keep the button enabled and gate in the handler, or handle Enter on `keydown`), and a test that presses Enter in a browser or in a DOM harness with the button disabled.
2. **RR-121 is only partly fixed (non-blocking on its own, should be fixed in the same round).** The ticket names two causes: whole-second `live.now` and `receivedAt` taken before the request. Only the first is addressed. `refresh()` still takes `receivedAt = Date.now()` before `Promise.all` of two requests (`web/js/console.js:812`), so a slow poll inflates the estimate by the poll's latency. With a 1.2–1.8 s poll the estimate moves by more than the 1.5 s threshold in `nextOffset`, the offset is replaced, and the stopwatch jumps ahead by about 2 s, then back by 2 s on the next fast poll (measured: +2/−2 pairs three times in 40 s). Suggested: take the time after the response (or the request midpoint), and/or keep the largest estimate seen. Also `tickClock` now rebuilds the clock nodes and calls `placeDetail()` (a layout read) 4 times a second even when the text is unchanged (`web/js/console.js:934`); harmless but worth guarding with a text compare.
3. **RR-122(b) the detail-panel change does not put the refusal under the button it answers (low).** The note was moved from above to below `.detail-actions` (`web/js/console-detail.js:263`), but `.detail-actions` now only ever holds **Take over**. The detail panel's **Send reminder** is in the Next reminder section of the body, so after pressing it the "Not sent: Opted out." note is still at the top of the panel, about 1000 px above the button and out of view. The script's step (book row Send reminder → "Refused: Opted out" under the button) already works on main and still works, so the script matches the screen; but the commit message and `test_rr122_note_sits_under_the_button` claim a fix that the panel does not show. Either show the refusal next to the detail Send reminder, or drop that claim.
4. **New tests are static (low).** 6 of 7 new tests are regexes over JS/Python source (`"row.taken_over" in shape`, `setInterval(tickClock, <=250)`, `'"taken_over"' in src`, a fixed `root.append(...)` order). `test_rr122_api_detail_has_taken_over` imports TestClient and never calls the API. Only the RR-121 Node test exercises logic, and it simulates polls with ≤60 ms jitter only, so it misses finding 2. The real-Chrome ui_smoke harness runs in this VM (it passed in step 2), so behaviour tests for Take over (queue and detail) and for the busy composer are practical.

## Doc lines for the orchestrator

- None for docs/demo-script.md: the 8:30 script now matches the screen (Take over is on the detail panel after an automatic handoff; "Refused: Opted out" is under the book row's Send reminder).
- If RR-126 stays open: KNOWN_ISSUES line, "Phone composer: Enter while a reply is pending still gives no cue (RR-126); wait for the reply before typing the next question."
