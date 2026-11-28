"""The storage backend (RR-21): one small interface, SQLite by default, PostgreSQL as an option.

One environment variable chooses the backend:

* ``RENEWALS_DATABASE_URL`` unset (or blank): SQLite at ``RENEWALS_DB_PATH``, exactly as before RR-21;
* ``sqlite:///relative/file.db`` or ``sqlite:////absolute/file.db``: SQLite at that file;
* ``postgresql://...`` (also ``postgres://`` and ``postgresql+psycopg://``): PostgreSQL through the optional
  psycopg driver (``pip install '.[postgres]'``).

The connection string lives in the environment only. Nothing here writes it to a file or a log without first
hiding the password (``redact``). No host, vendor or account is assumed: that choice is the founder's.

The interface every backend gives (``Backend``):

``name``, ``paramstyle``   "sqlite"/"qmark" or "postgresql"/"format" (the app always writes ``?``; the
                           PostgreSQL connection rewrites it)
``connect()``              a new autocommit connection with the sqlite3 interface (``app.db`` rules apply)
``in_transaction(conn)``   whether a transaction is open on it
``skip_locked``            whether ``FOR UPDATE SKIP LOCKED`` is available (the outbox claim uses it)
``lock_for_migrations``    what the migration runner does to keep a second runner out
``describe()``             backend name and target, password hidden

``app.db.connect()`` asks this module only when RENEWALS_DATABASE_URL is set and no path was given.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Mapping, Protocol
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from app.db import transaction

DATABASE_URL_ENV = "RENEWALS_DATABASE_URL"

__all__ = ["Backend", "DATABASE_URL_ENV", "StorageError", "backend_for_url", "connect", "database_url",
           "get_backend", "redact", "transaction"]


class StorageError(RuntimeError):
    """The storage backend cannot be chosen or reached. The message never holds a password."""


class Backend(Protocol):
    name: str
    paramstyle: str
    skip_locked: bool

    @property
    def identity(self) -> str: ...

    def connect(self) -> Any: ...

    def in_transaction(self, conn: Any) -> bool: ...

    def lock_for_migrations(self, conn: Any) -> None: ...

    def describe(self) -> str: ...


def database_url(env: Mapping[str, str] | None = None) -> str | None:
    """The value of RENEWALS_DATABASE_URL, or None when it is unset or blank."""
    env = os.environ if env is None else env
    value = (env.get(DATABASE_URL_ENV) or "").strip()
    return value or None


_SECRET_PARAMS = {"password", "sslpassword", "passfile", "sslkey"}


def redact(url: str) -> str:
    """The URL with any password (in the user part or a query parameter) replaced by ``***``."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return "<unreadable database URL>"
    netloc, changed = parts.netloc, False
    if "@" in netloc:
        userinfo, _, hostport = netloc.rpartition("@")
        if ":" in userinfo:
            user = userinfo.split(":", 1)[0]
            netloc, changed = f"{user}:***@{hostport}", True
    query = parts.query
    if query:
        pairs = parse_qsl(query, keep_blank_values=True)
        if any(key.lower() in _SECRET_PARAMS for key, _ in pairs):
            query = urlencode([(key, "***" if key.lower() in _SECRET_PARAMS else value) for key, value in pairs],
                              safe="*")
            changed = True
    if not changed:
        return url
    return urlunsplit((parts.scheme, netloc, parts.path, query, parts.fragment))


_SCHEME = re.compile(r"^([A-Za-z][A-Za-z0-9+.\-]*):")


def backend_for_url(url: str) -> Backend:
    """The backend a URL names. An unknown scheme is refused, naming the scheme only."""
    match = _SCHEME.match(url.strip())
    scheme = match.group(1).lower() if match else ""
    if scheme == "sqlite":
        from app.storage.sqlite import SqliteBackend

        rest = url.strip()[len("sqlite:"):]
        if not rest.startswith("///"):
            raise StorageError("A SQLite URL looks like sqlite:///relative/file.db or sqlite:////absolute/file.db.")
        return SqliteBackend(Path(rest[3:]))
    if scheme in ("postgresql", "postgres") or scheme.startswith("postgresql+"):
        from app.storage.postgres import PostgresBackend

        return PostgresBackend("postgresql:" + url.strip()[len(scheme) + 1:])
    raise StorageError(f"{DATABASE_URL_ENV} has the scheme '{scheme or '?'}'; use sqlite:/// or postgresql://.")


def get_backend(env: Mapping[str, str] | None = None) -> Backend:
    """The backend chosen by the environment: SQLite at RENEWALS_DB_PATH when RENEWALS_DATABASE_URL is unset."""
    url = database_url(env)
    if url is None:
        from app.storage.sqlite import SqliteBackend

        return SqliteBackend(None)
    return backend_for_url(url)


def connect() -> Any:
    """A new autocommit connection to the chosen backend. Close it when done."""
    return get_backend().connect()


from app.storage import dialect, sqlite  # noqa: E402  (the submodules, for ``storage.sqlite.SqliteBackend``)

try:  # the PostgreSQL module imports no driver at import time, so this always works
    from app.storage import postgres  # noqa: E402,F401
except ImportError:  # pragma: no cover
    postgres = None  # type: ignore[assignment]
