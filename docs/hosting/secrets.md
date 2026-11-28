# Secrets handling (RR-23, T-45)

Only secret **names** live in this repository. Values live in the host's secret store in the India region and reach the
app as environment variables at start, through `/etc/renewals/env` (mode 0600) on the VM (`docs/adr/hosting.md`,
`deploy/env.template`, RR-98). `hosting.env.template` lists the names RR-23 adds, each with an empty value.

## The secrets

| Name | What it protects | Who can read it | If it leaks |
|---|---|---|---|
| `RENEWALS_SECRET` | Signs pay links and document links (`app/security.py`) | The running service only | Rotate: every open pay and document link stops working |
| `RENEWALS_ACCESS_CODE` | Opens the console and the demo pages | The running service; staff who sign in | Rotate: every console session ends |
| `ANTHROPIC_API_KEY` | Calls to the AI model | The running service only | Revoke at the provider, issue a new one |
| `LITESTREAM_ACCESS_KEY_ID`, `LITESTREAM_SECRET_ACCESS_KEY` | Write access to the backup bucket in the India region (`deploy/litestream.yml`) | The Litestream sidecar only | Rotate at the provider; check the bucket for unknown writes or deletes |
| `[CHANNEL TOKEN NAME]` | The messaging channel, once a real one is chosen (RR-18) | The running service only | Revoke at the provider |
| `[DATABASE URL NAME]` | The Postgres database, once RR-21 lands | The running service; the backup job | Change the password, check the audit trail |

## Rules

1. **Never in the repository.** Not in code, docs, tests, fixtures or commit messages. `tests/test_hygiene.py` scans for
   key-shaped strings; `tests/test_rr23_hosting_config.py` checks the hosting files hold names only.
2. **Never in a log.** `app/logsetup.py` masks the value of every secret-named variable, key-shaped strings and bearer
   tokens, so a careless log line still prints `[secret]`.
3. **Never typed into a command line or a chat.** Create a secret from standard input (`--data-file=-` style) so it stays
   out of shell history.
4. **Least access.** Only the service's runtime identity can read the runtime secrets. People get access for a task and
   lose it after.
5. **One value per environment.** The pilot, a staging copy and a developer's machine never share a value.
6. **Unset means safe default.** With no `ANTHROPIC_API_KEY` the app runs the simulated assistant; with no
   `RENEWALS_SECRET` it generates one beside the database (fine for a demo, not for a hosted pilot: set it).

Rotation is in `docs/hosting/key-rotation.md`.
