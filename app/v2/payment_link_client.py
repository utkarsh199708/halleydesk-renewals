"""The payment link from v2.0 behind the ``PaymentProvider`` interface (RR-20; proposed call ``request_issuance``).

v2.0 takes the money; the product never does. For a price that came from v2.0 this client

* asks v2.0 for its payment link with one idempotency key per payment (``<renewal_id>-payment-<payment_id>``),
  so asking again never makes a second payment;
* uses the link only when the whole answer validates: the same renewal and key, the amount of the stored
  payment, a short expiry still to come, and an address on v2.0's own host. Anything else is refused and
  audited (``v2_response_refused``) and no link is returned;
* never falls back to the simulated page for a v2.0 price: with v2.0 down it raises ``V2Unavailable``.

A price from the sample rate card (the demo, or the labelled fallback) is paid on the simulated page, as
today. ``verify_callback`` reads v2.0's signed result event, signed like RR-19's webhook deliveries
(``X-V2-Timestamp``, an ISO time with an offset, and ``X-V2-Signature``, ``sha256=`` HMAC of
``<timestamp>.<body>`` with the secret named by ``RENEWALS_V2_WEBHOOK_SECRET``), and still reads the
simulator's own events. The signing scheme is an assumption for v2.0's technology team.
"""

from __future__ import annotations

import hmac
import json
import os
import re
import sqlite3
from datetime import datetime
from typing import Any, Literal, Mapping
from urllib.parse import urlsplit

from pydantic import AwareDatetime, Field, StrictInt, StrictStr, ValidationError, model_validator

from app import audit, clock, db
from app.interfaces import PaymentProvider
from app.models import PaymentEvent
from app.payments.provider import CallbackRejected, SimulatedProvider
from app.payments.service import get_payment, stored_quote
from app.v2.client import LOOPBACK_HOSTS, PermanentError, sign
from app.v2.pricing_client import (
    ACTOR,
    CALLBACK_SECRET_ENV,
    UNAVAILABLE,
    ProposedCalls,
    V2Config,
    V2ResponseRefused,
    _Answer,
    as_unavailable,
    host_of,
    problems_of,
    record_failure,
    transport_for,
    v2_selected,
)

CALL = "request_issuance"
EVENT_CALL = "issuance_result_event"  # the name a refused signed result is audited under
V2_SIGNATURE_HEADER = "X-V2-Signature"
V2_TIMESTAMP_HEADER = "X-V2-Timestamp"
MAX_EVENT_AGE_SECONDS = 5 * 60
LINK_ACTION = "v2_payment_link_received"
METHOD = "v2.0"

MAX_KEY_LENGTH = 160
# A payment number has at most 18 digits, so it always fits SQLite's 64-bit INTEGER (and Python's int limits).
_KEY = re.compile(r"^(?P<renewal>[A-Za-z0-9_\-]{1,120})-payment-(?P<payment>\d{1,18})$")
_REF = r"^[A-Za-z0-9._\-]{1,64}$"
_POLICY_NUMBER = r"^[A-Z0-9][A-Z0-9_/\-]{2,63}$"


def idempotency_key_for(v2_renewal_id: str, payment_id: int) -> str:
    """The one key for a payment: a retry with it never makes a second payment."""
    return f"{v2_renewal_id}-payment-{int(payment_id)}"


def payment_id_from_key(key: str) -> int | None:
    """The payment id inside a key this product made, or None."""
    if not isinstance(key, str) or len(key) > MAX_KEY_LENGTH:
        return None
    match = _KEY.match(key)
    return int(match.group("payment")) if match else None


def _web_address(url: str) -> bool:
    """True for a plain web address we may hand to an owner: printable ASCII only, no whitespace.

    urlsplit silently drops newlines and tabs and keeps spaces, so without this an address that starts with
    v2.0's real host could carry text of its own (a second payment link) into the message the owner reads.
    """
    if not isinstance(url, str) or not url.isascii() or any(c.isspace() or not c.isprintable() for c in url):
        return False
    try:
        parts = urlsplit(url)
    except ValueError:
        return False  # not an address at all
    if parts.username is not None or parts.password is not None:
        return False  # no user or password in a link we hand to an owner
    if host_of(url) is None:
        return False  # no host, or a port that cannot be read
    if parts.scheme == "https":
        return bool(parts.hostname)
    return parts.scheme == "http" and parts.hostname in LOOPBACK_HOSTS  # plain http only for the local stub


