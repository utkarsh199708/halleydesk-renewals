"""Payments: the simulated payment provider and the payment table rules (PRD 11.4, FR-10 to FR-13).

``get_provider()`` is the factory the rest of the product uses. In the pilot the
payment link and issuance belong to the customer's platform (v2.0); this package
is the labelled stand-in.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.interfaces import PaymentProvider


def get_provider() -> "PaymentProvider":
    """The payment provider in use: the simulator, unless RENEWALS_PRICE_SOURCE is v2 (RR-20)."""
    from app.payments.provider import SimulatedProvider
    from app.v2.pricing_client import v2_selected  # RR-20 selection hook

    if v2_selected():
        from app.v2.payment_link_client import V2PaymentLinkClient

        return V2PaymentLinkClient()

    return SimulatedProvider()
