"""RR-125 (F25-C11): the pay page while a person holds the conversation is served with HTTP 200.

The hold is an expected state, not a client error, so a normal walk leaves the browser console clean.
The page keeps the hold copy and shows no Pay button. Pressing a button on a page held open from before
the hold is still refused (the POST is a refused action and keeps its 409).
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest

from app import clock, db
from app.config import get_settings
from app.models import PremiumBreakdown, Quote, make_quote_id
from app.payments import get_provider
from app.payments.service import create_payment, get_payment

FORM = {"content-type": "application/x-www-form-urlencoded"}


@pytest.fixture
def held_link(conn, make_renewal) -> tuple[dict[str, Any], str]:
    """A pending payment and its link token, for a renewal in payment_pending that a person holds."""
    renewal = make_renewal(state="payment_pending", handled_by="operator")
    quote = Quote(
        quote_id=make_quote_id(1, "SBI_GENERAL"), insurer_code="SBI_GENERAL", insurer_name="SBI General",
        cover_type="comprehensive", idv=750000, addons=[], ncb_percent=35,
        premium=PremiumBreakdown(own_damage=14000, ncb_discount=4900, addons=2500, third_party=2094, gst=516, total=14210),
    )
    hold = clock.now() + timedelta(days=7)
    cursor = conn.execute(
        "INSERT INTO quote_sets (renewal_id, inputs, quotes, valid_until, created_at) VALUES (?, '{}', '[]', ?, ?)",
        (renewal["id"], clock.iso(hold), clock.iso()),
    )
    set_id = int(cursor.lastrowid)
    quote.quote_id = make_quote_id(set_id, "SBI_GENERAL")
    conn.execute("UPDATE quote_sets SET quotes = ? WHERE id = ?", (db.to_json([quote.model_dump(mode="json")]), set_id))
    payment = create_payment(conn, renewal["id"], quote, hold)
    return payment, get_provider().create_link(payment["id"]).rsplit("/pay/", 1)[1]


def test_the_on_hold_pay_page_is_served_with_200(client, held_link) -> None:
    _, token = held_link
    page = client.get(f"/pay/{token}")
    assert page.status_code == 200
    assert "This payment is on hold" in page.text
    assert f"A member of the {get_settings().partner_name} team is helping with this renewal" in page.text
    assert "Nothing was charged." in page.text
    assert "<form" not in page.text and "Pay ₹" not in page.text and "<button" not in page.text


def test_a_press_on_hold_is_still_refused_and_changes_nothing(conn, client, held_link) -> None:
    payment, token = held_link
    pressed = client.post(f"/pay/{token}/submit", content="outcome=paid", headers=FORM)
    assert pressed.status_code == 409 and "This payment is on hold" in pressed.text
    after = get_payment(conn, payment["id"])
    assert after["status"] == "pending" and after["attempts"] == 0
