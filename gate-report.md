GATE PASSED

# Cloud gate: RR-21 `rr-21-postgres-outbox`, round 2

Judged `origin/rr-21-postgres-outbox` at `0e47a3a` (fix commit), diff `git diff origin/main...HEAD` against `origin/main` at `97daf13`. Checked out read-only (detached). No product code or tests edited.

No Anthropic key in this VM. All suites ran with `env -u ANTHROPIC_API_KEY`. **The Claude-mode demo_check and llm_smoke were NOT run here.** The orchestrator's local key step runs them.

## Results

| # | Check | Result |
|---|-------|--------|
| F1 | Previous finding 1 (redact a password with `/`, `?`, `#`) | **Fixed.** I re-ran the original probe: `RENEWALS_DATABASE_URL=postgresql://gate:pa/ss@127.0.0.1:4699/nope python scripts/migrate.py` prints `database: postgresql postgresql://gate:***@127.0.0.1:4699/nope`. With psycopg installed (separate venv), the connect error is `Could not connect to postgresql://gate:***@127.0.0.1:4699/nope (OperationalError)`. `?` and `#` give the same masked output. Mixed `gate:p@ss/w?rd#x@host/db?password=zz` gives `gate:***@…?password=***`. A bad port, a multi-host URL, or no `@` after `/` gives `<database URL hidden>`. 10 more edge cases (newline, space, `%ZZ`, `@` in the query, upper-case scheme, socket `host=`) leaked nothing. `python -m app.runtime status` / `worker --once` against an unreachable DB: 0 occurrences of the password in the output. |
| F2 | Previous finding 2 (merge origin/main) | **Fixed.** `c11c0cf` is a plain merge of origin/main. `git rev-list HEAD..origin/main` = 0 (origin/main has not moved since). |
| F3 | Previous finding 3 (`max_attempts=0`) | **Fixed.** `0` and `-1` both raise `ValueError: max_attempts must be at least 1.` `None` still stores 8. |
| F4 | Previous finding 4 (`delay_seconds` inf/NaN) | **Fixed.** `inf`, `-inf`, `nan`, `1e12` and `-5` raise `ValueError: delay_seconds must be a finite number of seconds from 0 to 31622400.` `"abc"` and `None` raise `ValueError: delay_seconds must be a number of seconds.` |
| F5 | Previous finding 5 (dialect edge cases) | **Fixed.** `?1`, `?12`, `:id`, `@x`, `$1` raise `UnsupportedSQL`. `PRAGMA table_info('outbox')`, `("outbox")`, `(outbox)` and `('outbox');` all map to the information_schema query. `('out box')` and `(?)` raise `UnsupportedSQL`. `IS?` and `IS NOT?` map to `IS [NOT] DISTINCT FROM %s`. No false refusals: the same characters inside string literals, comments, `"col:name"`, `::text` casts, `'$.a'` JSON paths and `strftime('%Y')` pass through correctly. No raw SQL in `app/` uses `?N`, `:name`, `@name` or `$name`. |
| 1 | Scope (`--stat`, 16 files) | All files are on the writer's list: `app/storage/*`, `migrations/*` (incl. README), `app/runtime.py`, `scripts/migrate.py`, `app/db.py` (+5 lines, delegation hook only), `pyproject.toml` (optional `postgres` extra only), `tests/test_rr21_*.py`. No edits to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/demo-script.md, docs/KNOWN_ISSUES.md, scripts/*smoke*, scripts/demo_check.py. The fix commit touches only app/runtime.py, app/storage/__init__.py, app/storage/dialect.py and 4 rr21 test files. Nothing outside scope. |
| 2 | Touched / importing tests + hygiene (`tests/test_rr21_*.py tests/test_hygiene.py`) | 157 passed, 10 skipped. The 10 skips are in test_rr21_postgres.py, reason "PostgreSQL tests need HALLEYDESK_TEST_POSTGRES_URL set to a throwaway database". |
| 2b | Same rr21 tests against a **real PostgreSQL 16** (local throwaway cluster, 127.0.0.1:4698, psycopg 3.3.9, separate venv) | **132 passed, 0 skipped.** `scripts/migrate.py` run twice: `applied 0001_outbox`, then `nothing to apply (1 already applied)`. `--status` shows `0001_outbox: applied`. Cluster stopped afterwards. |
| 2c | Full no-key suite (run as extra assurance, not required in round 2) | 6599 collected, 10 skipped (the same PG skips), 0 failed, 0 errors. The final count line was not captured because the run used `-q -q -x`. The summary listed only SKIPPED, and an `-x` run that hit a failure would have printed FAILED and stopped. ui_smoke tests ran with no failures. |
| 3 | Simulated demo_check (port 4651, temp DB, throwaway code) | **15/15 passed** in 0.4 s. Server stopped. |
| 4a | New tests vs a `git archive origin/main` copy | All 4 collectable rr21 test modules error at import (`cannot import name 'storage' from 'app'`), as expected. |
| 4b | Round-2 tests vs the pre-fix code (`c11c0cf`) | **24 failed / 98 passed.** Every new fix test fails on the old code: redact `/ ? #` and fail-closed, migrate-script slash, connect error, max_attempts 0, inf/-inf/nan/1e30, negative delay, `?N`/`:name`/`@`/`$`, quoted table_info, `IS?`. All pass on the branch. |
| 4c | Adversarial inputs (≥3 per rule) | redact: 20 URLs. enqueue max_attempts: 7 values. delay: 9 values. dialect: 23 statements. Results are in rows F1 and F3–F5. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean, tree `951fda6`. No conflicting files. |

