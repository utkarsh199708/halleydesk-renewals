"""Write the monthly neutrality export for audit (RR-72): JSON and CSV, and an audit row.

    python scripts/neutrality_export.py                    # last month, into <var>/exports
    python scripts/neutrality_export.py --month 2026-11 --out some/folder

The JSON holds the ranking rule file's approval record, the group-insurer share of policies issued
(rolling 12 months against the cap, with financial-year and month views; sample history left out),
the policies placed, and every showing of prices with the rule version and why each insurer was shown. The CSV has one row per insurer shown per showing. The
database is the one RENEWALS_DB_PATH names. Writing the files audits ``neutrality_export_made``.
No owner name or mobile number is written. Exit codes: 0 written, 2 bad arguments.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import audit, db  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.quotes import neutrality  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write the monthly neutrality export (JSON and CSV).")
    parser.add_argument("--month", help="the month as YYYY-MM (default: last month)")
    parser.add_argument("--out", help="the folder to write into (default: <folder of the database>/exports)")
    args = parser.parse_args(argv)

    month = args.month or neutrality.previous_month()
    try:
        neutrality.parse_month(month)
    except ValueError as error:
        print(f"Refused: {error}", file=sys.stderr)
        return 2
    out = Path(args.out) if args.out else get_settings().var_dir / "exports"
    out.mkdir(parents=True, exist_ok=True)

    conn = db.connect()
    try:
        export = neutrality.monthly_export(conn, month)
        json_path = out / f"neutrality-{export['month']}.json"
        csv_path = out / f"neutrality-{export['month']}.csv"
        json_path.write_text(json.dumps(export, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        with csv_path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=neutrality.CSV_COLUMNS)
            writer.writeheader()
            writer.writerows(neutrality.csv_rows(export))
        with db.transaction(conn):
            audit.record(conn, None, "system", "neutrality_export_made", {
                "month": export["month"],
                "files": [json_path.name, csv_path.name],
                "shown_events": len(export["shown"]),
                "placements": export["month_share"]["placements"],
                "group_placements": export["month_share"]["group_placements"],
                "decisions_logged": export["decisions_logged"],
                "alert": (export["rolling_12_months_share"]["alert"] or {}).get("level"),
            })
    finally:
        conn.close()

    share = export["month_share"]
    rolling = export["rolling_12_months_share"]
    print(f"Neutrality export for {export['month']}: {json_path} and {csv_path}")
    print(f"  {len(export['shown'])} showings of prices; {share['placements']} policies this month, "
          f"{share['group_placements']} with group insurers. Rolling 12 months: {rolling['status']}.")
    if rolling["alert"]:
        print(f"  ALERT: {rolling['alert']['message']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
