GATE FAILED

# Gate report: RR-98 hosting basis spec (`rr-98-hosting-spec`), round 1

Judged: `git diff origin/main...HEAD` at `5510921`. Read-only checkout; no product code, tests or branch touched.
Claude-mode demo_check and llm_smoke were **not** run here (no Anthropic key in this VM); a separate local step runs them.

## Results

| # | Check | Result |
|---|---|---|
| 1 | Diff scope (`--stat`) | PASS. 9 files, all in the allowed list (`docs/adr/hosting.md`, `deploy/**` ×6, `scripts/healthz_check.py`, `tests/test_rr98_deploy_files.py`). No edit to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, root `Dockerfile` or `app/**`. |
| 2a | Full no-key pytest | PASS. `4820 passed, 2 skipped` (195 s). No ui_smoke failures. The 2 skips are the branch's own PyYAML deep-parse tests (PyYAML is not a project dependency, so they `importorskip`). |
| 2b | Those 2 skipped tests with PyYAML installed (scratch venv) | PASS. 18/18 in `tests/test_rr98_deploy_files.py`. |
| 2c | `tests/test_hygiene.py` alone | PASS. 35 passed. |
| 3 | Simulated demo_check, `run.py` on 127.0.0.1:4651, temp DB | PASS. 15/15. `scripts/healthz_check.py` against it: `OK: status ok`, exit 0. |
| 4a | New tests on a `git archive origin/main` copy | 16 fail, 2 pass. The 2 that pass on base pass vacuously (finding 4). |
| 4b | Ticket acceptance: `docker build` + run on a port other than 4300, temp `RENEWALS_DB_PATH` | PASS, with a workaround. The Docker daemon could be started in this VM. A plain `docker build` fails at `pip install`: inside the build, pip cannot verify the VM's HTTPS-proxy CA. That is an environment limitation, not the branch. I built from a scratch copy of the root Dockerfile that only adds the proxy CA for the pip step (CA removed after the step; repo Dockerfile untouched). The container ran on 127.0.0.1:4660 with `RENEWALS_DB_PATH=/home/renewals/var/gate/renewals.db`. **demo_check 15/15** against it. |
| 4c | Full compose stack (`deploy/docker-compose.yml` + gate-only override: built image, Caddy ports moved to 127.0.0.1:4661/4662, Litestream pointed at a local `type: file` replica) | PASS. App healthy, Litestream 0.3.13 replicated across containers (generation and snapshot written), Caddy served TLS (internal CA, `RENEWALS_DOMAIN=localhost`). **demo_check 15/15 over https through Caddy.** `/` without the code → 303 to login. HSTS and nosniff headers present. `Server` header removed. |
| 4d | Real Litestream restore drill (real `litestream restore` from the file replica via `deploy/restore_drill.py`) | PASS. `integrity_check: ok`, renewals 60, messages 65 (equal to the live DB). `--expect-rows 60` passes. An existing output file is refused (exit 2). The restored copy is WAL mode and the read-only open works. |
| 4e | Config validity | PASS. Compose and litestream.yml parse with PyYAML. `docker compose config` is valid. `caddy validate` → "Valid configuration". `caddy fmt` gives no diff. `systemd-analyze verify deploy/renewals.service` is clean (systemd 255). |
| 4f | Adversarial: `scripts/healthz_check.py` (12 inputs) | Mostly PASS. Correct: list body, non-JSON, bad UTF-8, `"OK"` uppercase, `null` body, slow server (timeout), no host, `ftp:`/`javascript:` schemes (exit 2), `problems: []` → ok. One nit: a 302 is followed silently (finding 6). |
| 4g | Adversarial: `deploy/restore_drill.py` (11 inputs) | Mostly PASS. Correct: empty or garbage file with `--table`, exit 0 with no file, exit 1 with a file, SQL-injection table name rejected, missing table, per-table `--expect-rows` mismatch, overwrite refused. Gaps: finding 5. |
| 4h | Adversarial: logs through Caddy (real access-log lines) | **FAIL.** Caddy's JSON access log records the full signed bearer tokens (finding 1). The Cookie header is redacted (good). |
| 4i | The restore drill exactly as the ADR documents it | **FAIL** (finding 2). |
| 5 | `git merge-tree --write-tree origin/main HEAD` | PASS. Clean, no conflicting files (branch is 20 commits behind main). |

Cleanup: all servers and containers stopped, compose volumes removed. The throwaway `/etc/renewals/env` (dummy values, created only for `compose config`) was deleted. No secret was printed or written.

## Findings

