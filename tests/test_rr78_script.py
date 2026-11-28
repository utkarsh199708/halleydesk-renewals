"""RR-78 part 1: scripts/transcript_export.py, run as a separate process like staff would run it."""

from __future__ import annotations

import csv
import io
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from app import db
from app.config import ROOT

SCRIPT = ROOT / "scripts" / "transcript_export.py"


def add_message(conn: Any, renewal_id: int, at: str, direction: str, body: dict[str, Any], **extra: Any) -> int:
    row = {
        "renewal_id": renewal_id,
        "direction": direction,
        "kind": extra.pop("kind", "text"),
        "body": db.to_json(body),
        "answered_by": extra.pop("answered_by", "owner" if direction == "in" else "system"),
        "at": at,
        **extra,
    }
    names = ", ".join(row)
    marks = ", ".join("?" for _ in row)
    return int(conn.execute(f"INSERT INTO messages ({names}) VALUES ({marks})", list(row.values())).lastrowid)


def run(*args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    full_env = {**os.environ, **(env or {})}
    full_env.pop("ANTHROPIC_API_KEY", None)
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, env=full_env, cwd=ROOT, timeout=60)


def test_export_one_renewal_to_a_csv_file(conn: Any, make_renewal: Any, tmp_path: Path) -> None:
    rid = make_renewal()["id"]
    add_message(conn, rid, "2026-11-18T10:00:00+05:30", "in", {"text": "@SUM(1) ring +910000000101"})
    out = tmp_path / "rohan.csv"
    result = run("export", "--renewal", str(rid), "--format", "csv", "--out", str(out))
    assert result.returncode == 0, result.stderr
    rows = list(csv.DictReader(io.StringIO(out.read_text(encoding="utf-8"))))
    assert rows[0]["text"].startswith("'@SUM") and "+910000000101" not in out.read_text(encoding="utf-8")


def test_export_a_date_range_as_json_to_stdout(conn: Any, make_renewal: Any) -> None:
    rid = make_renewal()["id"]
    add_message(conn, rid, "2026-11-18T10:00:00+05:30", "in", {"text": "hello"})
    result = run("export", "--from", "2026-11-16", "--to", "2026-11-22")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["counts"] == {"conversations": 1, "messages": 1}


def test_the_weekly_sample_writes_a_worksheet_and_is_repeatable(conn: Any, make_renewal: Any, tmp_path: Path) -> None:
    for n in range(4):
        add_message(conn, make_renewal()["id"], f"2026-11-1{7 + n}T10:00:00+05:30", "in", {"text": f"question {n}"})
    args = ("sample", "--seed", "weekly", "--week", "2026-W47", "--size", "2")
    first = run(*args, "--out-dir", str(tmp_path / "a"))
    second = run(*args, "--out-dir", str(tmp_path / "b"))
    assert first.returncode == 0 and second.returncode == 0, first.stderr + second.stderr
    files_a, files_b = sorted((tmp_path / "a").iterdir()), sorted((tmp_path / "b").iterdir())
    assert [p.suffix for p in files_a] == [".json", ".md"]
    assert [p.read_bytes() for p in files_a] == [p.read_bytes() for p in files_b]


def test_the_default_week_follows_the_given_today(conn: Any, make_renewal: Any, tmp_path: Path) -> None:
    add_message(conn, make_renewal()["id"], "2026-11-18T10:00:00+05:30", "in", {"text": "q"})
    result = run("sample", "--seed", "w", "--today", "2026-11-25", "--out-dir", str(tmp_path))
    assert result.returncode == 0, result.stderr
    assert "2026-W47" in result.stdout and "standard: 1" in result.stdout


def test_a_missing_database_is_a_clear_error_and_creates_nothing(tmp_path: Path) -> None:
    missing = tmp_path / "nowhere" / "renewals.db"
    result = run("export", "--from", "2026-11-16", "--to", "2026-11-22", env={"RENEWALS_DB_PATH": str(missing)})
    assert result.returncode == 2 and "database" in result.stderr.lower()
    assert not missing.parent.exists()
