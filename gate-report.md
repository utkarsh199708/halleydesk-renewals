GATE PASSED

# Gate report: RR-98 hosting basis spec (`rr-98-hosting-spec`), round 3

Gated commit: `82bca6f` (origin/rr-98-hosting-spec). Base: origin/main `97daf13`. Cloud VM, no Anthropic key. **Claude-mode demo_check and llm_smoke were NOT run here; the separate local step runs them.**

Previous findings: none blocking, so there was nothing to reproduce. Since round 2 the branch changed in two places. Merge `760fafe` brought in origin/main (pilot report, simulated-mode fixes). Commit `82bca6f` added `encoding="utf-8"` to three `read_text()` calls in `tests/eval/test_providers_guards.py`. `deploy/**`, `docs/adr/hosting.md`, `scripts/healthz_check.py` and `tests/test_rr98_deploy_files.py` have not changed since `10d5f1e`. The fix touched a file outside the original list, so the full no-key suite was run.

## Results

| # | Check | Result |
|---|---|---|
| 1 | `git diff origin/main...HEAD --stat` | 10 files. 9 are in scope. 1 is outside the list: `tests/eval/test_providers_guards.py` (3 lines, encoding only). It is justified; see finding 1. No edits to test_hygiene.py, hygiene_hashes.json, demo-script.md, scripts/*smoke*, scripts/demo_check.py, app/**, Dockerfile or KNOWN_ISSUES.md. |
| 2a | Full no-key pytest (`env -u ANTHROPIC_API_KEY`) | **6494 passed, 2 skipped, 0 failed** (248 s). ui_smoke ran and passed (Chrome rendered). The 2 skips are rr98 YAML deep-parse tests: PyYAML is not a project dependency. They were run separately (2c). The first full run had 1 failure, caused by my own demo server on port 4651; see finding 4. |
| 2b | `tests/test_hygiene.py` + rr98 + provider guard tests | 75 passed, 2 skipped (YAML) |
| 2c | rr98 tests with PyYAML on PYTHONPATH (scratch dir, venv untouched) | 29/29 passed |
| 3 | Simulated demo_check on 127.0.0.1:4651, temp DB, throwaway code | **15/15 passed** (0.4 s); 0 tracebacks in the server log; server stopped |
| 4a | New rr98 tests against a `git archive origin/main` copy | **29/29 fail** on base (all pass on the branch) |
| 4b | Guard-test fix justified? | Yes. On main, `app/ai/language.py`, `app/i18n/hi.py` and `app/i18n/mr.py` cannot be decoded as cp1252, so the old `read_text()` errors on Windows. Assertions are unchanged. No other remote branch touches the file. |
| 4c | Compose validity | PyYAML parse OK. `docker compose config -q` OK with `--env-file` (scratch copy with only the env_file path swapped); without it, it fails on RENEWALS_DOMAIN, as the ADR says. Docker daemon unavailable, so no build or run. |
| 4d | Caddyfile validity | `caddy validate` (v2.8.4): **Valid configuration**. Adapted JSON shows the default logger filter deleting `request>uri`, `Cookie` and `Authorization`. |
| 4e | Caddy 502 log probe | Probe copy on 127.0.0.1:4660 with a dead upstream; 3 requests with tokens in path, query and `;param`, plus Cookie/Auth headers. All 502. Log has 0 token, cookie or auth hits. |
| 4f | systemd unit | `systemd-analyze verify`: no warnings |
| 4g | Restore drill with the **real** Litestream v0.3.13 | File replica of a synthetic DB (250 rows, then 10 more written after replication started). Drill PASS with 260/40 rows. `--expect-rows 250` → FAIL exit 1. Empty replica → FAIL exit 1 with the "no matching backups found" tail. |
| 4h | Restore drill adversarial inputs (stand-in binary) | Wrong count → 1. Negative count → 2. No `--table` → 2. SQL-ish table name → 1 ("missing"). Garbage file → 1. Exit 0 with nothing written → 1. Restore error → 1 with tail. Missing binary → 1. Output exists → 2. Output is a symlink to the live DB → 2 (refused). Gaps: see findings 2 and 3. |
| 4i | healthz_check adversarial inputs | Live app /healthz → 0. App 303/HTML, non-JSON, JSON list, `"OK"` uppercase, problems list → 1. Refused port → 1. Slow server with `--timeout 1` → 1. `ftp://` and `file://` → 2. A 302 to a healthy /healthz → 0 (urllib follows redirects; acceptable). |
| 4j | Access code binding | `/api/renewals` without the code → 401; `/healthz` open; `referrer-policy: no-referrer` on responses |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean (`02a0cbf`), no conflicts |

## Findings

None blocking. Non-blocking notes for the writer or a follow-up:

1. **Out-of-scope file, justified.** `tests/eval/test_providers_guards.py` (owned by RR-97, already on main) gets `encoding="utf-8"` on three reads. This fixes a latent Windows-only failure on main: cp1252 cannot decode the Hindi and Marathi strings in three app files. The change is test-only and does not weaken any assertion. No other branch touches the file, and the merge is clean.
2. **Restore drill: an `--expect-rows` for a table not given with `--table` is silently ignored.** For example, `--table renewals --expect-rows renewal=99` (a typo) or `--expect-rows =99` gives `PASS` with exit 0. A drill that is meant to catch a bad backup should reject an expectation it cannot apply. Suggest erroring with exit 2 when an expect name is not in `--table`.
3. **Restore drill nit:** `--expect-rows renewals=²` gets past `str.isdigit()` and crashes in `int()` with a traceback (exit 1 instead of the documented 2). Suggest `number.isascii() and number.isdigit()`, or try/except.
4. **Test port collision:** `tests/test_rr98_deploy_files.py` binds fixed ports 4651-4654 and probes 4659. Port 4651 is the gate's own demo_check port, so `test_healthz_check_ok` fails with `Address already in use` whenever a demo server is up. I reproduced this by accident: my demo server was still running. The clean re-run is green. Suggest binding port 0 and reading `server.server_address[1]`.
5. **Hardening note (Caddy):** the error-log filter does not delete `request>headers>Referer`. A request carrying a token-bearing Referer during a 502 is logged with it (verified with the probe copy). It is mitigated today because the app sends `Referrer-Policy: no-referrer` on its responses. Consider adding `request>headers>Referer delete` so the guarantee does not depend on the app.

Gate housekeeping: the Caddy probe copy used the site address `http://127.0.0.1:4660` and Caddy bound it as `*:4660`, not loopback only. It ran in this throwaway VM during the probe and has been stopped. All servers I started (app on 4651, Caddy on 4660, test HTTP server on 4662, Litestream replicate) are stopped, and no listeners remain on 4650-4699. Temp DBs were under /tmp or the session scratchpad.

## Doc lines for the orchestrator

- RR-98 gate r3 PASSED at `82bca6f`. Ran: full no-key suite (6494 passed), simulated demo_check 15/15, `caddy validate` 2.8.4, `docker compose config` and `systemd-analyze verify`, and a real Litestream v0.3.13 restore drill on a synthetic file replica. Not run here: docker build or run (no daemon), Claude-mode demo_check and llm_smoke (local step).
- Main has a latent Windows-only failure in `tests/eval/test_providers_guards.py` (cp1252 decode of hi/mr strings). The RR-98 branch fixes it when merged.
- Follow-up (small): restore_drill should reject `--expect-rows` names not given as `--table`. The rr98 tests should use ephemeral ports. Caddy filter: also delete Referer.
