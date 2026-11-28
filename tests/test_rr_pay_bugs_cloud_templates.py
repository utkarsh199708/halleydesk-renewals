"""RR-104/RR-105 with the WhatsApp Cloud adapter (rr-18): the two no-policy receipts have approved Cloud
templates, so on the Cloud channel the late payer gets them too.

The adapter sends a template only when its text matches the approved wording word for word, and the
approved wording carries no demo-only line: a message still carrying "(Demo: ...)" is refused rather than
sent to a real owner, exactly like ``payment_received`` (``tests/test_rr18_cloud_send.py``).
"""

from __future__ import annotations

from typing import Any

import pytest

from app.channel import whatsapp_cloud as wc
from app.channel.templates import TEMPLATE_NAMES, render
from app.config import get_settings
from app.interfaces import ChannelRefused

DEMO_LINE = " (Demo: simulated payment.)"
NEW = ("payment_received_no_policy", "payment_received_hold_ended")


def _row(conn: Any, renewal_id: int) -> dict[str, Any]:
    return dict(conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal_id,)).fetchone())


@pytest.mark.parametrize("name", NEW)
def test_the_no_policy_receipts_have_approved_cloud_templates(conn, make_renewal, name) -> None:
    assert name in TEMPLATE_NAMES and name in wc.TEMPLATE_SPECS
    message = render(name, _row(conn, make_renewal()["id"]), amount=12345, provider_ref="DEMO-PAY-00A0B0")
    assert message.text.endswith(DEMO_LINE)
    real = message.model_copy(update={"text": message.text[: -len(DEMO_LINE)]})  # what a real build sends
    spec, values = wc.match_template(real)
    assert spec.name == name and spec.source == name
    assert values == ["₹12,345", "DEMO-PAY-00A0B0", get_settings().partner_name]


@pytest.mark.parametrize("name", ("payment_received",) + NEW)
def test_a_no_policy_receipt_still_carrying_the_demo_line_is_refused_like_the_plain_receipt(conn, make_renewal, name) -> None:
    message = render(name, _row(conn, make_renewal()["id"]), amount=12345, provider_ref="DEMO-PAY-00A0B0")
    with pytest.raises(ChannelRefused, match="approved template"):
        wc.match_template(message)
