"""The optional PostgreSQL backend (RR-21), behind the sqlite3 interface the app already uses.

``PgConnection`` wraps a psycopg connection so that every building block that takes ``conn`` keeps working unchanged:

* ``execute(sql, params)`` takes SQLite SQL with ``?`` placeholders (rewritten by ``app.storage.dialect``);
* rows are read by column name (any case) or position, and ``dict(row)`` works, like ``sqlite3.Row``;
* ``cursor.lastrowid`` is filled from ``RETURNING id`` for tables that have an ``id`` column;
* ``in_transaction``, ``executescript`` and ``db.transaction`` (BEGIN / COMMIT / ROLLBACK, savepoints) behave alike;
* driver errors are raised as ``sqlite3.IntegrityError`` / ``sqlite3.OperationalError`` / ..., so the app's
  ``except sqlite3.IntegrityError`` still catches a duplicate key;
* ``BEGIN IMMEDIATE`` (what ``db.transaction`` sends) takes one app-wide advisory lock, so write transactions run
  one at a time as on SQLite: the check-then-write paths (reminder cap, one-minute gap, state changes) rely on it;
* inside a transaction each statement runs in its own savepoint: on PostgreSQL an error aborts the whole
  transaction, on SQLite it does not, and code that catches an error and goes on relies on SQLite's behaviour.

Values: ``True``/``False`` are sent as 1/0, ``date``/``datetime`` as ISO text (the columns are TEXT, as on
SQLite); a ``Decimal`` read back (``SUM`` of integers) is given as ``int`` when whole, else ``float``.

The driver (psycopg 3) is an optional extra: ``pip install '.[postgres]'``. It is imported only when a
PostgreSQL URL is selected. The connection string comes from the environment only and is never logged
unredacted.
"""

from __future__ import annotations

import itertools
import re
import sqlite3
import threading
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Iterable, Iterator, Sequence

from app.storage import dialect

IDLE = 0  # psycopg's TransactionStatus.IDLE
_CONTROL = ("BEGIN", "COMMIT", "END", "ROLLBACK", "SAVEPOINT", "RELEASE")
_savepoints = itertools.count(1)
BUSY_TIMEOUT_MS = 5000  # as app.db.BUSY_TIMEOUT_MS: how long a writer waits for the write lock
_DELETE_ALL = re.compile(r'^\s*DELETE\s+FROM\s+"?(\w+)"?\s*$', re.IGNORECASE)
_ROLLBACK_TO = re.compile(r"^\s*ROLLBACK\s+(?:WORK\s+|TRANSACTION\s+)?TO\b", re.IGNORECASE)

_ready: set[str] = set()
_ready_lock = threading.Lock()


def forget_ready() -> None:
    """Forget which databases were migrated in this process (tests that make a fresh schema call this)."""
    with _ready_lock:
        _ready.clear()


def _import_driver() -> Any:
    import psycopg  # the optional extra

    return psycopg


# --------------------------------------------------------------------------- rows and values


def _value(value: Any) -> Any:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, memoryview):
        return value.tobytes()
    return value


def _param(value: Any) -> Any:
    """A parameter as sqlite3 would store it in a TEXT/INTEGER column."""
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, datetime):
        return value.isoformat(" ")
    if isinstance(value, date):
        return value.isoformat()
    return value


def _params(params: Any) -> tuple[Any, ...]:
    if params is None:
        return ()
    if isinstance(params, dict):
        raise sqlite3.ProgrammingError("Named parameters are not supported by the PostgreSQL shim; use '?'.")
    return tuple(_param(value) for value in params)


class Row:
    """A row readable like ``sqlite3.Row``: by position, by column name (any case), and as ``dict(row)``."""

    __slots__ = ("_keys", "_values", "_lower")

    def __init__(self, keys: Sequence[str], values: Sequence[Any]) -> None:
        self._keys = list(keys)
        self._values = tuple(_value(value) for value in values)
        self._lower = {key.lower(): index for index, key in reversed(list(enumerate(self._keys)))}

    def keys(self) -> list[str]:
        return list(self._keys)

    def __getitem__(self, key: int | slice | str) -> Any:
        if isinstance(key, str):
            index = self._lower.get(key.lower())
            if index is None:
                raise IndexError("No item with that key")
            return self._values[index]
        return self._values[key]

    def __iter__(self) -> Iterator[Any]:
        return iter(self._values)

    def __len__(self) -> int:
        return len(self._values)

    def __eq__(self, other: object) -> bool:
        if isinstance(other, Row):
            return self._keys == other._keys and self._values == other._values
        return NotImplemented

    def __hash__(self) -> int:
        return hash((tuple(self._keys), self._values))

    def __repr__(self) -> str:
        return f"Row({dict(zip(self._keys, self._values))!r})"


