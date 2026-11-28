# Monitoring (RR-23, T-45)

Config as data. Nothing is provisioned and no monitoring account is opened.

| File | What it is |
|---|---|
| `metrics.json` | Every metric name the rules and the dashboard may use, and where it comes from (`planned` where nothing emits it yet) |
| `alert-rules.json` | Alert rules (Prometheus-style expressions), each with a severity from `docs/security/incident-response.md` and a runbook |
| `health-checks.json` | Health and uptime checks on `/healthz`; targets are `${RENEWALS_PUBLIC_BASE_URL}` placeholders |
| `dashboards/overview.json` | One overview dashboard as a panel list |
| `probe.py` | Probes `/healthz` once and prints metric lines; loopback only unless `--allow-remote` |

Try the probe against a local test server (never port 4300):

```
python deploy/monitoring/probe.py http://127.0.0.1:4601
```

Exit 0 means healthy, 1 unhealthy, 2 refused. Thresholds in the rules are starting guesses to tune during the pilot.
An S1 or S2 alert opens the incident steps in `docs/hosting/incident-reporting-runbook.md`.
