"""Apply the numbered migrations in migrations/ to the database (RR-21). Safe to run again: it only adds.

    python scripts/migrate.py                 # the database RENEWALS_DATABASE_URL names (SQLite by default)
    python scripts/migrate.py --sqlite PATH   # a SQLite file
    python scripts/migrate.py --status        # list applied and pending migrations, change nothing

A connection string is read from the environment (RENEWALS_DATABASE_URL) only, never from the command line,
so it does not land in shell history or process listings. The password is never printed.
Exit codes: 0 done, 1 a migration problem, 2 the database could not be reached.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import storage  # noqa: E402
from app.storage import migrate  # noqa: E402
from app.storage.sqlite import SqliteBackend  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Apply the numbered migrations (idempotent).")
    parser.add_argument("--sqlite", metavar="PATH", help="a SQLite file to migrate instead of RENEWALS_DATABASE_URL")
    parser.add_argument("--status", action="store_true", help="list applied and pending migrations; change nothing")
    args = parser.parse_args(argv)

    try:
        backend = SqliteBackend(Path(args.sqlite)) if args.sqlite else storage.get_backend()
        print(f"database: {backend.describe()}")
        conn = backend.connect(migrate_on_connect=False)
    except storage.StorageError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    try:
        if args.status:
            result = migrate.status(conn)
            for item in result.already:
                print(f"{item.label}: applied")
            for item in result.pending:
                print(f"{item.label}: pending")
            return 0
        result = migrate.migrate(conn, backend=backend)
    except migrate.MigrationError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    finally:
        conn.close()
    for item in result.applied:
        print(f"applied {item.label}")
    if not result.applied:
        print(f"nothing to apply ({len(result.already)} already applied)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
