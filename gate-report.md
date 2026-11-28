GATE FAILED

# Gate report: RR-27 load, failure and security drills (`rr-27-drills`), round 2

Gated commit: `29f0be8` (detached `origin/rr-27-drills`), base `origin/main` = `97daf13`. Read-only: I did not change any product code, test, or branch.

Claude-mode demo_check and llm_smoke were **not run here**. This VM has no Anthropic key. The separate local key step runs them.

## Results

| Step | Result |
|---|---|
| 1. Diff scope (`git diff origin/main...HEAD --stat`) | PASS. 17 files, all in the allowed list: `scripts/drills/*.py` (7 including `run_all.py`), `tests/drills/*` (7), `docs/drills/README.md`, `docs/drills/reports/2026-11-28-full.{md,json}`. No edits to `app/**`, `web/**`, `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `docs/KNOWN_ISSUES.md`, `scripts/*smoke*` or `scripts/demo_check.py`. Nothing outside scope. |
| 2a. Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 pytest -q -p no:cacheprovider`) | PASS. 6531 passed, 9 xfailed, 339.7 s. The 9 xfails are the drills' strict known-defect pins. No ui_smoke failures. I ran the full suite because the drill tests now run in the normal suite and I wanted to rule out cross-test leaks. |
| 2b. `tests/test_hygiene.py` alone | PASS. 35 passed. |
| 2c. `tests/drills` alone | PASS. 64 passed, 9 xfailed, 8.4 s (10.6 s wall). That is under the 30 s budget. |
| 3. Simulated demo_check (port 4651, temp DB, throwaway code) | PASS. 15/15 in 0.6 s. Server stopped. |
| 4a. New tests against a `git archive origin/main` copy | Fail as expected: `ModuleNotFoundError: _common`, because the drills do not exist on main. The branch's drills copied onto the main copy: 64 passed, 9 xfailed. That is identical, because the product code is identical. |
| 4b. Mutation probes (branch drills on a main copy with one product rule broken) | 5 of 7 flip the suite red. See the table below. The two that do not flip are explained: another layer still holds the rule. Probing also found finding 1. |
| 4c. Full drill run `run_all.py --out <scratch>` (real uvicorn servers on 4650-4699) | PASS. Exit 0 in 48.7 s: 45 PASS, 9 FAIL (each FAIL names a finding), 1 SKIPPED (V6). This matches the committed report. Drill errors: none. No stray servers or `rr27-drill-*` temp folders were left behind. |
| 4d. `run_all.py` exit codes | PASS. `--only nope` gives 2. A clean run gives 0. A run with the duplicate-payment guard removed gives 1, listing I1, I2, I3, I4, I5, I7, I9 and I11 as drill errors. `idempotency.py` on its own also gives 1. |
| 4e. Strict pin semantics (synthetic results through `expect_known` + `known_defect`) | PASS. Only "FAIL with the pinned finding" counts as xfail. These all fail the test: FAIL with another finding, FAIL with no finding, SKIPPED, and PASS (the defect fixed, so strict XPASS). |
| 4f. Committed report and README hygiene | PASS. No rupee or INR amounts (all `₹<amount>`). No secrets or tokens. No `/tmp` paths. The only non-local URL is `http://attacker.invalid` (reserved TLD). |
| 5. `git merge-tree --write-tree origin/main HEAD` | PASS. Clean (`3ff0b74`), no conflicts. main has not moved since the branch merged it (`456d097`). |

### Round 1 findings, re-probed

| # | Round-1 finding | Now |
|---|---|---|
| 1 | BLOCKING: drill 5, the runner, the fast tests, README and reports missing | FIXED. `security.py` has S1-S11 and the route table: 40+ routes, columns Route / Methods / Module / Access rule / Own check / Observed with no cookie. `raw_http` is used by the full run. `run_all.py` writes `docs/drills/reports/<date>-<mode>.{md,json}`. `tests/drills/` has 7 files and runs in 8.4 s. `docs/drills/README.md` has the findings table with severity and ticket titles, and the committed report has a repro per finding. |
| 2 | Should-fix: merge main; re-check SKIPPED reasons | FIXED. main is merged (`456d097`). I13 (webhook redelivery, also after a later message) and I14 (status events out of order and repeated) now run against RR-18's `app.channel.whatsapp_cloud.process_webhook` with signed `wamid.*` bodies, and both PASS. There is no webhook HTTP route on main, so calling the function as a route would is reasonable. V6 is still SKIPPED with a correct reason: PR #55 is still open. |
| 3 | Should-fix (design): drills exit 1 on known defects | FIXED as designed. Exit 0 means every FAIL is a listed finding, 1 means an unexplained FAIL (drill error), 2 means a bad argument (step 4d). Fast tests assert the exact status per check, and known defects are `xfail(strict=True, raises=KnownDefect)` pinned to their finding id (step 4e). One check's oracle defeats this pinning, see finding 1. |
| 4 | Nit: `raw_http` refuses only 4300 | FIXED. `raw_http` refuses 4300, 8080, 4649, 4700 and 80 with `ValueError`. `LiveServer` refuses 4300 and 4700. |
| 5 | Observation: mobiles repeat every 100 renewals | ACCEPTED as a documented limit (README "Limits of the drills"). Not fixed. Harmless for the send-only load drill. |

### Mutation probes (step 4b)

| Mutation on the main copy | Result |
|---|---|
| none | 64 passed, 9 xfailed |
| `apply_event`: duplicate check and `already_paid` reject removed | RED. I1, I2, I3, I4, I5, I7, I9, I11 fail, plus `every_failure_is_explained`. |
| `is_open_path` opens `/api/console/*` | RED. S2 fails, plus the route-table test. **S1 still PASSES** (see finding 2). |
| `MAX_BODY_BYTES` raised to 64 MB | RED. S5 fails. |
| F-SEC-5 fixed (`RecursionError` caught in `auth._submitted_code` and `pay._audit_rejection`) | RED, but for the wrong reason: S6 becomes **FAIL with no finding** instead of PASS (finding 1). |
| `send.py` opt-out guard removed | still green. The stop guard and the scheduler still exclude opted-out owners (defense in depth), so no opted-out send happens. Not a drill defect. |
| `is_open_path` traversal guard removed | still green. Routing and the PDF regex `[^/]+` still block every S7 target. Not a drill defect. |

## Findings

1. **Should-fix: S6's "nothing changes" condition is false on main, and F-SEC-5 hides it.** In `scripts/drills/security.py` (`malformed`), S6 POSTs seven bad JSON bodies to every target. One target is `ctx["open_link"] + "/submit"`, the open renewal's simulated pay button. That route answers 200 to all seven and pays the renewal. As a result, `c.facts(ctx["open_id"])["state"]` is `issued`, not `payment_pending`, and the judge condition `... and before["state"] == "payment_pending"` is false on main. The variable is named `before` but is read after the requests.
   - Today the 500s from F-SEC-5 attach that finding to S6, so the report and the fast test show "S6 FAIL F-SEC-5" and attribute the failure to the nested-JSON 500s alone.
   - Repro: on a main copy, catch `RecursionError` in `app/api/auth.py` `_submitted_code` and `app/api/pay.py` `_audit_rejection`. Then `security.run(fast=True)` gives `S6 FAIL None "9 routes x 7 bodies; 5xx: none; ..."`. `run_all.py` would then exit 1 ("drill error"), and the fast test fails with "S6 should fail only with F-SEC-5; it is FAIL with None". This contradicts the README ("the day the defect is fixed, the check passes, strict mode fails the test").
   - The suite still turns red, so no check is weakened. But the person who fixes F-SEC-5 gets a misleading drill error, and the committed report's S6 evidence is incomplete.
   - Fix in the drill: send the pay-submit bodies against a renewal of its own, or expect that renewal's state change. Read the facts before and after. Then re-check every other pinned check (C2, C3, V1b, I8, R1b, R2b, R3b, S11) the same way: with its defect condition removed, the check must PASS. Today only S6 has been shown to fail this.
   - Suggested ticket title: "RR-27 drills: S6 must not pay the renewal it checks; verify each pinned check passes once its defect is gone".
2. **Nit: S1 takes its expected access rule from the product's own `app.security.is_open_path`** (`route_table` sets `open = is_open_path(sample)`). A route the product wrongly opens is classed as "open without the code", and S1 passes. In the full run the report's table would also say so. Mutation: open `/api/console/*`, and S1 stays PASS. Only `test_the_route_table_lists_every_route_with_its_rule`, with its hard-coded open set, and S2 catch it. Fix: pin the expected open list inside the drill (the same six paths the test pins) and flag any route whose live rule differs.
3. **Nit: `LiveServer.start` opens the server log file (`log = open(...)`) and never closes it.** This leaks a handle per start and can raise `ResourceWarning` under `-W error`. Close it in `stop()` and `kill()`.
4. **Observation, not this branch:** `python run.py` starts a child `python -m app` that keeps serving after `run.py` gets SIGTERM. I had to kill the child, identified by its `RENEWALS_PORT=4651` environment, to stop the demo_check server. Gate and ops scripts should stop the process group, not just `run.py`.

## Doc lines for the orchestrator

- RR-27 round 2: deliverable complete (5 drills, runner, fast tests in 8 s, README, report with 11 findings); round-1 findings 1-4 fixed, 5 accepted as a documented limit. Re-gate after the S6 oracle fix (finding 1).
- Product defects the drills report (for tickets, not RR-27 fixes): F-RESTART-1 (high); F-FAIL-1, F-FAIL-2, F-FAIL-3, F-SEC-1 (medium); F-IDEM-1, F-SEC-2, F-SEC-5 (low); F-LOAD-1, F-SEC-3, F-SEC-4 (observation). Ticket titles are in `docs/drills/README.md`.
- V6 (v2.0 pricing, payment link and issuance drill) is SKIPPED until PR #55 merges; re-run `scripts/drills/run_all.py --only failures` after that.
- Claude-mode demo_check and llm_smoke: not run in the cloud gate (no key); local key step to run.
