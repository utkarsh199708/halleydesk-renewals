GATE FAILED

# Cloud gate: rr-23-hosting-config (RR-23 hosting config: logging, monitoring, retention), round 1

Checked out read-only at `origin/rr-23-hosting-config` = `d74a466`. Diff judged: `git diff origin/rr-98-hosting-spec...HEAD`
(base `origin/rr-98-hosting-spec` = `5510921`, which is fully merged into the branch). Nothing was committed to,
pushed to or merged into the writer's branch or `main`.

No Anthropic key exists in this VM. Every suite ran with `env -u ANTHROPIC_API_KEY`. **Claude-mode demo_check and
llm_smoke were NOT run here**: a separate local step runs them.

## Results

| # | Step | Result |
|---|---|---|
| 1 | Diff scope (`--stat`) | Pass. 23 files, +1418, all inside the allowed list: `app/logsetup.py`, `deploy/logging/*`, `deploy/monitoring/*`, `deploy/retention/*`, `docs/hosting/*`, `tests/test_rr23_hosting_{config,logsetup,retention}.py`. No edit to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `app/ai/*`, `docs/adr/hosting.md`, RR-98's `deploy/` files, `docs/KNOWN_ISSUES.md` or `.claude/**`. |
| 2a | Full no-key pytest | Pass: `4867 passed, 2 skipped in 259 s`. The 2 skips are in the base's `tests/test_rr98_deploy_files.py:24` (`yaml` is not installed; not this change). The real-Chrome ui_smoke tests ran and passed in this VM. |
| 2b | `tests/test_hygiene.py` alone | Pass: 35 passed. |
| 3 | Simulated demo_check (port 4651, temp DB under /tmp, throwaway access code) | Pass: 15/15 steps. Server and its `python -m app` child stopped afterwards; none left running. |
| 4a | New tests vs base code (`git archive origin/rr-98-hosting-spec` copy + the 3 new test files) | Pass. `test_rr23_hosting_logsetup.py`: collection error (no `app.logsetup`). `test_rr23_hosting_retention.py`: 10/10 fail. `test_rr23_hosting_config.py`: 15 fail, 4 pass; the 4 are guard tests over owned files (no secret value, no real host, no price, no compliance claim) and pass vacuously when the files do not exist. On the branch: 47/47 pass. |
| 4b | Adversarial: log redaction (`app/logsetup.py`) | **Fail**: common Indian phone formats leak (finding 1). Secrets and long owner text held. |
| 4c | Adversarial: log redaction through the real engine path (TestClient, login, demo reset, remind, 6 inbound texts with phone/key/secret/one-word/5000-char/format-string payloads, a 404 path carrying a phone) | Pass: 13 log lines, none carried any planted value. |
| 4d | Adversarial: `deploy/retention/prune.py` | Mostly pass. Refused: `--keep-days 10`, `--keep-days -5`, root `/`, `/etc/../etc`, a symlink to `/etc`, a repo subfolder, unknown class, unset root env. Sub-folders and a symlinked `app-link.log -> /etc/hostname` were left alone with `--apply`; the live `renewals.db` was not matched. Weakness: `--now` bypasses the 180-day floor (finding 2). |
| 4e | Adversarial: `deploy/monitoring/probe.py` | Pass. Refused (rc 2): `localhost.example.com`, `127.1`, `127.0.0.1:4652@example.com`, `ftp://`, `0.0.0.0`. Against the real app: `renewals_probe_up 1`, rc 0; a wrong base path gives rc 1. Nit on redirects (finding 5). |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Pass: clean, no conflicting files (tree `7704a89`). |

## Findings

1. **Blocking: owner phone numbers in common Indian formats are logged verbatim** (`app/logsetup.py:46` `_SAFE_ARG`
   and `:55-58` `_PHONES`). The ticket rule is that logs never carry owner phone numbers, and the module docstring says
   phone masking covers arguments, extra fields and the template. The phone patterns only match `+91…` or an unbroken
   run of 10+ digits, and `_SAFE_ARG` lets `-` and `.` through, so these reach the JSON line unchanged (checked with
   `configure_from_env` and a planted synthetic number):
   - `log.info("sent to %s", "98765-43210")` → `"msg": "sent to 98765-43210"`
   - `log.info("sent to %s", "98765.43210")` → `"msg": "sent to 98765.43210"`
   - `log.info("x", extra={"owner": "98765-43210"})` → `"owner": "98765-43210"` (the field name is not phone-like)
   - template `"owner 98765 43210 replied"` and `"owner (+91) 98765 43210"` are not masked either.

   `0`- or `91`-prefixed unbroken numbers and `+91 00000 00117` are masked correctly. No current call in `app/`
   passes a phone to a logger (the engine run in step 4c leaked nothing), so this is a hole in the guarantee rather than
   a live leak today. Fix direction for the writer: mask a 10-digit number made of digit groups split by single spaces,
   hyphens, dots or brackets, with an optional `+91`/`91`/`0` prefix, in `redact()`. Add the five cases above to
   `tests/test_rr23_hosting_logsetup.py`.

