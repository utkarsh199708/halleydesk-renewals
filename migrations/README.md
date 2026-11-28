# Migrations (RR-21)

Numbered SQL files, applied once each, in order, by `app/storage/migrate.py`:

    python scripts/migrate.py            # the database RENEWALS_DATABASE_URL names; SQLite by default
    python scripts/migrate.py --status   # applied / pending, changes nothing
    python scripts/migrate.py --sqlite var/renewals.db

* Name: `NNNN_snake_name.sql` (four digits). Never edit a file once it has been applied anywhere: the runner
  records its SHA-256 in `schema_migrations` and refuses to go on when it changes. Put a change in a new file.
* Write the SQL in the SQLite dialect (`?` is not used here; `INTEGER PRIMARY KEY`, `TEXT`, `IF NOT EXISTS`).
  On PostgreSQL each statement is rewritten by `app/storage/dialect.py`, exactly like the app's own SQL.
* One run is one transaction (with an advisory lock on PostgreSQL): a failing migration leaves nothing behind,
  and two runners at once apply each file once. Running it again does nothing.
* The base tables stay in `app/db.py` (`SCHEMA`, all `IF NOT EXISTS`); every run adds whatever of them is
  missing, so a table appended to `app.db.TABLES` reaches an existing PostgreSQL database too.

With `RENEWALS_DATABASE_URL` unset nothing here runs on its own: the SQLite file is exactly what it was before
RR-21. The `outbox` table (0001) is created the first time something uses the outbox, or by this script.

## Backends

| `RENEWALS_DATABASE_URL`        | backend                                                                  |
|--------------------------------|--------------------------------------------------------------------------|
| unset / blank                  | SQLite at `RENEWALS_DB_PATH` (the default, unchanged)                    |
| `sqlite:///relative/file.db`   | SQLite at that file (`sqlite:////abs/path.db` for an absolute path)      |
| `postgresql://...`             | PostgreSQL; needs the optional driver: `pip install '.[postgres]'`       |

The connection string belongs in the environment only (never in a file in this repository). No host or
provider is assumed here.

## The worker

    python -m app.runtime worker                    # sends the outbox until SIGTERM / SIGINT
    python -m app.runtime worker --once             # drains what is due, then exits
    python -m app.runtime worker --with-scheduler   # also runs the reminder scheduler's tick
    python -m app.runtime status                    # outbox counts as JSON

Run as many workers as you like against one database: a row is leased to one worker at a time, and every write
transaction (`BEGIN IMMEDIATE`) runs one at a time on both backends (SQLite's write lock; on PostgreSQL one
app-wide advisory lock), so a worker, the scheduler and the console can never both pass the reminder cap or the
one-minute gap. A founder who prefers SERIALIZABLE with retries on PostgreSQL can change that in
`app/storage/postgres.py` (`_take_write_lock`).
If the worker runs the scheduler (`--with-scheduler`), leave `RENEWALS_SCHEDULER` off in the web process.
