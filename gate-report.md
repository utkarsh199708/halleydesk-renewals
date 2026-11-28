GATE FAILED

# Cloud gate: RR-21 PostgreSQL option, worker and outbox (`rr-21-postgres-outbox`), round 1

Branch head checked: `711a574` (3 commits on merge-base `e41bdd5`). Diff judged: `git diff origin/main...HEAD`.
No Anthropic key in this VM (`HALLEY_ANTHROPIC_API_KEY` not set), so the Claude-mode demo_check and llm_smoke were NOT run here. The orchestrator's local key step runs them.

## Results

| # | Check | Result |
|---|-------|--------|
| 1 | Scope (`git diff origin/main...HEAD --stat`) | PASS. 15 files, +2936/-0, all on the writer's list: `app/storage/{__init__,dialect,migrate,postgres,sqlite}.py`, `migrations/0001_outbox.sql`, `app/runtime.py` (appended below the existing settings helpers, which are unchanged), `scripts/migrate.py`, `pyproject.toml` (optional `postgres` extra only), `app/db.py` (+5 lines: `import os` and a 3-line hook in `connect()` that only runs when `RENEWALS_DATABASE_URL` is set and no path is given), `tests/test_rr21_*.py` (5 files). No edits to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/demo-script.md, scripts/\*smoke\*, scripts/demo_check.py or docs/KNOWN_ISSUES.md. |
| 2a | Full no-key pytest on the branch | PASS. 5926 passed, 10 skipped, in 4 min 06 s. The 10 skips are all `tests/test_rr21_postgres.py`, skipped because `HALLEYDESK_TEST_POSTGRES_URL` is not set, as designed. The real-Chrome ui_smoke tests ran and passed. |
| 2b | tests/test_hygiene.py on its own | PASS. 35 passed. |
| 2c | PostgreSQL tests against a real server (extra) | PASS. 10/10 passed against a throwaway local PostgreSQL 16 (127.0.0.1:4660, trust auth, temp dir; deleted afterwards), with psycopg[binary]==3.2.10 installed in the gate venv. |
| 3 | Simulated demo_check, default SQLite (port 4651) | PASS. 15/15. The DB afterwards has exactly the 9 tables main has (no `outbox`, no `schema_migrations`), so with no new env var nothing changes. |
| 3b | Simulated demo_check, whole app on PostgreSQL (extra, port 4652, `RENEWALS_DATABASE_URL` set to the throwaway DB) | PASS. 15/15. No SQLite file was created. |
| 4a | New tests fail on base | PASS. On a `git archive origin/main` copy: storage/dialect/migrations tests fail at import (`app.storage` missing); outbox tests fail 30/31. With `app/storage` and `migrations/` copied in but without the `app/db.py` hook, `test_sqlite_url_selects_that_file` still fails, so the hook is what that test checks. |
| 4b | Adversarial probes | Outbox, engine path, leases, migrations: PASS. Redaction: FAIL (finding 1). Details below. |
| 5 | Merge-readiness (`git merge-tree --write-tree origin/main HEAD`) | Clean, no conflicting files. But the branch is 5 merges behind origin/main (finding 2). A trial merge in a scratch worktree (not pushed) passed the full no-key suite: 6554 passed, 10 skipped. With the PostgreSQL URL set, rr21 + hygiene passed 132/132. Main has not touched `app/db.py`, `app/runtime.py`, `app/v2`, `app/engine/reminders.py` or `app/scheduler` since the merge-base. |

### Adversarial probes (what was tried)
- **Outbox claim and lease:** 4 threads × 300 rows, every 7th row failing once, on SQLite and on PostgreSQL. Result: 300/300 delivered, 0 errors, and 0 keys with more than one committed handler run. Lease fencing on PostgreSQL: worker A claims; a third worker cannot claim while A's lease is live; B takes over after the lease expires (attempts=2); A's late completion is `lost` and its writes roll back; only B's effect is committed.
- **Reminder through the real engine (`_deliver_reminder`):**
  - step 2 queued before step 1: dead, no message;
  - step 9: no message;
  - an `issued` or `closed` renewal: dead, no message;
  - a missing renewal: dead;
  - the same reminder queued again after delivery: same key, nothing claimed, still 1 message;
  - the same key with another renewal_id: `OutboxConflict`.

  The writer's own tests already cover opt-out, quiet hours and pause.
- **enqueue:**
  - unknown or wrong-case topic, blank or non-string key, `max_attempts=-1`: refused;
  - key order in the payload: same row;
  - a NaN payload: stored without a false conflict;
  - `max_attempts=0` and `delay_seconds=inf`: see the nits.
- **Migrations:** `scripts/migrate.py` run twice on a SQLite file and twice on PostgreSQL: the first run applies `0001_outbox`, the second finds nothing to apply, exit 0 both times. `--status` lists it as applied. An unreachable host exits 2 with a redacted URL. The writer's tests cover an edited migration, a failing migration and two runners at once (PostgreSQL ran here).
- **Dialect:** `?` and `%` inside literals, quoted names and comments; `INSERT OR IGNORE … RETURNING`; `REPLACE INTO` (refused); the `replace()` function (left alone); a column named `integer_count`; a `'INTEGER'` default; `;` inside literals and comments in `split_statements`. All correct, apart from the edge cases in finding 5.
- **URL redaction:** `u:p@ss@h`, an empty user, `?PASSWORD=` / `?password=` in the query and a percent-encoded `/` were all masked. A libpq `key=value` DSN is refused without echoing it. Unencoded `/`, `?` or `#` in the password was NOT masked (finding 1).

