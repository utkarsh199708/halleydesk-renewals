GATE PASSED

# RR-27 drills (`rr-27-drills`), cloud gate, round 3

Head gated: `ae1a96c` (detached `origin/rr-27-drills`), base `origin/main` `c45c29d`.
Since round 2, the writer's only commit is `f85c739` ("Full drill report regenerated after merging origin/main"). It touches `docs/drills/reports/2026-11-28-full.{md,json}` and nothing else. The rest is plain merges of origin/main.

Claude-mode demo_check and llm_smoke were **not** run here: this VM has no Anthropic key. The separate local step runs them.

## Results

| Step | Result | Evidence |
|---|---|---|
| 1. Scope (`git diff origin/main...HEAD --stat`) | PASS | 19 files, all under `scripts/drills/`, `tests/drills/`, `docs/drills/`. No edit to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/demo-script.md, scripts/*smoke*, scripts/demo_check.py, app/**, web/**. Nothing outside scope was added in this round. |
| 2. Tests (round 3 rule: touched + importers + hygiene) | PASS | `pytest tests/drills tests/test_hygiene.py`: **115 passed, 10 xfailed in 17.2 s**. The xfails are strict and are the listed findings (F-FAIL-*, F-IDEM-1, F-RESTART-1, F-SEC-1, F-SEC-5). The full suite was not run: the fix touched only in-list files and this is round 3. |
| 3. Simulated demo_check (127.0.0.1:4651, temp DB, throwaway code) | PASS | **15/15 steps passed in 0.5 s**. The server was started with setsid and its process group was stopped; nothing was left running. |
| 4a. New tests fail on base | PASS | tests/drills on a `git archive origin/main` copy: `ModuleNotFoundError: No module named '_common'` (the drill scripts do not exist on main). |
| 4b. Pinned checks pass under model fixes | PASS | `scripts/drills/pins.py`: C2, V1b, I8 and S6 each PASS under their model fix (output quoted under nit 1). |
| 5. Merge-readiness (`git merge-tree --write-tree origin/main HEAD`) | PASS | Clean, tree `5c04273`, no conflicting files. |
| Hygiene of the regenerated report | PASS | No secrets, no Halley Desk prices or fees, no port 4300, no local /tmp or /home paths in the added lines of `f85c739`. |

### Previous findings, re-probed

| # | Previous finding | Status now | Probe |
|---|---|---|---|
| 1 | The observed text of pinned checks is a fixed defect narrative | **Still present (nit)** | `pins.py` output under model fixes: C2 PASS still says "...is written down as dropped and is not tried again until the next schedule day..."; I8 PASS says "...issues the policy at the expired price" next to `policies 0`; V1b PASS says "...sent only the general hand-off line" next to `receipts 1`. |
| 2 | C2 does not enforce "once each" | **Still present (nit)** | `scripts/drills/failures.py:250`: `ok = len(back.sent) == len(ids)`. It does not check `next_day.sent` or a count per renewal. |
| 3 | S6 reads only `open_id`, not `paid_id` | **Still present (nit)** | `scripts/drills/security.py:481,492`: `before`/`after` come only from `c.facts(ctx["open_id"])`, plus the spare renewal. The paid renewal is not compared. |
| 4 | `LiveServer.start()` twice orphans the first server | **Still present (nit)** | Probe: `start(); start(); stop()` on port 4662. The first pid (959) was still alive after `stop()`; I killed it. `_common.py:529` calls only `_close_log()`. No drill calls `start()` twice, so the results are not affected. |
| 5 | Observation: the committed report predated the RR-78 `/api/review` routes | **Resolved** | The regenerated report lists the 5 `/api/review/*` routes in the route table (lines 677-681), each answering 401 without the access cookie. |
| 6 | Observation (not this branch): `python run.py` leaves its child after SIGTERM | Unchanged, out of scope | This gate stopped the process group (setsid plus kill of the group). No process was left. |

## Findings

None blocking or should-fix. The four nits carried from round 2 were not fixed this round. They are listed here for the orchestrator to ticket or fold into a later round:

1. Nit (carried): pinned checks C2, V1b and I8 keep a defect narrative in `observed` that contradicts a PASS. Suggested ticket: "RR-27 drills: pinned checks' observed text must follow the result".
2. Nit (carried): C2 passes without enforcing "once each" (`not next_day.sent` and a send count per renewal).
3. Nit (carried): S6 claims "the other renewals unchanged" but does not compare `paid_id` before and after.
4. Nit (carried): `LiveServer.start()` on a running instance orphans the earlier uvicorn. Call `self.stop()` at the top of `start()`.

## Doc lines for the orchestrator

- docs/drills: the regenerated full report (2026-11-28) now covers the RR-78 `/api/review/*` routes (cookie-gated, 401 without the cookie).
- Ops (carried, not this branch): gate and ops scripts should stop `python run.py` by process group, because SIGTERM to the parent leaves `python -m app` running.
