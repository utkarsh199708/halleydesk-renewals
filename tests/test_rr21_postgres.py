"""RR-21: the optional PostgreSQL backend against a real server.

These tests run only when ``HALLEYDESK_TEST_POSTGRES_URL`` names a THROWAWAY PostgreSQL database (each test works
in its own schema and drops it afterwards) and the optional driver is installed (``pip install .[postgres]``).
Otherwise every test here is skipped with that reason. No connection string is written in the repository.
"""

from __future__ import annotations

import os
import sqlite3
import threading
import uuid
from collections import Counter
from datetime import timedelta
from pathlib import Path
from typing import Iterator
from urllib.parse import quote

import pytest

from app import audit, clock, db, runtime, storage
from app.models import StatusUpdate
from app.storage import migrate

PG_URL_ENV = "HALLEYDESK_TEST_POSTGRES_URL"
URL = (os.environ.get(PG_URL_ENV) or "").strip()  # read at import: the autouse fixture clears RENEWALS_* only

try:
    import psycopg  # noqa: F401
    HAVE_DRIVER = True
except ImportError:
    HAVE_DRIVER = False

pytestmark = [
    pytest.mark.skipif(not URL, reason=f"PostgreSQL tests need {PG_URL_ENV} set to a throwaway database"),
    pytest.mark.skipif(not HAVE_DRIVER, reason="PostgreSQL tests need the optional driver: pip install '.[postgres]'"),
]


def _with_schema(url: str, schema: str) -> str:
    joiner = "&" if "?" in url else "?"
    return f"{url}{joiner}options={quote(f'-c search_path={schema}')}"


