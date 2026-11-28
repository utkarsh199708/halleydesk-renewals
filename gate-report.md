GATE PASSED

# Gate RR-27 load, failure and security drills (`rr-27-drills`), round 3

Branch head `0aefdae` (fix commit for round 2: `0aefdae`). Base `origin/main` merge-base `97daf13`; current `origin/main` `2e835e8`.
Claude-mode demo_check and llm_smoke were **not** run here (this VM has no Anthropic key). The separate local key step runs them.

## Results

| # | Step | Result |
|---|---|---|
| 1 | `git diff origin/main...HEAD --stat` scope | 19 files, all in `scripts/drills/*.py`, `tests/drills/*`, `docs/drills/README.md`, `docs/drills/reports/**`. No product code. No edit to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py` or `docs/KNOWN_ISSUES.md`. Nothing outside scope. |
| 2 | Previous finding 1 (S6 pays the renewal it checks) | **Fixed.** On a scratch copy I patched the product source itself (2 lines: `RecursionError` caught in `app/api/auth.py` `_submitted_code` and `app/api/pay.py` `_audit_rejection`). `security.run(fast=True)` and `security.run(fast=False)` (live server) both give `S6 PASS`: "9 routes x 7 bodies; 5xx: none; ... the open renewal unchanged: True (state payment_pending); the pay-button renewal: payments 1, paid 1, policies 1". The security exit code is 0 with no drill errors. In the same copy, `tests/drills/test_drills_security.py` reports `[XPASS(strict)] F-SEC-5` plus the F-SEC-5 id check. That is the intended "remove the marker" signal, not a misleading drill error. |
| 3 | Previous finding 1, the other pins (C2, C3, V1b, I8, R1b, R2b, R3b, S11) | **Done.** The writer added `scripts/drills/pins.py`, which puts a model fix in place in the test process only. `python scripts/drills/pins.py` exits 0 and all 9 pins PASS with their model fix. `tests/drills/test_drills_pins.py` runs it (9 parametrized cases, plus a check that every fix is put back). I read each model fix: each one removes only its own defect condition. |
| 4 | Previous finding 2 (S1 trusts `is_open_path`) | **Fixed.** `EXPECTED_OPEN` is now pinned in the drill, and S1 flags any route where `gate_open != open`. I ran three source-level mutations of `app/security.py` on scratch copies: (a) open `/api/console/*`: S1 FAIL, 61 problems; (b) close `/pay/{token}/submit`: S1 FAIL, "the gate treats it as closed, the pinned rule says open"; (c) open `/api/demo/reset`: S1 FAIL, 3 problems. In all three, `run_all` would exit 1 (drill error S1). The writer's in-process mutation test also passes. |
| 5 | Previous finding 3 (log handle leak) | **Fixed.** `_close_log()` is called in `stop()`, `kill()`, on start failure and before a re-open. Probe under `python -X dev -W error`: start/stop, start/kill and start/start/stop leave no `.log` fd open. The drill tests pass under `-W error::ResourceWarning`. A new harness test covers start failure. (Side effect of my double start: see nit 4.) |
| 6 | Previous finding 4 (`run.py` child outlives SIGTERM) | Not this branch, so still an observation. This round I started demo_check under `setsid` and stopped it with `kill -TERM -- -<pgid>`. Both `run.py` and the `python -m app` child stopped, and port 4651 closed. |
| 7 | Touched tests + hygiene: `pytest tests/drills tests/test_hygiene.py -W error::ResourceWarning` | 112 passed, 9 xfailed (strict, each its own finding), 18.5 s. Nothing outside `tests/drills` imports `scripts/drills`. |
| 8 | `tests/test_hygiene.py` alone | 35 passed |
| 9 | Full no-key suite | Not run. This is round 3, and the fix touched only files in the original list. |
| 10 | Simulated demo_check (port 4651, temp DB, throwaway code) | 15/15 passed in 0.7 s. Server stopped (process group). |
| 11 | Full drill run `run_all.py --out <scratch>` | Exit 0, 51.7 s: 45 PASS, 9 FAIL (each a listed finding), 1 SKIPPED, drill errors none. This matches the committed `docs/drills/reports/2026-11-28-full.md`. No drill servers were left running. |
| 12 | New tests against base | Against a `git archive origin/main` copy, `tests/drills` cannot import (`_common` is absent on main), as expected for new drill files. The real "fails without the fix" evidence is the source-level mutations in rows 2 and 4. |
| 13 | Merge-readiness `git merge-tree --write-tree origin/main HEAD` | Clean (tree `26cb8e5`), no conflicts. On the merged tree (main now has RR-78 `/api/review`), `tests/drills` + hygiene: 112 passed, 9 xfailed. S1 covers the new routes with 0 problems. |

## Findings

None blocking or should-fix. Nits (fix if trivial, else list):

1. **Nit: the observed text of some pinned checks is a fixed defect narrative.** In `scripts/drills/failures.py` (C2, V1b) and `idempotency.py` (I8), the `observed` string always says the defect is present. Under the model fix, `pins.py` shows `C2 PASS` with "...is written down as dropped and is not tried again until the next schedule day...". I8 PASS says "...issues the policy at the expired price" while `policies 0`. Today's FAIL reports are accurate, but once a real fix lands the report will contradict its own status. Make the narrative conditional on `ok`. Suggested ticket: "RR-27 drills: pinned checks' observed text must follow the result".
2. **Nit: C2 does not enforce "once each".** The PASS condition is only `len(back.sent) == len(ids)`. A retry that also re-sends the next day (`next_day.sent`) or duplicates step 1 would still PASS. Add `not next_day.sent` and a per-renewal count.
3. **Nit: S6 says "the other renewals unchanged" but reads only `open_id`.** The paid renewal (`paid_id`) is not compared before and after.
4. **Nit: `LiveServer.start()` on a running instance orphans the earlier server.** `_common.py` closes the old log but does not stop `self.process`. If the port is busy, `/healthz` can also answer from the wrong process. My probe (start, start, stop) left a uvicorn on 4661, which I killed. No drill code calls `start()` twice, so this does not affect results. Call `self.stop()` at the top of `start()`.
5. **Observation:** the committed full report predates main's RR-78 `/api/review` routes. After the next merge of main, a re-run will add them to the route table (they already pass S1 on the merged tree).
6. **Observation (not this branch, carried from round 2):** `python run.py` leaves its `python -m app` child running after SIGTERM. Gate and ops scripts should stop the process group.

## Doc lines for the orchestrator

- RR-27 gate r3 PASSED. Claude-mode demo_check and llm_smoke are still to be run by the local key step.
- Ops/gate note: stop `run.py` servers by process group (`setsid` + `kill -TERM -- -<pgid>`). `run.py`'s child survives a plain SIGTERM.
