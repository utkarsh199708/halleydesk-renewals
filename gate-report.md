GATE FAILED

# Cloud gate: RR-98 hosting spec (`rr-98-hosting-spec`), round 1

Judged: `git diff origin/main...HEAD` at `5510921` (9 files, +557). Opus / high, separate session. Nothing was fixed, deployed or provisioned.
Claude-mode demo_check and llm_smoke were NOT run here (no Anthropic key in this VM); a separate local step runs them.

## Results

| # | Check | Result |
|---|---|---|
| 1 | Scope (`--stat`) | PASS. All 9 files are on the writer's list (`docs/adr/hosting.md`, `deploy/{docker-compose.yml,Caddyfile,renewals.service,litestream.yml,env.template,restore_drill.py}`, `scripts/healthz_check.py`, `tests/test_rr98_deploy_files.py`). No edit to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `app/**` or the root `Dockerfile`. |
| 2a | Full no-key pytest | PASS. `4820 passed, 2 skipped in 154.49s`. The 2 skips are `tests/test_rr98_deploy_files.py` YAML tests (`could not import 'yaml'`; PyYAML is not a dev dependency). No ui_smoke failure seen. |
| 2b | `tests/test_hygiene.py` alone | PASS. `35 passed`. |
| 2c | RR-98 tests with PyYAML present (separate venv, `--noconftest`) | PASS. `18 passed`. |
| 3 | Simulated demo_check, `run.py` on 127.0.0.1:4651, temp DB | PASS. `All 15 steps passed`. `scripts/healthz_check.py` against it: `OK: status ok`, exit 0. Server stopped. |
| 3b | Container proof (ticket acceptance): `docker build` + run on 127.0.0.1:4652, `RENEWALS_DB_PATH=/tmp/gate-db/renewals.db`, simulated | PASS. Image builds (gate-only change: proxy CA added for pip, because this VM's egress re-terminates TLS; root Dockerfile otherwise used unchanged). Runs as uid 10001. demo_check `All 15 steps passed`. The compose healthcheck command, run in the container, exits 0. `/` without code gives 303. Container removed. |
| 3c | Compose syntax | PASS. `docker compose config -q` exit 0 (with a temp env file in place of `/etc/renewals/env` and `RENEWALS_DOMAIN` set); fails clearly without them, as designed. PyYAML parses both YAML files. |
| 3d | Caddyfile | PASS. Real Caddy v2.8.4: `caddy validate` gives `Valid configuration`; `caddy fmt` gives no diff. |
| 3e | systemd unit | PASS. `systemd-analyze verify deploy/renewals.service` exit 0, no warnings. |
| 3f | litestream.yml | PASS. Real Litestream v0.3.13 `databases -config deploy/litestream.yml` (dummy env values) parses: `/home/renewals/var/renewals.db  s3`. |
| 3g | Real Litestream restore drill, synthetic DB, file replica (same retention/interval fields) | PASS. `replicate` turned the DB to WAL; rows written after start were replicated; `restore_drill.py` with the real binary: `integrity_check: ok`, `renewals: 10 rows`, `PASS`, exit 0. Live file left alone. |
| 4a | New tests fail on base (`git archive origin/main` + branch test file) | PASS with a nit. `14 failed, 2 passed, 2 skipped`. The 2 that pass on base pass vacuously (finding 5). |
| 4b | Adversarial: restore drill (10 inputs) | 8 behave correctly (empty replica: 1; output exists: 2; SQL-injection table name: rejected, 1; missing table: 1; garbage file: 1; db-path not in config: 1; binary missing: 1; live DB untouched). 2 weak (finding 4). |
| 4c | Adversarial: healthz check (12 inputs) | PASS. HTML body, JSON list, `problems` as a string, slow (timeout), bad UTF-8, `"OK"` uppercase, redirect to a dead port: all exit 1. `problems: []`: exit 0. `ftp://`, `javascript:`: exit 2. `http:` and uppercase `HTTP://` to a dead port: exit 1. |
| 4d | ruff on the 3 new .py files (repo's pyproject config; ruff is not in CI) | 8 hits (finding 6). |
| 5 | `git merge-tree --write-tree origin/main HEAD` | PASS. Clean, tree `278de82`, no conflicting files. |

## Findings

1. **Caddy's access log keeps signed capability tokens for 180 days.** `deploy/Caddyfile` turns on a JSON access log to stdout, and Caddy logs the full `request.uri`. That records `/pay/<signed token>` and `/api/policies/<id>/pdf?t=<signed token>`. The app goes out of its way to keep these out of logs: `app/__main__.py` sets `access_log=False` ("request paths can carry signed link tokens"), and `app/api/console.py` redacts `/pay/` links. The ADR proposes shipping this log to a 180-day store and leaves the fix to RR-23 ("if a signed link path must be hidden, RR-23 drops the path field"). This file is owned by RR-98 and the fix is a few lines. Either drop the `log` block, or use `format filter` to delete `request>uri` (or delete the `/pay/` path and the `t` query) before anything is retained.
2. **The documented restore drill cannot run on the specified VM.** ADR step 1 is `python deploy/restore_drill.py --output /var/tmp/drill/restored.db --table renewals --table messages`. That uses the script's defaults `--config /etc/litestream.yml` and `--litestream-bin litestream`. In this design `/etc/litestream.yml` exists only inside the Litestream container (a bind mount of `deploy/litestream.yml`). No Litestream binary is installed on the host. The `litestream/litestream` image has no Python (checked by inspection only: Docker Hub rate-limited the pull here). The app image has Python but no Litestream. "Recovery from loss of the VM" relies on the same restore, and nothing in `deploy/` installs Litestream on the host. Needed: a drill command that works as written, for example host Litestream install steps plus `--config /opt/renewals/deploy/litestream.yml`, or a `docker compose run --rm litestream restore ...` step that writes into a host-mounted scratch dir, followed by the verify step. Gate evidence: the drill logic is sound (3g, run with the real binary on the host).
3. **The backup claim misses two files in the same volume.** The ADR says "a failed disk is a short outage, not data loss, because of continuous replication". Litestream replicates only `renewals.db`. The container's var dir also holds two other files (seen in 3b):
   - `ranking_log.jsonl`, the append-only ranking decision log (`app/quotes/ranking_rules.py`, RR-71, now on main). It is not backed up at all.
   - `secret`, the signing key, which the app generates when `RENEWALS_SECRET` is blank. `env.template` leaves `RENEWALS_SECRET=` empty without saying it is required. After a rebuild, a new generated key breaks every signed link and session.

   Needed in the ADR, residency and recovery sections: name both files, make `RENEWALS_SECRET` mandatory (say so in `env.template`), and give the ranking log a backup path with the same 180-day, in-India rule (or hand it to RR-23 explicitly).
4. (nit) `deploy/restore_drill.py`: with no `--table`, a 0-byte restored file passes (`integrity_check: ok`, `PASS`, exit 0). `--expect-rows` is silently ignored when no `--table` is given. A missing table is reported as `cannot read restored file: OperationalError`, which misleads. Suggest requiring at least one `--table` and naming the missing table in the message.
5. (nit) Tests: `test_restore_drill_refuses_to_overwrite` and `test_healthz_check_only_accepts_http_urls` pass on base, because Python exits 2 when the script file is missing. They should also assert on the `REFUSED` or `must start with http` text. The two YAML deep-parse tests always skip in the project venv (PyYAML is not in `requirements-dev.txt`, which the writer may not change), so compose and Litestream structure is never parsed in CI. Say so in the PR, or have the orchestrator add PyYAML to the dev requirements.
6. (nit) ruff on new files: F401 unused `import os` (`tests/test_rr98_deploy_files.py:5`), RUF100 unused `# noqa: S310` (`scripts/healthz_check.py:21`), PLW1510 `subprocess.run` without `check=` (3 places), FURB167 `re.M`/`re.I` (3 places). The task said "lint-clean".

## Not covered here

- The full compose stack (app + Litestream sidecar + Caddy) was not brought up: the `litestream/litestream` and `caddy` image pulls hit Docker Hub 429, and a real S3 replica is out of bounds. The pieces were proven one by one (3b–3g).
- Claude-mode demo_check and llm_smoke: not run (no key). The separate local step runs them.

## Doc lines for the orchestrator

- RR-23 depends on finding 1 being fixed in `deploy/Caddyfile` before any log retention is wired.
- `requirements-dev.txt`: consider adding PyYAML so `tests/test_rr98_deploy_files.py` YAML tests run (owner: orchestrator; RR-98 may not touch it).
- Root `Dockerfile`: still headed "for Google Cloud Run"; it works unchanged for this compose file (verified 3b). No change needed for RR-98.
