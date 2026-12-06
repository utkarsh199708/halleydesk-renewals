"""Create Section II endorsement cases in SolutionAI (RR-168).

Halley never prices the cover: ``premium_inr`` must come from the insurer schedule
in ``app/data/section_ii_premiums.json``. The mock stores cases in
``solutionai_cases`` so the console inbox can show the endorsement with its
timestamp. A configured HTTP base posts the same payload to SolutionAI.

Network I/O for the HTTP client is intentionally separated from SQLite writes so
callers can run ``deliver_section_ii`` outside a ``BEGIN IMMEDIATE`` transaction
(PRD 11.4: no long work while a write lock is held).
"""

from __future__ import annotations

import ipaddress
import json
import logging
import os
import secrets
import sqlite3
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from typing import Any, Mapping
from urllib.parse import urlsplit

from app import audit, clock, db

log = logging.getLogger("renewals.solutionai")

BASE_URL_ENV = "RENEWALS_SOLUTIONAI_BASE_URL"
TOKEN_ENV = "RENEWALS_SOLUTIONAI_TOKEN"
TIMEOUT_ENV = "RENEWALS_SOLUTIONAI_TIMEOUT_SECONDS"
CHANNEL_ENV = "RENEWALS_CHANNEL"
WA_API_BASE_ENV = "RENEWALS_WA_API_BASE"

ENDORSEMENT_TYPE_SECTION_II = "Section II — Occupant / Pillion"
"""Primary endorsement type string for the SolutionAI case (RR-164 / RR-168).

Until RR-164 lands the dedicated catalogue row, SolutionAI may also accept the
existing classification label ``Add-on / Coverage``; the payload always includes
both ``endorsement_type`` and ``endorsement_types``.
"""

ADDON_COVERAGE_ALIAS = "Add-on / Coverage"
INTAKE_PATH = "/api/v1/intake/whatsapp-section-ii"
LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")
DEFAULT_TIMEOUT_SECONDS = 10.0


@dataclass(frozen=True)
class SectionIIEndorsementRequest:
    """One YES-accepted Section II mid-term add-on, ready for SolutionAI."""

    renewal_id: int
    v2_renewal_id: str
    policy_number: str
    insurer_code: str
    insurer_name: str
    customer_name: str
    mobile_e164: str
    vehicle_registration: str
    vehicle_make_model: str
    cover_kind: str  # occupant | pillion
    cover_label: str
    premium_inr: int
    premium_source: str
    effective_at: str
    channel: str = "whatsapp"
    idempotency_key: str = ""
    command_id: str = ""

    def payload(self) -> dict[str, Any]:
        key = self.idempotency_key or f"section-ii-{self.v2_renewal_id}-{self.cover_kind}"
        command = self.command_id or key
        return {
            "command_id": command,
            "idempotency_key": key,
            "channel": self.channel,
            "endorsement_type": ENDORSEMENT_TYPE_SECTION_II,
            "endorsement_types": [ENDORSEMENT_TYPE_SECTION_II, ADDON_COVERAGE_ALIAS],
            "effective_at": self.effective_at,
            "premium": {
                "amount_inr": self.premium_inr,
                "source": self.premium_source,
                "currency": "INR",
                "priced_by": "issuing_insurer",
            },
            "cover": {
                "kind": self.cover_kind,
                "label": self.cover_label,
                "section": "II",
            },
            "policy": {
                "policy_number": self.policy_number,
                "insurer_code": self.insurer_code,
                "insurer_name": self.insurer_name,
                "prior_cover_type": "third_party",
            },
            "customer": {
                "full_name": self.customer_name,
                "mobile_e164": self.mobile_e164,
            },
            "vehicle": {
                "registration_number": self.vehicle_registration,
                "make_model": self.vehicle_make_model,
            },
            "source": {
                "system": "halleydesk-renewals",
                "renewal_id": self.renewal_id,
                "v2_renewal_id": self.v2_renewal_id,
                "campaign": "section_ii_whatsapp",
            },
            "requested_changes": [
                {
                    "field": f"section_ii_{self.cover_kind}",
                    "from_value": "absent",
                    "to_value": "add",
                    "premium_inr": self.premium_inr,
                }
            ],
        }


@dataclass(frozen=True)
class SectionIIEndorsementResult:
    """Ack from SolutionAI (or the local mock inbox)."""

    case_id: str
    effective_at: str
    transport: str
    premium_inr: int
    endorsement_type: str = ENDORSEMENT_TYPE_SECTION_II
    duplicate: bool = False
    response: Mapping[str, Any] | None = None


