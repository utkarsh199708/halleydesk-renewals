GATE FAILED

# Gate report: RR-98 hosting basis spec (`rr-98-hosting-spec`), round 2

Checked at `d22d8e4` (fix commit on top of `7f330c1`), detached and read-only. Base: `origin/main`. Opus, high effort, cloud VM.
Claude-mode demo_check and llm_smoke were **not** run here: there is no Anthropic key in this VM. A separate local step runs them.

This VM could start a Docker daemon, so round 2 tested the compose stack, the restore drill and Caddy for real. Round 1 could only parse them. Test-only deviations, none in the product:
- The app image was built from a scratch copy of the root `Dockerfile` with one extra layer that trusts the VM's proxy CA for pip. The real Dockerfile was not changed.
- `litestream.yml` (scratch copy only) used a `type: file` replica, because no object store exists here. The compose file, `restore_drill.py` and the ADR commands were used unchanged.
- Docker Hub rate-limited `caddy:2.8` (429), so I ran the Caddy v2.8.4 release binary in a container on the compose network with the branch's `deploy/Caddyfile`.
- Caddy was never bound to host ports 80/443. The host only used ports 4651 and 4655, both on 127.0.0.1. Every container, volume, the throwaway `/etc/renewals/env` file and the Docker daemon were removed or stopped afterwards.

## Results