1. **The Caddyfile logs signed bearer tokens. This undoes a deliberate app control, and the ADR proposes keeping those logs 180 days.** `deploy/Caddyfile` enables `log { output stdout; format json }`, and Caddy's default access log includes `request.uri`. Observed in the running stack: entries for `/pay/<token>`, `/pay/<token>/submit` and `/api/policies/<id>/<token>`, i.e. the signed pay-page and policy-PDF links. Anyone holding one of those links can open a payment page or a policy document (personal data). The app turns off uvicorn's access log for exactly this reason (`app/__main__.py`: `access_log=False  # request paths can carry signed link tokens; keep them out of the logs`) and uses `_safe_path` for its own log lines. The ADR (Residency section) admits the path is logged and defers it to RR-23 ("if a signed link path must be hidden"). But the deploy file as shipped is the leak, and RR-23 is only the retention wiring. Fix, inside `deploy/Caddyfile`: either redact the URI with Caddy's `format filter` (e.g. a regexp on `request>uri` that removes path segments longer than 24 characters, matching `_safe_path`) or drop `request>uri`. Add a test that the Caddyfile carries the filter. Then update the ADR sentence.
2. **The restore drill cannot run as the ADR documents it on the specified VM.** ADR step 1 is `python deploy/restore_drill.py --output /var/tmp/drill/restored.db --table renewals --table messages`. On the host this fails: exit 1, `restore did not run: FileNotFoundError`. Reproduced here for three reasons:
   - the default `--config /etc/litestream.yml` exists only inside the Litestream container (the host copy is `/opt/renewals/deploy/litestream.yml`);
   - no `litestream` binary is installed on the host by anything in `deploy/`;
   - `LITESTREAM_*` are in `/etc/renewals/env` but not exported to the shell.

   It also cannot run inside the Litestream container: the `litestream/litestream:0.3.13` image has no Python (checked). `--litestream-bin` uses `nargs="+"`, so it cannot take a `docker run --rm -v ...` command either: argparse rejects words that start with `-`. I needed a wrapper script to run it. Fix: give one runnable recipe. For example, document a wrapper (`deploy/litestream-restore.sh` running `docker run --rm --env-file /etc/renewals/env -v ...:ro -v DRILL:DRILL litestream/litestream:0.3.13 "$@"`) and pass `--config` explicitly, or install Litestream on the host and give the full command with `--config` and the env source. The drill's own logic is sound: it passed against a real Litestream replica here.
3. **Secrets are spread wider than needed (least privilege).** The `app` and `litestream` services share one `env_file`, so the app receives the object-store keys and Litestream receives `ANTHROPIC_API_KEY`, `RENEWALS_ACCESS_CODE` and `RENEWALS_SECRET`. The systemd `EnvironmentFile=` also loads every secret into the `docker compose` process, although compose interpolation only needs `RENEWALS_DOMAIN`. Fix: split into `/etc/renewals/app.env` and `/etc/renewals/litestream.env` (update the template and ADR), and give systemd only the non-secret file.
4. **Two new tests pass vacuously on base.** `test_restore_drill_refuses_to_overwrite` and `test_healthz_check_only_accepts_http_urls` assert only exit code 2. That is also Python's exit code when the script file does not exist, so both pass on `origin/main` without the feature. Fix: also assert the `REFUSED` / `must start with http` output (and, for the drill, that the existing file is unchanged).
5. **Restore-drill gaps (minor).**
   - With no `--table`, a 0-byte restored file passes (`integrity_check: ok` → `PASS`). Require at least one `--table`, or check that `sqlite_master` is not empty.
   - A missing table is reported as "cannot read restored file", which is misleading.
   - `--expect-rows` applies one count to every table, so the ADR's two-table example cannot use it.
   - A dangling symlink at `--output` is followed, and the restore writes through it.
   - Litestream leaves `restored.db-wal`/`-shm` and `.tmp-wal`/`.tmp-shm` beside the output. ADR step 4 ("delete the restored copy") should say to delete `restored.db*` (personal data).
6. **`healthz_check.py` follows redirects (nit).** A 302 from `/healthz` to another URL that returns `{"status":"ok"}` passes. Consider treating any redirect as a failure.

## Root Dockerfile (read only, as instructed)

No change is needed for this spec. It runs as uid 10001 and reads `PORT`, and the named volume inherits the image's `/home/renewals/var` ownership, so Litestream's `user: "10001:10001"` can write its `-litestream` dir (verified). The plain-pip build failure seen here is caused by the VM's proxy, not the Dockerfile.

## Doc lines for the orchestrator

- RR-98 r1 gate: compose stack proven locally (build, run, Caddy TLS, Litestream file-replica replication, real restore drill, demo_check 15/15 both direct and through Caddy). Blocking: Caddy access log leaks signed link tokens (finding 1); ADR restore-drill command not runnable on the VM (finding 2).
- Side note, not this branch: after `kill` of `run.py`, its `python -m app` child kept serving on the port until killed separately (`run.py` is outside this diff).
