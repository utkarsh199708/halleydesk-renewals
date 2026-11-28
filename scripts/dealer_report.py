"""Print the weekly dealer summary from the renewals database (read only).

    python scripts/dealer_report.py --week 2026-11-23 --format csv
    python scripts/dealer_report.py --format text            # the clock's current week

Reads RENEWALS_DB_PATH like the app. CSV cells that could run as spreadsheet formulas are defused.
"""
from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.dealer import credit, report  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--week", help="any date in the week, YYYY-MM-DD (default: this week)")
    parser.add_argument("--format", choices=("csv", "text"), default="text")
    args = parser.parse_args(argv)
    try:
        day = date.fromisoformat(args.week) if args.week else None
    except ValueError:
        parser.error("--week must be a date like 2026-11-23")
    db_file = Path(get_settings().db_path)
    if not db_file.is_file():  # read only: never let connect() create an empty database at a typo
        parser.error(f"database file not found: {db_file}")
    conn = db.connect()
    try:
        summary = credit.weekly_summary(conn, day)
    except credit.WeekOutOfRange:
        parser.error("--week is outside the dates the report can cover")
    finally:
        conn.close()
    sys.stdout.write(report.to_csv(summary) if args.format == "csv" else report.to_text(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
