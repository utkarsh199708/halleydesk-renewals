# ADR: Hosting basis for the pilot (RR-98)

Status: proposed. Spec and infrastructure-as-code only; nothing is provisioned or deployed. No deploy without the founder's word.

## Context

RR-23 needs a hosting target with a cost bound. The regulator's 2026 cyber guidelines for brokers expect logs kept 180 days inside India and a cloud provider on the government empanelment list. Several popular small-app hosts have no India region, so they are out. The product is small: one FastAPI process, one standard-library SQLite file, a few hundred to a few thousand conversations a month, one console user group. The data set is personal data of vehicle owners, so residency matters more than scale.

## Decision

One small VM in the Mumbai region of a major cloud: **SMALL_VM_MUMBAI (to be confirmed with the customer)**. Provider, instance type and account are placeholders; this ADR names none and holds no account detail.

- Docker, using the existing root `Dockerfile` unchanged (it runs as a non-root user and reads `PORT`).
- The product's standard-library SQLite stays. No database server.
- Litestream runs as a sidecar and replicates the database continuously to an object store in the same Mumbai region.
- Caddy terminates TLS in front of the app. The app enforces `RENEWALS_ACCESS_CODE` (console is bound to the access code); `/healthz` stays open for the uptime check.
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
- One host to patch and watch. A reboot or a failed disk is a short outage, not data loss, because of continuous replication.
- Litestream turns on WAL mode for the database on first run; the app does not need to change. Only one process may write the file, which the app already assumes.
- Caddy gets and renews certificates itself; the domain name is supplied through `RENEWALS_DOMAIN`.

## Residency of data, logs and backups

- Database, backups and logs live in the Mumbai region only. The replica bucket is created in the same region (`ap-south-1` in `litestream.yml` is the Mumbai region code; change it with the provider if the customer picks another).
- Retention: **180 days** proposed. Litestream `retention: 4320h` keeps 180 days of restore points; host and Caddy logs are shipped to a log store in the same region with the same 180-day retention (RR-23 wires this).
- Application logs carry no message text, as today. The server runs with access logging off because request paths can contain signed link tokens. Caddy's access log records method, path and status but no bodies; if a signed link path must be hidden, RR-23 drops the path field.
- Open point for RR-23: the model call goes from the VM to a model endpoint. Whether that endpoint is outside India or an India endpoint changes what personal data crosses the border. This ADR does not decide it.

## Restore drill

Run monthly, and after any change to the backup config, on a scratch directory (never over the live file):

1. `python deploy/restore_drill.py --output /var/tmp/drill/restored.db --table renewals --table messages`
2. It runs `litestream restore` into a new file, runs `PRAGMA integrity_check`, and prints a row count per table. Add `--expect-rows N` to compare with a known count.
3. Record the date, the replica generation restored, the result and the time taken in the ops log.
4. Delete the restored copy. It contains personal data.

The script's logic is tested locally with a synthetic SQLite file and a fake replica directory (`tests/test_rr98_deploy_files.py`). A real restore against the object store has not been run: nothing is provisioned.

Recovery from loss of the VM: provision a new VM, install Docker, place `/etc/renewals/env`, run the same restore into `/home/renewals/var/renewals.db` (volume), then start the stack. Recovery point is seconds (sync interval 1s); recovery time is the provisioning time, TBD.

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

- RR-23: wire logging, monitoring and 180-day log retention; decide the model endpoint region.
- RR-21: if the image changes (for example a different run user), update the compose volume and Litestream `user`.
