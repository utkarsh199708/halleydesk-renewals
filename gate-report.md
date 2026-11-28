GATE PASSED

# Cloud gate: RR-18 WhatsApp Cloud API channel adapter (mock server), round 4

Branch `rr-18-whatsapp-cloud` at `80174c6`, judged as `git diff origin/main...HEAD`. Checked out read-only (detached HEAD). Nothing was committed to the branch or to main.

## Results

| Check | Result |
|---|---|
| Files in the round-4 fix commits (`8158b0a..80174c6`) | `app/channel/whatsapp_cloud.py`, `docs/whatsapp-go-live.md`, `tests/test_rr18_gate_fixes.py`. All three are on the allowed list. |
| Whole-branch diff stat (26 files) | Everything is on the allowed list except `app/seed.py` (3 lines). That edit came in round 1 (`7e434b2`) as the earlier gate's requested fix: seeding is pinned to the simulator through `simulator_only()`, and the round-2 and round-3 gates accepted it. No change to it this round. |
| Protected files (`tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `docs/KNOWN_ISSUES.md`, `app/ai|engine|payments/*`, `docs/PRD.md`, `.claude/**`) | Not touched |
| Finding 1a: the original probe (callback `msg:` + `"9"*30`, and `msg:9223372036854775808`) | **Fixed.** Both are counted as `ignored=1`; nothing is raised. On round-3 code (`8158b0a`) the same probes raise `OverflowError`. |
| Finding 1b: the original probe (failed status with `errors[0].code = 10**30`, and `2**63`) | **Fixed.** The status is stored as `failed` with `error_code` NULL. On round-3 code both raise `OverflowError`. |
| Note (send path, `str(raw_code).isdigit()`) | **Addressed.** `_answer_from` now uses `_sqlite_int`. Codes `"²"`, `"9"*30`, `{"a":1}` and `-5` give a refusal with `code=None`. Codes `10**30` and `2**63` sent through the real mock HTTP server give `ChannelRefused` ("error None"). Codes 131050 and 131047 still map to the opt-out and window reasons. |
| Adversarial probes on the branch (33, run through the real send to the mock server and then `process_webhook` with signed bodies) | 33/33 pass. Details below. |
| New tests on round-3 code | 32 fail on `8158b0a` (OverflowError, or `_sqlite_int`/`_answer_from` missing). All pass on the branch. |
| New test files on an `origin/main` copy | All three `tests/test_rr18_*.py` fail at collection: ImportError, because `app.channel.whatsapp_cloud` does not exist there. |
| Test files the fix touched or that import a changed module (`test_rr18_cloud_send`, `test_rr18_cloud_webhook`, `test_rr18_gate_fixes`), plus `test_channel` and `test_seed` | 186 passed |
| `tests/test_hygiene.py` on its own | 35 passed |
| Full no-key suite | Not run. This is round 4 and the fix stayed inside the original file list, so the gate rules do not call for it. |
| Simulated demo_check (127.0.0.1:4651, temp DB, throwaway access code) | **15/15 passed.** `/healthz` reported `channel: simulated`. The server was stopped afterwards; see the process note below. |
| Merge readiness: `git merge-tree --write-tree origin/main HEAD` | Clean (tree `1d660c4`), no conflicts |
| Claude-mode demo_check and llm_smoke | **Not run here.** This VM has no Anthropic key. A separate local step runs them. |

### Adversarial probes run (all on the branch)
- **Callback id.** These are all ignored and none raises: `msg:`+`9`×30, `msg:9223372036854775808`, `msg:18446744073709551616`, `msg:`+`9`×5000 (this one raised a 4300-digit `ValueError` on round 3), `msg:-1`, `msg:+1`, `msg: 1`, `msg:１` (a full-width digit), `msg:0x10`, `msg:`+25 zeros+`1`, and an empty `msg:`. `msg:9223372036854775807` (in range) runs the lookup without error.
- **`errors[0].code`.** Each value is stored as NULL and the status still becomes `failed`: `10**30`, `2**63`, `-(2**63)-1`, `-1` (round 3 stored -1), `1e30`, `Infinity`, `NaN`, `"9"`×5000, `"131050x"`, `[131050]` and `{"c":1}`.
- **`timestamp`.** None of these raises: `Infinity`, `NaN`, `"9"`×5000, `10**30`, `-(10**30)` and `"1e400"`. `_meta_time` catches TypeError, ValueError, OverflowError and OSError.
- **Send-path refusal codes through the mock HTTP server.** Codes `10**30`, `2**63`, `131050` and `131047` each come back as `ChannelRefused` with the right reason.

### Process note (gate side, not a product finding)
`run.py` starts a child process, `python -m app`. Killing the `run.py` pid left the child (pid 730) still listening on 4651. I found it through the socket table, checked that its environment had `RENEWALS_PORT=4651` and `RENEWALS_BIND_HOST=127.0.0.1`, and stopped it. Port 4651 is now closed and no server processes remain. Later gates should stop the `python -m app` child as well as `run.py`.

## Findings

(none)

### Observation (not a finding)
- `_sqlite_int` now accepts an ASCII-digit **string** error code in a status webhook. Before, only a JSON int was accepted. So a signed status carrying `"code": "131050"` would now mark the number as opted out. Meta sends integer codes, and the body must carry a valid signature, so this is harmless and arguably more robust. Flagged only so the route owner knows.

## Doc lines for the orchestrator
- RR-18 gate round 4: PASSED. The findings of rounds 1 to 3 are closed. A webhook number (callback id or error code) is used only from 0 to 2**63-1; anything else counts as absent.
- Still open (from the writer's go-live doc, section 12): the future webhook route must choose whether to run `handle_inbound` before answering 200, or to queue the inbound events durably. Until then, owner messages are handled at most once.
- Claude-mode demo_check and llm_smoke must still run in the separate local step.
