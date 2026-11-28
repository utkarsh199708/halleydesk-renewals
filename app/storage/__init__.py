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
``connect_readonly()``     the same, refusing writes (the review/audit and billing readers use it)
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
from urllib.parse import urlsplit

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

    def connect_readonly(self) -> Any: ...

    def in_transaction(self, conn: Any) -> bool: ...

    def lock_for_migrations(self, conn: Any) -> None: ...

    def describe(self) -> str: ...


def database_url(env: Mapping[str, str] | None = None) -> str | None:
    """The value of RENEWALS_DATABASE_URL, or None when it is unset or blank."""
    env = os.environ if env is None else env
    value = (env.get(DATABASE_URL_ENV) or "").strip()
    return value or None


HIDDEN = "<database URL hidden>"
_URL_HEAD = re.compile(r"^([A-Za-z][A-Za-z0-9+.\-]*)://")
_SECRET_QUERY = re.compile(r"([?&](?:password|sslpassword|passfile|sslkey)=)[^&#]*", re.IGNORECASE)


def redact(url: str) -> str:
    """The URL with any password replaced by ``***``. Fails closed: when in doubt, nothing of it is shown.

    The raw text is used, not a URL parser: a generated password often holds ``/``, ``?``, ``#`` or ``@``, which
    a parser would read as the path, query or fragment and leave in view. So when the text after ``scheme://``
    holds an ``@``, everything from the first ``:`` after ``://`` up to the LAST ``@`` is masked. Secret query
    parameters (``password=`` and the like) are masked too. Text that is not ``scheme://...``, or that does not
    parse after masking, comes back as ``<database URL hidden>``.
    """
    if not isinstance(url, str):
        return HIDDEN
    text = url.strip()
    head = _URL_HEAD.match(text)
    if head is None:
        return HIDDEN
    rest = text[head.end():]
    if "@" in rest:
        userinfo, hostpart = rest[: rest.rindex("@")], rest[rest.rindex("@"):]
        if ":" in userinfo:
            rest = userinfo[: userinfo.index(":")] + ":***" + hostpart
    rest = _SECRET_QUERY.sub(r"\1***", rest)
    shown = head.group(0) + rest
    try:
        parts = urlsplit(shown)
        parts.port  # noqa: B018 - raises ValueError on a malformed port
    except ValueError:
        return HIDDEN
    return shown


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