| Check | Result |
|---|---|
| 1. `git diff origin/main...HEAD --stat` | 9 files, all on the allowed list (`docs/adr/hosting.md`, `deploy/**`, `scripts/healthz_check.py`, `tests/test_rr98_deploy_files.py`). No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`. The fix commit touched only files on the list. Nothing out of scope. |
| 2. Touched tests: `tests/test_rr98_deploy_files.py` | 23 passed, 2 skipped (YAML deep-parse tests: no PyYAML in the venv). With PyYAML installed locally (not committed): 25 passed. Two runs, no flakes. |
| 2. `tests/test_hygiene.py` | pass (58 passed together with the RR-98 file) |
| 2. Full no-key suite | Not run, per the round-2 rule: round 2, and the fix touched no file outside the original list. |
| 3. Simulated demo_check, host server, 127.0.0.1:4651, temp DB | **15/15** |
| 3b. Simulated demo_check against the built image, `docker run -p 127.0.0.1:4655:8080`, temp `RENEWALS_DB_PATH` | **15/15**. `healthz_check.py` returns OK, exit 0. The container log has no `/pay/` or `?t=` lines. |
| 3c. `docker compose up app litestream`, demo_check inside the app container | 15/15. Litestream wrote a snapshot and WAL segments. With `RENEWALS_SECRET` set, no `secret` file was created, as the ADR says. |
| 4. New tests against `git archive origin/main` | 23 failed, 2 skipped: they fail on base. |
| 4. New fix-round tests against round-1 code (`7f330c1`) | The 6 new tests fail as intended. The empty-file test also passes on round-1 code; it is a regression guard. |
| 4. Adversarial: drill (10 inputs), Caddy (6 requests), compose (4 commands) | See findings. Drill logic is sound. The documented command lines are not. |
| ruff (default rules, and the round-1 codes F401/RUF100/PLW1510/FURB167, `--preview`) | Clean. A broader pedantic preview set flags only style rules (PLR2004 magic values, PLR1702-type, FURB171); not counted. |
| `caddy adapt` / `caddy fmt` on `deploy/Caddyfile` | Valid, fmt-clean. Adapted JSON has no `logging` section and no server `logs`. |
| `docker compose config` | Valid only when `RENEWALS_DOMAIN` is in the shell environment (see finding 2). |
| 5. `git merge-tree --write-tree origin/main HEAD` | Clean, no conflicts. |

### Round-1 findings re-probed

| # | Round-1 finding | Now |
|---|---|---|
| 1 | Caddy access log keeps signed tokens | **Partly fixed.** The `log` block is gone and the adapted config has no access log. Caddy's default `http.log.error` logger still writes the full URI, token included, on every upstream error. Reproduced: see new finding 3. |
| 2 | Documented drill cannot run on the VM | **Not fixed as written.** The compose-run design works: I restored through `docker compose run ... litestream`, verified on the host, and got PASS with 60 renewals and 65 messages. The documented command line still fails: see new findings 1 and 2. |
| 3 | Backup claim misses `ranking_log.jsonl` and `secret` | **Fixed.** The ADR names both files, scopes "no loss" to `renewals.db`, makes `RENEWALS_SECRET` mandatory (`env.template` says REQUIRED) and hands the ranking-log backup to RR-23 explicitly. Verified: with the secret set, no `secret` file is created. Recovery on a fresh volume restored the DB, and the ranking log was absent, as documented. |
| 4 | Drill: 0-byte file passes; `--expect-rows` ignored; missing table message misleading | **Fixed.** `--table` is now required: exit 2, "give at least one --table". A missing table is named. An empty or garbage file fails. |
| 5 | Tests pass on base; YAML tests always skip | **Test half fixed**: the asserts now check `REFUSED` and `must start with http`. **PR half not done**: PR #50's body has no PyYAML note. Moved to orchestrator lines. |
| 6 | ruff nits | **Fixed.** |

## Findings

1. **The documented drill command fails at argument parsing (exit 2), so round-1 finding 2 still stands.** ADR "Restore drill" step 2 is:
   `python3 restore_drill.py --output /var/tmp/drill/restored.db --container-output /drill/restored.db --table renewals --table messages --litestream-bin docker compose run --rm --no-deps -u root -v /var/tmp/drill:/drill litestream`.
   `--litestream-bin` is `nargs="+"`, and argparse stops at the first word starting with `-`. The script exits with `error: unrecognized arguments: --rm --no-deps -u root -v /var/tmp/drill:/drill litestream`. Reproduced verbatim from `/opt/renewals/deploy`-equivalent, with and without `RENEWALS_DOMAIN`. `--litestream-bin python3 -I fake.py` fails the same way. The `--litestream-bin=...` single-string form is taken as one executable name: `FileNotFoundError`.
   The test (`test_restore_drill_can_pass_a_container_side_output_path`) passes only because its stand-in command has no dash-prefixed words.
   With a two-line wrapper script (`exec docker compose run --rm --no-deps -u root -v /var/tmp/drill:/drill litestream "$@"`), the rest of the design works. The real `litestream/litestream:0.3.13` entrypoint takes `restore -config /etc/litestream.yml -o /drill/restored.db ...`, the host check passes, `--expect-rows 60` passes, 61 fails.
   Needed: a command line that works as written, plus a test whose stand-in command includes dash-prefixed words. Options: ship that wrapper in `deploy/`, take `--litestream-bin` as one string and `shlex.split` it, or take the command after a `--` separator.

2. **Every `docker compose` command in the ADR's drill and recovery sections fails from a plain shell, because of `${RENEWALS_DOMAIN:?set RENEWALS_DOMAIN}`.** Compose interpolates the whole file for any subcommand, including `run litestream`. `RENEWALS_DOMAIN` lives only in `/etc/renewals/env`, which compose reads as `env_file:` (container environment), not for interpolation. Observed:
   - `env -u RENEWALS_DOMAIN docker compose run --rm --no-deps litestream version` gives `error while interpolating services.caddy.environment.RENEWALS_DOMAIN: required variable RENEWALS_DOMAIN is missing a value`. `docker compose config` gives the same error.
   - Through `restore_drill.py`, this shows only as `FAIL: restore failed (exit 1)`, because the script drops Litestream's stderr.
   - The systemd unit is fine: `EnvironmentFile=` exports it.
   - Adding `--env-file /etc/renewals/env` to the compose command made the drill PASS with no shell variable set (verified).

   The recovery steps (chown, `restore`, `up -d --build`) worked once the variable was set. Verified on a fresh volume: owner 10001, 60/65 rows restored, app healthy, Litestream replicating again.
   Needed: `docker compose --env-file /etc/renewals/env ...` in every ADR command, or a documented `.env` in `/opt/renewals/deploy`. Suggested nit: have the drill print the last lines of the restore command's stderr when it fails.

3. **Signed tokens still reach Caddy's log, through the default error logger.** With the branch's Caddyfile in front of the app, normal requests (`/healthz`, `/pay/<token>`, `/api/policies/x/pdf?t=<token>`) produce no log line. When the upstream fails, every request writes a `"logger":"http.log.error"` JSON line with `"request":{..."uri":"/pay/<TOKEN>"...}` or `"uri":"/api/policies/x/pdf?t=<TOKEN>"`. I triggered this by stopping the app, which gives a 502; the same happens during every `up -d --build` recreate, a crash or an upstream timeout. Observed: 2 of 2 error requests logged the token.
   The ADR sends Caddy's logs to a 180-day store ("host and Caddy logs are shipped to a log store ... 180-day retention"). It also says "Caddy keeps no access log ... its log would record the full URI", which reads as if no URI is logged. Same file and owner as round-1 finding 1, and a few lines to fix: for example a global options block `log default { format filter { wrap json  fields { request>uri delete } } }` (or delete the `/pay/` path and the `t` query), a test that asserts it, and one ADR sentence on the error log.

4. (nit) ADR drill step 4 deletes only `/var/tmp/drill/restored.db`. The real restore also leaves `restored.db-shm`, `restored.db-wal`, `restored.db.tmp-shm` and `restored.db.tmp-wal` (root-owned, 0600) in that directory. Say `rm -rf /var/tmp/drill`. The ADR also says the verify runs "with the app's Python"; it runs with the host's `python3`, which the VM image must provide. Worth one line in the recovery or provisioning steps.

5. (nit) `--expect-rows` applies one count to every `--table`. The ADR shows `--table renewals --table messages` and then suggests `--expect-rows N`, which fails unless both tables hold N rows. Verified with the real Litestream binary: renewals 7, messages 0, `--expect-rows 7`, FAIL. Either allow `table=N`, or say in the ADR that it is for a single table. Exit code 2 also means both "refused, output exists" and an argparse usage error; the docstring mentions only the first.

## Lines for the orchestrator

- PR #50 description: the two YAML deep-parse tests (`test_compose_*`, `test_litestream_*`) always skip in the project venv because PyYAML is not in `requirements-dev.txt`. With PyYAML installed they pass (25/25). Either add `PyYAML` to `requirements-dev.txt` (the orchestrator owns that file), or state this in the PR.
- ADR "Restore drill" paragraph: "the compose form above is untested until a VM exists" is out of date. This gate ran it on Docker 29 with `litestream/litestream:0.3.13` and a file replica: the mechanism works, but the command line does not (findings 1 and 2).
- RR-23 (stacked on RR-98) should know about finding 3 before it wires Caddy logs into the 180-day store.
- No `docs/KNOWN_ISSUES.md` change from this gate.
