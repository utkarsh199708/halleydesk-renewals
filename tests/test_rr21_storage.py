"""RR-21: the storage backend is chosen by one environment variable; SQLite stays the default.

With ``RENEWALS_DATABASE_URL`` unset, ``app.db.connect()`` is exactly today's SQLite connection: same file,
same tables, nothing new created (the outbox and the migration ledger only appear when something asks for them).
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from app import db, storage
from app.config import get_settings
from app.storage import sqlite as sqlite_backend


def _tables(conn) -> set[str]:
    return {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def test_unset_url_keeps_the_sqlite_file_and_creates_nothing_new() -> None:
    assert storage.database_url() is None
    backend = storage.get_backend()
    assert backend.name == "sqlite" and backend.paramstyle == "qmark"
    assert backend.path == get_settings().db_path
    conn = db.connect()
    try:
        assert isinstance(conn, sqlite3.Connection)
        assert _tables(conn) == set(db.TABLES)  # no outbox, no schema_migrations by default
    finally:
        conn.close()


def test_blank_url_counts_as_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(storage.DATABASE_URL_ENV, "   ")
    assert storage.database_url() is None
    assert storage.get_backend().name == "sqlite"


def test_sqlite_url_selects_that_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    target = tmp_path / "other" / "chosen.db"
    monkeypatch.setenv(storage.DATABASE_URL_ENV, f"sqlite:///{target}")
    backend = storage.get_backend()
    assert backend.name == "sqlite" and backend.path == target
    conn = db.connect()  # the hook in app.db delegates to the chosen backend
    try:
        assert isinstance(conn, sqlite3.Connection)
        assert _tables(conn) >= set(db.TABLES)
    finally:
        conn.close()
    assert target.exists()
    assert not get_settings().db_path.exists()  # the default file was not touched


def test_relative_sqlite_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(storage.DATABASE_URL_ENV, "sqlite:///var/x.db")
    assert storage.get_backend().path == Path("var/x.db")


def test_explicit_path_still_wins_over_the_url(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv(storage.DATABASE_URL_ENV, "postgresql://localhost/never_used")
    conn = db.connect(tmp_path / "explicit.db")
    try:
        assert isinstance(conn, sqlite3.Connection)
    finally:
        conn.close()


@pytest.mark.parametrize("url", ["postgresql://localhost/rr21", "postgres://localhost/rr21",
                                 "postgresql+psycopg://localhost/rr21"])
def test_postgres_urls_select_the_postgres_backend(url: str) -> None:
    backend = storage.backend_for_url(url)
    assert backend.name == "postgresql" and backend.paramstyle == "format"
    assert backend.skip_locked is True
    assert backend.url.startswith("postgresql://")


def test_unknown_scheme_is_refused_without_echoing_the_url() -> None:
    with pytest.raises(storage.StorageError) as caught:
        storage.backend_for_url("mysql://someone:hunter2@localhost/db")
    assert "hunter2" not in str(caught.value) and "mysql" in str(caught.value)


def test_redact_hides_the_password_only() -> None:
    assert storage.redact("postgresql://app:s3cret@localhost:5432/renewals") == "postgresql://app:***@localhost:5432/renewals"
    assert storage.redact("postgresql://localhost/renewals") == "postgresql://localhost/renewals"
    assert "s3cret" not in storage.redact("postgresql://localhost/renewals?password=s3cret")
    assert storage.redact("sqlite:///var/renewals.db") == "sqlite:///var/renewals.db"


def test_missing_driver_gives_a_clear_message(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.storage import postgres

    def no_driver():
        raise ImportError("No module named 'psycopg'")

    monkeypatch.setattr(postgres, "_import_driver", no_driver)
    backend = storage.backend_for_url("postgresql://localhost/rr21")
    with pytest.raises(storage.StorageError) as caught:
        backend.connect()
    assert "psycopg" in str(caught.value) and "optional" in str(caught.value).lower()


def test_sqlite_backend_connect_is_todays_connect(tmp_path: Path) -> None:
    backend = sqlite_backend.SqliteBackend(tmp_path / "a.db")
    conn = backend.connect()
    try:
        assert conn.row_factory is sqlite3.Row
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert backend.in_transaction(conn) is False
        with storage.transaction(conn):
            assert backend.in_transaction(conn) is True
    finally:
        conn.close()


def test_describe_names_backend_and_redacted_target(monkeypatch: pytest.MonkeyPatch) -> None:
    assert storage.get_backend().describe().startswith("sqlite ")
    monkeypatch.setenv(storage.DATABASE_URL_ENV, "postgresql://app:pw@localhost/renewals")
    text = storage.get_backend().describe()
    assert text.startswith("postgresql ") and "pw@" not in text
