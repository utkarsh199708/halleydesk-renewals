"""Issuance from v2.0 behind the product's ``issue_policy`` interface (RR-20).

v2.0 issues the policy; the product never does. For a payment made on v2.0's link, ``issue_policy``
records a policy only on v2.0's confirmation: a result that says ``paid`` and names the issued policy,
either received as v2.0's signed event (``record_confirmation``) or read back by polling the proposed
``get_issuance_result``. The policy number and the document are v2.0's; none is made up.

A result that does not validate, or does not belong to this payment (another renewal, key, reference,
amount or insurer, or a document off v2.0's host), is refused and audited and records nothing. With v2.0
down, nothing is recorded and ``PolicyRefused`` says that v2.0 could not be reached. A payment for a
price from the sample rate card is issued by the simulator, as today.
"""

from __future__ import annotations

import sqlite3
from typing import Any, Mapping, Protocol, runtime_checkable

from pydantic import ValidationError

from app import audit, clock
from app.db import from_json, to_json
from app.payments.provider import CallbackRejected
from app.payments.service import get_payment, stored_quote
from app.policy import issue
from app.policy.issue import PREMIUM_LINES, PolicyRefused
from app.v2.client import PermanentError
from app.v2.payment_link_client import (
    METHOD,
    V2IssuanceResult,
    check_result,
    is_v2_priced,
    link_details,
    parse_result,
    payment_id_from_key,
    verify_v2_result,
)
from app.v2.pricing_client import (
    ACTOR,
    SOURCE_V2,
    UNAVAILABLE,
    ProposedCalls,
    V2Config,
    V2ResponseRefused,
    problems_of,
    record_failure,
    transport_for,
    v2_selected,
)

CALL = "get_issuance_result"
CONFIRMED_ACTION = "v2_issuance_confirmed"
NOT_CONFIRMED = "v2.0 has not confirmed the policy for this payment yet. Nothing was recorded."
NOT_REACHED = "v2.0 could not be reached to confirm the policy. Nothing was recorded."
NOT_VALID = "v2.0's answer about the policy does not validate. Nothing was recorded."
DISAGREES = "v2.0 reports this payment as failed, but it is paid here. Nothing was recorded; a person must check."
NOT_V2_MONEY = "This payment is marked as taken by v2.0, but its price did not come from v2.0. Nothing was recorded."
OTHER_REFERENCE = "This payment was settled under a reference v2.0 did not give for its link. Nothing was recorded."
DISAGREES_ACTION = "v2_status_disagrees"


@runtime_checkable
class Issuer(Protocol):
    """What issues the policy for a paid payment: the simulator in the demo, v2.0 in the pilot."""

    def issue_policy(self, conn: sqlite3.Connection, payment_id: int) -> dict[str, Any]:
        """The policy, in the shape ``app.policy.issue.issue_policy`` returns. Raises PolicyRefused. Never commits."""
        ...


class DemoIssuer:
    """The simulated issuance, exactly as today (``app.policy.issue.issue_policy``)."""

    def issue_policy(self, conn: sqlite3.Connection, payment_id: int) -> dict[str, Any]:
        return issue.issue_policy(conn, payment_id)


def _stored_confirmation(conn: sqlite3.Connection, payment_id: int) -> dict[str, Any] | None:
    for row in reversed(audit.list(conn, action=CONFIRMED_ACTION, actor=ACTOR)):
        if row["detail"].get("payment_id") == int(payment_id):
            return dict(row["detail"])
    return None


