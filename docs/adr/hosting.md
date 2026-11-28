# ADR: Hosting basis for the pilot (RR-98)

Status: proposed. Spec and infrastructure-as-code only; nothing is provisioned or deployed. No deploy without the founder's word.

## Context

RR-23 needs a hosting target with a cost bound. The regulator's 2026 cyber guidelines for brokers expect logs kept 180 days inside India and a cloud provider on the government empanelment list. Several popular small-app hosts have no India region, so they are out. The product is small: one FastAPI process, one standard-library SQLite file, a few hundred to a few thousand conversations a month, one console user group. The data set is personal data of vehicle owners, so residency matters more than scale.

## Decision

One small VM in the Mumbai region of a major cloud: **SMALL_VM_MUMBAI (to be confirmed with the customer)**. Provider, instance type and account are placeholders; this ADR names none and holds no account detail.

- Docker, using the existing root `Dockerfile` unchanged (it runs as a non-root user and reads `PORT`).
- The product's standard-library SQLite stays. No database server.
- Litestream runs as a sidecar and replicates the database continuously to an object store in the same Mumbai region.
- Caddy terminates TLS in front of the app. It keeps no URI-bearing log (see Residency). The app enforces `RENEWALS_ACCESS_CODE` (console is bound to the access code); `/healthz` stays open for the uptime check.
- The model key arrives only as the environment variable `ANTHROPIC_API_KEY`, rendered into `/etc/renewals/env` from the host's secret store. It is never in the image, the compose file or the repository.
- A hosted-demo option on a no-cost Mumbai tier is possible later; it is a separate decision and is not specified here.

Files: `deploy/docker-compose.yml`, `deploy/Caddyfile`, `deploy/renewals.service`, `deploy/litestream.yml`, `deploy/env.template`, `deploy/restore_drill.py`, `scripts/healthz_check.py`.

| Item | Value |
|---|---|
| VM size | TBD (to be confirmed with the customer) |
| Monthly cost | TBD |
| Object store cost | TBD |
| Cost per 1,000 conversations | TBD |

## Consequences

- Fixed cost, small, and independent of volume; the per-conversation share falls as volume grows.
- One host to patch and watch. A reboot or a failed disk is a short outage with no loss of the database, because `renewals.db` is replicated continuously. The var directory holds two more files that Litestream does not cover (see Residency): the ranking log and, unless `RENEWALS_SECRET` is set, the signing key.
- Litestream turns on WAL mode for the database on first run; the app does not need to change. Only one process may write the file, which the app already assumes.
- Caddy gets and renews certificates itself; the domain name is supplied through `RENEWALS_DOMAIN`.

## Residency of data, logs and backups

- Database, backups and logs live in the Mumbai region only. The replica bucket is created in the same region (`ap-south-1` in `litestream.yml` is the Mumbai region code; change it with the provider if the customer picks another).
- Retention: **180 days** proposed. Litestream `retention: 4320h` keeps 180 days of restore points; host and Caddy logs are shipped to a log store in the same region with the same 180-day retention (RR-23 wires this).
- Application logs carry no message text, as today. The server runs with access logging off because request paths can contain signed link tokens (`/pay/<token>`, `...?t=<token>`). Caddy keeps **no site access log** for the same reason. Its default error logger would still write the request URI when the upstream fails (a 502 during every `up -d --build` recreate, a crash or a timeout), so the Caddyfile filters that logger: `request>uri` and the `Cookie` and `Authorization` headers are deleted before a line is written. Whatever is shipped to the 180-day store is therefore token-free; any new logger must filter the URI out the same way.
- The var directory (`/home/renewals/var`, one Docker volume) holds three things:
  1. `renewals.db`: replicated by Litestream to the Mumbai bucket, 180-day retention.
  2. `ranking_log.jsonl`: the append-only ranking decision log. **Litestream does not back it up.** Gap until RR-23 adds a copy of this file to a bucket in the same Mumbai region with the same 180-day rule; until then a lost disk loses this log. RR-23 owns that item explicitly.
  3. `secret`: the signing key the app generates when `RENEWALS_SECRET` is blank. **`RENEWALS_SECRET` is mandatory** here (see `env.template`); with it set from the host's secret store the file is never created, and a rebuilt VM keeps every signed link and session valid. Never back the key up into the bucket.
- Open point for RR-23: the model call goes from the VM to a model endpoint. Whether that endpoint is outside India or an India endpoint changes what personal data crosses the border. This ADR does not decide it.

