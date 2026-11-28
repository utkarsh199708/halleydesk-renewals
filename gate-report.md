GATE PASSED

# Cloud gate: RR-21 `rr-21-postgres-outbox`, round 3

Change checked: `origin/rr-21-postgres-outbox` at `a6ff875` (fix commit `209d53a`, then a plain merge of origin/main `c45c29d`). I compared it with `origin/main...HEAD`. The checkout was read-only and I made no product or test edits.

Not run here: Claude-mode demo_check and llm_smoke. This VM has no Anthropic key, so a separate local step runs those.

## Results

| # | Check | Result |
|---|-------|--------|
| 0 | Previous findings | None were blocking or should-fix, so there was nothing to re-probe. The new work this round is `209d53a`: PostgreSQL `BEGIN IMMEDIATE`/`EXCLUSIVE` now takes one app-wide advisory transaction lock (5 s wait, then `database is locked`). I verified it below. |
| 1 | Diff scope (`--stat`, 19 files) | `app/db.py` changed by +5 lines, the RR-21 hook only. The `pyproject.toml` change is the optional `postgres` extra. Two files are outside the original list: `app/review/transcripts.py` (+17) and `scripts/usage_report.py` (+17/−5). Both arrived in the earlier gate-round fix `2d94103`. They are additive hooks, active only when `RENEWALS_DATABASE_URL` is set, so readers use the selected backend and never a stale SQLite file. I count them as justified and they are not a finding. The round-3 fix commit `209d53a` touches only in-list files (`app/storage/*`, `migrations/README.md`, `tests/test_rr21_*`). No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py` or `docs/KNOWN_ISSUES.md`. |
| 2 | Full no-key pytest (`env -u ANTHROPIC_API_KEY`) | **7002 passed, 15 skipped, 0 failed** (329.9 s). All 15 skips are `tests/test_rr21_postgres.py` with the reason "need HALLEYDESK_TEST_POSTGRES_URL". No ui_smoke failures. |
| 2b | `tests/test_hygiene.py` alone | 35 passed |
| 2c | `tests/test_rr21_*.py` against a real PostgreSQL 16 (local throwaway cluster on 127.0.0.1:4660, trust auth, deleted afterwards) | **159 passed, 0 skipped**. This includes the 4 new race tests and the migration-twice tests. |
| 3 | Simulated demo_check, SQLite default (port 4651) | **15/15 passed**. The `renewals.db` file was created at the temp path, so the default backend is unchanged. |
| 3b | Extra: simulated demo_check on the PostgreSQL backend (port 4653) | 15/15 passed. No SQLite file was created and the server log had no tracebacks. |
| 4a | New tests on base (`git archive origin/main` + branch `tests/test_rr21_*.py`) | 5 files fail at collection (`app.storage` missing) and `test_rr21_outbox.py` has 46 failed / 1 passed. They fail on base as expected. |
| 4b | Round-3 tests with the fix reverted (pre-`209d53a` `postgres.py`/`dialect.py`), real PostgreSQL | 9 failed: all 4 race tests (`two_console_sends_at_once`, `two_sends_at_the_cap`, `first_reminder_twice`, `outbox_worker_and_the_console`) and 5 dialect lock tests. They pass with the fix, so the tests really prove the fix. |
| 4c | Adversarial probes, real PostgreSQL (details below) | All passed |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean (tree `378ddaa`). origin/main is already an ancestor of HEAD. No conflicts. |

### Adversarial probes (rule: write transactions are serialised on PostgreSQL as on SQLite)

Engine / connection path (`app.db.connect()` with `RENEWALS_DATABASE_URL` set to the throwaway database):
- P1: while connection A holds `BEGIN IMMEDIATE`, connection B's `BEGIN IMMEDIATE` raises `sqlite3.OperationalError('database is locked')` after 5.0 s. Afterwards B is not left in a transaction and is still usable (`SELECT 1` works).
- P2: these variants all take the lock: `-- note\nBEGIN IMMEDIATE`, `/* x */ BEGIN IMMEDIATE`, `  BEGIN EXCLUSIVE TRANSACTION  `.
- P3: an exception inside `db.transaction()` rolls back and releases the lock, so the next writer gets it at once.
- P4: a nested `db.transaction()` (savepoint) does not deadlock on itself (0.00 s).
- P5: neither a plain/deferred `BEGIN` nor a `connect_readonly()` read is blocked by a writer that holds the lock.
- P6: a `connect_readonly()` connection refuses an INSERT (`OperationalError`).
- P7: five threads in `db.transaction()` for 0.1 s each: at most 1 writer is ever inside at a time.

Real HTTP path (server on 127.0.0.1:4652, PostgreSQL backend, simulated LLM):
- H1: 6 due renewals, each hit by 6 concurrent `POST /api/console/renewals/{id}/remind` plus one concurrent `POST /api/console/reminders/bulk` (37 requests, all 200). Each renewal got **exactly 1** new outbound reminder, and the others were refused with "less than a minute ago".
- H2: renewals at 4 of 5 sent, raced the same way, went to exactly 5. A renewal already at 5 of 5 got 0 sends, refused "Reminder cap reached (5 of 5 sent)".
- H3: the burst repeated immediately gave 0 extra sends, refused by the one-minute gap. The server log had no tracebacks.

## Findings

(none blocking or should-fix)

Nits / observations (not blocking):
1. Nit: `app/storage/dialect.py`. The `_BEGIN` regex does not accept a trailing `;`, but the new `_WRITE_BEGIN` does. So `conn.execute("BEGIN IMMEDIATE;")` passes through as `BEGIN IMMEDIATE`, and PostgreSQL rejects it with a syntax error. SQLite accepts it. No app code sends that form: the only caller is `db.transaction`, which sends `"BEGIN IMMEDIATE"`. The fix is trivial: add `\s*;?` to `_BEGIN`.
2. Nit: the comment at `app/runtime.py:363` ("PostgreSQL: row locks") is out of date. Since `209d53a`, `db.transaction` also takes the app-wide advisory write lock on PostgreSQL. `migrations/README.md` already describes it correctly.
3. Observation: atomic outbox handlers run inside `db.transaction`, so on PostgreSQL they now hold the app-wide write lock while they run. That is the same as SQLite's write lock today. A future handler that makes a slow external call should stay non-atomic, or it will block all writers for that long.

## Doc lines for the orchestrator

- RR-21: on PostgreSQL, every `BEGIN IMMEDIATE`/`EXCLUSIVE` (`db.transaction`) takes one app-wide advisory lock (key 20210001, 5 s wait, then `database is locked`), so check-then-write rules such as the reminder cap and the one-minute gap hold across processes as they do on SQLite. Plain `BEGIN` and read-only sessions do not take it.
- RR-21: PostgreSQL tests need `HALLEYDESK_TEST_POSTGRES_URL` (a throwaway database) and `pip install '.[postgres]'`. Otherwise those 15 tests are skipped with that reason.
