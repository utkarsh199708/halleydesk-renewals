GATE PASSED

# Gate report: RR-98 hosting spec (`rr-98-hosting-spec` @ ec39eb6), round 3

Opus, high effort, cloud VM. Read-only checkout `git checkout --detach origin/rr-98-hosting-spec`; diff judged is `git diff origin/main...HEAD`.

Not run here: Claude-mode demo_check and llm_smoke. This VM has no Anthropic key; a separate local step runs them.

## Results

| # | Check | Result |
|---|-------|--------|
| 1 | Diff scope (`--stat`): 9 files, all on the writer's list (`deploy/Caddyfile`, `deploy/docker-compose.yml`, `deploy/env.template`, `deploy/litestream.yml`, `deploy/renewals.service`, `deploy/restore_drill.py`, `docs/adr/hosting.md`, `scripts/healthz_check.py`, `tests/test_rr98_deploy_files.py`) | PASS. Nothing outside scope. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, root `Dockerfile`, `app/**`, or `docs/KNOWN_ISSUES.md` |
| 2 | Round-3 fix commit `ec39eb6` touches only `deploy/restore_drill.py` and `tests/test_rr98_deploy_files.py` | PASS. Both files are in scope, so the full suite is not required this round (see note below) |
| 3 | Finding 1 probe: `--table renewals --expect-rows renewal=99`, `=99`, `other=0` | PASS. Each exits 2 with "names '…', which is not one of the --table values". Also `messages=0` with one table, `messagez=0` with two tables, and `renewals=2=3` all exit 2. The output file is not created |
| 4 | Finding 2 probe: `renewals=²`, `renewals=٥` (Arabic-Indic), `renewals=１` (full-width), `renewals=`, `-1`, `+2`, `" 2"` | PASS. Each exits 2 with "needs a whole number (digits 0-9)". No traceback |
| 5 | Drill control cases: `renewals=2`, bare `2`, `renewals=02` | All PASS, exit 0. `renewals=3` gives FAIL, exit 1. A two-table run with `messages=0 renewals=2` gives PASS, exit 0 |
| 6 | Finding 3 probe: fixed ports in `tests/test_rr98_deploy_files.py` | PASS. `grep -E '46[0-9]{2}'` finds nothing. The stubs bind port 0 and read `server_address[1]`, and the "nothing listens" test takes a free port from the OS |
| 7 | Finding 4 probe: Caddy error-log filter and `Referer` | NOT FIXED (non-blocking, carried forward). The filter still deletes only `uri`, `Cookie` and `Authorization`. The app still sends `Referrer-Policy: no-referrer` (`app/security.py:254`) |
| 8 | `tests/test_rr98_deploy_files.py` + `tests/test_hygiene.py` (no key) | 69 passed, 2 skipped. The 2 skips need `yaml`, which is not in `requirements-dev.txt`. With `pyyaml` added to the gate venv only: 36/36 RR-98 tests pass |
| 9 | `tests/test_hygiene.py` on its own | 35 passed |
| 10 | Simulated demo_check, `127.0.0.1:4651`, temp `RENEWALS_DB_PATH`, throwaway access code | **15/15 passed** (0.5 s). The server was stopped and the port confirmed free |
| 11 | `scripts/healthz_check.py` against the live server | `OK: status ok`, exit 0 |
| 12 | New tests on base: the branch test file run against a `git archive origin/main` copy | 36 failed (expected: `deploy/` does not exist on main) |
| 13 | New tests against the previous round (`86d3dfc`) | 5 failed, 31 passed. All 5 failures are the new `rejects_an_expectation_that_could_not_be_checked` cases (`renewal=99`, `=99`, `other=0`, `²`, `٥`), so the new tests catch the round-2 bugs |
| 14 | `docker compose config -q` | PASS (exit 0), using a scratch copy with the `env_file` path pointed at a scratch env holding the fake domain `gate.example.invalid`. As written, the file needs `/etc/renewals/env` and a set `RENEWALS_DOMAIN`, which is the intended behaviour |
| 15 | Docker build/run, `caddy validate` | NOT RUN. The Docker client is installed but no daemon is running in this VM (`/var/run/docker.sock` is missing), and there is no local `caddy` binary. The container floor gate stays with the separate session, as the ticket says |
| 16 | `git merge-tree --write-tree origin/main HEAD` | Clean (exit 0). No conflicting files |
| 17 | Full no-key suite | Not run. This is round 3 and the fix touched only files on the original list, so the round-3 rules call for the targeted suites only |

## Findings (blocking)

None.

## Non-blocking notes

1. **(carried, still open) Caddy error-log filter keeps `Referer`.** Suggest adding `request>headers>Referer delete`, so the no-token-in-logs guarantee does not depend on the app's `Referrer-Policy: no-referrer`.
2. **(new, minor) A repeated `--expect-rows` for the same table is silently last-wins.** `--expect-rows renewals=3 --expect-rows renewals=2` prints PASS and exits 0. Suggest exit 2 on a duplicate target.
3. **(new, minor) `pyyaml` is not in `requirements-dev.txt`,** so the two compose/litestream YAML parse tests skip in a fresh dev venv. Adding `pyyaml` to the dev requirements is outside this writer's file list, so it is the orchestrator's call.

Previous notes 1-3 (`--expect-rows` for a table not in `--table`, non-ASCII digits, fixed test ports) are fixed and verified above.

## Doc lines for the orchestrator

- RR-98 gate round 3 passed. The container floor gate (docker build + run, demo_check 15/15 against the container, Claude-mode demo_check and llm_smoke) still has to run in a session with a Docker daemon and the key. No deploy without the founder's word.
