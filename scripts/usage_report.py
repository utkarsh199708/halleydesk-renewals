"""Monthly usage report and invoice for one tenant, written as JSON, plain text and CSV.

    python scripts/usage_report.py --month 2026-11 [--tenant demo] [--flat-fee 1.00] [--out DIR]

The flat fee comes from --flat-fee or RENEWALS_BILLING_FLAT_FEE_INR; without either a fake DEMO
placeholder is used and the invoice says so. The database is only read. Running it twice for
the same month and tenant writes identical files.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.billing import build_invoice, collect_usage, render_csv, render_text  # noqa: E402
from app.billing.config import flat_fee_paise  # noqa: E402
from app.billing.usage import check_month, check_tenant  # noqa: E402
from app import storage  # noqa: E402


def _dump(data: dict) -> str:
    return json.dumps(data, indent=2, sort_keys=True) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--month", required=True, help="YYYY-MM")
    parser.add_argument("--tenant", default="demo")
    parser.add_argument("--flat-fee", default=None, help="rupees per renewed case (default: environment, then DEMO placeholder)")
    parser.add_argument("--out", default="var/billing", help="output directory")
    args = parser.parse_args(argv)

    try:
        check_month(args.month)
        check_tenant(args.tenant)
        fee, demo = flat_fee_paise(args.flat_fee)
    except (ValueError, TypeError) as error:
        print(f"usage_report: {error}", file=sys.stderr)
        return 2
    try:  # RR-21: read the backend RENEWALS_DATABASE_URL selects, never a leftover SQLite file
        backend = storage.get_backend()
        conn = None if backend.name == "sqlite" else backend.connect_readonly()
    except storage.StorageError as error:
        print(f"usage_report: {error}", file=sys.stderr)
        return 1
    if conn is None:
        db_path = backend.path
        if not db_path.exists():
            print(f"No database at {db_path}", file=sys.stderr)
            return 1
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        usage = collect_usage(conn, args.tenant, args.month)
    finally:
        conn.close()
    invoice = build_invoice(usage, flat_fee_paise=fee, demo_fee=demo)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    number = invoice["invoice_number"]
    files = {
        f"usage-{args.tenant}-{args.month}.json": _dump(usage),
        f"invoice-{number}.json": _dump(invoice),
        f"invoice-{number}.txt": render_text(invoice),
        f"invoice-{number}.csv": render_csv(invoice),
    }
    for name, text in files.items():
        (out / name).write_text(text, encoding="utf-8")
    print(render_text(invoice), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
