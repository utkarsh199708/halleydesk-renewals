GATE FAILED

# Gate report: RR-25 stop conditions that pause sending (`rr-25-stop-conditions`), round 2

Commit judged: `4fdba36` (origin/rr-25-stop-conditions). Base: `origin/rr-16-scheduler` at `6dcfb6a`, which is an ancestor of HEAD, so the branch is up to date with its base. Diff judged: `git diff origin/rr-16-scheduler...HEAD`.
Fix commits since round 1: `e4c7ebe` (base merge), `122860d` (tests), `5517c63` (fixes in `app/api/pause.py`, `app/engine/pause.py`, `app/engine/stopguard.py`), `4fdba36` (base merge).

Not run here (no key in this VM): Claude-mode demo_check and llm_smoke. A separate local step runs them.

## Results

| Step | Result |
|---|---|
| 1. Scope (`--stat`) | PASS. 12 files, all on the writer's list: `app/api/pause.py`, `app/audit.py` (+6, additive), `app/engine/pause.py`, `app/engine/send.py` (+9/-1, hook lines), `app/engine/stopguard.py`, `app/scheduler/tick.py` (+11/-4, hook lines), `web/console.html` (+2), `web/js/pause.js`, 4 × `tests/test_rr25_*.py`. No edits to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/demo-script.md, scripts/*smoke*, scripts/demo_check.py or docs/KNOWN_ISSUES.md. The fix commits touched only listed files. |
| 2. Full no-key pytest | PASS. 4280 passed in 99.7 s. I ran the full suite even though round 2 did not require it. No Chrome-related failures. |
| 2b. tests/test_hygiene.py alone | PASS. 35 passed. |
| 2c. Changed-module tests (test_rr25_*, test_hygiene, test_rr16_*, test_rr100_cost_telemetry) | PASS. 255 passed. test_rr25_* alone: 86 passed. |
| 3. Simulated demo_check (port 4651, temp DB, throwaway code) | PASS. 15/15. The output matches the base branch's run (port 4652) byte for byte, apart from the URL line and the timings. After the run the DB has no `send_pause*` settings rows and no `stop_condition_found` or `sends_paused` rows, so nothing triggered. Both servers are stopped. |
| 4a. New tests against base (`git archive origin/rr-16-scheduler`) | PASS. All 4 test_rr25 files fail on base: collection errors, because `app.engine.pause` and `app.engine.stopguard` do not exist there. |
| 4b. Gate-fix tests against the pre-fix commit `122860d` | PASS. 33 failed and 1 passed (the negative "message before opt-out" case), so the tests do pin the fixes. |
| 4c. Adversarial probes (engine and HTTP) | FAIL on 2 residual variants (findings below). Everything else passes. |
| 5. `git merge-tree --write-tree origin/main HEAD` | CLEAN, no conflicting files (main at `5bd4fba`). It is also clean against `origin/rr-16-scheduler`. |

### Round-1 findings re-probed

| # | Original probe | Now |
|---|---|---|
| 1 | `POST /api/console/pause/resume {"reviewer":"​","note":"⁠"}` while paused | 422 and still paused. The same holds for U+FEFF and for a mix of Cf characters, and for the incident's `reported_by` and `note`. **But** invisible characters outside Unicode category Cf still get through: see finding 1. |
| 2 | `opted_out_at` set 5 minutes ago with no audit row, then an outbound message is stored | Fixed. `find()` returns `opted_out_message` with the message as evidence. Also fixed when `opted_out_at` is written in UTC (`…Z`). The real send path still refuses the message and causes no false pause. **But** the case where an older audited opt-in exists is still missed: see finding 2. |
| 3 | Branch behind base, conflicts in audit.py and console.html | Fixed. The base was merged (`e4c7ebe`, `4fdba36`) with both sides kept: `assistant_turn_cost` and the RR-17 actions sit next to the RR-25 actions, and `console-tools.js` sits next to `pause.js`. merge-tree is clean. |
| 4 | Policy `issued_at` before its payment's `paid_at`, no audit rows | Fixed. It is flagged, and also when the gap is 1 s and when the two times are in mixed time zones. Issued at the same moment as the payment is not flagged. (A note, not a finding: a `paid` payment whose `paid_at` is NULL is not flagged by the timing check.) |
| 5 | Unreadable `send_pause` JSON | Fixed: it fails closed. `{bad`, `null`, `true`, `{}`, `[]`, `42`, `""`, `" "`, `{"conditions":"x"}` and `{"conditions":[1]}` all keep sending paused with "the pause state could not be read". The console banner shows it as paused. An incident can be added on top. A reviewed resume over HTTP lifts it and is audited (`sends_resumed`). |