2. **Minor: `prune.py --now` defeats the 180-day floor.** The docstring and README say "a window shorter than
   `minimum_days` is refused, so nothing younger is ever deleted". But `--now 99999999999` (help text: "for tests")
   makes a 1-day-old `app-2026-11-27.log` a deletion candidate, and with `--apply` it would be deleted. Suggest refusing
   a `--now` later than the real clock, or accepting it only from tests (for example by calling `run()`/`candidates()`
   directly rather than through a CLI flag).

3. **Minor: some owner content can pass the "safe identifier" rule.** A one-word owner reply (`"Nahi"`, `"Haan"`) or
   an email address (`owner@mail.example.com`) given as a log argument, or as an extra field whose name is not in
   `CONTENT_FIELDS` (for example `owner_message`), is kept as is. A non-string `msg` (`log.info({...})`) is rendered in
   full. The first and last cases fall partly under the documented "template is trusted" limit, but one-word replies
   and emails should be called out in the docstring or withheld. Seen in the app today: `app/seed.py:403` logs
   `row["owner_name"]`; a single-word owner name would be logged when JSON logs are on (a name with a space is withheld).

4. **Minor, for later: connection-string secrets are not masked.** `"postgres://u:pw@db.example.com/r"` as an argument
   passes `_SAFE_ARG` and no key shape matches. `_SECRET_ENV` masks only names ending in
   `KEY|SECRET|TOKEN|PASSWORD|ACCESS_CODE`, so a database-URL variable (expected from rr-21-postgres) would not be
   masked by value. Suggest masking the `user:password@` part of URLs and adding `*_URL`/`*_DSN` variables that carry
   credentials.

5. **Nit: the probe's loopback-only rule checks only the first hop.** `urllib.request.urlopen` follows redirects
   (and honours proxy environment variables), so a loopback server answering 30x could send the probe elsewhere. The
   risk is low because the target is our own app. A no-redirect opener would close it.

6. **Note (not a defect, documented by the writer):** `RENEWALS_JSON_LOGS=1` does nothing in the running app until
   the `app/__main__.py` hook lands. Likewise, `RENEWALS_MODEL_BASE_URL` does nothing until the `app/ai/agent.py:263`
   hook lands. Both hooks are spelled out in `docs/hosting/README.md` and `docs/hosting/model-endpoint.md`. No compliance
   claim was found. Every IRDAI checklist item carries the "to confirm with an insurance professional / the customer's
   compliance team" note. No price, real host or secret value appears in the owned files.

## Doc lines for the orchestrator

- Hooks owed by other owners (from `docs/hosting/README.md`, a few lines each):
  - `app/__main__.py` `main()`: call `app.logsetup.configure_from_env()` after `logging.basicConfig`, and pass
    `log_config=None` to `uvicorn.run` when it returns True.
  - `app/ai/agent.py:263`: `base_url=os.environ.get("RENEWALS_MODEL_BASE_URL", "").strip() or None` on
    `AsyncAnthropic(...)`.
  - `.env.example` and RR-98's `deploy/env.template`: add the empty names `RENEWALS_MODEL_BASE_URL`,
    `RENEWALS_MODEL_REGION`, `RENEWALS_JSON_LOGS`, `RENEWALS_LOG_DIR`, `RENEWALS_BACKUP_DIR`.
  - RR-98's `deploy/Caddyfile` and `deploy/docker-compose.yml`: the log filter and `RENEWALS_JSON_LOGS=1`.
- Base branch note: the 2 skips in `tests/test_rr98_deploy_files.py` come from `yaml` (PyYAML) missing from
  `requirements-dev.txt` on the RR-98 base.
- Still to run locally: Claude-mode `demo_check` and `llm_smoke` (not run in this VM, no key).
