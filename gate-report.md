GATE PASSED

# Gate report: RR-21 `rr-21-postgres-outbox`, round 3

Branch head `2d94103` (fix commit on top of merge `37fba91`). Base `origin/main` = `7ccfaa9`, which is an ancestor of HEAD. I checked the change read-only and changed no product code or tests.

Claude-mode demo_check and llm_smoke were **not run here**. This VM has no Anthropic key, so the orchestrator's separate local key step runs them. Every suite here ran with `env -u ANTHROPIC_API_KEY`.

PostgreSQL probes used a throwaway PostgreSQL 16 cluster on 127.0.0.1:4660 with trust auth and no secrets, plus psycopg 3.2.10, the pinned optional extra. I stopped and deleted the cluster afterwards. App servers ran on ports 4651 (SQLite) and 4652 (PostgreSQL), each with a temporary `RENEWALS_DB_PATH` under /tmp and a throwaway access code. I stopped both, including the `python -m app` children.

## Results

| # | Check | Result |
|---|-------|--------|
| 1 | Finding 1 (review export on PostgreSQL, no SQLite file present) | **fixed.** `/api/review/counts`, `/sample`, `/transcripts/{id}`, `/transcripts?from&to` (JSON and CSV) and `POST /worksheets` all return 200 with PostgreSQL data. No SQLite file is created. |
| 1b | Finding 1 (with a leftover SQLite file at `RENEWALS_DB_PATH`) | **fixed.** I tried two leftover files: an empty one, and a copy trimmed to 17 messages. Every endpoint still reads PostgreSQL, which holds 60 renewals and 68 messages. |
| 1c | Parity with SQLite | Same demo_check on both backends gives identical results: counts `{opt_out:1, handoff:1, expiry_hold:0, standard:8}`, the same seeded sample ids `[25,32,14,15,17,19,28,34,48,60]`, and 162 CSV lines each. |
| 1d | PostgreSQL down while the app runs (stale 17-message SQLite file present) | Fails closed: every review endpoint returns 500 and the log shows `DatabaseMissing: Could not connect to … (OperationalError)`. Stale data is never served. The status is 500 rather than 503 because of main's RR-78 bug (r2 observation 4), not because of this branch. |
| 1e | Read-only session | On the PostgreSQL reader, `DELETE`, `UPDATE` and `CREATE TABLE` are each refused with `cannot execute … in a read-only transaction`. |
| 1f | `scripts/usage_report.py` | With the URL unset it bills from the file, as before. With the PostgreSQL URL it bills from PostgreSQL: the usage JSON is identical to the full SQLite book's and differs from the stale file's (25 vs 8 free messages). Unreachable PG with a password in the URL: exit 1, password shown as `***`, no output files. `mysql://`: exit 1 with one line. |
| 2 | Nit 2 `enqueue(max_attempts=…)` | **fixed.** `2.7`, `True` and `'x'` each give `ValueError: max_attempts must be a whole number`. `0` and `-1` are refused, `3` is stored, and `None` gives the default 8. |
| 3 | Nit 3 `python -m app.runtime` against a bad DB | **fixed** for `status` and `worker --once`: one `error:` line, exit 2, password redacted. I tried three URLs: unreachable PG, `mysql://` and a malformed `sqlite://`. The long-running `worker` logs a traceback for each failed pass and keeps retrying, with no password in 56 log lines (see observation A). |
| 4 | Diff scope (`git diff origin/main...HEAD --stat`) | 19 files. Two are outside the original list: `app/review/transcripts.py` (+17, a hook placed before the existing code) and `scripts/usage_report.py` (+12/−5). Both are the hook the r2 gate asked for and both are named in the fix commit message. Nothing touches `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `docs/KNOWN_ISSUES.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `app/engine|ai|payments|quotes`, `web/` or `.claude/`. The `app/db.py` edit is still 5 lines. No prices, hosts or vendors were added. |
| 5 | Full no-key pytest | **6995 passed, 11 skipped**, exit 0, in 313 s. The 11 skips are all `tests/test_rr21_postgres.py` ("need HALLEYDESK_TEST_POSTGRES_URL"). The real-Chrome ui_smoke tests ran and passed. |
| 6 | `tests/test_rr21_postgres.py` against the throwaway PG | **11 passed**, including the new `test_the_review_readers_use_postgres_read_only_not_a_leftover_file`. |
| 7 | Touched and importing test files (test_rr21_*, test_rr78_*, test_rr84_billing, test_rr16_scheduler, test_hygiene) with the PG URL set | **479 passed** |
| 8 | `tests/test_hygiene.py` alone | **35 passed** |
| 9 | Simulated demo_check, SQLite default (port 4651) | **15/15 passed** |
| 10 | Simulated demo_check, PostgreSQL (port 4652) | **15/15 passed** |
| 11 | New tests on base code | Against `origin/main`, `test_rr21_review.py` fails at import (there is no `app.storage`). Against the pre-fix commit `37fba91`, 5 of its 7 tests fail. The 2 that pass are the regression guards for the default path and an explicit path, and they should pass. The new outbox and PG tests also fail on `37fba91`: 6 `max_attempts` cases, 2 exit-2 cases and the PG review test, 9 in all. All of them pass on the branch. |
| 12 | Adversarial URL forms through `open_readonly()` | A whitespace-only URL falls back to the default file. `postgres://`, `postgresql+psycopg://` and an upper-case `POSTGRESQL://` all read PG. A `sqlite:///missing.db` URL gives `DatabaseMissing`, and no file is created. A `sqlite:///` URL reads the file it names. An explicit `path=` argument still reads that file even with a PG URL set. |
| 13 | Migration runner twice on PG (`scripts/migrate.py`) | Both runs exit 0 with "nothing to apply (1 already applied)". It is idempotent. |
| 14 | Merge-readiness `git merge-tree --write-tree origin/main HEAD` | Clean, no conflicts. |