## Findings

1. **[medium] Invisible characters outside category Cf can still stand in for the reviewer and the note on a resume.** This is the round-1 finding 1, only partly closed.
   - Reproduced over HTTP with a data incident in place: `POST /api/console/pause/resume` with both `reviewer` and `note` set to any of these characters returns **200 and `paused: false`**:
     - U+3164 HANGUL FILLER, U+FFA0 HALFWIDTH HANGUL FILLER, U+2800 BRAILLE PATTERN BLANK (categories Lo and So);
     - U+034F COMBINING GRAPHEME JOINER, U+FE0F VARIATION SELECTOR-16 (category Mn);
     - NUL `\x00` and BEL `\x07` (category Cc);
     - U+E000 (private use, category Co).
   - The pause is lifted and the history row and the `sends_resumed` audit row record a reviewer no one can read. The incident's `reported_by` and `note` accept the same characters.
   - The category-Cf characters (U+200B, U+2060, U+FEFF, U+180E, U+E0020) and the whitespace characters (NBSP, U+3000) are refused (422).
   - Cause: `app/engine/pause.py` `_clean` removes only category Cf before the emptiness check, and `app/api/pause.py` `_required` uses the same function.
   - Suggested fix: after cleaning, require at least one letter or digit (a character whose `unicodedata.category` starts with `L` or `N`, not counting the Hangul fillers U+115F, U+1160, U+3164 and U+FFA0). Also drop Cc and Mn-only input. Add a test with the characters above.
2. **[low] An opt-out recorded only in `renewals.opted_out_at` is still missed when the renewal has an earlier audited `opted_in` row.**
   - Planted, in the style of the branch's own tests:
     - (a) audit `opted_out`, then `opted_in`, then `opted_out_at` set with no audit row, then an outbound message is stored. `stopguard.find()` returns `[]`.
     - (b) only an `opted_in` audit row, then `opted_out_at` set, then a message. `find()` returns `[]`.
   - The renewal is opted out now, yet the message after the opt-out pauses nothing.
   - Cause: `messages_to_opted_out` uses `opted_out_at` only when there are no audit steps at all (`if not steps:`).
   - Suggested fix: when `opted_out_at` is set and is later than the last audited step, or the last step is `opted_in`, add a synthetic `opted_out` step at `opted_out_at` and place messages by time. Add a test.
   - The real opt-out path (`conversation.opt_out`) always writes the audit row, so this matters only for a write that bypasses the audit trail, which is the same premise as round-1 finding 2.

## Doc lines for the orchestrator

- RR-25 r2: the round-1 findings 2–5 are closed, and finding 1 is closed for Unicode category Cf only. Open: a resume with a non-Cf invisible reviewer or note (Hangul filler, braille blank, control characters) is accepted. Also open: an opt-out recorded only in `opted_out_at` is missed when there is an earlier audited opt-in.
- PRD 4.8 exemption (from the writer's code, unchanged): while paused, only the opt-out confirmation and the "messages are stopped" reply to an inbound message go out (`stopguard.exempt`). The START confirmation, the receipt and the policy templates are held.
- Claude-mode demo_check and llm_smoke were not run in this VM (no key). They are still owed by the local step.