@pytest.fixture
def pg_url(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """A fresh schema for this test, selected by RENEWALS_DATABASE_URL; dropped afterwards."""
    import psycopg

    schema = f"rr21_{uuid.uuid4().hex[:12]}"
    admin = psycopg.connect(URL, autocommit=True)
    admin.execute(f"CREATE SCHEMA {schema}")
    url = _with_schema(URL, schema)
    monkeypatch.setenv(storage.DATABASE_URL_ENV, url)
    storage.postgres.forget_ready()
    try:
        yield url
    finally:
        admin.execute(f"DROP SCHEMA {schema} CASCADE")
        admin.close()


@pytest.fixture
def pconn(pg_url: str) -> Iterator[storage.postgres.PgConnection]:
    connection = db.connect()
    yield connection
    connection.close()


def _tables(conn) -> set[str]:
    return {row["name"] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def test_connect_selects_postgres_and_creates_the_schema(pconn) -> None:
    assert isinstance(pconn, storage.postgres.PgConnection)
    assert set(db.TABLES) | {"outbox", "schema_migrations"} <= _tables(pconn)


def test_migrations_run_twice_apply_once(pg_url: str) -> None:
    backend = storage.get_backend()
    conn = backend.connect(migrate_on_connect=False)
    try:
        first = migrate.migrate(conn)
        assert [m.version for m in first.applied] == [m.version for m in migrate.discover()]
        second = migrate.migrate(conn)
        assert second.applied == [] and len(second.already) == len(first.applied)
    finally:
        conn.close()


def test_two_runners_at_once_apply_once(pg_url: str) -> None:
    backend = storage.get_backend()
    results: list = []
    errors: list = []

    def run() -> None:
        conn = backend.connect(migrate_on_connect=False)
        try:
            results.append(migrate.migrate(conn))
        except Exception as error:  # pragma: no cover - reported below
            errors.append(error)
        finally:
            conn.close()

    threads = [threading.Thread(target=run) for _ in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert errors == []
    assert sum(len(r.applied) for r in results) == len(migrate.discover())


def test_the_sqlite_interface_holds(pconn, make_pg_renewal) -> None:
    renewal = make_pg_renewal()
    assert isinstance(renewal["id"], int)
    row = pconn.execute("SELECT * FROM renewals WHERE id = ?", (renewal["id"],)).fetchone()
    assert row["owner_name"] == "Rohan Mehta" and row[0] == renewal["id"] and dict(row)["state"] == "due"
    audit_id = audit.record(pconn, renewal["id"], "system", "note", {"n": 1})
    assert isinstance(audit_id, int) and audit.list(pconn, renewal["id"])[0]["detail"] == {"n": 1}
    runtime.set(pconn, "k", "v1")
    runtime.set(pconn, "k", "v2")  # the upsert
    assert runtime.get(pconn, "k") == "v2"
    with pytest.raises(sqlite3.IntegrityError):
        pconn.execute("INSERT INTO renewals (v2_renewal_id, record, expiry_date, owner_name, owner_first_name,"
                      " dealer_code) VALUES (?, '{}', '2026-12-25', 'x', 'x', 'D')", (renewal["v2_renewal_id"],))
    assert pconn.execute("SELECT COUNT(*) FROM renewals WHERE v2_renewal_id LIKE ?", ("v2-rnw-%",)).fetchone()[0] == 1


def test_a_failed_statement_keeps_the_transaction(pconn, make_pg_renewal) -> None:
    renewal = make_pg_renewal()
    with db.transaction(pconn):
        with pytest.raises(sqlite3.IntegrityError):
            pconn.execute("INSERT INTO settings (key, value, updated_at) VALUES (NULL, 'x', 'y')")
        pconn.execute("UPDATE renewals SET reminders_sent = 3 WHERE id = ?", (renewal["id"],))
    assert pconn.execute("SELECT reminders_sent FROM renewals WHERE id = ?", (renewal["id"],)).fetchone()[0] == 3


def test_rollback_undoes_everything(pconn, make_pg_renewal) -> None:
    renewal = make_pg_renewal()
    with pytest.raises(RuntimeError):
        with db.transaction(pconn):
            pconn.execute("UPDATE renewals SET reminders_sent = 9 WHERE id = ?", (renewal["id"],))
            raise RuntimeError("undo")
    assert pconn.execute("SELECT reminders_sent FROM renewals WHERE id = ?", (renewal["id"],)).fetchone()[0] == 0


def test_reminder_through_the_outbox_on_postgres(pconn, make_pg_renewal) -> None:
    renewal = make_pg_renewal()
    key = runtime.enqueue_reminder(pconn, renewal["id"], step=1)
    assert runtime.Dispatcher().run_once().delivered == [key]
    row = pconn.execute("SELECT state, reminders_sent FROM renewals WHERE id = ?", (renewal["id"],)).fetchone()
    assert (row["state"], row["reminders_sent"]) == ("reminded", 1)
    assert len(audit.list(pconn, renewal["id"], action="v2_status_pushed")) == 1


def test_two_workers_skip_locked_rows(pconn, make_pg_renewal) -> None:
    renewal = make_pg_renewal()
    with db.transaction(pconn):
        for n in range(30):
            update = StatusUpdate(renewal_id=renewal["v2_renewal_id"], event="reminded", occurred_at=clock.now(),
                                  idempotency_key=f"{renewal['v2_renewal_id']}-reminded-{n + 1}")
            runtime.enqueue_v2_status(pconn, update)
    workers = [runtime.Dispatcher(worker_id=f"P{n}", batch=2) for n in range(3)]

    def drain(worker: runtime.Dispatcher) -> None:
        for _ in range(30):
            worker.run_once()

    threads = [threading.Thread(target=drain, args=(w,)) for w in workers]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=120)
    rows = pconn.execute("SELECT status, attempts FROM outbox").fetchall()
    assert len(rows) == 30 and {(r["status"], r["attempts"]) for r in rows} == {("delivered", 1)}
    assert pconn.execute("SELECT COUNT(*) FROM v2_outbox").fetchone()[0] == 30


def _book(conn) -> dict:
    """What the demo book holds, independent of row ids."""
    renewals = {r["v2_renewal_id"]: (r["state"], r["reminders_sent"], r["handled_by"], r["opted_out_at"])
                for r in conn.execute("SELECT * FROM renewals")}
    counts = {table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in db.TABLES}
    actions = Counter(r["action"] for r in conn.execute("SELECT action FROM audit_log"))
    return {"renewals": renewals, "counts": counts, "actions": actions}


def test_the_demo_book_builds_the_same_on_both_backends(pg_url: str, monkeypatch: pytest.MonkeyPatch,
                                                         tmp_path: Path) -> None:
    from app import seed

    seed.reset()
    conn = db.connect()
    try:
        on_postgres = _book(conn)
    finally:
        conn.close()
    monkeypatch.delenv(storage.DATABASE_URL_ENV)
    monkeypatch.setenv("RENEWALS_DB_PATH", str(tmp_path / "parity" / "renewals.db"))
    seed.reset()
    conn = db.connect()
    try:
        on_sqlite = _book(conn)
    finally:
        conn.close()
    assert on_postgres["counts"] == on_sqlite["counts"]
    assert on_postgres["renewals"] == on_sqlite["renewals"]
    assert on_postgres["actions"] == on_sqlite["actions"]


def test_the_console_answers_on_postgres(pg_url: str) -> None:
    from fastapi.testclient import TestClient

    from app import seed
    from app.main import create_app

    seed.reset()
    with TestClient(create_app(seed_on_start=False), follow_redirects=False) as client:
        assert client.get("/healthz").status_code == 200
        summary = client.get("/api/console/summary")
        assert summary.status_code == 200, summary.text
        listing = client.get("/api/console/renewals")
        assert listing.status_code == 200, listing.text
        first = listing.json()["rows"][0]
        detail = client.get(f"/api/console/renewals/{first['id']}")
        assert detail.status_code == 200, detail.text
        assert client.get("/api/console/audit").status_code == 200
        assert client.get("/api/console/dealers").status_code == 200
        assert client.get("/api/console/renewals.csv").status_code == 200


@pytest.fixture
def make_pg_renewal(pconn, renewal_record):
    """Rohan Mehta's renewal, inserted the way the conftest ``make_renewal`` does, on PostgreSQL."""
    from app.models import RenewalDue

    def make() -> dict:
        validated = RenewalDue.model_validate(renewal_record())
        row = {
            "v2_renewal_id": validated.renewal_id, "record": db.to_json(validated.to_record()), "state": "due",
            "expiry_date": validated.policy.expiry_date.isoformat(), "owner_name": validated.customer.full_name,
            "owner_first_name": validated.customer.first_name, "mobile": validated.customer.mobile_e164,
            "dealer_code": validated.dealer.dealer_code, "language": "en",
            "consent_opted_in": int(validated.customer.whatsapp_opt_in),
            "consent_at": clock.iso(validated.customer.opt_in_at), "consent_source": validated.customer.opt_in_source,
        }
        cursor = pconn.execute(f"INSERT INTO renewals ({', '.join(row)}) VALUES ({', '.join('?' for _ in row)})",
                               list(row.values()))
        return dict(pconn.execute("SELECT * FROM renewals WHERE id = ?", (cursor.lastrowid,)).fetchone())

    return make


def test_the_review_readers_use_postgres_read_only_not_a_leftover_file(pg_url: str) -> None:
    """Gate round 3: the weekly sample and the transcript export read PostgreSQL, never RENEWALS_DB_PATH."""
    from fastapi.testclient import TestClient

    from app import seed
    from app.config import get_settings
    from app.main import create_app
    from app.review import transcripts

    seed.reset()
    db.connect(get_settings().db_path).close()  # a leftover, empty SQLite book
    with transcripts.open_readonly() as conn:
        assert isinstance(conn, storage.postgres.PgConnection)
        assert conn.execute("SELECT COUNT(*) FROM renewals").fetchone()[0] == 60
        with pytest.raises(sqlite3.Error):
            conn.execute("DELETE FROM audit_log")
    with TestClient(create_app(seed_on_start=False), follow_redirects=False) as client:
        counts = client.get("/api/review/counts", params={"week": "2026-W48"})
        assert counts.status_code == 200, counts.text
        assert counts.json()["total"] > 0
        sample = client.get("/api/review/sample", params={"seed": "gate", "week": "2026-W48"})
        assert sample.status_code == 200, sample.text
        with transcripts.open_readonly() as conn:
            first_id = conn.execute("SELECT MIN(id) FROM renewals").fetchone()[0]
        first = client.get(f"/api/review/transcripts/{first_id}")
        assert first.status_code == 200, first.text


# ---------------------------------------------------------------- review round: write transactions are serialised


def _race(monkeypatch: pytest.MonkeyPatch, *calls) -> list:
    """Run ``calls`` in threads at once, each held at a barrier in ``reminders.next_step`` (after it has read the
    renewal). Without a write lock both read the old row; with one, the second waits and the barrier times out."""
    from app.engine import reminders

    barrier = threading.Barrier(len(calls), timeout=2)
    real = reminders.next_step

    def held(row):
        try:
            barrier.wait()
        except threading.BrokenBarrierError:
            pass  # the other caller is waiting for the write lock: the behaviour SQLite has
        return real(row)

    monkeypatch.setattr(reminders, "next_step", held)
    results: list = [None] * len(calls)

    def run(index, call):
        try:
            results[index] = call()
        except Exception as error:  # reported by the assertions
            results[index] = error

    threads = [threading.Thread(target=run, args=(n, call)) for n, call in enumerate(calls)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    return results


def _sent_so_far(pconn, renewal_id: int, sent: int) -> None:
    pconn.execute("UPDATE renewals SET state = 'reminded', reminders_sent = ?, last_reminder_at = ? WHERE id = ?",
                  (sent, clock.iso(clock.now() - timedelta(days=2)), renewal_id))


def _outbound(pconn, renewal_id: int) -> int:
    return pconn.execute("SELECT COUNT(*) FROM messages WHERE renewal_id = ? AND direction = 'out'",
                         (renewal_id,)).fetchone()[0]


def test_two_console_sends_at_once_send_one_reminder(pconn, make_pg_renewal, monkeypatch) -> None:
    from app.engine.reminders import send_reminder

    renewal = make_pg_renewal()
    _sent_so_far(pconn, renewal["id"], 1)
    results = _race(monkeypatch, lambda: send_reminder(renewal["id"], "operator"),
                    lambda: send_reminder(renewal["id"], "operator"))
    assert not [r for r in results if isinstance(r, Exception)], results
    assert sorted(r.sent for r in results) == [False, True]
    assert _outbound(pconn, renewal["id"]) == 1
    assert pconn.execute("SELECT reminders_sent FROM renewals WHERE id = ?", (renewal["id"],)).fetchone()[0] == 2


def test_two_sends_at_the_cap_never_pass_it(pconn, make_pg_renewal, monkeypatch) -> None:
    from app.engine.reminders import send_reminder

    renewal = make_pg_renewal()
    _sent_so_far(pconn, renewal["id"], 4)  # the cap is 5
    results = _race(monkeypatch, lambda: send_reminder(renewal["id"], "operator"),
                    lambda: send_reminder(renewal["id"], "operator"))
    assert not [r for r in results if isinstance(r, Exception)], results
    assert sorted(r.sent for r in results) == [False, True]
    assert pconn.execute("SELECT reminders_sent FROM renewals WHERE id = ?", (renewal["id"],)).fetchone()[0] == 5
    assert _outbound(pconn, renewal["id"]) == 1


def test_the_first_reminder_twice_is_a_refusal_not_an_error(pconn, make_pg_renewal, monkeypatch) -> None:
    from app.engine.reminders import send_reminder

    renewal = make_pg_renewal()  # state due: the second caller used to hit IllegalTransition
    results = _race(monkeypatch, lambda: send_reminder(renewal["id"], "operator"),
                    lambda: send_reminder(renewal["id"], "operator"))
    assert not [r for r in results if isinstance(r, Exception)], results
    assert sorted(r.sent for r in results) == [False, True]
    assert _outbound(pconn, renewal["id"]) == 1


def test_an_outbox_worker_and_the_console_send_one_reminder(pconn, make_pg_renewal, monkeypatch) -> None:
    from app.engine.reminders import send_reminder

    renewal = make_pg_renewal()
    _sent_so_far(pconn, renewal["id"], 1)
    runtime.enqueue_reminder(pconn, renewal["id"], step=2)
    results = _race(monkeypatch, lambda: runtime.Dispatcher().run_once(),
                    lambda: send_reminder(renewal["id"], "operator"))
    assert not [r for r in results if isinstance(r, Exception)], results
    assert _outbound(pconn, renewal["id"]) == 1
    assert pconn.execute("SELECT reminders_sent FROM renewals WHERE id = ?", (renewal["id"],)).fetchone()[0] == 2
