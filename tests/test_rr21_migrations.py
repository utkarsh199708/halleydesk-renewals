"""RR-21: numbered SQL migrations and an idempotent runner (``app.storage.migrate``, ``scripts/migrate.py``)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from app import db, storage
from app.config import ROOT
from app.storage import migrate


def _tables(conn) -> set[str]:
    return {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def test_the_shipped_migrations_are_numbered_and_found() -> None:
    found = migrate.discover()
    assert found, "migrations/ holds at least the outbox migration"
    versions = [m.version for m in found]
    assert versions == sorted(versions) and len(set(versions)) == len(versions)
    assert found[0].version == "0001" and found[0].name == "outbox"
    assert all(len(m.checksum) == 64 for m in found)


def test_running_twice_applies_once(conn) -> None:
    first = migrate.migrate(conn)
    assert [m.version for m in first.applied] == [m.version for m in migrate.discover()]
    assert {"outbox", "schema_migrations"} <= _tables(conn)
    second = migrate.migrate(conn)
    assert second.applied == [] and [m.version for m in second.already] == [m.version for m in first.applied]
    rows = conn.execute("SELECT version, name, checksum FROM schema_migrations ORDER BY version").fetchall()
    assert [(r["version"], r["name"]) for r in rows] == [(m.version, m.name) for m in migrate.discover()]


def test_base_schema_is_added_on_an_empty_file(tmp_path: Path) -> None:
    backend = storage.sqlite.SqliteBackend(tmp_path / "empty.db")
    raw = __import__("sqlite3").connect(str(tmp_path / "empty.db"), isolation_level=None)
    raw.close()
    conn = backend.connect()
    try:
        migrate.migrate(conn)
        assert set(db.TABLES) | {"outbox", "schema_migrations"} <= _tables(conn)
    finally:
        conn.close()


def test_status_lists_pending_then_nothing(conn) -> None:
    before = migrate.status(conn)
    assert [m.version for m in before.pending] == [m.version for m in migrate.discover()] and before.already == []
    migrate.migrate(conn)
    after = migrate.status(conn)
    assert after.pending == [] and len(after.already) == len(migrate.discover())


def test_a_changed_applied_migration_is_refused(conn, tmp_path: Path) -> None:
    folder = tmp_path / "migrations"
    folder.mkdir()
    (folder / "0001_demo.sql").write_text("CREATE TABLE IF NOT EXISTS demo_a (id INTEGER PRIMARY KEY);\n")
    migrate.migrate(conn, directory=folder)
    (folder / "0001_demo.sql").write_text("CREATE TABLE IF NOT EXISTS demo_b (id INTEGER PRIMARY KEY);\n")
    with pytest.raises(migrate.MigrationError, match="0001.*changed"):
        migrate.migrate(conn, directory=folder)
    assert "demo_b" not in _tables(conn)


def test_a_failing_migration_leaves_nothing_behind(conn, tmp_path: Path) -> None:
    folder = tmp_path / "migrations"
    folder.mkdir()
    (folder / "0001_good.sql").write_text("CREATE TABLE IF NOT EXISTS demo_good (id INTEGER PRIMARY KEY);")
    (folder / "0002_bad.sql").write_text("CREATE TABLE demo_half (id INTEGER PRIMARY KEY);\nSELECT * FROM no_such_table;")
    with pytest.raises(migrate.MigrationError, match="0002"):
        migrate.migrate(conn, directory=folder)
    tables = _tables(conn)
    assert "demo_good" not in tables and "demo_half" not in tables  # one transaction: all or nothing
    assert "schema_migrations" not in tables or conn.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] == 0


@pytest.mark.parametrize("name", ["1_x.sql", "0001-x.sql", "0001_X.sql"])
def test_badly_named_sql_files_are_refused(tmp_path: Path, name: str) -> None:
    (tmp_path / name).write_text("SELECT 1;")
    with pytest.raises(migrate.MigrationError, match="name"):
        migrate.discover(tmp_path)


def test_duplicate_numbers_are_refused(tmp_path: Path) -> None:
    (tmp_path / "0001_a.sql").write_text("SELECT 1;")
    (tmp_path / "0001_b.sql").write_text("SELECT 1;")
    with pytest.raises(migrate.MigrationError, match="0001"):
        migrate.discover(tmp_path)


def test_other_files_in_the_folder_are_ignored(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text("notes")
    (tmp_path / "0001_a.sql").write_text("SELECT 1;")
    assert [m.name for m in migrate.discover(tmp_path)] == ["a"]


def _run_script(*args: str, env_extra: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if not k.startswith("RENEWALS_") and k != "ANTHROPIC_API_KEY"}
    env.update(env_extra or {})
    return subprocess.run([sys.executable, str(ROOT / "scripts" / "migrate.py"), *args], cwd=ROOT, env=env,
                          capture_output=True, text=True, timeout=60)


def test_the_script_is_idempotent_on_a_sqlite_file(tmp_path: Path) -> None:
    target = tmp_path / "var" / "renewals.db"
    first = _run_script("--sqlite", str(target))
    assert first.returncode == 0, first.stderr
    assert "applied 0001_outbox" in first.stdout
    second = _run_script("--sqlite", str(target))
    assert second.returncode == 0, second.stderr
    assert "nothing to apply" in second.stdout
    status = _run_script("--sqlite", str(target), "--status")
    assert status.returncode == 0 and "0001_outbox: applied" in status.stdout


def test_the_script_reads_the_url_from_the_environment(tmp_path: Path) -> None:
    target = tmp_path / "chosen.db"
    done = _run_script(env_extra={"RENEWALS_DATABASE_URL": f"sqlite:///{target}"})
    assert done.returncode == 0, done.stderr
    assert target.exists() and "sqlite" in done.stdout


def test_the_script_never_prints_a_password() -> None:
    done = _run_script("--status", env_extra={"RENEWALS_DATABASE_URL": "postgresql://app:pw-not-real@localhost:1/x"})
    assert "pw-not-real" not in done.stdout + done.stderr
    assert done.returncode != 0  # nothing listens there (or the driver is not installed): a clear failure


def test_the_script_takes_no_url_argument() -> None:
    done = _run_script("--database-url", "postgresql://localhost/x")
    assert done.returncode != 0  # connection strings come from the environment only


def test_the_script_hides_a_password_with_a_slash() -> None:
    done = _run_script("--status", env_extra={"RENEWALS_DATABASE_URL": "postgresql://gate:pa/ss@localhost:1/nope"})
    assert "pa/ss" not in done.stdout + done.stderr
    assert done.returncode != 0