## Findings

None blocking or should-fix.

Nits (optional; fine to leave):
1. **nit.** `runtime.enqueue(max_attempts=2.7)` stores 2 and `max_attempts=True` stores 1, through `int()`. `max_attempts="x"` raises the bare `int()` message `invalid literal for int() with base 10: 'x'` rather than a clear one. No caller passes these.
2. **nit.** `python -m app.runtime status|worker` against an unreachable PostgreSQL ends with a Python traceback (exit 1), not a one-line `error:` and exit 2 as `scripts/migrate.py` does. The traceback holds only the redacted URL, so no secret is shown.
3. **observation.** `redact()` hides multi-host URLs (`h1:5432,h2:5433`) entirely as `<database URL hidden>`. This fails closed, so it is acceptable.
4. **observation.** `enqueue` now refuses a negative `delay_seconds`, which was accepted before. Nothing in the product calls `enqueue` yet, so this breaks nothing.

## Notes for the orchestrator
- Round-1 observations 6–9 still apply and are out of this ticket's scope:
  - the outbox is not wired into the scheduler, console or v2 yet;
  - the reminder handler trusts the enqueuer for `due_step` timing;
  - RR-19's `v2_outbox` and this outbox would both replay v2.0 pushes;
  - a real network v2.0 client must register with `atomic=False`.
- Gate harness note (this applies to `main`, not this branch): `run.py` starts a `python -m app` child that keeps running after the `run.py` PID is killed. A gate must kill the child too, or the port stays bound. I found and stopped mine (port 4651) this way.
- PostgreSQL 16 binaries exist in this VM image (`/usr/lib/postgresql/16/bin`). Future gates can run the optional PG tests against a throwaway local cluster on a 4650–4699 port, with `initdb` run as the `postgres` user.

## Doc lines to add
- docs/ops (owner rr-81) or migrations/README: "Optional PostgreSQL: `pip install '.[postgres]'`, set `RENEWALS_DATABASE_URL=postgresql://…` in the environment only, run `python scripts/migrate.py` (idempotent). Unset = SQLite at RENEWALS_DB_PATH. The password is never printed; odd URLs show as `<database URL hidden>`."