## Findings

1. **should-fix (secret handling).** `app/storage/__init__.py` `redact()` does not hide a password that contains an unescaped `/`, `?` or `#`. In that case `urlsplit` puts the password outside the netloc and the URL comes back unchanged. Two places print it:
   - `scripts/migrate.py`, on its `database:` line;
   - the `StorageError` from `PostgresBackend.connect`, so it can reach logs too.

   Seen here with a throwaway value: `RENEWALS_DATABASE_URL=postgresql://gate:pa/ss@127.0.0.1:4699/nope python scripts/migrate.py` printed `database: postgresql postgresql://gate:pa/ss@127.0.0.1:4699/nope` and the same text again in the error line. Such a URL is not RFC-valid, but generated passwords often contain `/`. The project rule is that a password is never printed.

   Fix: fail closed. When the raw text after `scheme://` contains an `@`, mask everything between the first `:` after `://` and the last `@`. If the URL cannot be parsed safely, print `<database URL hidden>`. Add tests for `/`, `?` and `#` in the password.
2. **should-fix (process).** The writer did not merge origin/main before finishing, which the task required. origin/main moved during the writer's run (#65, #67, #51, #38, #69 merged between 17:27 and 17:38 UTC; the writer's last commit is 17:42 UTC), so the branch is 5 merges behind. A plain merge is clean and the merged tree passes everything (row 5). Plain-merge origin/main into the branch.
3. **nit.** `runtime.enqueue(..., max_attempts=0)` quietly stores 8 because of `int(max_attempts or DEFAULT_MAX_ATTEMPTS)`, while `-1` is refused with "must be at least 1". Use `DEFAULT_MAX_ATTEMPTS if max_attempts is None else int(max_attempts)`.
4. **nit.** `runtime.enqueue(..., delay_seconds=float("inf"))` (or NaN) raises a bare `OverflowError` / `ValueError` from `timedelta`. Check that the value is finite and give a clear `ValueError`.
5. **nit (dialect edge cases; the app uses none of these today).** `dialect.to_postgres` gets three forms wrong:
   - **Numbered placeholders:** `?1` becomes `%s1` without any warning.
   - **Quoted `table_info`:** `PRAGMA table_info('outbox')` (quoted-literal form) runs nothing and returns no rows. Only the bare and double-quoted forms are mapped.
   - **`IS?` with no space:** this becomes `IS%s`, which fails on PostgreSQL.

   Refusing these with `UnsupportedSQL` would be safer than mistranslating.

### Observations (no action required for this ticket; for the orchestrator)
6. **The outbox is not wired in yet.** Nothing in the product calls `runtime.enqueue_*`. The scheduler, console and v2.0 pushes still send directly. That is expected, because `app/engine/*`, `app/scheduler/*` and `app/v2/*` are outside the writer's list. A follow-up ticket is needed before "reminders and v2.0 write-backs go through the outbox" is true in production.
7. **The reminder handler does not check timing.** It checks next step, stop conditions, `can_send` and quiet hours, but not `due_step` timing. It trusts whoever enqueues to do so only when a step is due. Whoever wires it in must keep that rule, or have the handler call `app.scheduler.due.due_step`.
8. **There would be two outboxes for v2.0 pushes.** The v2 topics sit on top of RR-19's existing `v2_outbox` ledger and its replay of rows with no ack (`app/v2/client.py`). Decide which one owns retries when this is wired in.
9. **A real network client should not be atomic.** Handlers are `atomic=True` by default, so on SQLite a handler holds the `BEGIN IMMEDIATE` write lock while it runs. That is fine with today's `MockAdapter`. A real HTTP v2.0 client should be registered with `atomic=False`, as the docstring already says, so a slow push does not block writes from the web process (5 s busy timeout).

## Doc lines the orchestrator may add
- Ops/README: `RENEWALS_DATABASE_URL` (unset = SQLite at `RENEWALS_DB_PATH`, `sqlite:///path`, or `postgresql://…`). It is set in the environment only, never committed. PostgreSQL needs `pip install '.[postgres]'` (psycopg 3.2.10).
- Ops/README: `python scripts/migrate.py [--sqlite PATH] [--status]` applies the numbered `migrations/*.sql`. It is idempotent. Exit codes: 0 done, 1 migration problem, 2 database unreachable.
- Ops/README: `python -m app.runtime worker [--once] [--with-scheduler]` and `python -m app.runtime status`. With `--with-scheduler`, turn the web process's scheduler off (`RENEWALS_SCHEDULER`).
- Testing: `HALLEYDESK_TEST_POSTGRES_URL=<throwaway db>` turns on `tests/test_rr21_postgres.py` (10 tests; each one uses its own schema and drops it afterwards).
- Known issues, for the orchestrator to decide (the gate did not touch docs/KNOWN_ISSUES.md): on PostgreSQL, `ORDER BY` puts NULLs last (first on SQLite) and `GROUP BY` is strict. The outbox is not yet wired into the scheduler, console or v2.0 pushes (observation 6).
