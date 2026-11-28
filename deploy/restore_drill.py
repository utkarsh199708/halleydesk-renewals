"""Litestream restore drill (RR-98). Standard library only.

Restores the latest replica into a NEW file, then proves it is usable: PRAGMA integrity_check, a row count per --table, and
optionally an exact --expect-rows. It never touches the live database and refuses to overwrite an existing output file.

    python3 deploy/restore_drill.py --output /var/tmp/drill/restored.db --table renewals [--expect-rows N | TABLE=N]
        [--litestream-bin "COMMAND WORDS"] [--container-output PATH_IN_CONTAINER] [--config /etc/litestream.yml]
    At least one --table is required. On the VM there is no host litestream: the command is docker compose run (see the ADR).

Exit 0 pass, 1 fail, 2 refused (output exists) or bad usage (argparse message on stderr). Needs the same env names as the replica (see env.template); holds no secret.
"""
from __future__ import annotations

import argparse
import os
import re
import shlex
import sqlite3
import subprocess
import sys
from pathlib import Path


def split_command(text: str) -> list[str]:
    """One command string into words; dash-prefixed words are fine ('docker compose run --rm ...')."""
    if os.name == "nt":
        return [w[1:-1] if len(w) > 1 and w[0] == w[-1] == '"' else w for w in shlex.split(text, posix=False)]
    return shlex.split(text)


def restore(binary: list[str], config: str, db_path: str, output: Path, container_output: str | None = None) -> tuple[bool, str]:
    cmd = [*binary, "restore", "-config", config, "-o", container_output or str(output), db_path]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=900)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f"restore did not run: {type(exc).__name__}"
    if proc.returncode != 0 or not output.exists():
        tail = "\n".join((proc.stderr or proc.stdout or "").strip().splitlines()[-5:])
        return False, f"restore failed (exit {proc.returncode})" + (f"\n{tail}" if tail else "")
    return True, "restored"


def verify(output: Path, tables: list[str], expect: dict[str, int]) -> list[str]:
    """Problems found; empty means the restored copy passed."""
    problems: list[str] = []
    try:
        con = sqlite3.connect(f"{output.resolve().as_uri()}?mode=ro", uri=True)
        try:
            result = con.execute("PRAGMA integrity_check").fetchone()[0]
            print(f"integrity_check: {result}")
            if result != "ok":
                problems.append("integrity_check not ok")
            present = {row[0] for row in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            for table in tables:
                if table not in present:
                    problems.append(f"table {table!r} is missing from the restored file")
                    continue
                if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", table):
                    problems.append(f"bad table name {table!r}")
                    continue
                count = con.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
                print(f"{table}: {count} rows")
                if table in expect and count != expect[table]:
                    problems.append(f"{table}: expected {expect[table]} rows, found {count}")
        finally:
            con.close()
    except sqlite3.Error as exc:
        problems.append(f"cannot read restored file: {type(exc).__name__}")
    return problems


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--output", required=True, help="new file to restore into; must not exist")
    p.add_argument("--table", action="append", default=[], help="table that must exist; its rows are counted (repeatable, at least one)")
    p.add_argument("--container-output", help="the same file as --output, as the litestream command sees it (docker compose run with a mounted dir)")
    p.add_argument("--expect-rows", action="append", default=[], metavar="N|TABLE=N",
                   help="exact row count: TABLE=N (repeatable), or a bare N when there is exactly one --table")
    p.add_argument("--config", default="/etc/litestream.yml")
    p.add_argument("--db-path", default="/home/renewals/var/renewals.db", help="the database path named in the config")
    p.add_argument("--litestream-bin", default="litestream",
                   help="the litestream command as ONE quoted string, e.g. \"docker compose --env-file /etc/renewals/env run --rm litestream\"")
    a = p.parse_args(argv)
    if not a.table:
        p.error("give at least one --table; an empty file would otherwise pass")
    expect: dict[str, int] = {}
    for item in a.expect_rows:
        name, sep, number = item.rpartition("=")
        if not sep and len(a.table) != 1:
            p.error("a bare --expect-rows N needs exactly one --table; use TABLE=N for several")
        if not (number.isascii() and number.isdigit()):
            p.error(f"--expect-rows needs a whole number (digits 0-9), got {item!r}")
        target = name if sep else a.table[0]
        if target not in a.table:
            p.error(f"--expect-rows names {target!r}, which is not one of the --table values {a.table}; the check would not run")
        expect[target] = int(number)
    out = Path(a.output)
    if out.exists():
        print(f"REFUSED: {out} already exists; choose a new path.")
        return 2
    ok, msg = restore(split_command(a.litestream_bin), a.config, a.db_path, out, a.container_output)
    print(msg)
    problems = verify(out, a.table, expect) if ok else [msg]
    for item in problems:
        print(f"FAIL: {item}")
    if not problems:
        print("PASS: restored copy is intact")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