# ------------------------------------------------------------------------------------------------- the answers' shapes


class V2LinkAnswer(_Answer):
    renewal_id: StrictStr
    idempotency_key: StrictStr
    payment_url: StrictStr = Field(min_length=1, max_length=2048)
    payment_ref: StrictStr = Field(pattern=_REF)
    amount: StrictInt = Field(gt=0)
    expires_at: AwareDatetime


class V2IssuanceResult(_Answer):
    """v2.0's result for one payment: the body of its signed callback, or the answer to a poll."""

    event_id: StrictStr | None = Field(default=None, max_length=64)
    renewal_id: StrictStr
    idempotency_key: StrictStr = Field(max_length=MAX_KEY_LENGTH, pattern=_KEY.pattern)
    payment_ref: StrictStr = Field(pattern=_REF)
    status: Literal["pending", "paid", "failed"]
    amount: StrictInt = Field(gt=0)
    insurer_code: StrictStr
    policy_number: StrictStr | None = Field(default=None, pattern=_POLICY_NUMBER)
    policy_pdf_url: StrictStr | None = Field(default=None, max_length=2048)
    occurred_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def _consistent(self) -> "V2IssuanceResult":
        if self.policy_number is not None and self.status != "paid":
            raise ValueError("a policy number is given for a payment that is not paid")
        if self.policy_number is not None and not self.policy_pdf_url:
            raise ValueError("a policy number is given without its document")
        if self.policy_pdf_url is not None and self.policy_number is None:
            raise ValueError("a document is given without a policy number")
        if self.policy_pdf_url is not None and not _web_address(self.policy_pdf_url):
            raise ValueError("the document address is not a web address")
        if self.status != "pending" and self.occurred_at is None:
            raise ValueError("a final result needs occurred_at")
        return self

    @property
    def confirms_issuance(self) -> bool:
        """True only when v2.0 says the payment is paid and names the issued policy."""
        return self.status == "paid" and self.policy_number is not None


def parse_result(body: Any) -> V2IssuanceResult:
    """Read one v2.0 result. Raises ValidationError or ValueError when it does not validate."""
    if not isinstance(body, dict):
        raise ValueError("the result is not an object")
    return V2IssuanceResult.model_validate(body)


def check_result(result: V2IssuanceResult, *, v2_renewal_id: str, payment: Mapping[str, Any], link: Mapping[str, Any]) -> list[str]:
    """What makes a valid result disagree with our records. An empty list means it belongs to this payment."""
    problems = []
    if result.renewal_id != v2_renewal_id:
        problems.append("renewal_id: not this payment's renewal")
    if result.idempotency_key != link["idempotency_key"]:
        problems.append("idempotency_key: not this payment's key")
    if result.payment_ref != link["payment_ref"]:
        problems.append("payment_ref: not the reference v2.0 gave for this payment")
    if result.amount != payment["amount"]:
        problems.append("amount: not the amount of this payment")
    if result.insurer_code != payment["insurer_code"]:
        problems.append("insurer_code: not the insurer the owner chose")
    if result.policy_pdf_url is not None and host_of(result.policy_pdf_url) != link["payment_host"]:
        problems.append("policy_pdf_url: not on v2.0's host")
    return problems


def verify_v2_result(headers: Mapping[str, str], raw_body: bytes) -> V2IssuanceResult:
    """Check the signature and the age of a v2.0 result event, then read it. Raises ``CallbackRejected``."""
    lowered = {str(name).lower(): value for name, value in headers.items()}
    secret = os.environ.get(CALLBACK_SECRET_ENV)
    if not secret:
        raise CallbackRejected("not_configured", f"{CALLBACK_SECRET_ENV} is not set: no v2.0 result can be trusted.")
    timestamp = str(lowered.get(V2_TIMESTAMP_HEADER.lower()) or "").strip()
    signature = str(lowered.get(V2_SIGNATURE_HEADER.lower()) or "")
    if not timestamp or not signature or not hmac.compare_digest(sign(secret, timestamp, raw_body), signature):
        raise CallbackRejected("bad_signature", "The signature does not match.")
    try:
        sent_at = datetime.fromisoformat(timestamp)
        if sent_at.utcoffset() is None:
            raise ValueError
    except ValueError:
        raise CallbackRejected("bad_timestamp", "The timestamp is not an ISO date-time with an offset.") from None
    if abs((clock.now() - sent_at).total_seconds()) > MAX_EVENT_AGE_SECONDS:
        raise CallbackRejected("stale_timestamp", "The event is older than 5 minutes, or from the future.")
    try:
        return parse_result(json.loads(raw_body))
    except (ValueError, ValidationError):
        raise CallbackRejected("malformed", "The event could not be read.") from None


