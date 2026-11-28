"""The weekly dealer summary as CSV or plain text. Counts only: no owner names, no phone numbers."""

from __future__ import annotations

import csv
import io
from typing import Any

from app.dealer.credit import WEEK_COLUMNS

_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")
HEADER = ("dealer_code", "dealer_name", *WEEK_COLUMNS)


def _w(column: str) -> int:
    return max(8, len(column))


def csv_safe(value: Any) -> Any:
    """Defuse a spreadsheet formula (to_csv also quotes every text cell): text that starts with = + - @ tab or CR gets a leading apostrophe."""
    if isinstance(value, str) and value.startswith(_FORMULA_START):
        return "'" + value
    return value


def to_csv(summary: dict[str, Any]) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n", quoting=csv.QUOTE_NONNUMERIC)
    writer.writerow(HEADER)
    for row in summary["dealers"]:
        writer.writerow([csv_safe(row.get(name, "")) if row.get(name) is not None else "" for name in HEADER])
    return out.getvalue()


def to_text(summary: dict[str, Any]) -> str:
    lines = [f"Weekly dealer summary, {summary['week_start']} to {summary['week_end']} (sample data)", ""]
    width = max([len(str(r["dealer_code"])) for r in summary["dealers"]] + [6])
    lines.append(f"{'Dealer':<{width}}  " + "  ".join(f"{c:>{_w(c)}}" for c in WEEK_COLUMNS))
    for row in summary["dealers"]:
        lines.append(f"{str(row['dealer_code']):<{width}}  " + "  ".join(f"{row[c]:>{_w(c)}}" for c in WEEK_COLUMNS))
    return "\n".join(lines) + "\n"
