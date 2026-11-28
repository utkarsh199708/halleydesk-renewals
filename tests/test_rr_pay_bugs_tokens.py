"""RR-101 (F25-B1): a pay link or a policy-PDF link made before Reset demo never opens a row made after it.

A reset empties every table, so row ids start again at 1 and the next owner's payment or policy gets the
id an earlier owner's link names. The signing secret survives the reset (FR-64: links survive a
restart), so the old token still verifies unless it is bound to the reset. These tests replace the
reset's seeding with a stub that empties the tables and makes another owner's payment and policy under
the same ids: the real seeding takes seconds and the ids it reaches do not matter here.
"""

from __future__ import annotations

import importlib
from datetime import timedelta
from typing import Any

import pytest

from app import clock, db, security
from app.models import PremiumBreakdown, Quote, make_quote_id
from app.payments import get_provider
from app.payments.service import apply_event, create_payment, get_payment
from app.policy.issue import issue_policy

FORM = {"content-type": "application/x-www-form-urlencoded"}
ANANYA = {"full_name": "Ananya Deshpande", "mobile_e164": "+910000000102", "email": "ananya.deshpande@example.com"}


def _quote(code: str, total: int) -> Quote:
    return Quote(
        quote_id=make_quote_id(1, code), insurer_code=code, insurer_name=code, cover_type="comprehensive",
        idv=750000, addons=[], ncb_percent=35,
        premium=PremiumBreakdown(own_damage=14000, ncb_discount=4900, addons=2500, third_party=2094, gst=516, total=total),
    )


def _pending(conn: Any, renewal: dict[str, Any], code: str, total: int) -> dict[str, Any]:
    quote = _quote(code, total)
    cursor = conn.execute(
        "INSERT INTO quote_sets (renewal_id, inputs, quotes, valid_until, created_at) VALUES (?, '{}', '[]', ?, ?)",
        (renewal["id"], clock.iso(clock.now() + timedelta(days=7)), clock.iso()),
    )
    set_id = int(cursor.lastrowid)
    quote.quote_id = make_quote_id(set_id, code)
    conn.execute("UPDATE quote_sets SET quotes = ? WHERE id = ?", (db.to_json([quote.model_dump(mode="json")]), set_id))
    return create_payment(conn, renewal["id"], quote, clock.now() + timedelta(days=7))


def _paid_with_policy(conn: Any, renewal: dict[str, Any], code: str, total: int) -> dict[str, Any]:
    payment = _pending(conn, renewal, code, total)
    provider = get_provider()
    headers, raw = provider.build_event(payment, "paid")
    assert apply_event(conn, provider.verify_callback(headers, raw))["outcome"] == "applied"
    return issue_policy(conn, payment["id"])


def _token(url: str) -> str:
    return url.rsplit("/pay/", 1)[1]


def _empty(conn: Any) -> None:
    for table in reversed(db.TABLES):
        conn.execute(f"DELETE FROM {table}")


@pytest.fixture
def reset_with(monkeypatch):
    """``reset_with(build)``: Reset demo through its route, with ``build()`` in place of the seeding."""
    from app import seed

    def install(build) -> None:
        def fake_reset() -> dict[str, Any]:
            conn = db.connect()
            try:
                _empty(conn)
                build()
            finally:
                conn.close()
            return {"renewals": 1, "cast": 0, "background": 1, "reset_at": clock.iso()}

        monkeypatch.setattr(seed, "reset", fake_reset)

    return install


def test_a_pay_link_from_before_a_reset_does_not_open_or_pay_the_next_owners_payment(
    conn, client, make_renewal, reset_with
) -> None:
    rohan = make_renewal(state="payment_pending")
    rohans = _pending(conn, rohan, "HDFC_ERGO", 14210)
    old_link = _token(get_provider().create_link(rohans["id"]))
    assert client.get(f"/pay/{old_link}").status_code == 200  # works before the reset

    made: dict[str, Any] = {}

    def build() -> None:
        ananya = make_renewal(state="payment_pending", renewal_id="V2-RNW-000002", customer=ANANYA)
        made["payment"] = _pending(conn, ananya, "ICICI_LOMBARD", 34501)

    reset_with(build)
    clock.advance(minutes=5)
    assert client.post("/api/demo/reset").status_code == 200
    ananyas = made["payment"]
    assert ananyas["id"] == rohans["id"]  # the reset restarted the ids: the old link names her row

    page = client.get(f"/pay/{old_link}")
    assert page.status_code == 400 and "34,501" not in page.text and "ICICI" not in page.text
    pressed = client.post(f"/pay/{old_link}/submit", content="outcome=paid", headers=FORM)
    assert pressed.status_code == 400 and "34,501" not in pressed.text
    assert get_payment(conn, ananyas["id"])["status"] == "pending"
    assert conn.execute("SELECT COUNT(*) FROM policies").fetchone()[0] == 0

    # Her own link, made after the reset, works.
    assert client.get(f"/pay/{_token(get_provider().create_link(ananyas['id']))}").status_code == 200


def test_a_policy_pdf_link_from_before_a_reset_does_not_open_the_next_owners_policy(
    conn, client, make_renewal, reset_with
) -> None:
    from app.api.policy import pdf_link

    rohan = make_renewal(state="issued")
    rohans = _paid_with_policy(conn, rohan, "HDFC_ERGO", 14210)
    old_link = pdf_link(rohans["id"]).split("://", 1)[1].split("/", 1)[1]
    assert client.get("/" + old_link).status_code == 200

    made: dict[str, Any] = {}

    def build() -> None:
        ananya = make_renewal(state="issued", renewal_id="V2-RNW-000002", customer=ANANYA)
        made["policy"] = _paid_with_policy(conn, ananya, "ICICI_LOMBARD", 34501)

    reset_with(build)
    clock.advance(minutes=5)
    assert client.post("/api/demo/reset").status_code == 200
    assert made["policy"]["id"] == rohans["id"]

    opened = client.get("/" + old_link)
    assert opened.status_code == 403 and opened.headers["content-type"].startswith("application/json")
    new_link = pdf_link(made["policy"]["id"]).split("://", 1)[1].split("/", 1)[1]
    fresh = client.get("/" + new_link)
    assert fresh.status_code == 200 and fresh.headers["content-type"] == "application/pdf"


def test_links_still_survive_a_restart_and_the_access_session_survives_a_reset(client, monkeypatch, reset_with) -> None:
    """FR-64 stays: a restart does not end a link. A reset ends the links, not the founder's session."""
    monkeypatch.setenv("RENEWALS_ACCESS_CODE", "throwaway-test-code")
    link = security.sign_token({"payment_id": 42}, ttl_seconds=3600)
    cookie = security.make_access_cookie()
    reloaded = importlib.reload(security)
    assert reloaded.verify_token(link)["payment_id"] == 42

    reset_with(lambda: None)
    client.cookies.set(reloaded.ACCESS_COOKIE, cookie)
    assert client.post("/api/demo/reset").status_code == 200
    assert reloaded.access_cookie_ok(cookie) is True
    with pytest.raises(reloaded.TokenInvalid):
        reloaded.verify_token(link)
    assert reloaded.verify_token(reloaded.sign_token({"payment_id": 42}, ttl_seconds=3600))["payment_id"] == 42


def test_each_reset_starts_a_new_generation(client, reset_with) -> None:
    reset_with(lambda: None)
    assert client.post("/api/demo/reset").status_code == 200
    first = security.sign_token({"payment_id": 1}, ttl_seconds=3600)
    assert client.post("/api/demo/reset").status_code == 200
    with pytest.raises(security.TokenInvalid):
        security.verify_token(first)