def whatsapp_in_mock_mode() -> bool:
    """True while WhatsApp sends stay simulated (simulator channel or loopback Cloud mock).

    Campaign acceptance: sends must not go live on Meta until WhatsApp is out of mock mode.
    """
    choice = (os.environ.get(CHANNEL_ENV) or "").strip().lower() or "simulator"
    if choice != "whatsapp_cloud":
        return True
    base = (os.environ.get(WA_API_BASE_ENV) or "").strip()
    if not base:
        return True
    host = (urlsplit(base).hostname or "").lower()
    return host in LOOPBACK_HOSTS


def uses_http() -> bool:
    return bool((os.environ.get(BASE_URL_ENV) or "").strip())


def _timeout() -> float:
    raw = (os.environ.get(TIMEOUT_ENV) or "").strip()
    try:
        value = float(raw)
    except ValueError:
        return DEFAULT_TIMEOUT_SECONDS
    return value if value > 0 else DEFAULT_TIMEOUT_SECONDS


def _is_loopback_host(host: str | None) -> bool:
    if not host:
        return False
    if host.lower() in LOOPBACK_HOSTS:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def check_solutionai_base_url(url: str) -> str:
    """Require HTTPS except on loopback (same rule as WhatsApp Cloud). Returns the trimmed base."""
    base = (url or "").strip().rstrip("/")
    if not base:
        raise RuntimeError(f"{BASE_URL_ENV} is empty.")
    parts = urlsplit(base)
    scheme = (parts.scheme or "").lower()
    host = parts.hostname
    if not host:
        raise RuntimeError(f"{BASE_URL_ENV} must include a host.")
    if not (scheme == "https" or (scheme == "http" and _is_loopback_host(host))):
        raise RuntimeError(
            f"{BASE_URL_ENV} must be an https address (plain http only on this machine)."
        )
    return base


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse redirects so a bearer token and PII never follow an unchecked Location."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001, D401
        return None


def _http_opener() -> urllib.request.OpenerDirector:
    """No proxy, no redirects — matches the v2 outbound client controls."""
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())


def _store_case(
    conn: sqlite3.Connection,
    *,
    case_id: str,
    request: SectionIIEndorsementRequest,
    transport: str,
    payload: Mapping[str, Any],
) -> None:
    conn.execute(
        "INSERT INTO solutionai_cases ("
        "case_id, renewal_id, endorsement_type, insurer_code, cover_kind, "
        "premium_inr, premium_source, effective_at, payload, created_at, transport"
        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            case_id,
            request.renewal_id,
            ENDORSEMENT_TYPE_SECTION_II,
            request.insurer_code,
            request.cover_kind,
            request.premium_inr,
            request.premium_source,
            request.effective_at,
            db.to_json(dict(payload)),
            clock.iso(),
            transport,
        ),
    )


def existing_section_ii(
    conn: sqlite3.Connection, request: SectionIIEndorsementRequest | str
) -> SectionIIEndorsementResult | None:
    """Lookup by idempotency_key across the full inbox (not a recent-N window).

    Pass a request or the raw key. Call this before ``deliver_section_ii`` so a
    repeated YES does not POST again when the local case already exists.
    """
    key = (
        request
        if isinstance(request, str)
        else str(request.payload()["idempotency_key"])
    )
    candidate = conn.execute(
        "SELECT case_id, effective_at, transport, premium_inr, endorsement_type, payload "
        "FROM solutionai_cases WHERE json_extract(payload, '$.idempotency_key') = ? "
        "ORDER BY id DESC LIMIT 1",
        (key,),
    ).fetchone()
    if candidate is None:
        return None
    return SectionIIEndorsementResult(
        case_id=candidate["case_id"],
        effective_at=candidate["effective_at"],
        transport=candidate["transport"],
        premium_inr=int(candidate["premium_inr"]),
        endorsement_type=candidate["endorsement_type"],
        duplicate=True,
    )


def _existing(conn: sqlite3.Connection, key: str) -> SectionIIEndorsementResult | None:
    return existing_section_ii(conn, key)


