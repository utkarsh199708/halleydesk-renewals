GATE PASSED

# Cloud gate, round 2: rr-bug-console-js (RR-118, RR-121, RR-122, RR-126)

Tip checked: `42dd9f0` (detached `origin/rr-bug-console-js`). Diff judged: `git diff origin/main...HEAD`. The parent `rr-17-console-bulk` is already in main, and main is fully merged into the branch.
The fix-round commit is `651f4d7`; it touches the same files as round 1.

Claude mode was **not** run here because this VM has no Anthropic key. The Claude-mode demo_check and llm_smoke are left to the separate local step.

## Results

| Step | Result |
|---|---|
| 1. Diff scope (`--stat`) | 6 files, all on the allowed list: `app/api/console.py` (+1 additive `taken_over` field on detail), `web/js/console.js`, `web/js/console-detail.js`, `web/js/phone.js`, `web/css/phone.css`, NEW `tests/test_rr_ui_bugs_console.py`. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/**`, `scripts/*`, `.claude/**`. |
| 2a. Full no-key pytest | **4077 passed, 0 failed, 0 skipped** (131 s). Real-Chrome ui_smoke and the new Chromium tests ran and passed. |
| 2b. `tests/test_hygiene.py` alone | 35 passed |
| 3. Simulated demo_check (fresh temp DB, 127.0.0.1:4651, throwaway code) | **15/15 passed** |
| 4a. New tests against a `git archive origin/main` copy | **5/5 fail on main**, 5/5 pass on the branch |
| 4b. Previous finding 1 (RR-126 real Enter) | Fixed: measured in Chromium |
| 4c. Previous finding 2 (RR-121 slow polls) | Fixed for the reported case: measured in Chromium |
| 4d. Previous finding 3 (RR-122(b) refusal placement) | Fixed: measured in Chromium |
| 4e. Previous finding 4 (static tests) | Fixed: 3 of 5 tests drive real Chromium, 1 runs the real `nextOffset` in Node |
| 5. `git merge-tree --write-tree origin/main HEAD` | Clean (`8b44316`), no conflicting files |
| Ports | Only 127.0.0.1:4651 and :4652 used by me, never 4300. All servers stopped; none left running. The test fixtures pick an OS-assigned loopback port, the same as the existing `tests/test_ui_smoke.py`. |

## Previous findings: reproduced probes

1. **RR-126 (was blocking): fixed.** In Chromium with `/inbound` held for 3 s, the Send button has `disabled=false` and `aria-disabled="true"`.
   - Typing with the real keyboard and pressing Enter shows the notice "A reply is still arriving. Your message is kept; press Send again in a moment." and keeps the text. Only one message is pending.
   - A raw mouse click on the greyed Send gives the same notice and keeps the text.
   - Enter in an empty box while busy shows no notice, which is correct.
   - When the reply lands, the notice clears and the text stays. Enter then sends it once.
   - On main the same test fails (`noticeHidden is True`).
2. **RR-121: fixed for the reported case.** `receivedAt` is now taken after both responses, and `nextOffset` keeps the largest estimate.
   - Measured with a MutationObserver over 45 s, with 60% of console polls delayed 1.2–1.8 s (split before and after the server): 46 changes, every step +1 s, gaps 750–1076 ms.
   - Control on main with the same probe: the clock stepped backward twice (0:19→0:18, 0:44→0:43), stalled 2.0 s twice, and had gaps from 109 to 2000 ms.
   - `tickClock` now returns early while the shown text is unchanged. It runs every 250 ms, so the rebuild and `placeDetail()` happen once per second.
   - One residual edge case is in note A below.
3. **RR-122(b): fixed.**
   - For Isha (STOP) in the detail panel, a real click on the detail Send reminder shows "Not sent: Opted out." directly under the button (button y=539 h=26, note y=565). Both are in the viewport, and the top note is hidden. It stays in place after 4.5 s of polls.
   - The note does not follow to another owner's panel.
   - A sent reminder shows "Reminder sent (step 2)." in the same spot. A quick re-press shows only one note ("A reminder was sent less than a minute ago").
   - Take over moves the note to the top and removes the reminder note.
   - The book-row Send reminder still shows "Refused: Opted out" under the button.
4. **Tests: fixed.** The suite has 5 tests:
   - RR-126: real Enter in Chromium.
   - RR-118 and RR-122(a): queue and detail Take over in Chromium.
   - RR-122(b): note position measured by bounding box.
   - RR-121: `nextOffset` in Node with 1.2–1.8 s polls.
   - A tick guard check, which is the only remaining static test.

   All 5 fail on main.

## Adversarial checks of the change's rules (real HTTP and Chromium, branch code)

- **RR-118 queue key now includes `taken_over`.**
  - (a) A real click on the queue Take over flips the row to "A team member" in about 110 ms, with no Take over left in the row.
  - (b) Take over from the detail panel flips the queue row in about 100 ms.
  - (c) A manual Take over on an owner with no handoff (Nikhil) puts a row in the queue already reading "A team member".
  - A reload shows the same text for all three rows.
- **RR-122(a) detail Take over while `taken_over === false`.**
  - (a) After an auto handoff, the detail panel shows Take over, in view. Clicking it removes the button and shows "You have the conversation…".
  - (b) With the detail open, Take over from the queue removes the detail button within one poll.
  - (c) Hand back clears the queue row, and the detail shows Take over again.
  - (d) The API over HTTP returns the right `taken_over` in each case:

    | State | `handled_by` | `taken_over` |
    |---|---|---|
    | No handoff | assistant | False |
    | Auto handoff | operator | False |
    | Operator reply without Take over | operator | True (button hidden) |
    | After release | assistant | False |
    | Manual Take over | operator | True |
    | Double Take over | operator | True |

    Summary rows agree. A missing id returns 404 and a non-numeric id returns 422.
- **RR-121 `nextOffset`.** Tested with slow polls, a whole-second server clock, and one 6.5 s poll (note A). The new Node test also uses 1.2–1.8 s latencies.
- **RR-126 busy gate.** Tested with real Enter, a raw click, empty Enter, re-sending after the reply, and switching owner while busy (note B).
- **RR-122(b) note placement.** Tested with a refusal, a sent reminder, a throttled double-press, switching owner, and a following Take over.

## Findings

(none blocking)

## Non-blocking notes (for a follow-up ticket if wanted; none is a regression a demo walk will hit)

A. **RR-121, a single poll slower than 5 s.** The reset branch of `nextOffset` (`web/js/console.js:236`, `Math.abs(estimate - previous) > 5000`) is symmetric. A single poll whose two requests take more than 5 s in total replaces the offset with a low estimate, and the next fast poll replaces it again.
   - Measured with one 6.5 s poll: the stopwatch went back 6 s (0:35→0:29) and then forward 6 s (0:31→0:37).
   - On loopback this needs a very slow server. Claude calls use `AsyncAnthropic`, so they do not block polls. It is reachable over a slow tunnel or hotspot.
   - Main misbehaves too under the same probe (+2/−1 jumps).
   - Possible fix: only accept a lower estimate when the poll's round trip was short (for example under 1 s), or after two lower estimates in a row.

B. **RR-126, the busy notice lingers after switching owner.** Press Enter while a reply is pending, then switch owner in the phone switcher. "A reply is still arriving…" stays on the other owner's phone until that phone's next send completes.
   - Cause: `select()` calls `setBusy(false)` but not `clearNotice("busy")` (`web/js/phone.js:239`), and `send()` returns early when the conversation changed (`web/js/phone.js:567`).
   - It is cosmetic, but it is new with this change. A one-line `clearNotice("busy")` in `select()` would fix it.

C. **Nit.** The comment above `nextOffset` reads "only only ever raise it" (`web/js/console.js:232`).

## Doc lines for the orchestrator

- RR-118, RR-121, RR-122, RR-126 (branch `rr-bug-console-js` @ `42dd9f0`): cloud gate r2 PASSED.
  - No-key suite: 4077 passed.
  - Hygiene: 35 passed.
  - Simulated demo_check: 15/15.
  - New Chromium tests fail on main and pass on the branch.
  - Merges cleanly into main.
- Still to run locally: Claude-mode demo_check 15/15 and llm_smoke, plus the 8:30 walk in Claude mode (Take over on Ananya's detail panel; opted-out refusal under the detail Send reminder).
- Possible follow-up (low): RR-121 a >5 s poll still jumps the stopwatch ±6 s (note A); RR-126 the busy notice lingers after switching owner (note B).
