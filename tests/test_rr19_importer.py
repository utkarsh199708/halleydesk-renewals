"""RR-19 gate finding: the importer must stop, with a plain error, when v2.0 repeats a cursor or never ends."""

from __future__ import annotations

from datetime import date

import pytest

from app.v2 import importer
from app.v2.client import RetryPolicy, V2Client
from app.v2.transport_stub import FakeClock


class _LoopingTransport:
    """Always the same page with the same cursor: a buggy platform."""

    name = "looping"

    def __init__(self, cursors):
        self.cursors = list(cursors)
        self.calls = 0

    def fetch_page(self, due_from: date, due_to: date, cursor, limit):
        self.calls += 1
        if self.calls > 50:
            raise AssertionError("the importer kept asking")
        nxt = self.cursors[min(self.calls - 1, len(self.cursors) - 1)]
        return {"items": [], "next_cursor": nxt}

    def send(self, kind, payload, idempotency_key):
        raise AssertionError("not used")


def _client(transport):
    return V2Client(transport, clock=FakeClock(), policy=RetryPolicy(max_attempts=1))


def test_a_cursor_that_comes_back_unchanged_stops_the_import(conn):
    transport = _LoopingTransport(["same"])
    with pytest.raises(importer.CursorLoopError) as caught:
        importer.import_due(conn, adapter=_client(transport))
    assert transport.calls == 2
    assert "cursor" in str(caught.value).lower()


def test_a_cursor_that_cycles_stops_the_import(conn):
    transport = _LoopingTransport(["a", "b", "a"])
    with pytest.raises(importer.CursorLoopError):
        importer.import_due_report(conn, adapter=_client(transport))
    assert transport.calls == 3


def test_a_feed_that_never_ends_stops_at_the_page_cap(conn, monkeypatch):
    monkeypatch.setattr(importer, "MAX_PAGES", 5)
    transport = _LoopingTransport([str(n) for n in range(1, 100)])
    with pytest.raises(importer.CursorLoopError) as caught:
        importer.import_due(conn, adapter=_client(transport))
    assert transport.calls == 5
    assert "5 pages" in str(caught.value)


def test_nothing_is_imported_from_a_looping_feed(conn):
    with pytest.raises(importer.CursorLoopError):
        importer.import_due(conn, adapter=_client(_LoopingTransport(["same"])))
    assert conn.execute("SELECT COUNT(*) FROM renewals").fetchone()[0] == 0