def deliver_section_ii(request: SectionIIEndorsementRequest) -> SectionIIEndorsementResult:
    """Mint or fetch the case from SolutionAI without touching the caller's DB transaction.

    Safe to call while no write transaction is open. Persisting is ``persist_section_ii``.
    Callers should prefer ``existing_section_ii`` first when a connection is available.
    """
    payload = request.payload()
    if uses_http():
        base = check_solutionai_base_url(os.environ.get(BASE_URL_ENV) or "")
        token = (os.environ.get(TOKEN_ENV) or "").strip()
        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            f"{base}{INTAKE_PATH}",
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                **({"Authorization": f"Bearer {token}"} if token else {}),
            },
        )
        try:
            with _http_opener().open(req, timeout=_timeout()) as response:
                raw = response.read()
        except urllib.error.HTTPError as error:
            status = error.code
            # Opener already refuses to follow; call out 3xx so callers never treat a
            # redirect as a normal intake refusal, and so the token/PII stay on this host.
            if 300 <= status < 400:
                raise RuntimeError(
                    f"SolutionAI answered Section II intake with a redirect (HTTP {status}). "
                    "Redirects are not followed, so nothing was sent to another address."
                ) from None
            detail = error.read().decode("utf-8", errors="replace")[:500]
            raise RuntimeError(f"SolutionAI refused Section II intake ({status}): {detail}") from error
        except urllib.error.URLError as error:
            raise RuntimeError(f"SolutionAI was unreachable: {error.reason}") from error
        try:
            answer = json.loads(raw.decode("utf-8") if raw else "{}")
        except ValueError as error:
            raise RuntimeError("SolutionAI returned unreadable JSON.") from error
        case_id = str(answer.get("case_id") or answer.get("endorsement_id") or "").strip()
        if not case_id:
            raise RuntimeError("SolutionAI answer had no case_id.")
        return SectionIIEndorsementResult(
            case_id=case_id,
            effective_at=str(answer.get("effective_at") or request.effective_at),
            transport="http",
            premium_inr=request.premium_inr,
            duplicate=bool(answer.get("duplicate")),
            response=answer,
        )
    # Mock: allocate an id without the caller's write lock (no DB write yet).
    case_id = f"END-SII-{secrets.token_hex(3).upper()}"
    return SectionIIEndorsementResult(
        case_id=case_id,
        effective_at=request.effective_at,
        transport="mock",
        premium_inr=request.premium_inr,
    )


def persist_section_ii(
    conn: sqlite3.Connection, request: SectionIIEndorsementRequest, result: SectionIIEndorsementResult
) -> SectionIIEndorsementResult:
    """Store the delivered case in the local inbox. Idempotent on ``idempotency_key``."""
    payload = request.payload()
    key = str(payload["idempotency_key"])
    prior = _existing(conn, key)
    if prior is not None:
        return prior
    stored = dict(payload)
    if result.response:
        stored["solutionai_response"] = dict(result.response)
    _store_case(conn, case_id=result.case_id, request=request, transport=result.transport, payload=stored)
    audit.record(
        conn,
        request.renewal_id,
        "system",
        "solutionai_section_ii_created",
        {
            "case_id": result.case_id,
            "effective_at": result.effective_at,
            "premium_inr": request.premium_inr,
            "premium_source": request.premium_source,
            "insurer_code": request.insurer_code,
            "cover_kind": request.cover_kind,
            "transport": result.transport,
            "whatsapp_mock_mode": whatsapp_in_mock_mode(),
        },
    )
    return result


def create_section_ii_endorsement(
    conn: sqlite3.Connection, request: SectionIIEndorsementRequest
) -> SectionIIEndorsementResult:
    """Convenience for tests: deliver then persist. Prefer the split path in production."""
    prior = _existing(conn, str(request.payload()["idempotency_key"]))
    if prior is not None:
        return prior
    result = deliver_section_ii(request)
    return persist_section_ii(conn, request, result)


def list_inbox(conn: sqlite3.Connection, *, limit: int = 50) -> list[dict[str, Any]]:
    """Newest SolutionAI cases for the console endorsement inbox."""
    rows = conn.execute(
        "SELECT case_id, renewal_id, endorsement_type, insurer_code, cover_kind, "
        "premium_inr, premium_source, effective_at, created_at, transport, payload "
        "FROM solutionai_cases ORDER BY id DESC LIMIT ?",
        (max(1, min(int(limit), 200)),),
    ).fetchall()
    out: list[dict[str, Any]] = []
    for row in rows:
        payload = db.from_json(row["payload"], {})
        out.append(
            {
                "case_id": row["case_id"],
                "renewal_id": row["renewal_id"],
                "endorsement_type": row["endorsement_type"],
                "insurer_code": row["insurer_code"],
                "cover_kind": row["cover_kind"],
                "premium_inr": row["premium_inr"],
                "premium_source": row["premium_source"],
                "effective_at": row["effective_at"],
                "created_at": row["created_at"],
                "transport": row["transport"],
                "customer_name": (payload.get("customer") or {}).get("full_name"),
                "policy_number": (payload.get("policy") or {}).get("policy_number"),
                "whatsapp_mock_mode_at_create": bool(
                    (payload.get("source") or {}).get("whatsapp_mock_mode", whatsapp_in_mock_mode())
                ),
            }
        )
    return out


def request_as_dict(request: SectionIIEndorsementRequest) -> dict[str, Any]:
    return asdict(request)
