"""Transcript export and the weekly verification sample, from the command line (RR-78 part 1).

Read only: the database is opened in SQLite read-only mode; nothing is added to the main tables.

    python scripts/transcript_export.py export --renewal 12 --format csv --out rohan.csv
    python scripts/transcript_export.py export --from 2026-11-16 --to 2026-11-22 > week.json
    python scripts/transcript_export.py sample --seed <team seed> [--week 2026-W47] [--size 10] [--out-dir DIR]
    python scripts/transcript_export.py sample --seed <team seed> --today 2026-11-25   # the clock to use

The database is RENEWALS_DB_PATH (default var/renewals.db). Worksheets go to --out-dir, else
RENEWALS_REVIEW_DIR, else a folder in the user's data directory; never inside the repository.
Phone numbers are masked except their last two digits. A worksheet that already exists is never
overwritten. Exit code 2 means a usage or data problem, or that worksheet already being there.
"""

from __future__ import annotations

import argparse
import sys
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import clock  # noqa: E402
from app.review import sampling, transcripts  # noqa: E402


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Transcript export and the weekly verification sample (read only).")
    commands = parser.add_subparsers(dest="command", required=True)

    export = commands.add_parser("export", help="Export transcripts as JSON or CSV.")
    which = export.add_mutually_exclusive_group(required=True)
    which.add_argument("--renewal", type=int, help="One renewal, by its id.")
    which.add_argument("--from", dest="start", help="First day of a date range (YYYY-MM-DD, India time).")
    export.add_argument("--to", dest="end", help="Last day of the date range (YYYY-MM-DD). Defaults to --from.")
    export.add_argument("--format", choices=("json", "csv"), default="json")
    export.add_argument("--out", type=Path, help="Write to this file instead of standard output.")

    sample = commands.add_parser("sample", help="Draw the weekly verification sample and write its worksheet.")
    sample.add_argument("--seed", required=True, help="The seed: the same seed and week give the same sample.")
    sample.add_argument("--week", help="ISO week such as 2026-W47. Default: the last complete week.")
    sample.add_argument("--size", type=int, default=sampling.DEFAULT_SAMPLE_SIZE)
    sample.add_argument("--today", help="Take this day (YYYY-MM-DD) as today when choosing the default week.")
    sample.add_argument("--out-dir", type=Path, help="Folder for the worksheet files (outside the repository).")
    return parser


def _export(args: argparse.Namespace) -> int:
    with transcripts.open_readonly() as conn:
        if args.renewal is not None:
            exported = transcripts.export_renewal(conn, args.renewal)
            if exported is None:
                print(f"There is no renewal {args.renewal}.", file=sys.stderr)
                return 2
            conversations, scope = [exported], {"renewal_id": args.renewal}
        else:
            end = args.end or args.start
            conversations = transcripts.export_range(conn, args.start, end)
            scope = {"from": args.start, "to": end}
    text = transcripts.to_csv(conversations) if args.format == "csv" else transcripts.to_json(conversations, scope=scope)
    if args.out is None:
        sys.stdout.write(text)
    else:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8", newline="")
        counts = transcripts.counts(conversations)
        print(f"Wrote {counts['conversations']} conversations, {counts['messages']} messages to {args.out.name}.")
    return 0


def _sample(args: argparse.Namespace) -> int:
    now = None
    if args.today:
        now = clock.to_ist(datetime.combine(date.fromisoformat(args.today), datetime.min.time()))
    with transcripts.open_readonly() as conn:
        drawn = sampling.draw_sample(conn, seed=args.seed, week=args.week, size=args.size, now=now)
    path = sampling.write_worksheet(drawn, args.out_dir)
    print(f"Week {drawn['week']} ({drawn['from']} to {drawn['to']}): {drawn['total']} conversations, {drawn['size']} sampled.")
    for name in sampling.CLASSES:
        print(f"  {name}: {drawn['counts'][name]} in the week, {drawn['sampled'][name]} sampled")
    for note in drawn["notes"]:
        print(f"Note: {note}")
    print(f"Worksheet: {path}")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return _export(args) if args.command == "export" else _sample(args)
    except transcripts.DatabaseMissing as error:
        print(f"No database to read: {error}", file=sys.stderr)
        return 2
    except sampling.WorksheetExists as error:
        print(str(error), file=sys.stderr)
        return 2
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
