"""Run the RR-27 drills and write one report: ``docs/drills/reports/<date>-<mode>.md`` (and ``.json``).

    python scripts/drills/run_all.py                 # the full drills (real servers on 127.0.0.1:4650-4699)
    python scripts/drills/run_all.py --fast          # the small versions the test suite runs (no server)
    python scripts/drills/run_all.py --only load,security --out /some/folder

Everything runs against throwaway databases in temporary folders, with the simulated assistant and no
API key; nothing is sent to any other host. The product code is not changed: a defect a drill finds is
written into the report with a repro and a suggested ticket title.

Exit code: 0 when the drills ran and every FAIL is a known product defect with a listed finding (the
defects are the drills' result, reported, not an error); 1 for a drill error: a check that failed with
no finding (the drill broke, or a new problem nobody has explained yet); 2 for a bad argument.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import _common as c  # noqa: E402

DRILLS = ("load", "failures", "idempotency", "restart", "security")
DEFAULT_OUT = c.ROOT / "docs" / "drills" / "reports"
_SEVERITY_ORDER = {name: index for index, name in enumerate(c.SEVERITIES)}
_RUPEES = re.compile(r"₹\s?[\d,]+")


def redact(text: str) -> str:
    """Keep sample premiums out of the report: they are synthetic, but a report needs no amounts."""
    return _RUPEES.sub("₹<amount>", text)


def run_drills(names: list[str], fast: bool) -> list[c.DrillResult]:
    results = []
    for name in names:
        module = c.load_drill(name)
        results.append(module.run(fast=fast))
    return results


def _commit() -> str:
    try:
        done = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=str(c.ROOT), capture_output=True, text=True,
                              timeout=10)
        dirty = subprocess.run(["git", "status", "--porcelain", "--", "app", "web"], cwd=str(c.ROOT),
                               capture_output=True, text=True, timeout=10)
        return done.stdout.strip() + (" (app/ or web/ changed locally)" if dirty.stdout.strip() else "")
    except Exception:
        return "unknown"


def unexplained(results: list[c.DrillResult]) -> list[str]:
    return [f"{r.name}/{check.check_id}" for r in results for check in r.checks
            if check.status == c.FAIL and not check.finding]


def render(results: list[c.DrillResult], fast: bool, started_at: datetime) -> str:
    findings = sorted((f for r in results for f in r.findings), key=lambda f: (_SEVERITY_ORDER[f.severity], f.finding_id))
    totals = {c.PASS: 0, c.FAIL: 0, c.SKIPPED: 0}
    for result in results:
        for key, value in result.counts().items():
            totals[key] += value
    lines = [
        f"# RR-27 drill report: {'fast' if fast else 'full'} run, {started_at:%Y-%m-%d}",
        "",
        "Load, failure and security drills against a throwaway server and database (RR-27, T-49). "
        "Everything is synthetic: made-up owners (\"Drill OwnerNNNNN\", phones +9100000001NN, example.com emails), the "
        "simulated assistant (no API key), the simulated channel and payment provider, and a throwaway signing "
        "secret and access code. Servers bind 127.0.0.1 on a port in 4650-4699, never 4300. No product code was "
        "changed by the drills; a defect is reported here with a repro, not fixed. Sample premiums are shown as "
        "`₹<amount>`.",
        "",
        f"* Commit: `{_commit()}`",
        f"* Started: {started_at:%Y-%m-%d %H:%M} (local time of the machine); mode: "
        f"{'fast (in-process, no server; what the test suite runs)' if fast else 'full'}",
        f"* Checks: {totals[c.PASS]} PASS, {totals[c.FAIL]} FAIL, {totals[c.SKIPPED]} SKIPPED; "
        f"findings: {len(findings)} ({', '.join(f'{sum(1 for f in findings if f.severity == s)} {s}' for s in c.SEVERITIES)})",
        f"* Defects found (each FAIL below names its finding): "
        f"{', '.join(sorted({ch.finding for r in results for ch in r.checks if ch.status == c.FAIL and ch.finding})) or 'none'}",
        f"* Drill errors (a FAIL with no finding): {', '.join(unexplained(results)) or 'none'}",
        "",
        "## Summary",
        "",
        c.markdown_table(["Drill", "PASS", "FAIL", "SKIPPED", "Seconds"],
                         [[r.title, *r.counts().values(), f"{r.seconds:.1f}"] for r in results]),
        "",
        "Every check, one line each:",
        "",
        c.markdown_table(["Check", "Title", "Status", "Finding"],
                         [[check.check_id, check.title, check.status, check.finding or ""]
                          for r in results for check in r.checks]),
        "",
        "## Findings",
        "",
        "Real defects and observations, most severe first. Each has a suggested ticket title and a repro; none is "
        "fixed here (RR-27 changes no product code).",
        "",
        c.render_findings(findings),
    ]
    for result in results:
        lines += [c.render_drill(result), ""]
    return redact("\n".join(lines).rstrip() + "\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--fast", action="store_true", help="the small versions (no real server)")
    parser.add_argument("--only", default="", help=f"comma-separated drills from {', '.join(DRILLS)}")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="folder for the report (default docs/drills/reports)")
    parser.add_argument("--no-write", action="store_true", help="print the report instead of writing it")
    args = parser.parse_args(argv)
    names = [name.strip() for name in args.only.split(",") if name.strip()] or list(DRILLS)
    unknown = [name for name in names if name not in DRILLS]
    if unknown:
        print(f"Unknown drill(s): {', '.join(unknown)}. Choose from {', '.join(DRILLS)}.", file=sys.stderr)
        return 2
    started_at = datetime.now()
    begun = time.perf_counter()
    results = run_drills(names, args.fast)
    report = render(results, args.fast, started_at)
    if args.no_write:
        print(report)
    else:
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        stem = f"{started_at:%Y-%m-%d}-{'fast' if args.fast else 'full'}"
        (out / f"{stem}.md").write_text(report, encoding="utf-8")
        data = {"started_at": started_at.isoformat(timespec="seconds"), "mode": "fast" if args.fast else "full",
                "commit": _commit(), "drills": [r.as_dict() for r in results]}
        (out / f"{stem}.json").write_text(redact(json.dumps(data, indent=2, ensure_ascii=False, default=str)) + "\n",
                                          encoding="utf-8")
        print(f"Wrote {out / (stem + '.md')} and .json ({time.perf_counter() - begun:.1f} s).")
    for result in results:
        print("  " + c.outcome_line(result))
    defects = sorted({f.finding_id for r in results for f in r.findings})
    print(f"Defects and observations found (reported, not an error): {', '.join(defects) or 'none'}")
    failed = unexplained(results)
    if failed:
        print(f"Drill errors (a FAIL with no finding): {', '.join(failed)}", file=sys.stderr)
    return c.exit_code(results)


if __name__ == "__main__":
    raise SystemExit(main())
