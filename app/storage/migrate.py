"""Numbered SQL migrations and an idempotent runner (RR-21).

Files live in ``migrations/`` at the project root and are named ``NNNN_snake_name.sql`` (four digits, then
lower-case letters, digits and underscores). They are written in the SQLite dialect; on PostgreSQL every
statement goes through ``app.storage.dialect`` like any other.

``migrate(conn)``:

1. creates ``schema_migrations`` (version, name, checksum, applied_at) when it is missing;
2. in ONE transaction, holding the backend's migration lock (SQLite: BEGIN IMMEDIATE; PostgreSQL: an advisory
   lock), adds whatever the base schema in ``app.db.SCHEMA`` lacks (every statement there is IF NOT EXISTS, so
   a table another branch appends to ``app.db.TABLES`` also reaches an existing PostgreSQL database), then
   applies each numbered migration not yet recorded, in order, and records it;
3. refuses to go on when a migration already applied has been edited since (its checksum changed): write a new
   numbered file instead. A migration that fails undoes the whole run.

Running it again does nothing. Two runners at once apply each migration once: the second waits for the lock
and then finds everything recorded.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app import clock, db
from app.config import ROOT
from app.storage import dialect

MIGRATIONS_DIR = ROOT / "migrations"
NAME = re.compile(r"^(\d{4})_([a-z0-9_]+)\.sql$")

LEDGER = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version    TEXT PRIMARY KEY,
    name       TEXT NOT NULL,
    checksum   TEXT NOT NULL,
    applied_at TEXT NOT NULL
)
"""


class MigrationError(RuntimeError):
    """A migration file is misnamed, numbered twice, edited after it was applied, or failed to apply."""


@dataclass(frozen=True)
class Migration:
    version: str
    name: str
    path: Path
    sql: str
    checksum: str

    @property
    def label(self) -> str:
        return f"{self.version}_{self.name}"


@dataclass
class MigrateResult:
    applied: list[Migration] = field(default_factory=list)
    already: list[Migration] = field(default_factory=list)
    pending: list[Migration] = field(default_factory=list)


def discover(directory: str | Path | None = None) -> list[Migration]:
    """The migrations in the folder, by number. Files that are not ``.sql`` are ignored (a README may sit there)."""
    folder = Path(directory) if directory is not None else MIGRATIONS_DIR
    if not folder.is_dir():
        raise MigrationError(f"The migrations folder {folder} is missing.")
    found: dict[str, Migration] = {}
    for path in sorted(folder.iterdir()):
        if not path.is_file() or path.suffix.lower() != ".sql":
            continue
        match = NAME.match(path.name)
        if match is None:
            raise MigrationError(f"{path.name}: a migration file name is NNNN_snake_name.sql.")
        version, name = match.groups()
        if version in found:
            raise MigrationError(f"Migration number {version} is used twice ({found[version].path.name}, {path.name}).")
        text = path.read_text(encoding="utf-8")
        found[version] = Migration(version, name, path, text, hashlib.sha256(text.encode("utf-8")).hexdigest())
    return [found[version] for version in sorted(found)]


def _ledger(conn: Any) -> dict[str, dict[str, Any]]:
    present = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
                           ("schema_migrations",)).fetchone()
    if present is None:
        return {}
    rows = conn.execute("SELECT version, name, checksum, applied_at FROM schema_migrations").fetchall()
    return {row["version"]: dict(row) for row in rows}


def status(conn: Any, *, directory: str | Path | None = None) -> MigrateResult:
    """What is applied and what is pending, without changing anything."""
    done = _ledger(conn)
    result = MigrateResult()
    for migration in discover(directory):
        (result.already if migration.version in done else result.pending).append(migration)
    return result


def _backend_for(conn: Any) -> Any:
    from app.storage.postgres import PgConnection, PostgresBackend
    from app.storage.sqlite import SqliteBackend

    if isinstance(conn, PgConnection):
        return PostgresBackend("postgresql://")  # only its lock is used
    return SqliteBackend(None)


def migrate(conn: Any, *, backend: Any = None, directory: str | Path | None = None,
            base_schema: bool = True) -> MigrateResult:
    """Bring the database up to date. Safe to run again and from two places at once. See the module notes."""
    migrations = discover(directory)
    backend = backend if backend is not None else _backend_for(conn)
    result = MigrateResult()
    with db.transaction(conn):
        backend.lock_for_migrations(conn)
        conn.execute(LEDGER)
        if base_schema:
            db.init_schema(conn)
        done = _ledger(conn)
        for migration in migrations:
            recorded = done.get(migration.version)
            if recorded is not None:
                if recorded["checksum"] != migration.checksum:
                    raise MigrationError(
                        f"Migration {migration.label} was changed after it was applied. "
                        "Put the change in a new numbered file instead.")
                result.already.append(migration)
                continue
            try:
                for statement in dialect.split_statements(migration.sql):
                    conn.execute(statement)
            except Exception as error:
                raise MigrationError(f"Migration {migration.label} failed: {error}") from error
            conn.execute("INSERT INTO schema_migrations (version, name, checksum, applied_at) VALUES (?, ?, ?, ?)",
                         (migration.version, migration.name, migration.checksum, clock.iso()))
            result.applied.append(migration)
    return result
