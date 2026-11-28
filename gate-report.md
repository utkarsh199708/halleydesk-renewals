GATE PASSED

# Gate report: RR-98 hosting spec (`rr-98-hosting-spec`), round 3

Gate checked out `origin/rr-98-hosting-spec` at `86d3dfc`, detached and read-only. Base is `origin/main` at `c45c29d`. The gate ran in a cloud VM with no Anthropic key. **The Claude-mode demo_check and llm_smoke were NOT run here; a separate local step runs them.**

Since round 2, the fix round contains only merges of `origin/main` (`d221dd8`, `7132d8f`, `86d3dfc`). None of the three touches an in-scope file. The newest commit touching the writer's files is still `82bca6f`. Because nothing outside the original list changed and this is round 3, the full no-key suite was not re-run, as the round-3 rules say. The gate ran the touched tests, tests/test_hygiene.py and the simulated demo_check.

## Results

| # | Check | Result |
|---|-------|--------|
| 1 | `git diff origin/main...HEAD --stat`: files outside the allowed list | None. 9 files, all allowed: `deploy/{Caddyfile,docker-compose.yml,env.template,litestream.yml,renewals.service,restore_drill.py}`, `docs/adr/hosting.md`, `scripts/healthz_check.py`, `tests/test_rr98_deploy_files.py`. No edits to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/demo-script.md, scripts/*smoke*, scripts/demo_check.py, docs/KNOWN_ISSUES.md, app/** or the root Dockerfile. |
| 2a | `tests/test_rr98_deploy_files.py` (no key) | 27 passed, 2 skipped (PyYAML is not a project dependency). With PyYAML added to the gate venv only: **29 passed**. |
| 2b | `tests/test_hygiene.py` on its own | **35 passed** |
| 2c | Full no-key suite | Not run: the round-3 rule applies (no file outside the original list was touched). |
| 3 | Simulated demo_check on 127.0.0.1:4651 (temp DB under /tmp, throwaway access code) | **All 15 steps passed** (exit 0). `scripts/healthz_check.py` against the same live server: `OK: status ok`, exit 0. Server stopped and port confirmed closed. |
| 4a | Branch tests against a `git archive origin/main` copy | **29 failed** on the base, 29 passed on the branch |
| 4b | Adversarial probes of healthz_check, local mock on port 4660 | 15 of 15 correct. Results: JSON list, `"OK"` uppercase, `null`, a bare string, HTML, a 204 empty body, 201, 500, non-empty `problems` and a 3 s reply with `--timeout 1` all exit 1. Empty `problems: []` exits 0. `file://`, `ftp://`, a URL with no scheme and `javascript:` all exit 2. |
| 4c | Adversarial probes of restore_drill, fake litestream binaries | All correct apart from carried notes 1 and 2. Exit 2 (refused): existing output, output that is a symlink to the live DB, no `--table`, bare N with two tables, negative N. Exit 1 (FAIL): missing table, SQL-injection table name, random-bytes restore, page-corrupted restore, restore that exits 1, restore that exits 0 but writes no file, missing binary, empty table with expect 1. Exit 0 (PASS): per-table `TABLE=N` across two tables. The live DB was unchanged afterwards (5 rows). |
| 4d | YAML deep parse | `docker-compose.yml` (services, volumes) and `litestream.yml` (dbs) parse with `yaml.safe_load` |
| 4e | ADR and deploy content scan | Placeholder `SMALL_VM_MUMBAI (to be confirmed with the customer)` is present. Cost cells say TBD. No price, currency, instance or provider names (`t4g`, Lightsail, Oracle, EC2). No local paths. No key-shaped strings. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean (exit 0, tree `392b1d6`). No conflicting files. `origin/main` is an ancestor of the branch. |
| — | docker build/run, caddy validate | Not possible here. The docker client is installed but no daemon is running (`/var/run/docker.sock` is missing), and caddy is not installed. Compose and Caddyfile were checked by YAML parse and the branch's text and brace tests only. The ticket's "docker build + run" proof and the floor gate against the container still need a host with Docker. |

### Re-check of the previous gate's notes (all were non-blocking; each original probe reproduced)

| Note | Probe | Status now |
|------|-------|-----------|
| 1. `--expect-rows` for a table not in `--table` | `--table renewals --expect-rows renewal=99` / `=99` / `other=0` | **Still open, unchanged.** All three print PASS and exit 0. |
| 2. Non-ASCII digits | `--expect-rows renewals=²` | **Still open, unchanged.** `ValueError` traceback, exit 1 (should be exit 2). |
| 3. Fixed test ports | `grep 465x tests/test_rr98_deploy_files.py` | **Still open, unchanged.** The test binds 4651-4654 and probes 4659, which collides with the gate's demo_check port. Harmless only when run one after the other, as here. |
| 4. Caddy error-log filter keeps `Referer` | `grep -i referer deploy/Caddyfile` | **Still open, unchanged.** Only `Cookie` and `Authorization` are deleted. |

Nothing new was added outside scope.

## Findings

None blocking.

Non-blocking notes carried forward, still open and unchanged:

1. **Restore drill accepts `--expect-rows` for a table not in `--table`.** `--table renewals --expect-rows renewal=99`, `=99` and `other=0` all print PASS and exit 0. Suggest exit 2 when an expect name is not among the `--table` values.
2. **Restore drill: non-ASCII digits.** `renewals=²` passes `str.isdigit()`, then `int()` raises a traceback and the script exits 1 instead of 2. Suggest `number.isascii() and number.isdigit()`.
3. **Fixed test ports.** `tests/test_rr98_deploy_files.py` binds 4651 (and 4652-4654) and probes 4659, which collides with the gate's demo_check port. Suggest binding port 0 and reading `server.server_address[1]`.
4. **Caddy error-log filter keeps `Referer`.** Suggest adding `request>headers>Referer delete`, so the no-token-in-logs guarantee does not depend on the app's `Referrer-Policy`.

## Doc lines for the orchestrator

- RR-98 gate r3: the spec, deploy files, restore drill and healthz check pass. The container proof is still outstanding: docker build/run, demo_check 15/15 against the container, and the floor gate against the container. It needs a host with a Docker daemon, and no deploy happens without the founder's word.
- Gate procedure: `run.py` starts the server as a child `python -m app`. Killing the backgrounded `run.py` (or its `nice` wrapper) leaves the child listening on the port. Gate prompts should stop the server with `pkill -f 'python -m app'` limited to the gate's port or DB, or start it in its own process group and kill the group. This is outside this diff; the gate saw it and cleaned up by hand.
