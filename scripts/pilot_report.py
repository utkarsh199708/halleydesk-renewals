"""Print the weekly pilot report from the renewals database (read only).

    python scripts/pilot_report.py --week 3 --format md
    python scripts/pilot_report.py --format json     # the clock's current pilot week

Reads RENEWALS_DB_PATH like the app. Baseline and region come from app/pilot/pilot_config.json.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db  # noqa: E402
from app.pilot import config as pcfg  # noqa: E402
from app.pilot import report  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--week", type=int, help="pilot week number (default: from the clock)")
    parser.add_argument("--format", choices=("md", "json"), default="md")
    parser.add_argument("--config", help="path to a pilot config file")
    args = parser.parse_args(argv)
    conn = db.connect()
    try:
        rep = report.build(conn, pcfg.load(args.config), week=args.week)
    except (ValueError, pcfg.PilotConfigError) as exc:
        parser.error(str(exc))
    finally:
        conn.close()
    print(report.to_markdown(rep) if args.format == "md" else json.dumps(rep, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
