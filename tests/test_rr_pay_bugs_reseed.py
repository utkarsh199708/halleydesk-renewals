"""RR-101 gate finding: a restart that re-seeds the data must not reuse the old links.

On Cloud Run the secret comes from RENEWALS_SECRET and the var directory is lost on every restart, so a
re-seeded book starts the row ids again under the same secret and with no saved link generation. Two
guards: (1) a pay link is bound to its payment's ``created_at`` and a document link to its policy's
``issued_at``, checked against the row the link opens; (2) start-up starts a new link generation
before it builds an empty book. A restart that finds a book keeps every link (FR-64).
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from typing import Any

from app import clock, db, security
from app.models import PremiumBreakdown, Quote, make_quote_id
from app.payments import get_provider
from app.payments.service import apply_event, create_payment, get_payment
from app.policy.issue import issue_policy


def _renewal(conn: Any, number: int = 1, name: str = "Rohan Mehta") -> int:
    record = {"vehicle": {"make": "Tata", "model": "Nexon", "registration_number": "DL3CAB1234"}}
    cursor = conn.execute(
        "INSERT INTO renewals (v2_renewal_id, record, state, expiry_date, owner_name, owner_first_name, mobile,"
        " dealer_code, language, consent_opted_in) VALUES (?, ?, 'payment_pending', ?, ?, ?, ?, 'DLR-014', 'en', 1)",
        (f"V2-RNW-{number:06d}", db.to_json(record), (clock.today() + timedelta(days=30)).isoformat(), name,
         name.split()[0], f"+9100000001{number:02d}"),
    )
    return int(cursor.lastrowid)


def _payment(conn: Any, renewal_id: int, total: int) -> dict[str, Any]:
    quote = Quote(
        quote_id=make_quote_id(1, "SBI_GENERAL"), insurer_code="SBI_GENERAL", insurer_name="SBI General",
        cover_type="comprehensive", idv=750000, addons=[], ncb_percent=35,
        premium=PremiumBreakdown(own_damage=14000, ncb_discount=4900, addons=2500, third_party=2094, gst=516, total=total),
    )
    hold = clock.now() + timedelta(days=7)
    cursor = conn.execute(
        "INSERT INTO quote_sets (renewal_id, inputs, quotes, valid_until, created_at) VALUES (?, '{}', '[]', ?, ?)",
        (renewal_id, clock.iso(hold), clock.iso()),
    )
    set_id = int(cursor.lastrowid)
    quote.quote_id = make_quote_id(set_id, "SBI_GENERAL")
    conn.execute("UPDATE quote_sets SET quotes = ? WHERE id = ?", (db.to_json([quote.model_dump(mode="json")]), set_id))
    return create_payment(conn, renewal_id, quote, hold)


def _empty(conn: Any) -> None:
    for table in reversed(db.TABLES):
        conn.execute(f"DELETE FROM {table}")


def _pay_path(payment_id: int) -> str:
    return "/pay/" + get_provider().create_link(payment_id).rsplit("/pay/", 1)[1]


def _open(path: str) -> Any:
    """A fresh app on whatever database the settings name now (what a restart does), and one GET."""
    from fastapi.testclient import TestClient

    from app.main import create_app

    with TestClient(create_app(seed_on_start=False), follow_redirects=False) as client:
        return client.get(path)


def test_a_restart_that_reseeds_an_empty_book_refuses_the_old_links(tmp_path: Path, monkeypatch) -> None:
    """The gate's live repro: same secret, the var directory lost, a book seeded again under the same ids."""
    from app import main, seed

    monkeypatch.setenv("RENEWALS_SECRET", "throwaway-test-secret")
    monkeypatch.setenv("RENEWALS_DB_PATH", str(tmp_path / "x" / "renewals.db"))
    conn = db.connect()
    db.init_schema(conn)
    rohans = _payment(conn, _renewal(conn), 14210)
    old_link = _pay_path(rohans["id"])
    conn.close()
    assert _open(old_link).status_code == 200

    # The restart: an empty var directory, the same secret, the book seeded again a little later.
    monkeypatch.setenv("RENEWALS_DB_PATH", str(tmp_path / "y" / "renewals.db"))
    clock.advance(minutes=3)
    made: dict[str, Any] = {}

    def fake_seed_if_empty() -> bool:
        fresh = db.connect()
        try:
            db.init_schema(fresh)
            if fresh.execute("SELECT 1 FROM renewals LIMIT 1").fetchone() is not None:
                return False
            made["payment"] = _payment(fresh, _renewal(fresh, 2, "Ananya Deshpande"), 34501)
            return True
        finally:
            fresh.close()

    monkeypatch.setattr(seed, "seed_if_empty", fake_seed_if_empty)
    problems: list[str] = []
    main._start_data(problems)
    assert problems == [] and made["payment"]["id"] == rohans["id"]

    page = _open(old_link)
    assert page.status_code == 400 and "34,501" not in page.text
    assert _open(_pay_path(made["payment"]["id"])).status_code == 200  # her own link works


