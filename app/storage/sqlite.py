"""The SQLite backend (RR-21): today's behaviour, unchanged. ``connect()`` is ``app.db.connect(path)``."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from app import db
from app.config import get_settings


class SqliteBackend:
    """One SQLite file. ``path`` None means RENEWALS_DB_PATH, read when a connection is opened."""

    name = "sqlite"
    paramstyle = "qmark"
    skip_locked = False  # BEGIN IMMEDIATE takes the one write lock: claims are serialised anyway

    def __init__(self, path: str | Path | None) -> None:
        self._path = Path(path) if path is not None else None

    @property
    def path(self) -> Path:
        return self._path if self._path is not None else get_settings().db_path

    @property
    def identity(self) -> str:
        return f"sqlite:///{self.path.resolve()}"

    def describe(self) -> str:
        return f"{self.name} {self.path}"

    def connect(self, *, migrate_on_connect: bool = False) -> sqlite3.Connection:
        """Today's connection (WAL, busy timeout, foreign keys, the nine tables). Migrations only on request."""
        conn = db.connect(self.path)
        if migrate_on_connect:
            from app.storage import migrate

            migrate.migrate(conn, backend=self)
        return conn

    def in_transaction(self, conn: Any) -> bool:
        return bool(conn.in_transaction)

    def lock_for_migrations(self, conn: Any) -> None:
        """Nothing more: the runner's BEGIN IMMEDIATE already holds the one write lock."""