## Restore drill

There is no Litestream on the host and no Python in the Litestream image, so the drill runs the Litestream container through compose and verifies the result on the host with the host's `python3` (the VM image must provide it). Every compose command uses `--env-file /etc/renewals/env`, because compose interpolates the whole file (`RENEWALS_DOMAIN` is required) and that variable lives only there. Run it monthly, and after any change to the backup config, into a scratch directory (never over the live file). From `/opt/renewals/deploy`:

1. `mkdir -p /var/tmp/drill`
2. ```
   python3 restore_drill.py --output /var/tmp/drill/restored.db --container-output /drill/restored.db \
     --table renewals --table messages --expect-rows renewals=N \
     --litestream-bin "docker compose --env-file /etc/renewals/env run --rm --no-deps -u root -v /var/tmp/drill:/drill litestream"
   ```
   `--litestream-bin` is one quoted string. The script appends `restore -config /etc/litestream.yml -o /drill/restored.db /home/renewals/var/renewals.db`, so Litestream runs inside its own container (where `/etc/litestream.yml` and the bucket keys exist) and writes into the mounted scratch directory. It then runs `PRAGMA integrity_check` on the host copy and counts rows per table. At least one `--table` is required and a missing table is named. `--expect-rows TABLE=N` (repeatable) compares one table with a known count; a bare `N` works only with a single `--table`. On a failed restore the last lines of Litestream's output are printed. Exit 2 means refused (output exists) or bad usage.
3. Record the date, the result and the time taken in the ops log.
4. `rm -rf /var/tmp/drill`. The restore leaves `-wal`, `-shm` and `.tmp-*` files beside the database (root-owned), and all of it is personal data.

The script's logic is tested locally with a synthetic SQLite file and a stand-in for the Litestream command (`tests/test_rr98_deploy_files.py`). A real restore against the object store has not been run: nothing is provisioned. The gate ran the script with the real binary on a host and found the logic sound; the compose form above is untested until a VM exists.

Recovery from loss of the VM: provision a new VM, install Docker, place `/etc/renewals/env` (with `RENEWALS_SECRET`), then from `/opt/renewals/deploy` (host needs Docker and `python3`):

1. `docker compose --env-file /etc/renewals/env run --rm --no-deps -u root --entrypoint chown litestream -R 10001:10001 /home/renewals/var` (new volume is root-owned)
2. `docker compose --env-file /etc/renewals/env run --rm --no-deps litestream restore -config /etc/litestream.yml /home/renewals/var/renewals.db`
3. `docker compose --env-file /etc/renewals/env up -d --build` (the systemd unit does this on boot)

Recovery point for the database is seconds (sync interval 1s); recovery time is the provisioning time, TBD. `ranking_log.jsonl` is not restored until RR-23 adds its backup.

## Uptime check

`scripts/healthz_check.py https://DOMAIN/healthz` exits 0 only on HTTP 200, `status: ok` and no startup problems. An external monitor runs it every minute; three failures in a row page the owner. The compose healthcheck uses the same endpoint for restart decisions.

## Risks

- **Single VM**: one host, one zone. An outage lasts until restart or rebuild. Accepted for a pilot; a second VM is not planned.
- **SQLite single writer**: writes serialize. Fine for pilot load; it caps horizontal scaling and any second app instance.
- **Replica lag or silent backup failure**: mitigated by the monthly restore drill and by alerting on Litestream container exit.
- **Secrets on the host**: `/etc/renewals/env` is mode 0600; rotation is a host-side change.
- **Provider and empanelment**: the placeholder must be confirmed against the current empanelment list before any account is opened.

## Trigger to move to PostgreSQL

Move when any holds: sustained write contention (database-locked errors in more than a handful of requests a day); a need for more than one app instance or zero-downtime deploys; a tenant isolation requirement that SQLite cannot meet; or a restore-time objective tighter than a rebuild allows. RR-21 (PostgreSQL work) is a local founder task; this hosting basis does not wait for it, and Litestream and the compose app service are simply replaced when it lands.

## Follow-ups for other tickets

- RR-23: wire logging, monitoring and 180-day log retention; decide the model endpoint region; **back up `ranking_log.jsonl`** to a same-region bucket with 180-day retention.
- RR-21: if the image changes (for example a different run user), update the compose volume and Litestream `user`.