## Findings

(none blocking or should-fix)

## Observations (non-blocking, for the orchestrator)

A. **nit.** A long-running `python -m app.runtime worker` with a permanently wrong `RENEWALS_DATABASE_URL` (a `mysql://` scheme, a malformed sqlite URL) logs a full traceback every interval forever instead of exiting 2. For transient outages, retrying is the right behaviour for a daemon. A config error that can never succeed (`StorageError` from `backend_for_url`) could exit at start-up instead. Its output never showed the password.

B. **nit.** `PostgresBackend.connect_readonly()` calls `connect()` first, and on an empty PostgreSQL database that creates the schema and runs migrations. The review reader therefore writes the schema before `READ ONLY` is set. The SQLite reader does the opposite: it refuses a missing file. No stale or wrong data comes from this, and a read-only database role would get a connect error, which is still fail-closed.

C. **nit.** `enqueue(max_attempts=2**70)` raises a bare `OverflowError` from SQLite. No caller passes this.

D. **observation.** In-process code can still lift the read-only session with `SET SESSION CHARACTERISTICS AS TRANSACTION READ WRITE`, just as `PRAGMA query_only = OFF` can on SQLite. No HTTP input can reach this, and the review module issues plain SELECTs only.

E. **Carried from r2:** observation 4 (RR-78's `_readonly()` try/except does not catch the exception raised on `with` entry, so a missing DB gives 500, not 503, on any backend; it needs its own ticket on main's code) and the out-of-scope outbox wiring items in observation 5 are unchanged.

## Doc lines for the orchestrator

- RR-21 r3: the review export (`app/review/transcripts.py`) and `scripts/usage_report.py` follow `RENEWALS_DATABASE_URL` and read through a read-only session: PostgreSQL `SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY`, SQLite `mode=ro` + `query_only`. A leftover SQLite file is never read when another backend is selected.
- Known (RR-78, main): with the database missing or unreachable, the review endpoints answer 500 instead of the intended 503.
