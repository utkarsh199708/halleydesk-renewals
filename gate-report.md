GATE PASSED

# Gate report: rr-25-stop-conditions, round 3

Checked out read-only at `origin/rr-25-stop-conditions` = `59a19a7`. Diff judged: `git diff origin/rr-16-scheduler...HEAD`. Fix commits this round: `3299a69` (tests) and `03503f1` (code), plus the merge `59a19a7` of origin/rr-16-scheduler.

Claude-mode demo_check and llm_smoke were NOT run here, because this VM has no Anthropic key. A separate local step runs them.

## Results

| Check | Result |
|---|---|
| 1. Files changed vs `origin/rr-16-scheduler` | 12 files, all on the writer's list: `app/api/pause.py`, `app/audit.py` (+6, additive), `app/engine/pause.py`, `app/engine/send.py` (+9/-1 hook), `app/engine/stopguard.py`, `app/scheduler/tick.py` (+11/-1 hook), `tests/test_rr25_{demo_journey,gate_fixes,pause_api,stop_conditions}.py`, `web/console.html` (+2, banner), `web/js/pause.js`. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/**`, `scripts/*smoke*` or `scripts/demo_check.py`. The fix round touched only `app/engine/pause.py`, `app/engine/stopguard.py` and `tests/test_rr25_gate_fixes.py`. Nothing outside scope. |
| Previous finding 1: unreadable reviewer or note (re-probed) | **Closed.** Over real HTTP (server on 127.0.0.1:4651, access code set, data incident in place), `POST /api/console/pause/resume` returned **422** for all three body shapes (both fields bad, reviewer bad, note bad) for each of: U+3164, U+FFA0, U+2800, U+034F, U+FE0F, `\x00`, `\x07`, U+E000, U+115F+U+1160, U+E0100, `...`, and the mix `ㅤ⠀ ️\x07`. The pause stayed on and no `sends_resumed` row was written. A pytest probe through the TestClient and through `pause.resume`/`pause.trigger` also refused U+0300, U+20DD, U+0488, U+F0000, U+FFFC, U+2063, U+1D173, `_`, `-`, `.`, NBSP+U+3000 and `⠀⠀` (24 inputs × resume, incident and engine paths; all passed). Real names are still accepted: अनन्या, José, Zoë, Ops-7, 李华, محمد, ক্ষ. |
| Previous finding 2: opt-out only in `opted_out_at` after an audited `opted_in` (re-probed) | **Closed.** Planted case (a) (audited `opted_out` → `opted_in` → unaudited `opted_out_at` → message) and case (b) (`opted_in` only → unaudited `opted_out_at` → message): `stopguard.find()` now returns exactly one `opted_out_message` naming the later message. No false trigger: a message before the unaudited opt-out gives nothing; an audited opt-out whose `opted_out_at` is later rewritten gives nothing; the real path `opt_out` → `opt_in` → `opt_out` gives nothing. |
| Previous findings: does the fix's test fail on the pre-fix code? | `tests/test_rr25_gate_fixes.py` from HEAD, run on a `git archive 4fdba36` copy (round-2 code): **45 failed, 47 passed**. The 45 failures are the new round-2 cases (unreadable names, unaudited opt-out after START, control and combining marks dropped). On the branch: **92 passed**. |
| 2. Full no-key pytest | `env -u ANTHROPIC_API_KEY nice -n 10 .venv/bin/python -m pytest -q -p no:cacheprovider`: **4473 passed** in 118 s. 0 failed, 0 skipped. The real-Chrome ui_smoke tests ran and passed. |
| 2b. `tests/test_hygiene.py` alone | **35 passed** |
| 3. Simulated demo_check (127.0.0.1:4651, temp DB, throwaway code) | **15/15 passed** ("All 15 steps passed in 0.4 s"). After the demo, `GET /api/console/pause` showed `paused: false` and `POST /api/console/pause/check` kept `paused: false`, so nothing on the demo path triggers. Server stopped. |
| 4. New tests vs base | All four `tests/test_rr25_*.py` fail at collection on a `git archive origin/rr-16-scheduler` copy (`ImportError: cannot import name 'pause' from 'app.engine'`). All pass on the branch. |
| 4b. Adversarial (HTTP and engine) | Without the access cookie, `GET /api/console/pause` and `POST .../incident` return 401. The 36 bad resume bodies above all returned 422. A good resume returns 200 with `paused: false`, and the audit trail holds `sends_paused` and `sends_resumed` with the reviewer and note. Persistence: after an incident and a server restart on the same DB, the pause was still `paused: true`. A resume lifted it. |
| 5. Merge-readiness: `git merge-tree --write-tree origin/main HEAD` | Clean (exit 0, tree `8fac3eb`). No conflicting files. |

## Findings

(none blocking)

## Non-blocking observations (no ticket needed unless the orchestrator wants one)

- `app/engine/pause.py` `_clean` drops category Cc before it folds whitespace. So a tab, newline or CR inside a reviewer name, incident note or resume note glues the words together: `"Checked the logs.\nNo data left"` is stored as `"Checked the logs.No data left"`, and `"Test\tReviewer"` as `"TestReviewer"`.
  - Before this round, `.split()` turned these into spaces.
  - The console form uses single-line `<input>` fields, so this affects direct API callers only.
  - A one-line fix: map Cc whitespace to a space before dropping the other Cc characters.
- `app/engine/stopguard.py` `messages_to_opted_out` sorts the synthetic opt-out step (id 0) by `(time, id)`. When an unaudited `opted_out_at` has exactly the same timestamp as an audited `opted_in`, the synthetic opt-out sorts before the START, and a message at that same instant is not flagged.
  - This happens only under a frozen clock. With a moving clock the times differ, and the probes above pass.
- In the HTTP probe, a `remind` call made while paused was refused first by the reminder cap ("Reminder cap reached"), not by the pause, because demo renewal 1 was at its cap. So I did not show the `send_refused` path over HTTP. The branch's own tests cover it, and they pass in the full suite.

## Doc lines for the orchestrator

- RR-25 gate round 3: both round-2 findings are closed (unreadable reviewer/note → 422; an unaudited `opted_out_at` after an audited START is found). Full no-key suite: 4473 passed. Simulated demo_check: 15/15. Merges cleanly into main. Claude-mode demo_check and llm_smoke are still to be run in the local step.
