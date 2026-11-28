GATE PASSED

# Gate report: RR-21 `rr-21-postgres-outbox`, round 3 (report branch r5)

**Scope.** Branch head is `209d53a`. The last gate (report branch r4, "round 3") passed `2d94103`. Since then there is one new commit, `209d53a`: "PostgreSQL write transactions are serialised like SQLite's BEGIN IMMEDIATE". It touches `app/storage/dialect.py`, `app/storage/postgres.py`, `migrations/README.md`, `tests/test_rr21_dialect.py` and `tests/test_rr21_postgres.py`, all inside the writer's list.

**Base.** `origin/main` is `c45c29d`. It moved after the branch's last merge, but only by CI and `tests/eval/test_providers_guards.py`. `git merge-tree` is clean.

**How I checked.** I worked read-only and changed no product code or tests.

**PostgreSQL probes.** These used a throwaway PostgreSQL 16 cluster on 127.0.0.1:4660 with trust auth and no secrets, plus psycopg 3.2.10, the pinned optional extra. I stopped and deleted the cluster afterwards.

**App servers.** Two simulated servers ran: SQLite on 127.0.0.1:4651 and PostgreSQL on 127.0.0.1:4652. Each had a temporary `RENEWALS_DB_PATH` under /tmp and a throwaway access code. I stopped both, including the `python -m app` children, and nothing is left listening on 4650-4699.

**Claude-mode checks.** Claude-mode demo_check and llm_smoke were **not run here**. There is no Anthropic key in this VM, so the orchestrator's separate local key step runs them. Every suite here ran with `env -u ANTHROPIC_API_KEY`.

The "PREVIOUS FINDINGS" list in this round's prompt was empty. I re-verified the findings of the last failed gate (report branch r3: finding 1 and nits 2 and 3) and the r4 observations.

## Results

| # | Check | Result |
|---|-------|--------|
| 1 | r3 finding 1: review export on PostgreSQL with a leftover SQLite file | **Still fixed.** The leftover file was a copy whose `messages` table I emptied. `/api/review/counts?week=2026-W48` returned 200 with total 17, `/sample` returned 200 and `/transcripts/3` returned 200 with 5 messages. All of these are PostgreSQL data (PostgreSQL holds 76 messages; the file holds 0). |
| 1b | r3 finding 1: `scripts/usage_report.py` | **Still fixed.** With the PostgreSQL URL the usage JSON shows service 25 and utility 30. With the URL unset it reads the emptied file and shows 0 and 0. With an unreachable PostgreSQL that has a password in the URL, it exits 1 with one line and the password shown as `***`. |
| 2 | r3 nit 2: `enqueue(max_attempts=…)` | **Still fixed.** `2.7`, `True` and `'x'` each give `ValueError … a whole number (an int)`. `0` and `-1` give `ValueError … at least 1`. |
| 3 | r3 nit 3: `python -m app.runtime` against a bad database | **Still fixed.** `worker --once` and `status` with an unreachable PostgreSQL or a `mysql://` URL print one `error:` line and exit 2, with the password redacted. |
| 4 | Diff scope (`git diff origin/main...HEAD --stat`) | 19 files, +3629/−5. Two files are outside the original list: `app/review/transcripts.py` (+17) and `scripts/usage_report.py` (+12/−5). Both are the hook the r3 gate asked for, were already accepted at r4, and are unchanged since. The new commit stays inside the list. Nothing touches `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/**`, `scripts/demo_check.py`, `scripts/*smoke*`, `app/engine|ai|payments|quotes`, `web/` or `.claude/`. The `app/db.py` edit is still 5 lines. No prices, hosts or vendors were added. |
| 5 | Full no-key pytest (run because the fix rounds touched files outside the list) | **7002 passed, 15 skipped**, exit 0, in 312 s. The 15 skips are all `tests/test_rr21_postgres.py` ("need HALLEYDESK_TEST_POSTGRES_URL"). The real-Chrome ui_smoke tests ran and passed. |
| 6 | `tests/test_hygiene.py` alone | **35 passed** |
| 7 | `tests/test_rr21_postgres.py` against the throwaway PostgreSQL | **15 passed**, including the 4 new race tests. The race subset passed 3 more times in a row (7 passed each run), so it is not flaky. |
| 8 | All `tests/test_rr21_*.py` plus `test_hygiene.py`, with the PostgreSQL test URL set | **194 passed** |
| 9 | New tests against the pre-fix commit `2d94103` (branch test files copied over) | **9 fail on `2d94103`:** the 4 PostgreSQL race tests (console vs console, at the cap, first reminder, outbox vs console) and 5 dialect tests (the lock is taken, the EXCLUSIVE forms, a timeout becomes "database is locked", and the adjusted savepoint test). The "deferred BEGIN takes no lock" cases pass on both commits, as a regression guard should. All of them pass on the branch. |
| 10 | Simulated demo_check, SQLite default (port 4651) | **15/15 passed** |
| 11 | Simulated demo_check, PostgreSQL (port 4652) | **15/15 passed** |
| 12 | Adversarial: the write lock through the real HTTP path | I sent 8 concurrent `POST /api/console/renewals/{id}/remind` to each of 8 renewals, two of them at 4 of the cap of 5. On PostgreSQL every renewal got exactly 1 `sent:true`, 7 `sent:false`, +1 outbound message and `reminders_sent` +1. The cap was never passed. SQLite gives the same result on the same seeded book. |
| 13 | Adversarial: the lock primitives (PgConnection on real PostgreSQL) | **Lock held elsewhere:** `BEGIN IMMEDIATE` raises `OperationalError('database is locked')` after 5.0 s. The connection is left idle, the next query works, and `db.transaction` fails the same way. **Release:** the lock is freed on COMMIT and when the block raises (ROLLBACK). **Timeout scope:** `lock_timeout` is 5 s inside the transaction and back to 0 after it. **Short wait:** a second writer waits 1.3 s for a 1.5 s holder, then commits. **Nesting:** a nested `db.transaction` (savepoint) does not deadlock on itself. **Reader:** a `connect_readonly` session reads at once while a writer holds the lock. **Statement forms:** `  begin   exclusive  `, `-- c\nBEGIN IMMEDIATE` and `/* c */ BEGIN IMMEDIATE` take the lock; `BEGIN` and `BEGIN DEFERRED` do not. |
| 14 | Migration runner twice on PostgreSQL (`scripts/migrate.py`) | First run: "applied 0001_outbox", exit 0. Second run: "nothing to apply (1 already applied)", exit 0. It is idempotent. |
| 15 | Merge-readiness: `git merge-tree --write-tree origin/main HEAD` | Clean, no conflicting files. `origin/main` has 4 newer commits (CI workflow and an eval guard test only), so the writer may want a plain merge before the PR lands. |