# --------------------------------------------------------------------------- errors


_ERROR_MAP = (
    ("IntegrityError", sqlite3.IntegrityError),
    ("DataError", sqlite3.DataError),
    ("NotSupportedError", sqlite3.NotSupportedError),
    ("InterfaceError", sqlite3.InterfaceError),
    ("InternalError", sqlite3.InternalError),
    ("OperationalError", sqlite3.OperationalError),
    ("ProgrammingError", sqlite3.OperationalError),  # sqlite3 says OperationalError for "no such table"
)


def _sqlite_error(error: BaseException) -> sqlite3.Error:
    """The sqlite3 exception class that matches a driver error, found by class name (no driver import)."""
    names = {cls.__name__ for cls in type(error).__mro__}
    for name, mapped in _ERROR_MAP:
        if name in names:
            return mapped(str(error))
    return sqlite3.OperationalError(str(error))


# --------------------------------------------------------------------------- cursor and connection


class PgCursor:
    """What ``execute`` gives back: ``fetchone``, ``fetchall``, ``fetchmany``, iteration, ``lastrowid``, ``rowcount``."""

    def __init__(self, raw: Any = None, *, lastrowid: int | None = None, rows: list[Row] | None = None,
                 rowcount: int = -1, description: Any = None) -> None:
        self._raw = raw
        self._rows = rows
        self.lastrowid = lastrowid
        self.rowcount = rowcount
        self.description = description
        self.arraysize = 1

    @classmethod
    def empty(cls) -> "PgCursor":
        return cls(rows=[])

    def _keys(self) -> list[str]:
        return [column[0] for column in (self.description or [])]

    def fetchone(self) -> Row | None:
        if self._rows is not None:
            return self._rows.pop(0) if self._rows else None
        if self._raw is None or self.description is None:
            return None
        values = self._raw.fetchone()
        return Row(self._keys(), values) if values is not None else None

    def fetchall(self) -> list[Row]:
        if self._rows is not None:
            rows, self._rows = self._rows, []
            return rows
        if self._raw is None or self.description is None:
            return []
        keys = self._keys()
        return [Row(keys, values) for values in self._raw.fetchall()]

    def fetchmany(self, size: int | None = None) -> list[Row]:
        size = size or self.arraysize
        if self._rows is not None:
            rows, self._rows = self._rows[:size], self._rows[size:]
            return rows
        if self._raw is None or self.description is None:
            return []
        keys = self._keys()
        return [Row(keys, values) for values in self._raw.fetchmany(size)]

    def __iter__(self) -> Iterator[Row]:
        while True:
            row = self.fetchone()
            if row is None:
                return
            yield row

    def close(self) -> None:
        if self._raw is not None:
            self._raw.close()


