GATE PASSED

# Gate report: RR-98 hosting basis spec (`rr-98-hosting-spec`), round 3 re-gate (r7)

Gated commit: `7132d8f` (origin/rr-98-hosting-spec). Merge base with main: `7ccfaa9`. origin/main is now `c45c29d`, 4 commits ahead. This ran in a cloud VM with no Anthropic key, so only no-key suites ran. **Claude-mode demo_check and llm_smoke were NOT run here. The separate local step runs them.**

## What changed since the previous gate

The previous gate (r6) judged `d221dd8`. The only new commit since then is `7132d8f`, which merges origin/main into the branch (PR #62, rr-134-security-nits). It touches `docs/KNOWN_ISSUES.md`, `docs/security/*` and `tests/test_security_pack_docs.py`, all from main.

`git diff d221dd8 7132d8f` is empty for `deploy/**`, `docs/adr/hosting.md`, `scripts/healthz_check.py`, `tests/test_rr98_deploy_files.py` and `tests/eval/test_providers_guards.py`. The writer added no fix commits, so the four non-blocking notes are still open. They still reproduce exactly as before and are carried forward. The full suite was run anyway because main was merged in.

## Results

| # | Check | Result |
|---|---|---|
| 1 | `git diff origin/main...HEAD --stat` | 10 files, +719/-3. 9 are in the allowed list: `docs/adr/hosting.md`, `deploy/*` x6, `scripts/healthz_check.py` and `tests/test_rr98_deploy_files.py`. 1 is outside it: `tests/eval/test_providers_guards.py`, which adds `encoding="utf-8"` to 3 lines. That change was justified in earlier rounds (a Windows cp1252 fix, assertions unchanged) and is unchanged now. Nothing new is outside scope. The branch does not edit test_hygiene.py, hygiene_hashes.json, demo-script.md, scripts/*smoke*, scripts/demo_check.py, app/**, the root Dockerfile or KNOWN_ISSUES.md. |
| P1 | Note 1: `--expect-rows` for a table not given with `--table` | **Still reproduces (not fixed).** Synthetic 5-row DB with a stand-in litestream binary and `--table renewals`: `renewal=99`, `=99` and `other=0` each print PASS and exit 0. |
| P2 | Note 2: non-ASCII digits | **Still reproduces (not fixed).** `renewals=²` raises a `ValueError` traceback and exits 1 (the documented code is 2). `renewals=٥` is accepted as 5 and passes. |
| P3 | Note 3: fixed test ports | **Still reproduces (not fixed).** With the demo server on 4651, `tests/test_rr98_deploy_files.py` gives 1 failed (`OSError: [Errno 98] Address already in use`), 26 passed, 2 skipped. With 4651 free, everything passes (row 2b). |
| P4 | Note 4: Caddy error log keeps `Referer` | **Still open (not fixed).** `grep Referer deploy/Caddyfile` finds nothing. The risk is still mitigated because the app sends `referrer-policy: no-referrer` (checked in step 3). There was no caddy binary to re-run the 502 probe. The file is byte-identical to the one probed in round r5. |
| 2a | Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 ... pytest -q -p no:cacheprovider`) | **6885 passed, 2 skipped, 0 failed** (283 s). The ui_smoke tests ran and passed (Chrome rendered). The 2 skips are the rr98 YAML deep-parse tests, because PyYAML is not in requirements-dev.txt. |
| 2b | `tests/test_hygiene.py` alone; rr98 + provider guards + security pack docs with PyYAML on PYTHONPATH (scratch `--target` dir, venv untouched) | 35 passed; 84 passed |
| 3 | Simulated demo_check on 127.0.0.1:4651, temp DB under /tmp, throwaway code | **All 15 steps passed** (0.6 s). 0 tracebacks in the server log. `/api/renewals` without the code returns 401, and `/healthz` is open. The server and its `python -m app` child were stopped. |
| 4a | New rr98 tests against a `git archive origin/main` copy (with PyYAML) | **29/29 fail** on the base; all pass on the branch |
| 4b | Compose / Litestream / systemd | Both YAML files parse. The services are app, caddy and litestream. `docker compose config -q` passes with `--env-file` (scratch copy, env_file path swapped to a fake env file). Without the env file it fails on RENEWALS_DOMAIN, as the ADR says. `systemd-analyze verify deploy/renewals.service` exits 0 with no warnings. The docker CLI is present but there is no daemon (no socket), so no build or run. |
| 4c | Restore drill adversarial inputs (stand-in binary, synthetic DB) | Exact count gives PASS, exit 0. Wrong count gives FAIL, exit 1. Output already exists gives REFUSED, exit 2. No `--table` gives exit 2. A negative count gives exit 2. A SQL-ish table name is reported as missing (FAIL). A garbage restored file gives FAIL `DatabaseError`. A failing restore binary gives FAIL, exit 1. A missing binary gives FAIL `FileNotFoundError`. The only gaps are notes 1 and 2. |
| 4d | healthz_check adversarial inputs | `ftp://` gives 2, `file:///etc/passwd` gives 2, a refused port gives 1, and the live app's /healthz gives OK (exercised through the suite) |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean (`392b1d6`), no conflicting files |

Housekeeping: I stopped every process I started (`run.py` PID and its `python -m app` child). Afterwards nothing listened on 4650-4699. Temp DBs were under /tmp (removed) and scratch files under the session scratchpad. No secret was printed or written.

## Findings

None blocking.

Non-blocking notes carried forward, still open and unchanged:

1. **Restore drill accepts `--expect-rows` for a table not in `--table`.** `--table renewals --expect-rows renewal=99`, `=99` and `other=0` all print PASS and exit 0. Suggest exit 2 when an expect name is not among the `--table` values.
2. **Restore drill: non-ASCII digits.** `renewals=²` passes `str.isdigit()`, then `int()` raises a traceback and the script exits 1 instead of 2. Suggest `number.isascii() and number.isdigit()`.
3. **Fixed test ports.** `tests/test_rr98_deploy_files.py` binds 4651 (and 4652-4654) and probes 4659, which collides with the gate's demo_check port. Suggest binding port 0 and reading `server.server_address[1]`.
4. **Caddy error-log filter keeps `Referer`.** Suggest adding `request>headers>Referer delete`, so the no-token-in-logs guarantee does not depend on the app's `Referrer-Policy`.

## Doc lines for the orchestrator

- RR-98 gate r3 re-gate (`7132d8f`, report branch r7): PASSED. The only change since the last gate is a merge of main (PR #62 security docs). Full no-key suite: 6885 passed. Simulated demo_check: 15/15. Merge with current main is clean.
- The four non-blocking drill/test/Caddy notes are still open for a follow-up (RR-23 or a small cleanup ticket). The writer has not acted on them across three gate rounds. If they should block, say so explicitly in the next fix prompt.
- Still to do locally: Claude-mode demo_check and llm_smoke, plus docker build + run and the floor gate against the container. There was no Docker daemon in this VM.