class V2IssuanceClient:
    """Records the policy v2.0 issued, and only once v2.0 has confirmed it."""

    def __init__(self, transport: ProposedCalls | None = None, config: V2Config | None = None) -> None:
        self.config = config or V2Config.from_env()
        self.transport = transport or transport_for(self.config)

    # ------------------------------------------------------------------------------------------- issue_policy

    def issue_policy(self, conn: sqlite3.Connection, payment_id: int) -> dict[str, Any]:
        """The policy for a paid payment. Called again, it returns the same policy. Never commits.

        Raises ``PolicyRefused`` unless the payment is ``paid`` here and, for a v2.0 price, v2.0 has
        confirmed the issued policy.
        """
        payment = get_payment(conn, payment_id)
        if payment is None:
            raise PolicyRefused("There is no such payment.")
        if payment["status"] != "paid":
            raise PolicyRefused("A policy is issued only for a payment that is paid.")
        quote = stored_quote(conn, payment)
        if not is_v2_priced(quote):
            if payment["method"] == METHOD:
                # A v2.0 event can never be accepted for a sample price; if one got in, issue nothing.
                _refuse(conn, payment, "payment", ["payment: settled by v2.0 but priced by the sample rate card"])
                raise PolicyRefused(NOT_V2_MONEY)
            return issue.issue_policy(conn, payment["id"])  # a sample price: the simulator, as today

        existing = conn.execute("SELECT id FROM policies WHERE renewal_id = ?", (payment["renewal_id"],)).fetchone()
        if existing is not None:
            return issue.get_policy(conn, existing["id"])  # type: ignore[return-value]
        link = link_details(conn, payment["id"])
        if link is None:
            raise PolicyRefused("No v2.0 payment link is on record for this payment. Nothing was recorded.")
        if payment["provider_ref"] != link["payment_ref"]:
            _refuse(conn, payment, "payment", ["provider_ref: not the reference v2.0 gave for this payment's link"])
            raise PolicyRefused(OTHER_REFERENCE)
        confirmation = _stored_confirmation(conn, payment["id"])
        if confirmation is None:
            result = self._poll(conn, payment, link)
            if result.status == "failed":
                audit.record(conn, payment["renewal_id"], ACTOR, DISAGREES_ACTION,
                             {"call": CALL, "payment_id": payment["id"], "here": payment["status"], "v2": "failed"})
                raise PolicyRefused(DISAGREES)
            if not result.confirms_issuance:
                raise PolicyRefused(NOT_CONFIRMED)
            confirmation = _store_confirmation(conn, payment, result)
        return _record_policy(conn, payment, quote or {}, confirmation)

    def _poll(self, conn: sqlite3.Connection, payment: Mapping[str, Any], link: Mapping[str, Any]) -> V2IssuanceResult:
        v2_renewal_id = _v2_renewal_id(conn, payment["renewal_id"])
        payload = {"renewal_id": v2_renewal_id, "payment_ref": link["payment_ref"]}
        try:
            body = self.transport.call(CALL, payload)
            try:
                result = parse_result(body)
            except ValidationError as error:
                raise V2ResponseRefused(CALL, "the answer does not validate", problems_of(error)) from None
            except ValueError as error:
                raise V2ResponseRefused(CALL, "the answer does not validate", [f"answer: {error}"]) from None
            problems = check_result(result, v2_renewal_id=v2_renewal_id, payment=payment, link=link)
            if problems:
                raise V2ResponseRefused(CALL, "the answer does not belong to this payment", problems)
        except UNAVAILABLE as error:
            record_failure(conn, payment["renewal_id"], CALL, error)
            raise PolicyRefused(NOT_REACHED) from None
        except PermanentError as error:
            record_failure(conn, payment["renewal_id"], CALL, error)
            raise PolicyRefused(NOT_VALID) from None
        return result

    # ------------------------------------------------------------------------------------- the signed event

    def record_confirmation(self, conn: sqlite3.Connection, headers: Mapping[str, str], raw_body: bytes) -> dict[str, Any]:
        """Keep v2.0's signed result for a payment so ``issue_policy`` needs no call. Never commits.

        Returns ``{"outcome": "recorded" | "duplicate" | "not_final" | "rejected", "reason"}``. A result
        that fails its signature, does not validate or does not belong to the payment is ``rejected``
        (audited as ``v2_response_refused`` when it reached the payment checks).
        """
        try:
            result = verify_v2_result(headers, raw_body)
        except CallbackRejected as error:
            return {"outcome": "rejected", "reason": error.code}
        payment_id = payment_id_from_key(result.idempotency_key)
        payment = get_payment(conn, payment_id) if payment_id is not None else None
        if payment is None:
            return {"outcome": "rejected", "reason": "unknown_payment"}
        link = link_details(conn, payment["id"])
        problems = ["payment: no v2.0 link on record"] if link is None else check_result(
            result, v2_renewal_id=_v2_renewal_id(conn, payment["renewal_id"]), payment=payment, link=link
        )
        if problems:
            _refuse(conn, payment, "issuance_result_event", problems)
            return {"outcome": "rejected", "reason": "does_not_match"}
        if not result.confirms_issuance:
            return {"outcome": "not_final", "reason": result.status}
        stored = _stored_confirmation(conn, payment["id"])
        if stored is not None:
            if stored["policy_number"] == result.policy_number:
                return {"outcome": "duplicate", "reason": None}
            _refuse(conn, payment, "issuance_result_event", ["policy_number: differs from the one on record"])
            return {"outcome": "rejected", "reason": "conflicting_policy"}
        _store_confirmation(conn, payment, result)
        return {"outcome": "recorded", "reason": None}


def _refuse(conn: sqlite3.Connection, payment: Mapping[str, Any], call: str, problems: list[str]) -> None:
    record_failure(conn, payment["renewal_id"], call, V2ResponseRefused(call, "does not belong to this payment", problems))