class PgConnection:
    """A psycopg connection that speaks the subset of ``sqlite3.Connection`` the app uses. Autocommit."""

    def __init__(self, raw: Any, *, statement_savepoints: bool = True) -> None:
        self._raw = raw
        self._statement_savepoints = statement_savepoints
        self._id_tables: set[str] | None = None
        self._emptied: set[str] = set()  # tables emptied in the open transaction: realign their ids on ROLLBACK
        self.row_factory: Any = None  # set by code written for sqlite3; rows are always Row here
        self.isolation_level = None

    # --- state

    @property
    def raw(self) -> Any:
        """The driver connection (for code that needs PostgreSQL itself, such as an advisory lock)."""
        return self._raw

    @property
    def in_transaction(self) -> bool:
        info = getattr(self._raw, "info", None)
        return info is not None and int(getattr(info, "transaction_status", IDLE)) != IDLE

    def _tables_with_id(self) -> set[str]:
        if self._id_tables is None:
            cursor = self._raw.cursor()
            try:
                cursor.execute("SELECT table_name FROM information_schema.columns"
                               " WHERE table_schema = current_schema() AND column_name = 'id'")
                self._id_tables = {str(row[0]).lower() for row in cursor.fetchall()}
            finally:
                cursor.close()
        return self._id_tables

    # --- running SQL

    def _run(self, text: str, params: tuple[Any, ...]) -> Any:
        cursor = self._raw.cursor()
        try:
            cursor.execute(text, params)
        except Exception as error:  # only the driver raises here: give the app the sqlite3 class it expects
            cursor.close()
            raise _sqlite_error(error) from error
        return cursor

    def execute(self, sql: str, params: Iterable[Any] | None = None) -> PgCursor:
        table = dialect.insert_table(sql)
        if table is not None and table not in self._tables_with_id():
            self._id_tables = None  # a table made since the last look: look again once
            wants_id = table in self._tables_with_id()
        else:
            wants_id = table is not None
        try:
            text = dialect.to_postgres(sql, returning_id=wants_id)
        except dialect.UnsupportedSQL as error:
            raise sqlite3.OperationalError(str(error)) from error
        if text is None:
            return PgCursor.empty()
        values = _params(params)
        first = text.split(None, 1)[0].upper() if text.strip() else ""
        guarded = self._statement_savepoints and self.in_transaction and first not in _CONTROL
        if text.lstrip().upper().startswith("CREATE"):
            self._id_tables = None
        if not guarded:
            raw = self._run(text, values)
            if first == "BEGIN" and dialect.takes_write_lock(sql):
                self._take_write_lock()
        else:
            name = f"rr21_stmt_{next(_savepoints)}"
            self._run(f"SAVEPOINT {name}", ()).close()
            try:
                raw = self._run(text, values)
            except BaseException:
                if self.in_transaction:
                    self._run(f"ROLLBACK TO SAVEPOINT {name}", ()).close()
                    self._run(f"RELEASE SAVEPOINT {name}", ()).close()
                raise
            self._run(f"RELEASE SAVEPOINT {name}", ()).close()
        self._after(text)
        description = getattr(raw, "description", None)
        rowcount = getattr(raw, "rowcount", -1)
        lastrowid = None
        if wants_id and description is not None and not dialect._RETURNING.search(sql):
            row = raw.fetchone()
            raw.close()
            lastrowid = int(row[0]) if row is not None else None
            return PgCursor(lastrowid=lastrowid, rows=[], rowcount=rowcount)
        return PgCursor(raw, rowcount=rowcount, description=description)

    def _take_write_lock(self) -> None:
        """SQLite's BEGIN IMMEDIATE: wait (at most the busy timeout) for the one app-wide write lock.

        Without it two transactions at READ COMMITTED both read the old row and both pass a check such as the
        reminder cap. The lock is held until COMMIT or ROLLBACK. Reads outside such a transaction, and
        ``connect_readonly`` sessions, never take it.
        """
        try:
            self._run(f"SET LOCAL lock_timeout = '{BUSY_TIMEOUT_MS}ms'", ()).close()
            self._run(f"SELECT pg_advisory_xact_lock({WRITE_LOCK_KEY})", ()).close()
        except sqlite3.Error as error:
            if self.in_transaction:
                self._run("ROLLBACK", ()).close()
            cause = error.__cause__
            if cause is not None and type(cause).__name__ in ("LockNotAvailable", "QueryCanceled"):
                raise sqlite3.OperationalError("database is locked") from None
            raise

    def _after(self, text: str) -> None:
        """Keep SQLite's ids: a table emptied by ``DELETE FROM t`` starts again at max(id) + 1, as a rowid does.

        The demo reset (``app.seed``) empties the book and imports it again in ONE transaction, so the sequence is
        set at once. ``setval`` is not undone by a ROLLBACK, so after a ROLLBACK the ids of those tables are set
        again from the rows that came back. Do not empty a table while other processes write to it.
        """
        word = text.split(None, 1)[0].upper() if text.strip() else ""
        if word in ("COMMIT", "END"):
            self._emptied.clear()
        elif word == "ROLLBACK" and not _ROLLBACK_TO.match(text):
            self._realign(self._emptied)
        else:
            emptied = _DELETE_ALL.match(text)
            if emptied and emptied.group(1).lower() in self._tables_with_id():
                table = emptied.group(1).lower()
                self._realign({table})
                if self.in_transaction:
                    self._emptied.add(table)

    def _realign(self, tables: set[str]) -> None:
        for table in sorted(tables):
            self._run(f"SELECT setval(pg_get_serial_sequence('{table}', 'id'),"
                      f" COALESCE((SELECT MAX(id) FROM {table}), 0) + 1, false)", ()).close()
        if tables is self._emptied:
            self._emptied = set()

    def executemany(self, sql: str, seq_of_params: Iterable[Iterable[Any]]) -> PgCursor:
        total = 0
        for params in seq_of_params:
            cursor = self.execute(sql, params)
            total += max(cursor.rowcount, 0)
        return PgCursor(rows=[], rowcount=total)

    def executescript(self, script: str) -> PgCursor:
        for statement in dialect.split_statements(script):
            self.execute(statement)
        return PgCursor.empty()

    def cursor(self) -> "_CursorFactory":
        return _CursorFactory(self)

    # --- transactions and life

    def commit(self) -> None:
        if self.in_transaction:
            self._run("COMMIT", ()).close()
        self._emptied.clear()

    def rollback(self) -> None:
        if self.in_transaction:
            self._run("ROLLBACK", ()).close()
            self._realign(self._emptied)

    def close(self) -> None:
        try:
            if self.in_transaction:
                self.rollback()
        finally:
            self._raw.close()

    def __enter__(self) -> "PgConnection":
        return self

    def __exit__(self, kind: Any, value: Any, trace: Any) -> None:
        if kind is None:
            self.commit()
        else:
            self.rollback()


