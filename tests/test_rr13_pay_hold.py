"""RR-13 (FR-14): a payment link tied to a price hold that has ended stays refused. Clock-controlled.

The hold ends at ``valid_until`` exactly (the chat and the pay page must agree on that second), a
payment is never created on an ended hold, and an unpaid link is refused when its quote set's hold has
ended or when a newer payment of the same renewal exists.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest

from app import clock, db
from app.models import PremiumBreakdown, Quote, make_quote_id
from app.payments import get_provider
from app.payments.service import create_payment, get_payment, link_refusal

FORM = {"content-type": "application/x-www-form-urlencoded"}


def make_quote(code: str = "SBI_GENERAL", total: int = 14210) -> Quote:
    return Quote(
        quote_id=make_quote_id(1, code), insurer_code=code, insurer_name="SBI General", cover_type="comprehensive",
        idv=750000, addons=[], ncb_percent=35,
        premium=PremiumBreakdown(own_damage=14000, ncb_discount=4900, addons=2500, third_party=2094, gst=516, total=total),
    )


def store_quote_set(conn: Any, renewal_id: int, quote: Quote, valid_until) -> int:
    cursor = conn.execute(
        "INSERT INTO quote_sets (renewal_id, inputs, quotes, valid_until, created_at) VALUES (?, '{}', '[]', ?, ?)",
        (renewal_id, clock.iso(valid_until), clock.iso()),
    )
    set_id = int(cursor.lastrowid)
    quote.quote_id = make_quote_id(set_id, quote.insurer_code)
    conn.execute("UPDATE quote_sets SET quotes = ? WHERE id = ?", (db.to_json([quote.model_dump(mode="json")]), set_id))
    return set_id


@pytest.fixture
def paying(conn, make_renewal):
    """``paying(hold=..., link=...)``: a pending payment and its link token, for a renewal in payment_pending."""

    def build(hold: timedelta = timedelta(days=7), link: timedelta | None = None, renewal: dict | None = None):
        renewal = renewal or make_renewal(state="payment_pending")
        quote = make_quote()
        store_quote_set(conn, renewal["id"], quote, clock.now() + hold)
        payment = create_payment(conn, renewal["id"], quote, clock.now() + (link if link is not None else hold))
        token = get_provider().create_link(payment["id"], ttl_seconds=30 * 24 * 3600).rsplit("/pay/", 1)[1]
        return renewal, payment, token

    return build


def test_no_payment_is_created_on_a_hold_that_has_ended(conn, make_renewal) -> None:
    renewal = make_renewal(state="insurer_chosen")
    quote = make_quote()
    store_quote_set(conn, renewal["id"], quote, clock.now())
    with pytest.raises(ValueError, match="price hold has ended"):
        create_payment(conn, renewal["id"], quote, clock.now())
    with pytest.raises(ValueError, match="price hold has ended"):
        create_payment(conn, renewal["id"], quote, clock.now() - timedelta(seconds=1))
    assert conn.execute("SELECT COUNT(*) FROM payments").fetchone()[0] == 0
    assert create_payment(conn, renewal["id"], quote, clock.now() + timedelta(seconds=1))["status"] == "pending"


def test_the_pay_page_and_the_chat_agree_on_the_last_second(client, paying) -> None:
    _, payment, token = paying()
    expires = clock.parse(payment["link_expires_at"])
    clock.set_fixed(expires - timedelta(seconds=1))
    assert client.get(f"/pay/{token}").status_code == 200
    clock.set_fixed(expires)  # the chat already says the price is no longer held
    page = client.get(f"/pay/{token}")
    assert page.status_code == 410 and "This payment link has expired" in page.text
    assert client.post(f"/pay/{token}/submit", content="outcome=paid", headers=FORM).status_code == 410
    assert get_payment(db.connect(), payment["id"])["status"] == "pending"


def test_a_link_is_refused_when_its_quote_set_hold_has_ended(conn, client, paying) -> None:
    """The quote set's hold is the rule; a link time stored later than it does not extend it."""
    _, payment, token = paying(hold=timedelta(days=1), link=timedelta(days=7))
    clock.advance(days=1)
    assert link_refusal(conn, get_payment(conn, payment["id"])) == "expired"
    assert client.get(f"/pay/{token}").status_code == 410
    assert client.post(f"/pay/{token}/submit", content="outcome=paid", headers=FORM).status_code == 410
    assert get_payment(conn, payment["id"])["status"] == "pending"


def test_an_older_link_of_the_same_renewal_is_refused(conn, client, paying) -> None:
    renewal, older, old_token = paying()
    _, newer, new_token = paying(renewal=renewal)
    assert link_refusal(conn, get_payment(conn, older["id"])) == "superseded"
    assert link_refusal(conn, get_payment(conn, newer["id"])) is None
    page = client.get(f"/pay/{old_token}")
    assert page.status_code == 410 and "Please use the latest payment link in the chat." in page.text
    assert "14,210" not in page.text
    assert client.post(f"/pay/{old_token}/submit", content="outcome=paid", headers=FORM).status_code == 410
    assert get_payment(conn, older["id"])["status"] == "pending"
    assert client.get(f"/pay/{new_token}").status_code == 200


def test_a_paid_link_still_shows_already_paid_after_the_hold(conn, client, paying) -> None:
    _, payment, token = paying()
    assert client.post(f"/pay/{token}/submit", content="outcome=paid", headers=FORM).status_code == 200
    clock.advance(days=8)
    assert link_refusal(conn, get_payment(conn, payment["id"])) is None  # a paid payment is never refused
    page = client.get(f"/pay/{token}")
    assert page.status_code == 200
