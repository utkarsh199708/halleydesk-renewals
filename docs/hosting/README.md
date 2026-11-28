# Hosting config (RR-23, T-45)

Config and docs for hosting the pilot in India. Built on the hosting ADR (`docs/adr/hosting.md`, RR-98). **Nothing is
provisioned, no account is opened and nothing is deployed** from this work. No claim of compliance is made anywhere.

| Doc | What it covers |
|---|---|
| `irdai-cyber-checklist.md` | The ticket's three IRDAI cyber points as a checklist; every reading to confirm |
| `incident-reporting-runbook.md` | The 6-hour reporting clock, contacts and template (placeholders) |
| `secrets.md` | Which secrets exist, where they live, the rules |
| `key-rotation.md` | When and how to rotate each secret |
| `model-endpoint.md` | `RENEWALS_MODEL_BASE_URL`: the AI model on an India endpoint, and the hook for `app/ai/` |
| `hosting.env.template` | Every hosting setting by name, with empty values |

Config files: `deploy/logging/`, `deploy/monitoring/`, `deploy/retention/`. Code: `app/logsetup.py`.

## Hooks for other owners

These files belong to other branches; this branch does not edit them. Each change is a few lines.

1. **`app/__main__.py`, `main()`**: after `logging.basicConfig(...)` add
   ```python
   from app.logsetup import configure_from_env
   json_logs = configure_from_env()
   ```
   and pass `log_config=None if json_logs else uvicorn.config.LOGGING_CONFIG` to `uvicorn.run(...)`, so uvicorn does not
   replace the JSON handler on its own loggers. With `RENEWALS_JSON_LOGS` unset nothing changes.
2. **`app/ai/agent.py`**: read `RENEWALS_MODEL_BASE_URL` into the client's `base_url` (`model-endpoint.md`).
3. **`.env.example`**: add the names from `hosting.env.template` that are not there yet (`RENEWALS_MODEL_BASE_URL`,
   `RENEWALS_MODEL_REGION`, `RENEWALS_JSON_LOGS`, `RENEWALS_LOG_DIR`, `RENEWALS_BACKUP_DIR`), empty.
4. **`app/config.py` and `app/api/health.py`** (optional): show `RENEWALS_MODEL_REGION` and whether JSON logs are on.
5. **`deploy/env.template`** (RR-98): add `RENEWALS_JSON_LOGS=1`, `RENEWALS_MODEL_BASE_URL=`, `RENEWALS_MODEL_REGION=`,
   `RENEWALS_LOG_DIR=`, `RENEWALS_BACKUP_DIR=`.
6. **`deploy/Caddyfile`** (RR-98): drop the signed-token path, headers and client address at source, for example
   `format filter { wrap json  fields { request>uri delete  request>headers delete  request>remote_ip delete  request>client_ip delete } }`
   in the `log` block (check the syntax against the Caddy version used).
7. **`deploy/docker-compose.yml`** (RR-98): set `RENEWALS_JSON_LOGS=1` for the app service, and mount a host folder for
   `RENEWALS_LOG_DIR` if logs are also kept as local files.

Relation to RR-98: `scripts/healthz_check.py` is the uptime check the ADR names; `deploy/monitoring/probe.py` does the
same probe but prints metric lines for the alert rules and the dashboard.

## Decisions taken (PM delegation, more conservative option each time)

- Hosting basis is the settled one: a single Mumbai VM, Docker, SQLite and Litestream, as spec and config only
  (`docs/adr/hosting.md`). This work provisions nothing.
- Two probes stay: `scripts/healthz_check.py` (RR-98, the uptime check) and `deploy/monitoring/probe.py` (metric lines for
  the alert rules). Merging them would mean editing RR-98's files; that is left for later, if wanted.
- The model endpoint stays a config option (`RENEWALS_MODEL_BASE_URL`). No code in `app/ai/` is changed here; the hook
  above is for that file's owner.
- JSON logs stay off by default. Turning them on needs the `app/__main__.py` hook; until then the app logs as before.