def link_details(conn: sqlite3.Connection, payment_id: int) -> dict[str, Any] | None:
    """The latest validated v2.0 link on record for a payment (without its address), or None."""
    for row in reversed(audit.list(conn, action=LINK_ACTION, actor=ACTOR)):
        if row["detail"].get("payment_id") == int(payment_id):
            return dict(row["detail"])
    return None


def is_v2_priced(quote: Mapping[str, Any] | None) -> bool:
    """True when the stored quote behind a payment came from v2.0."""
    return bool(quote and quote.get("v2_quote_ref"))


def result_problems(
    conn: sqlite3.Connection, result: V2IssuanceResult, payment_id: int
) -> tuple[int | None, list[str]]:
    """(renewals.id, problems) for a v2.0 result against payment ``payment_id``. No problems: it belongs."""
    payment = get_payment(conn, payment_id)
    if payment is None:
        return None, ["idempotency_key: names no payment here"]
    if not is_v2_priced(stored_quote(conn, payment)):
        return payment["renewal_id"], ["payment: priced by the sample rate card, not by v2.0"]
    link = link_details(conn, payment_id)
    if link is None:
        return payment["renewal_id"], ["payment: no v2.0 link on record"]
    renewal = conn.execute("SELECT v2_renewal_id FROM renewals WHERE id = ?", (payment["renewal_id"],)).fetchone()
    v2_renewal_id = renewal["v2_renewal_id"] if renewal is not None else ""
    return payment["renewal_id"], check_result(result, v2_renewal_id=v2_renewal_id, payment=payment, link=link)


# ----------------------------------------------------------------------------------------------------------- client