def _v2_renewal_id(conn: sqlite3.Connection, renewal_id: int) -> str:
    row = conn.execute("SELECT v2_renewal_id FROM renewals WHERE id = ?", (renewal_id,)).fetchone()
    if row is None:
        raise PolicyRefused("The renewal behind this payment is missing.")
    return row["v2_renewal_id"]


def _store_confirmation(conn: sqlite3.Connection, payment: Mapping[str, Any], result: V2IssuanceResult) -> dict[str, Any]:
    detail = {
        "payment_id": payment["id"],
        "payment_ref": result.payment_ref,
        "event_id": result.event_id,
        "policy_number": result.policy_number,
        "policy_pdf_url": result.policy_pdf_url,
        "insurer_code": result.insurer_code,
        "amount": result.amount,
        "confirmed_at": clock.iso(result.occurred_at) if result.occurred_at else None,
    }
    audit.record(conn, payment["renewal_id"], ACTOR, CONFIRMED_ACTION, detail)
    return detail


def _record_policy(
    conn: sqlite3.Connection, payment: Mapping[str, Any], quote: Mapping[str, Any], confirmation: Mapping[str, Any]
) -> dict[str, Any]:
    """Store the policy v2.0 issued, in the shape of the demo's policy, marked ``issued_by: v2.0``."""
    renewal = conn.execute("SELECT * FROM renewals WHERE id = ?", (payment["renewal_id"],)).fetchone()
    if renewal is None:
        raise PolicyRefused("The renewal behind this payment is missing.")
    record = from_json(renewal["record"], {})
    quote_set = conn.execute("SELECT inputs FROM quote_sets WHERE id = ?", (payment["quote_set_id"],)).fetchone()
    inputs = from_json(quote_set["inputs"], {}) if quote_set is not None else {}
    start, end = issue._period(inputs if isinstance(inputs, dict) else {}, record)
    premium = quote.get("premium") or {}
    vehicle, customer, dealer = record.get("vehicle", {}), record.get("customer", {}), record.get("dealer", {})
    number = confirmation["policy_number"]
    body: dict[str, Any] = {
        "policy_number": number,
        "insurer_code": payment["insurer_code"],
        "insurer_name": quote.get("insurer_name", payment["insurer_code"]),
        "cover_type": quote["cover_type"],
        "start_date": start,
        "end_date": end,
        "idv": quote["idv"],
        "ncb_percent": quote.get("ncb_percent", 0),
        "addons": list(quote.get("addons", [])),
        "premium": {line: int(premium.get(line, 0) or 0) for line in PREMIUM_LINES},
        "previous_policy_number": record.get("policy", {}).get("policy_number", ""),
        "owner": {
            "name": customer.get("full_name", renewal["owner_name"]),
            "mobile": customer.get("mobile_e164", renewal["mobile"]),
            "email": customer.get("email"),
        },
        "vehicle": {key: vehicle.get(key) for key in (
            "registration_number", "make", "model", "variant", "fuel", "manufacture_year")},
        "dealer": {key: dealer.get(key) for key in ("dealer_code", "dealer_name", "city")},
        "issued_by": SOURCE_V2,
        "policy_pdf_url": confirmation["policy_pdf_url"],
        "payment_ref": confirmation["payment_ref"],
        "v2_quote_ref": quote.get("v2_quote_ref"),
        "price_source": quote.get("price_source", SOURCE_V2),
        "price_as_of": quote.get("price_as_of"),
    }
    try:
        cursor = conn.execute(
            "INSERT INTO policies (renewal_id, payment_id, policy_number, policy, issued_at) VALUES (?, ?, ?, ?, ?)",
            (payment["renewal_id"], payment["id"], number, to_json(body), clock.iso()),
        )
    except sqlite3.IntegrityError:
        existing = conn.execute("SELECT id FROM policies WHERE renewal_id = ?", (payment["renewal_id"],)).fetchone()
        if existing is None:
            raise PolicyRefused("v2.0's policy number is already on record for another renewal.") from None
        return issue.get_policy(conn, existing["id"])  # type: ignore[return-value]
    policy_id = int(cursor.lastrowid)
    audit.record(
        conn, payment["renewal_id"], "system", "policy_issued",
        {"policy_id": policy_id, "policy_number": number, "insurer_code": payment["insurer_code"], "issued_by": SOURCE_V2},
    )
    return issue.get_policy(conn, policy_id)  # type: ignore[return-value]


def get_issuer() -> Issuer:
    """The issuer chosen by ``RENEWALS_PRICE_SOURCE``: the simulator unless it says ``v2``."""
    if v2_selected():
        return V2IssuanceClient()
    return DemoIssuer()
