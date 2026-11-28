"""The simulated payment provider (D-17).

It makes the pay link, and builds and checks the signed events a real provider
would send. An event is a raw JSON body plus two headers:

* ``X-Demo-Timestamp``: seconds since 1970 when it was made;
* ``X-Demo-Signature``: hex HMAC-SHA256 over ``"<timestamp>." + raw body``.

``verify_callback`` is the only way an event becomes a ``PaymentEvent``.
"""

from __future__ import annotations

import json
import secrets
from typing import Any, Mapping

from pydantic import ValidationError

from app import clock
from app.config import get_settings
from app.models import PaymentEvent
from app.security import hmac_sign, hmac_verify, row_key, sign_token

SIGNATURE_HEADER = "X-Demo-Signature"
TIMESTAMP_HEADER = "X-Demo-Timestamp"
MAX_EVENT_AGE_SECONDS = 5 * 60


class CallbackRejected(ValueError):
    """The event cannot be trusted. ``code`` is a short word for the audit row."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def new_provider_ref() -> str:
    """A payment reference such as DEMO-PAY-7F3A21."""
    return "DEMO-PAY-" + secrets.token_hex(3).upper()


def _signed_bytes(timestamp: str, raw_body: bytes) -> bytes:
    return timestamp.encode("ascii") + b"." + raw_body


class SimulatedProvider:
    """Implements ``PaymentProvider`` for the demo. No money moves."""

    def create_link(self, payment_id: int, ttl_seconds: int | None = None) -> str:
        """``<base>/pay/<signed token>``. The token holds only the payment id and its expiry; its key is bound
        to the payment's ``created_at`` (RR-101), so it opens this row and no later one with the same id."""
        from app.payments.service import payment_stamp

        settings = get_settings()
        ttl = ttl_seconds if ttl_seconds is not None else settings.quote_valid_hours * 3600
        token = sign_token({"payment_id": int(payment_id)}, ttl, key=row_key(payment_stamp(payment_id)))
        return f"{settings.base_url}/pay/{token}"

    def build_event(
        self, payment_row: Mapping[str, Any], outcome: str, *, provider_ref: str | None = None
    ) -> tuple[dict[str, str], bytes]:
        """A signed event for this payment: ``outcome`` is 'paid' or 'failed'. Returns (headers, raw body).

        ``provider_ref`` fixes the reference; the seeder uses it so that every reset builds the
        same receipts. Left out, a new random reference is made, as a real provider would.
        """
        if outcome not in ("paid", "failed"):
            raise ValueError("The outcome must be 'paid' or 'failed'.")
        ref = provider_ref or new_provider_ref()
        body = {
            "event_id": ref,
            "payment_id": int(payment_row["id"]),
            "provider_ref": ref,
            "status": outcome,
            "amount": int(payment_row["amount"]),
            "occurred_at": clock.iso(),
            "method": "simulated",
        }
        raw = json.dumps(body, separators=(",", ":"), sort_keys=True).encode("utf-8")
        timestamp = str(int(clock.now().timestamp()))
        signature = hmac_sign(_signed_bytes(timestamp, raw))
        return {TIMESTAMP_HEADER: timestamp, SIGNATURE_HEADER: signature, "Content-Type": "application/json"}, raw

    def verify_callback(self, headers: Mapping[str, str], raw_body: bytes) -> PaymentEvent:
        """Check the signature and the age, then read the event. Raises ``CallbackRejected``."""
        lowered = {str(name).lower(): value for name, value in headers.items()}
        timestamp = (lowered.get(TIMESTAMP_HEADER.lower()) or "").strip()
        signature = lowered.get(SIGNATURE_HEADER.lower())
        if not timestamp.isascii() or not timestamp.isdigit() or not hmac_verify(
            _signed_bytes(timestamp, raw_body), signature
        ):
            raise CallbackRejected("bad_signature", "The signature does not match.")
        age = clock.now().timestamp() - int(timestamp)
        if abs(age) > MAX_EVENT_AGE_SECONDS:
            raise CallbackRejected("stale_timestamp", "The event is older than 5 minutes.")
        try:
            return PaymentEvent.model_validate(json.loads(raw_body))
        except (ValueError, ValidationError):
            raise CallbackRejected("malformed", "The event could not be read.") from None