class V2PaymentLinkClient:
    """Implements ``PaymentProvider``: v2.0's link for a v2.0 price, the simulated page for a sample price."""

    def __init__(
        self, transport: ProposedCalls | None = None, config: V2Config | None = None,
        simulator: SimulatedProvider | None = None,
    ) -> None:
        self.config = config or V2Config.from_env()
        self.transport = transport or transport_for(self.config)
        self.simulator = simulator or SimulatedProvider()

    def create_link(self, payment_id: int, *, conn: sqlite3.Connection | None = None) -> str:
        """The payment link for this payment. Takes ``conn`` (and never commits) or opens its own.

        Raises ``V2Unavailable`` or ``V2ResponseRefused`` for a v2.0 price that gets no valid link; both are audited.
        """
        own = conn is None
        if own:
            conn = db.connect()
        try:
            return self._create_link(conn, int(payment_id))
        finally:
            if own:
                conn.close()

    def link_details(self, conn: sqlite3.Connection, payment_id: int) -> dict[str, Any] | None:
        """See ``link_details``."""
        return link_details(conn, payment_id)

    def _create_link(self, conn: sqlite3.Connection, payment_id: int) -> str:
        payment = get_payment(conn, payment_id)
        if payment is None:
            raise ValueError(f"There is no payment {payment_id}.")
        quote = stored_quote(conn, payment)
        if not is_v2_priced(quote):
            return self.simulator.create_link(payment_id)  # a sample price: the simulated page, as today
        renewal = conn.execute("SELECT v2_renewal_id FROM renewals WHERE id = ?", (payment["renewal_id"],)).fetchone()
        v2_renewal_id = renewal["v2_renewal_id"]
        payload = {
            "renewal_id": v2_renewal_id,
            "v2_quote_ref": quote["v2_quote_ref"],
            "idempotency_key": idempotency_key_for(v2_renewal_id, payment_id),
        }
        previous = link_details(conn, payment_id)
        try:
            answer = self._validated(self.transport.call(CALL, payload), payload, payment)
            if previous is not None and previous["payment_ref"] != answer.payment_ref:
                raise V2ResponseRefused(
                    CALL, "the answer breaks idempotency", ["payment_ref: differs from the first answer for this key"]
                )
        except UNAVAILABLE as error:
            record_failure(conn, payment["renewal_id"], CALL, error)
            raise as_unavailable(CALL, error) from None
        except PermanentError as error:
            record_failure(conn, payment["renewal_id"], CALL, error)
            raise
        detail = {
            "payment_id": payment_id,
            "payment_ref": answer.payment_ref,
            "amount": answer.amount,
            "expires_at": clock.iso(answer.expires_at),
            "idempotency_key": answer.idempotency_key,
            "payment_host": host_of(answer.payment_url),
        }
        if detail != previous:
            audit.record(conn, payment["renewal_id"], ACTOR, LINK_ACTION, detail)
        return answer.payment_url

    def _validated(self, body: Any, payload: dict[str, Any], payment: Mapping[str, Any]) -> V2LinkAnswer:
        if not isinstance(body, dict):
            raise V2ResponseRefused(CALL, "the answer does not validate", ["answer: not an object"])
        try:
            answer = V2LinkAnswer.model_validate(body)
        except ValidationError as error:
            raise V2ResponseRefused(CALL, "the answer does not validate", problems_of(error)) from None
        now = clock.now()
        problems = []
        if answer.renewal_id != payload["renewal_id"]:
            problems.append("renewal_id: not the renewal that was asked for")
        if answer.idempotency_key != payload["idempotency_key"]:
            problems.append("idempotency_key: not the key that was sent")
        if answer.amount != payment["amount"]:
            problems.append("amount: not the amount of the stored payment")
        if answer.expires_at <= now:
            problems.append("expires_at: already passed")
        elif (answer.expires_at - now).total_seconds() > self.config.link_max_minutes * 60:
            problems.append(f"expires_at: later than {self.config.link_max_minutes} minutes from now")
        if not _web_address(answer.payment_url):
            problems.append("payment_url: not a web address")
        elif not self.config.base_url or host_of(answer.payment_url) != host_of(self.config.base_url):
            problems.append("payment_url: not on v2.0's host")
        if problems:
            raise V2ResponseRefused(CALL, "the answer does not validate", problems)
        return answer

    def verify_callback(
        self, headers: Mapping[str, str], raw_body: bytes, *, conn: sqlite3.Connection | None = None
    ) -> PaymentEvent:
        """A v2.0 result event (paid or failed) as a ``PaymentEvent``; the simulator's own events as today.

        Raises ``CallbackRejected``. A result that is not final (``pending``) is not a payment event. A
        signed result becomes an event only when it belongs to a payment made on v2.0's link: a payment
        priced by v2.0, with its link on record, and the same renewal, key, reference, amount and insurer.
        Anything else is refused (``does_not_match``) and audited as ``v2_response_refused``. Reads with
        ``conn`` (and writes only that audit row, never committing), or opens its own connection.
        """
        if V2_SIGNATURE_HEADER.lower() not in {str(name).lower() for name in headers}:
            return self.simulator.verify_callback(headers, raw_body)
        result = verify_v2_result(headers, raw_body)
        payment_id = payment_id_from_key(result.idempotency_key)
        if result.status == "pending" or payment_id is None:
            raise CallbackRejected("malformed", "The event is not a final payment result.")
        own = conn is None
        if own:
            conn = db.connect()
        try:
            renewal_id, problems = result_problems(conn, result, payment_id)
            if problems:
                record_failure(conn, renewal_id, EVENT_CALL, V2ResponseRefused(
                    EVENT_CALL, "the event does not belong to a payment made on v2.0's link", problems
                ))
                raise CallbackRejected("does_not_match", "The event does not belong to a payment made on v2.0's link.")
        finally:
            if own:
                conn.close()
        return PaymentEvent(
            payment_id=payment_id, provider_ref=result.payment_ref, status=result.status, amount=result.amount,
            occurred_at=result.occurred_at, method=METHOD, event_id=result.event_id,
        )

    def build_event(self, payment_row: Mapping[str, Any], outcome: str) -> tuple[dict[str, str], bytes]:
        """Simulator only: v2.0 builds its own events (the local stub does it in tests)."""
        return self.simulator.build_event(payment_row, outcome)


def get_payment_link_provider() -> PaymentProvider:
    """The payment provider chosen by ``RENEWALS_PRICE_SOURCE``: the simulator unless it says ``v2``."""
    if v2_selected():
        return V2PaymentLinkClient()
    return SimulatedProvider()