## Findings

(none blocking or should-fix)

## Observations (non-blocking, for the orchestrator)

A. **nit, existed before this commit.** `conn.execute("BEGIN IMMEDIATE;")` with a trailing semicolon is a syntax error on PostgreSQL. `dialect.to_postgres` strips the `;` but does not map it to `BEGIN`. The new `takes_write_lock()` regex accepts the `;`, so the two disagree. No caller sends this form: `db.transaction` sends `BEGIN IMMEDIATE`, and `executescript` splits statements first. SQLite accepts it.

B. **nit, stale comment.** `app/runtime.py:363` still says `# … PostgreSQL: row locks`. Since `209d53a`, PostgreSQL write transactions take the app-wide advisory lock.

C. **observation, design.** Every `BEGIN IMMEDIATE` transaction on PostgreSQL now runs one at a time across the whole app, as on SQLite. `SET LOCAL lock_timeout = 5s` also applies to row-lock waits for the rest of each such transaction. This matches SQLite's single writer and is documented in `migrations/README.md`, which also notes a SERIALIZABLE alternative for later. On PostgreSQL it caps write concurrency at one, a throughput trade-off the founder should know about. It is not a correctness issue.

D. **Carried from r4:** observations A to E are unchanged:
- the long-running worker retries forever on a permanent config error;
- `connect_readonly` on an empty PostgreSQL database first creates the schema;
- `max_attempts=2**70` gives an OverflowError;
- an in-process caller can lift the read-only session;
- RR-78's `_readonly()` returns 500 instead of 503 (main's bug);
- the outbox is not yet wired into the scheduler, the console or v2.0 pushes.

## Doc lines for the orchestrator

- RR-21 r5 gate: on PostgreSQL, `BEGIN IMMEDIATE`/`EXCLUSIVE` (what `db.transaction` sends) takes one app-wide advisory transaction lock (`WRITE_LOCK_KEY`). After a 5 s wait it fails with `database is locked`, like SQLite's busy timeout. Two senders (console, scheduler or outbox worker) can no longer both pass the reminder cap or the one-minute gap.
- Known (RR-78, main): with the database missing or unreachable, the review endpoints answer 500 instead of the intended 503.
