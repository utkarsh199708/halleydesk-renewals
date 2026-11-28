# Key rotation (RR-23, T-45)

When to rotate: on the schedule below, when someone with access leaves, and **at once** after any suspected leak (that
is an incident: `docs/hosting/incident-reporting-runbook.md`). Intervals are starting points to agree with the
customer's compliance team.

| Name | Interval | Steps | Effect on users |
|---|---|---|---|
| `RENEWALS_SECRET` | [INTERVAL, e.g. every 90 days] | 1. Add a new version in the host's secret store and render `/etc/renewals/env`. 2. Restart the service so it reads it. 3. Disable the old version. | Open pay and document links stop working; owners get a fresh link in the next message |
| `RENEWALS_ACCESS_CODE` | [INTERVAL] and when staff change | 1. Add a new version. 2. Restart. 3. Tell staff the new code by a separate channel. 4. Disable the old version. | Every console session ends; staff sign in again |
| `ANTHROPIC_API_KEY` | [INTERVAL] | 1. Create a new key at the provider. 2. Add it as a new secret version. 3. Restart. 4. Check `/healthz` shows the assistant OK. 5. Revoke the old key. | None if done in this order; while no key is readable the app falls back to the simulated assistant |
| `LITESTREAM_ACCESS_KEY_ID` / `LITESTREAM_SECRET_ACCESS_KEY` | [INTERVAL] | 1. Create a new key pair at the provider, scoped to the backup bucket. 2. Update `/etc/renewals/env`. 3. Restart the Litestream sidecar. 4. Check a new replica write lands, then run `deploy/restore_drill.py`. 5. Delete the old pair. | None; replication pauses for the restart |
| `[CHANNEL TOKEN NAME]` | [INTERVAL] | As for the model key | None if done in order |
| `[DATABASE URL NAME]` | [INTERVAL] | New password, new secret version, restart, revoke old | A few seconds of errors during restart |

## After every rotation

- Check `/healthz` (`python deploy/monitoring/probe.py ...`) and the `HealthProblems` alert.
- Write the date, the name (never the value) and who rotated it in [ROTATION LOG LOCATION].
- Search the last day of JSON logs for `[secret]`: a hit means some code tried to log a secret; find and fix the line.

## Never

- Never paste a value into a ticket, chat or commit to "hand it over".
- Never reuse an old value.
- Never shorten log retention to remove a leaked value; the logs hold `[secret]`, not the value.
