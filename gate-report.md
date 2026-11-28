GATE PASSED

# RR-98 hosting spec, cloud gate round 3

Branch `rr-98-hosting-spec` at `10d5f1e` (fix commit `10d5f1e` on top of merge `aa74ee1`). Diff judged: `git diff origin/main...HEAD`. Checked out detached and read-only; nothing was committed to the branch.

No Anthropic key exists in this VM, so only no-key suites ran. **Claude-mode demo_check and llm_smoke were NOT run here.** A separate local step runs them.

Docker was available here: `dockerd` was started in the VM, and the real `litestream/litestream:0.3.13` and `caddy:2.8` images were pulled. Every probe used a throwaway `/etc/renewals/env` with no real secrets (`RENEWALS_DOMAIN=:80`, `RENEWALS_LLM=simulated`, throwaway access code). It was deleted afterwards. All containers, volumes and servers were stopped and removed.

Where the gate setup differed from the branch (gate copies only, not repo changes):
- **Image build:** this VM's egress proxy needs its CA inside the build, so the image was built from a copy of the root `Dockerfile` with two extra lines (copy the CA and set `PIP_CERT` for `pip install`). The repo `Dockerfile` is unchanged and was not edited.
- **Litestream replica:** `litestream.yml` (gate copy) used a `type: file` replica inside the same volume instead of S3. No bucket and no network.
- **Recovery step 3:** a ports override (`127.0.0.1:4661:80`) was added, because the rules forbid 80/443 on all interfaces. `--no-build` was used because Docker Hub returned 429 on the base image metadata. The image was the one already built.

## Results

| Check | Result |
|---|---|
| Diff scope (`--stat`) | 9 files, all in the allowed list (`docs/adr/hosting.md`, `deploy/*` x6, `scripts/healthz_check.py`, `tests/test_rr98_deploy_files.py`). The fix commit touched only `deploy/Caddyfile`, `deploy/restore_drill.py`, `docs/adr/hosting.md` and the test file. No edits to the root Dockerfile, `app/**`, `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/demo_check.py`, `scripts/*smoke*` or `docs/KNOWN_ISSUES.md`. |
| R2 finding 1: drill command as written | PASS. The ADR step 2 command, run verbatim from the deploy directory with the real compose and Litestream and `RENEWALS_DOMAIN` unset in the shell, gives `restored / integrity_check: ok / renewals: 60 rows / messages: 51 rows / PASS`, exit 0. `renewals=61` gives FAIL, exit 1. The test stand-in now has dash-prefixed words (`python -I -B script`). |
| R2 finding 2: `--env-file` on every compose command | PASS. All 4 compose commands in the ADR carry `--env-file /etc/renewals/env`. `docker compose config` without it gives the interpolation error, exit 1; with it, exit 0. Recovery steps 1-3 were run verbatim on a fresh volume: chown exit 0, restore exit 0 (60/51 rows), stack up and healthy, `/healthz` through Caddy 200, Litestream replicating a new generation. The new stderr tail works: without `--env-file`, the drill prints the compose interpolation error under `restore failed (exit 1)`. |
| R2 finding 3: tokens in Caddy's error log | PASS. Normal requests (`/healthz`, `/pay/<TOK>`, `/api/policies/x/pdf?t=<TOK>`) wrote no log line. With the app stopped, 4 requests gave 4 x 502 and 4 `http.log.error` lines. None contained the URI, the Cookie or the Authorization header. `caddy validate` reports "Valid configuration". `caddy fmt --diff` shows no change. The test asserts the filter. The ADR sentence on the error log is present. |
| R2 finding 4 (nit): drill cleanup and host python | PASS. ADR step 4 is `rm -rf /var/tmp/drill`. Verified that it removes the root-owned `-shm`, `-wal` and `.tmp-*` files. The ADR now says the verify uses the host's `python3`, and recovery says "host needs Docker and `python3`". |
| R2 finding 5 (nit): per-table counts, exit 2 docs | PASS. `TABLE=N` is repeatable. A bare `N` with two tables gives a usage error, exit 2. A bare `N` with one table passes. The docstring and the ADR both say exit 2 means "refused or bad usage". |
| `tests/test_rr98_deploy_files.py` | 29 passed. In a fresh venv from `requirements-dev.txt`, 27 pass and 2 skip ("could not import 'yaml'"). After `pip install pyyaml` into the gate venv, all 29 pass. |
| `tests/test_hygiene.py` | 35 passed |
| New tests vs `origin/main` copy | 29 of 29 fail (the files do not exist) |
| New tests vs round-2 code (`aa74ee1`) | 9 fail, 20 pass. The failures are the fix-round tests: Caddy log filter, ADR drill text, dash-word stand-in, per-table expect, bare-N ambiguity and the stderr tail. |
| Full no-key suite | Not run. This is round 3 and the fix touched only files in the original list, so the round-3 rule does not require it. |
| Simulated demo_check, `run.py` on 127.0.0.1:4651 | 15/15 ("All 15 steps passed in 0.8 s"). `run.py` spawns `python -m app` as a child, which kept running after the parent was killed. It was stopped by PID, and `/healthz` then returned 000. |
| Simulated demo_check against the container on 127.0.0.1:4652 (ticket acceptance) | 15/15 ("All 15 steps passed in 0.7 s") |
| `healthz_check.py` through Caddy | `OK: status ok`, exit 0 |
| `git merge-tree --write-tree origin/main HEAD` | Clean, exit 0, no conflicts |