def test_start_up_with_a_book_keeps_every_link(client, conn, monkeypatch) -> None:
    from app import main, seed

    payment = _payment(conn, _renewal(conn), 14210)
    link = _pay_path(payment["id"])
    generation = security.link_generation()
    monkeypatch.setattr(seed, "seed_if_empty", lambda: False)
    main._start_data([])
    assert security.link_generation() == generation
    assert client.get(link).status_code == 200


def test_start_up_with_an_empty_book_starts_a_new_generation(conn, monkeypatch) -> None:
    from app import main, seed

    before = security.link_generation()
    monkeypatch.setattr(seed, "seed_if_empty", lambda: False)
    main._start_data([])
    assert security.link_generation() not in ("", before)


def test_a_pay_link_is_bound_to_its_row_even_without_a_new_generation(client, conn) -> None:
    """Rows emptied and made again under the same id (a database deleted by hand, say): the old link is refused."""
    rohans = _payment(conn, _renewal(conn), 14210)
    old_link = _pay_path(rohans["id"])
    generation = security.link_generation()
    _empty(conn)
    clock.advance(minutes=1)
    ananyas = _payment(conn, _renewal(conn, 2, "Ananya Deshpande"), 34501)
    assert ananyas["id"] == rohans["id"] and security.link_generation() == generation

    page = client.get(old_link)
    assert page.status_code == 400 and "34,501" not in page.text
    assert client.post(old_link + "/submit", data={"outcome": "paid"}).status_code == 400
    assert get_payment(conn, ananyas["id"])["status"] == "pending"
    assert client.get(_pay_path(ananyas["id"])).status_code == 200


def test_a_document_link_is_bound_to_its_policy(client, conn) -> None:
    from app.api.policy import pdf_link

    def paid_policy(renewal_id: int, total: int) -> dict[str, Any]:
        payment = _payment(conn, renewal_id, total)
        provider = get_provider()
        headers, raw = provider.build_event(payment, "paid")
        apply_event(conn, provider.verify_callback(headers, raw))
        conn.execute("UPDATE renewals SET record = ? WHERE id = ?", (db.to_json({
            "policy": {"expiry_date": (clock.today() + timedelta(days=30)).isoformat(), "policy_number": "OLD-1"},
            "vehicle": {"make": "Tata", "model": "Nexon", "registration_number": "DL3CAB1234"},
            "customer": {}, "dealer": {}}), renewal_id))
        return issue_policy(conn, payment["id"])

    rohans = paid_policy(_renewal(conn), 14210)
    old = pdf_link(rohans["id"]).split("://", 1)[1].split("/", 1)[1]
    assert client.get("/" + old).status_code == 200
    _empty(conn)
    clock.advance(minutes=1)
    ananyas = paid_policy(_renewal(conn, 2, "Ananya Deshpande"), 34501)
    assert ananyas["id"] == rohans["id"]
    assert client.get("/" + old).status_code == 403
    fresh = pdf_link(ananyas["id"]).split("://", 1)[1].split("/", 1)[1]
    assert client.get("/" + fresh).status_code == 200


def test_a_link_not_bound_to_a_row_never_opens_one(client, conn) -> None:
    payment = _payment(conn, _renewal(conn), 14210)
    unbound = security.sign_token({"payment_id": payment["id"]}, 600)
    page = client.get(f"/pay/{unbound}")
    assert page.status_code == 400 and "14,210" not in page.text


def test_a_link_made_before_its_payment_is_committed_works_after_the_commit(client, conn) -> None:
    """The engine makes the link inside the transaction that inserts the payment (Confirm and pay)."""
    renewal_id = _renewal(conn)
    with db.transaction(conn):
        payment = _payment(conn, renewal_id, 14210)
        link = _pay_path(payment["id"])  # signed while the row is not yet visible to other connections
    assert client.get(link).status_code == 200
