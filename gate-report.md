GATE FAILED

# Cloud gate: RR-21 `rr-21-postgres-outbox`, round 2 re-gate (report branch r3)

I judged `origin/rr-21-postgres-outbox` at `7d60211`. The diff was `git diff origin/main...HEAD` against `origin/main` at `a49633d`, which has not moved: `HEAD..origin/main` = 0. The branch was checked out detached and read-only. I edited no product code or tests.

The prompt's "PREVIOUS FINDINGS" block was empty. I took the findings from the earlier gate reports instead:
- `gate-rr-21-postgres-outbox-r1`: 5 findings, round 1, on `711a574`.
- `gate-rr-21-postgres-outbox-r2`: GATE PASSED on `0e47a3a`, 4 nits.

The only commit since the r2 gate is `7d60211`, a plain merge of origin/main. It brought in RR-78 (transcript audit, PR #19) and RR-20 (v2 pricing/issuance, PR #55). It changed no file on the writer's list: `git diff 0e47a3a HEAD` over `app/storage`, `app/runtime.py`, `app/db.py`, `migrations`, `scripts/migrate.py`, `pyproject.toml` and `tests/test_rr21_*` is empty.

There is no Anthropic key in this VM (`HALLEY_ANTHROPIC_API_KEY` is not set), and every suite ran with `env -u ANTHROPIC_API_KEY`. **I did not run the Claude-mode demo_check or llm_smoke. The orchestrator's local key step runs them.**

## Results

| # | Check | Result |
|---|-------|--------|
| F1 | r1 finding 1: redact a password containing `/`, `?` or `#` | **Still fixed.** I re-ran the original probe, `RENEWALS_DATABASE_URL=postgresql://gate:pa/ss@127.0.0.1:4699/nope python scripts/migrate.py`. It prints `database: postgresql postgresql://gate:***@127.0.0.1:4699/nope`, then `error: Could not connect to postgresql://gate:***@… (OperationalError).`, exit 2. `?`, `#` and a mixed `gate:p@s/s?x#y@…?password=zz` show 0 occurrences of the secret; the query part is shown as `password=***`. `python -m app.runtime status` against the same URL shows 0 occurrences. |
| F2 | r1 finding 2: merge origin/main | **Done again.** `7d60211` is a plain merge and the branch is 0 behind origin/main. |
| F3 | r1 finding 3: `max_attempts=0` | **Still fixed.** `0` and `-1` raise `ValueError: max_attempts must be at least 1.` `None` stores 8. |
| F4 | r1 finding 4: `delay_seconds` inf/NaN | **Still fixed.** `inf`, `-inf`, `nan`, `-5` and `1e30` raise `ValueError: …finite number of seconds from 0 to 31622400.` `'abc'` raises `…must be a number of seconds.` `60` is accepted. |
| F5 | r1 finding 5: dialect edge cases | **Still fixed.** `?1` and `:id` raise `UnsupportedSQL`. `PRAGMA table_info('outbox')` maps to the information_schema query. `IS?` maps to `IS NOT DISTINCT FROM %s` and `IS NOT?` to `IS DISTINCT FROM %s`. A `'?'` inside a literal is left alone. |
| 1 | Scope (`--stat`, 16 files) | **PASS.** 16 files, unchanged since r2, all on the writer's list: `app/storage/*`, `migrations/0001_outbox.sql` + `README.md`, `app/runtime.py`, `scripts/migrate.py`, `app/db.py` (+5 lines, delegation hook only), `pyproject.toml` (optional `postgres` extra only), `tests/test_rr21_*.py`. There are no edits to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/demo-script.md, docs/KNOWN_ISSUES.md, scripts/\*smoke\* or scripts/demo_check.py. The writer added nothing outside scope. |
| 2 | `tests/test_rr21_*.py tests/test_hygiene.py` | **157 passed, 10 skipped.** The 10 skips are `test_rr21_postgres.py`, reason "PostgreSQL tests need HALLEYDESK_TEST_POSTGRES_URL set to a throwaway database". |
| 2b | rr21 tests on a **real PostgreSQL 16** (throwaway local cluster 127.0.0.1:4698, trust auth, psycopg 3.3.9, separate venv) | **132 passed, 0 skipped.** |
| 2c | Full no-key suite (extra; the merge brought ~5.9k lines from main) | **6977 passed, 10 skipped, 0 failed**, in 4 min 06 s, exit 0. The skips are the same 10 PG tests. The real-Chrome ui_smoke tests ran and passed. |
| 3 | Simulated demo_check, default SQLite (port 4651, temp DB, throwaway code) | **15/15 passed** in 0.4 s. The DB has exactly main's 9 tables, with no `outbox` or `schema_migrations`. Server and its `python -m app` child stopped. |
| 3b | Simulated demo_check, whole app on PostgreSQL (extra, port 4652, `.venv` with `psycopg[binary]==3.2.10` as pinned in the extra) | **15/15 passed** in 1.9 s, with no SQLite file created. Without the driver, startup fails with a clear `StorageError` naming `pip install '.[postgres]'`, and no secret is shown. |
| 4a | New tests vs `git archive origin/main` | storage, dialect, migrations and postgres tests error at import (`cannot import name 'storage' from 'app'`). The outbox tests fail: **38 failed, 1 passed**. They pass on the branch. |
| 4b | Migrations run twice | SQLite file: `applied 0001_outbox`, then `nothing to apply (1 already applied)`, exit 0 both times. PostgreSQL: the same, and `--status` shows `0001_outbox: applied`. |
| 4c | Adversarial: outbox lock and at-least-once delivery | 4 separate **processes**, 200 rows, every 7th handler raising once, Backoff with base 0. Result on SQLite and on PostgreSQL alike: **200/200 delivered**, the 29 flaky rows at attempts=2, the rest at 1. **0 keys with more than 1 committed handler effect.** With `RetryLater(…, 0)` the rows stay `pending` without counting an attempt, as documented, and still never double-commit. |
| 4d | Adversarial: enqueue | Topics `'Reminder'`, `' reminder'`, `'x'` and `None` are refused. Keys `''`, `'  '`, `None` and `5` are refused. The same key with the payload's keys reordered returns the same row. The same key with another payload raises `OutboxConflict`. |
| 4e | Adversarial: PostgreSQL mode vs code merged from main | **FAIL, see finding 1.** RR-78's `/api/review/*` reads the SQLite file directly while PostgreSQL is selected. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean, tree `6890664`, no conflicting files. |

## Findings

1. **should-fix (correctness of the PostgreSQL option after the merge; new since r2).**

   **The problem.** `7d60211` merged RR-78 from main. RR-78's review and audit endpoints do not go through `db.connect()`. `app/review/transcripts.py:73-87` `open_readonly()` opens `sqlite3.connect(<RENEWALS_DB_PATH>?mode=ro)` directly, and `app/api/review.py` uses it for `/api/review/counts`, `/sample`, `/worksheets` and `/transcripts*`. With `RENEWALS_DATABASE_URL=postgresql://…`, these endpoints ignore the selected backend.

   **What I saw** (simulated app on PostgreSQL, port 4652, after a passing demo_check):
   - With no SQLite file present: `GET /api/review/counts?week=2026-W48`, `/sample?seed=gate&week=2026-W48` and `/transcripts/1` all return **HTTP 500** `Something went wrong on the server.`. The log shows `DatabaseMissing: There is no database at 'renewals.db'`. The error is raised inside the generator, after `_readonly()`'s try block, so the intended 503 never fires.
   - With a leftover SQLite file at `RENEWALS_DB_PATH`, which is the normal case when a deployment switches from SQLite to PostgreSQL: `/api/review/counts` returns **HTTP 200** with `{"opt_out":0,"handoff":0,"expiry_hold":0,"standard":0},"total":0`, and `/transcripts/1` returns 404 `There is no such renewal.`. PostgreSQL meanwhile holds 60 renewals and 68 messages.

   The weekly verification sample and the transcript export are compliance and audit outputs. Under the PostgreSQL option they now silently report stale or empty data. That contradicts "PostgreSQL behind the current SQLite interface". The default SQLite path is unaffected.

   **Fix: fail closed, smallest edit.** When `RENEWALS_DATABASE_URL` selects a non-SQLite backend, `transcripts.open_readonly()` must never read a SQLite file. Either:
   - delegate to `db.connect()` with a read-only session (PostgreSQL `SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY`, or `default_transaction_read_only`, in place of the dropped `PRAGMA query_only`); or
   - refuse with a clear `DatabaseMissing`/503 such as "review export reads SQLite only; not available with RENEWALS_DATABASE_URL yet".

   This is a few-line hook in `app/review/transcripts.py`, a file outside the writer's list, which the rules allow if the writer reports it. Add a `tests/test_rr21_*` test that sets the URL (SQLite-shim or skipped PG) and shows the review path does not read the `RENEWALS_DB_PATH` file. `scripts/usage_report.py:49` has the same direct `sqlite3.connect(...?mode=ro)` pattern (it was already on main before r2). Give it the same guard, or list it as known.

Nits (carried from r2, optional):

2. **nit.** `runtime.enqueue(max_attempts=2.7)` stores 2, `True` stores 1, and `"x"` raises the bare `int()` message. No caller passes these.
3. **nit.** `python -m app.runtime status|worker` against an unreachable PostgreSQL ends in a Python traceback (exit 1), not one `error:` line with exit 2 as `scripts/migrate.py` gives. Only the redacted URL appears in it.

### Observations (for the orchestrator; not this writer's to fix)
4. **Bug in main's RR-78 code, any backend.** `app/api/review.py` `_readonly()` wraps `transcripts.open_readonly()` in `try/except DatabaseMissing`. But `open_readonly` is a `@contextmanager` generator, so the exception is raised only on `with` entry, outside that `try`. A missing DB then gives HTTP 500 instead of the intended 503. This is RR-78's code on main; it needs its own small ticket.
5. **Still true from r1 and r2, out of this ticket's scope:**
   - the outbox is not yet wired into the scheduler, console or v2.0 pushes;
   - the reminder handler trusts the enqueuer for `due_step` timing;
   - RR-19's `v2_outbox` and this outbox would both replay v2.0 pushes. The newly merged RR-20 clients (`app/v2/*_client.py`) also write directly, not via the outbox;
   - a real network v2.0 client must register with `atomic=False`.
6. **Gate harness.** `run.py` re-executes the app in a `python -m app` child that keeps running after the `run.py` PID is killed. I stopped both of mine (ports 4651 and 4652) by matching `RENEWALS_PORT` in `/proc/<pid>/environ`. PostgreSQL 16 binaries in `/usr/lib/postgresql/16/bin` work for a throwaway cluster on a 4650-4699 port: run `initdb` as the `postgres` user.

## Doc lines the orchestrator may add
- docs/ops (owner rr-81) or migrations/README:
  - Optional PostgreSQL: run `pip install '.[postgres]'` and set `RENEWALS_DATABASE_URL=postgresql://…` in the environment only, never committed. Run `python scripts/migrate.py`, which is idempotent (exit 0 done, 1 migration problem, 2 unreachable).
  - Unset means SQLite at `RENEWALS_DB_PATH`.
  - The password is never printed; URLs that cannot be parsed safely show as `<database URL hidden>`.
- Known issues, for the orchestrator to decide (the gate did not touch docs/KNOWN_ISSUES.md):
  - until finding 1 is fixed, the review/audit endpoints (`/api/review/*`) and `scripts/usage_report.py` read only the SQLite file, even when `RENEWALS_DATABASE_URL` selects PostgreSQL;
  - on PostgreSQL, `ORDER BY` puts NULLs last and `GROUP BY` is strict.
