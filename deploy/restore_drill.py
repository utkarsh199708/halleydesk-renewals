"""Litestream restore drill (RR-98). Standard library only.

Restores the latest replica into a NEW file, then proves it is usable: PRAGMA integrity_check, a row count per --table, and
optionally an exact --expect-rows. It never touches the live database and refuses to overwrite an existing output file.

    python deploy/restore_drill.py --output /tmp/drill/restored.db --table renewals [--expect-rows N]
        [--config deploy/litestream.yml] [--litestream-bin litestream]

Exit 0 pass, 1 fail, 2 refused (output exists). Needs the same env names as the replica (see env.template); holds no secret.
"""
from __future__ import annotations

import argparse
import re
import sqlite3
import subprocess
import sys
from pathlib import Path


def restore(binary: list[str], config: str, db_path: str, output: Path) -> tuple[bool, str]:
    cmd = [*binary, "restore", "-config", config, "-o", str(output), db_path]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f"restore did not run: {type(exc).__name__}"
    if proc.returncode != 0 or not output.exists():
        return False, f"restore failed (exit {proc.returncode})"
    return True, "restored"


def verify(output: Path, tables: list[str], expect_rows: int | None) -> list[str]:
    """Problems found; empty means the restored copy passed."""
    problems: list[str] = []
    try:
        con = sqlite3.connect(f"{output.resolve().as_uri()}?mode=ro", uri=True)
        try:
            result = con.execute("PRAGMA integrity_check").fetchone()[0]
            print(f"integrity_check: {result}")
            if result != "ok":
                problems.append("integrity_check not ok")
            for table in tables:
                if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", table):
                    problems.append(f"bad table name {table!r}")
                    continue
                count = con.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
                print(f"{table}: {count} rows")
                if expect_rows is not None and count != expect_rows:
                    problems.append(f"{table}: expected {expect_rows} rows, found {count}")
        finally:
            con.close()
    except sqlite3.Error as exc:
        problems.append(f"cannot read restored file: {type(exc).__name__}")
    return problems


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--output", required=True, help="new file to restore into; must not exist")
    p.add_argument("--table", action="append", default=[], help="table to count (repeatable)")
    p.add_argument("--expect-rows", type=int)
    p.add_argument("--config", default="/etc/litestream.yml")
    p.add_argument("--db-path", default="/home/renewals/var/renewals.db", help="the database path named in the config")
    p.add_argument("--litestream-bin", nargs="+", default=["litestream"],
                   help="the litestream command; several words allowed, e.g. a Python interpreter and a stand-in script")
    a = p.parse_args(argv)
    out = Path(a.output)
    if out.exists():
        print(f"REFUSED: {out} already exists; choose a new path.")
        return 2
    ok, msg = restore(a.litestream_bin, a.config, a.db_path, out)
    print(msg)
    problems = verify(out, a.table, a.expect_rows) if ok else [msg]
    for item in problems:
        print(f"FAIL: {item}")
    if not problems:
        print("PASS: restored copy is intact")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