Adversarial inputs to the drill, all run with the real compose and Litestream:
- Unbalanced quote: Python traceback, exit 1.
- Empty `--litestream-bin`: "restore did not run", exit 1.
- `renewals=-1`: usage error, exit 2.
- Bare N with two tables: usage error, exit 2.
- Missing table: named in the FAIL, exit 1.
- SQL-ish table name: treated as missing, exit 1.
- Output already exists: REFUSED, exit 2.
- Quoted binary path containing a space: PASS.
- Expectation on a table not passed with `--table`, or `=5`: silently ignored, PASS (see follow-up 1).

Adversarial inputs to the Caddy log on a 502:
- URI with `/pay/` token: removed.
- URI with `?t=` token: removed.
- Cookie: removed.
- Authorization: removed.
- POST form body: never logged.
- Referer header: logged (see follow-up 3).
- X-Forwarded-For header: logged (client-supplied, not a token).

## Findings

(none blocking)

## Non-blocking follow-ups (nits; orchestrator may file or ignore)

1. `restore_drill.py --expect-rows TABLE=N` is silently ignored when TABLE is not also given as `--table`. This happens with a typo (`renewal=60`) or an empty name (`=5`). The drill then prints PASS without checking any count. Reproduced with `--table renewals --expect-rows messages=999`: PASS, exit 0. Suggested fix: a usage error when an expect name is not in `--table`.
2. An unbalanced quote in `--litestream-bin` ends in a `shlex` traceback (exit 1) instead of an argparse usage error (exit 2).
3. Caddy's filtered error log still keeps the `Referer` header. A browser on `/pay/<token>` would carry the token in Referer to the next request. The app sends `Referrer-Policy: no-referrer` (seen on responses), so browsers do not send it today. Deleting `request>headers>Referer` in the same filter would make this independent of the app.
4. The restore leaves `restored.db` root-owned with mode 0600 (`-u root` in the compose run), so the host-side verify must also run as root. A non-root operator in the docker group would get an open failure. This is by inspection, not run. One word in the ADR ("as root", or `sudo python3 ...`) would fix it.
5. `requirements-dev.txt` has no PyYAML, so 2 compose-parse tests skip in a fresh venv. That file is outside this ticket's list.

## Doc lines the orchestrator should add

- `docs/adr/hosting.md` "Restore drill", replacing "the compose form above is untested until a VM exists": "Gate round 3 ran the drill and the recovery steps verbatim with Docker Compose and the real `litestream/litestream:0.3.13` image locally, against a file replica (not S3): drill PASS 60/51 rows, recovery on a fresh volume healthy. A real restore from the Mumbai object store is still untested until a VM exists."
- Ops note: `run.py` starts `python -m app` as a child process. Stopping `run.py` with SIGKILL leaves the server running.
