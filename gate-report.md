GATE PASSED

# Gate report: RR-98 hosting basis spec (`rr-98-hosting-spec`), round 3 re-gate

Gated commit: `d221dd8` (origin/rr-98-hosting-spec). Base: origin/main `a49633d`, which is also the merge base. Cloud VM, no Anthropic key: only no-key suites ran. **Claude-mode demo_check and llm_smoke were NOT run here; the separate local step runs them.**

## What changed since the previous gate

The previous gate judged `82bca6f`. Since then the only new commit is `d221dd8`. It merges origin/main into the branch, bringing in RR-78 transcript audit and RR-20 v2 pricing/issuance. `git diff 82bca6f d221dd8` is empty for `deploy/**`, `docs/adr/hosting.md`, `scripts/healthz_check.py`, `tests/test_rr98_deploy_files.py` and `tests/eval/test_providers_guards.py`. The branch's own diff against main is the same 10 files as last round.

The writer added no fix commits for the previous non-blocking notes 2 to 5. All four still reproduce exactly as reported. They were non-blocking then and still are. They are carried forward below.

## Results

| # | Check | Result |
|---|---|---|
| 1 | `git diff origin/main...HEAD --stat` | 10 files, +719/-3. 9 files are in the allowed list (`docs/adr/hosting.md`, `deploy/*` x6, `scripts/healthz_check.py`, `tests/test_rr98_deploy_files.py`). 1 file is outside it: `tests/eval/test_providers_guards.py` (3 lines that add `encoding="utf-8"`). It was justified last round and is unchanged. Nothing new outside scope. The branch does not edit `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `app/**`, the root `Dockerfile` or `docs/KNOWN_ISSUES.md`. |
| P1 | Prev. note 1: out-of-scope guard-test encoding fix | Still justified. It is unchanged and has the same 3 encoding-only lines. `tests/eval/test_providers_guards.py` + `tests/test_hygiene.py`: 48 passed. |
| P2 | Prev. note 2: `--expect-rows` for a table not given with `--table` | **Still reproduces (not fixed).** A 5-row synthetic replica with `--table renewals`, through a stand-in litestream binary: `--expect-rows renewal=99`, `--expect-rows =99` and `--expect-rows other=0` each print `PASS` and exit 0. |
| P3 | Prev. note 3: non-ASCII digits | **Still reproduces (not fixed).** `renewals=²` gives a `ValueError` traceback with exit 1 (the documented code is 2). `renewals=٥` (Arabic-Indic 5) is accepted as 5 and gives PASS. That is harmless but odd. |
| P4 | Prev. note 4: fixed ports in the rr98 tests | **Still reproduces (not fixed).** With the demo server on 4651, `test_healthz_check_ok` fails with `OSError: [Errno 98] Address already in use` (1 failed, 26 passed, 2 skipped). With 4651 free: 27 passed, 2 skipped. |
| P5 | Prev. note 5: Caddy error log keeps `Referer` | **Still open (not fixed).** The `deploy/Caddyfile` filter still deletes only `request>uri`, `Cookie` and `Authorization`; there is no `Referer` line. It is still mitigated: the app sends `referrer-policy: no-referrer` (checked on `/healthz` in step 3). No caddy binary and no Docker daemon were available here, so the 502 log probe was not re-run. The file is byte-identical to the one probed last round. |
| 2a | Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 ... pytest -q -p no:cacheprovider`) | **6882 passed, 2 skipped, 0 failed** (256 s). The ui_smoke tests ran and passed; Chrome rendered. The 2 skips are the rr98 YAML deep-parse tests (`could not import 'yaml'`): PyYAML is not in `requirements-dev.txt`. The full suite ran because main was merged in. |
| 2b | `tests/test_hygiene.py` on its own (with the guard tests) | 48 passed |
| 2c | rr98 tests with PyYAML on PYTHONPATH (scratch `--target` dir, venv untouched) | 29/29 passed |
| 3 | Simulated demo_check, 127.0.0.1:4651, temp DB under /tmp, throwaway code | **All 15 steps passed** (0.5 s). The server log has 0 tracebacks. `/api/renewals` without the code gives 401. `/healthz` is open. |
| 4a | New rr98 tests against a `git archive origin/main` copy | **29/29 fail** on base, with PyYAML; without it, 27 fail and 2 skip. All pass on the branch. |
| 4b | Compose and Litestream YAML | Both parse with PyYAML. The services are `app`, `caddy` and `litestream`. Docker daemon unavailable, so no build or run. |
| 4c | systemd unit | `systemd-analyze verify deploy/renewals.service`: no warnings, exit 0 |
| 4d | Restore drill controls (stand-in binary, synthetic DB) | Exact count gives PASS 0. Wrong count gives FAIL 1. A bare `N` with one table gives PASS 0. A negative count gives a usage error, exit 2. |
| 4e | healthz_check adversarial inputs | `ftp://` gives 2. `file:///etc/passwd` gives 2. Nothing listening gives 1. The test suite covers the rest (non-JSON, wrong status, problems list). |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean (`720c3fb`), no conflicting files |

Gate housekeeping: `run.py` re-spawns the app as a child process (`python -m app`). Stopping the `run.py` PID left the child listening on 4651. I found it with a `/proc/net/tcp` scan (its environment had `RENEWALS_PORT=4651`, `RENEWALS_LLM=simulated`) and stopped it. Afterwards no process listened on 4650-4699 and no app processes remained. Temp DB under /tmp; scratch files under the session scratchpad. No secret was printed or written.

## Findings

None blocking.

Non-blocking notes carried forward from the previous gate, still open and unchanged:

1. **Restore drill accepts `--expect-rows` for a table not in `--table`.** `--table renewals --expect-rows renewal=99`, `=99` and `other=0` all give PASS, exit 0. Suggest exit 2 when an expect name is not among the `--table` values.
2. **Restore drill: non-ASCII digits.** `renewals=²` passes `str.isdigit()`, then `int()` raises a traceback, exit 1 instead of 2. Suggest `number.isascii() and number.isdigit()`.
3. **Fixed test ports.** `tests/test_rr98_deploy_files.py` binds 4651 (and 4652-4654, and probes 4659). That collides with the gate's demo_check port. Suggest binding port 0 and reading `server.server_address[1]`.
4. **Caddy error-log filter keeps `Referer`.** Suggest adding `request>headers>Referer delete` so the no-token-in-logs guarantee does not depend on the app's `Referrer-Policy`.

## Doc lines for the orchestrator

- RR-98 gate r3 re-gate (d221dd8): PASSED. Only change since the last gate is a merge of main. The four non-blocking drill/test/Caddy notes are still open for a follow-up (RR-23 or a small cleanup ticket).
- Gate tip: when stopping a gate demo server started with `run.py`, also stop its `python -m app` child, or the port stays bound.
- Still to do locally: Claude-mode demo_check and llm_smoke; docker build + run and the floor gate against the container. Docker daemon was unavailable in this VM this round.
