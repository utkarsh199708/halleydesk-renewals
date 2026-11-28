"""RR-21 gate round 3: the review/audit readers follow RENEWALS_DATABASE_URL and never read a stale SQLite file.

``app.review.transcripts.open_readonly()`` (the weekly verification sample, the transcript export) and
``scripts/usage_report.py`` opened ``RENEWALS_DB_PATH`` with sqlite3 directly. With another backend selected they
silently reported a leftover file (or failed with a 500). They now read the selected backend, read-only.
"""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from app import db, storage
from app.config import ROOT, get_settings
from app.review import transcripts


def _book_with(path: Path, make, count: int) -> None:
    """A SQLite file at ``path`` holding ``count`` renewals (made through the conftest helper's shape)."""
    conn = db.connect(path)
    try:
        for n in range(count):
            make(conn, n)
    finally:
        conn.close()


@pytest.fixture
def add_renewal(renewal_record):
    from app.models import RenewalDue

    def add(conn, n: int) -> None:
        record = renewal_record(renewal_id=f"V2-RNW-{n + 1:06d}")
        validated = RenewalDue.model_validate(record)
        conn.execute(
            "INSERT INTO renewals (v2_renewal_id, record, expiry_date, owner_name, owner_first_name, mobile,"
            " dealer_code) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (validated.renewal_id, db.to_json(validated.to_record()), validated.policy.expiry_date.isoformat(),
             validated.customer.full_name, validated.customer.first_name, validated.customer.mobile_e164,
             validated.dealer.dealer_code),
        )

    return add


def _count(conn) -> int:
    return int(conn.execute("SELECT COUNT(*) FROM renewals").fetchone()[0])


def test_default_still_reads_the_sqlite_file_read_only(add_renewal) -> None:
    _book_with(get_settings().db_path, add_renewal, 2)
    with transcripts.open_readonly() as conn:
        assert _count(conn) == 2
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("DELETE FROM renewals")


def test_a_sqlite_url_is_read_not_the_leftover_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
                                                    add_renewal) -> None:
    _book_with(get_settings().db_path, add_renewal, 1)  # the stale file a deployment leaves behind
    chosen = tmp_path / "chosen" / "renewals.db"
    _book_with(chosen, add_renewal, 3)
    monkeypatch.setenv(storage.DATABASE_URL_ENV, f"sqlite:///{chosen}")
    with transcripts.open_readonly() as conn:
        assert _count(conn) == 3


def test_another_backend_is_read_read_only_and_the_file_never_opened(monkeypatch: pytest.MonkeyPatch,
                                                                    tmp_path: Path, add_renewal) -> None:
    stale = get_settings().db_path
    _book_with(stale, add_renewal, 1)
    shim_file = tmp_path / "shim.db"
    _book_with(shim_file, add_renewal, 4)
    opened: list[str] = []

    class ShimBackend:
        """Stands in for PostgreSQL: any backend that is not SQLite."""

        name = "postgresql"

        def connect_readonly(self):
            opened.append("shim")
            return sqlite3.connect(f"{shim_file.resolve().as_uri()}?mode=ro", uri=True)

    real_connect = sqlite3.connect

    def watching(target, *args, **kwargs):
        assert str(stale.resolve()) not in str(target) and str(stale) not in str(target), "the stale file was read"
        return real_connect(target, *args, **kwargs)

    monkeypatch.setenv(storage.DATABASE_URL_ENV, "postgresql://localhost/shim")
    monkeypatch.setattr(storage, "get_backend", lambda env=None: ShimBackend())
    monkeypatch.setattr(sqlite3, "connect", watching)
    with transcripts.open_readonly() as conn:
        assert _count(conn) == 4
    assert opened == ["shim"]


def test_an_unreachable_backend_is_database_missing_not_the_stale_file(monkeypatch: pytest.MonkeyPatch,
                                                                       add_renewal) -> None:
    _book_with(get_settings().db_path, add_renewal, 1)
    monkeypatch.setenv(storage.DATABASE_URL_ENV, "postgresql://gate:pa/ss@localhost:1/nope")
    with pytest.raises(transcripts.DatabaseMissing) as caught:
        with transcripts.open_readonly():
            pass
    assert "pa/ss" not in str(caught.value)


def test_an_explicit_path_is_still_that_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, add_renewal) -> None:
    target = tmp_path / "explicit.db"
    _book_with(target, add_renewal, 2)
    monkeypatch.setenv(storage.DATABASE_URL_ENV, "postgresql://localhost:1/never")
    with transcripts.open_readonly(target) as conn:
        assert _count(conn) == 2


# ---------------------------------------------------------------- scripts/usage_report.py


def _usage(env_extra: dict[str, str], out: Path) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
    env.update(env_extra)
    return subprocess.run([sys.executable, str(ROOT / "scripts" / "usage_report.py"), "--month", "2026-11",
                           "--tenant", "demo", "--out", str(out)], cwd=ROOT, env=env, capture_output=True,
                          text=True, timeout=60)


def test_usage_report_reads_the_sqlite_url_not_the_leftover_path(tmp_path: Path) -> None:
    stale = tmp_path / "stale" / "renewals.db"  # RENEWALS_DB_PATH with no file: the old code stops here
    done = _usage({"RENEWALS_DB_PATH": str(stale), "RENEWALS_DATABASE_URL": f"sqlite:///{tmp_path / 'chosen.db'}"},
                  tmp_path / "out")
    assert "No database at" in done.stderr and str(tmp_path / "chosen.db") in done.stderr  # names the URL's file
    db.connect(tmp_path / "chosen.db").close()
    done = _usage({"RENEWALS_DB_PATH": str(stale), "RENEWALS_DATABASE_URL": f"sqlite:///{tmp_path / 'chosen.db'}"},
                  tmp_path / "out")
    assert done.returncode == 0, done.stderr
    assert not stale.exists()


def test_usage_report_never_bills_from_a_stale_file_when_another_backend_is_chosen(tmp_path: Path) -> None:
    stale = tmp_path / "var" / "renewals.db"
    db.connect(stale).close()
    done = _usage({"RENEWALS_DB_PATH": str(stale),
                   "RENEWALS_DATABASE_URL": "postgresql://gate:pa/ss@localhost:1/nope"}, tmp_path / "out")
    assert done.returncode != 0
    assert "pa/ss" not in done.stdout + done.stderr
    assert not (tmp_path / "out").exists() or not any((tmp_path / "out").iterdir())