class _CursorFactory:
    """``conn.cursor()`` for code written for sqlite3: ``execute`` here returns the cursor itself."""

    def __init__(self, conn: PgConnection) -> None:
        self._conn = conn
        self._last: PgCursor = PgCursor.empty()

    def execute(self, sql: str, params: Iterable[Any] | None = None) -> "_CursorFactory":
        self._last = self._conn.execute(sql, params)
        return self

    def __getattr__(self, name: str) -> Any:
        return getattr(self._last, name)

    def __iter__(self) -> Iterator[Row]:
        return iter(self._last)


# --------------------------------------------------------------------------- the backend


WRITE_LOCK_KEY = 2021_0001
"""The advisory lock every write transaction (``BEGIN IMMEDIATE``) takes on PostgreSQL: one writer at a time."""

ADVISORY_LOCK_KEY = 2021_0021
"""The advisory lock the migration runner takes on PostgreSQL, so two runners never apply at once."""


class PostgresBackend:
    """PostgreSQL, selected by a ``postgresql://`` URL in RENEWALS_DATABASE_URL."""

    name = "postgresql"
    paramstyle = "format"
    skip_locked = True

    def __init__(self, url: str) -> None:
        self.url = url

    @property
    def identity(self) -> str:
        return self.url

    def describe(self) -> str:
        from app.storage import redact

        return f"{self.name} {redact(self.url)}"

    def connect(self, *, migrate_on_connect: bool = True) -> PgConnection:
        """A new autocommit connection. The first one in a process runs the migrations (base tables included)."""
        from app.storage import StorageError, redact

        try:
            driver = _import_driver()
        except ImportError as error:
            raise StorageError(
                "RENEWALS_DATABASE_URL names PostgreSQL, but the optional driver is not installed. "
                "Install it with: pip install '.[postgres]' (psycopg 3)."
            ) from error
        try:
            raw = driver.connect(self.url, autocommit=True)
        except Exception as error:
            # The driver's message can repeat the connection string; say only where we tried to go.
            raise StorageError(f"Could not connect to {redact(self.url)} ({type(error).__name__}).") from None
        conn = PgConnection(raw)
        if migrate_on_connect and self.identity not in _ready:
            from app.storage import migrate

            try:
                migrate.migrate(conn, backend=self)
            except BaseException:
                conn.close()
                raise
            with _ready_lock:
                _ready.add(self.identity)
        return conn

    def connect_readonly(self) -> PgConnection:
        """A connection on which every transaction is READ ONLY (for the review and billing readers)."""
        conn = self.connect()
        try:
            conn.execute("SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY")
        except BaseException:
            conn.close()
            raise
        return conn

    def in_transaction(self, conn: Any) -> bool:
        return bool(conn.in_transaction)

    def lock_for_migrations(self, conn: Any) -> None:
        """Inside the runner's transaction: wait for any other runner, then hold the lock until COMMIT."""
        conn.execute(f"SELECT pg_advisory_xact_lock({ADVISORY_LOCK_KEY})").fetchone()
