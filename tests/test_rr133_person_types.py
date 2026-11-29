"""RR-133: only the registration id may be a number; a number as the NAME is no person."""
from __future__ import annotations

import pytest

from app.payments import get_provider
from app.policy.posp import _scalar_text, clean_person
from tests.test_rr68_posp import make_payment


def _block(**over):
    block = {"person_id": "POSP-DEMO-0099", "name": "Tara Placeholder (sample POSP)", "role": "POSP"}
    block.update(over)
    return block


@pytest.mark.parametrize("name", [12345, -1, 0, 3.5])
def test_a_number_as_the_name_is_no_person(name):
    assert clean_person(_block(name=name)) is None


def test_a_whole_number_id_is_still_read_as_text():
    assert clean_person(_block(person_id=12345))["person_id"] == "12345"


def test_an_absurdly_large_integer_is_not_a_crash():
    assert _scalar_text(10**5000) is None
    assert clean_person(_block(person_id=10**5000)) is None


@pytest.mark.parametrize("name", [12345, -1])
async def test_an_integer_name_is_flagged_not_issued_through_the_engine(conn, make_renewal, name):
    from app.engine.conversation import handle_payment_event

    renewal = make_renewal(state="payment_pending", record={"qualified_person": _block(name=name)})
    payment = make_payment(conn, renewal)
    conn.commit()
    provider = get_provider()
    headers, raw = provider.build_event(payment, "paid")
    result = await handle_payment_event(provider.verify_callback(headers, raw))
    assert result["outcome"] == "needs a person"
    assert conn.execute("SELECT COUNT(*) FROM policies").fetchone()[0] == 0
