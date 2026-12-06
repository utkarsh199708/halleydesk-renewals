"""Create Section II endorsement cases in SolutionAI (RR-168).

Halley never prices the cover: ``premium_inr`` must come from the insurer schedule
in ``app/data/section_ii_premiums.json``. The mock stores cases in
``solutionai_cases`` so the console inbox can show the endorsement with its
timestamp. A configured HTTP base posts the same payload to SolutionAI.
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from typing import Any, Mapping, Protocol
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


class SolutionAIClient(Protocol):
    def create_section_ii(self, conn: sqlite3.Connection, request: SectionIIEndorsementRequest) -> SectionIIEndorsementResult: ...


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


def _timeout() -> float:
    raw = (os.environ.get(TIMEOUT_ENV) or "").strip()
    try:
        value = float(raw)
    except ValueError:
        return DEFAULT_TIMEOUT_SECONDS
    return value if value > 0 else DEFAULT_TIMEOUT_SECONDS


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


def _existing(conn: sqlite3.Connection, key: str) -> SectionIIEndorsementResult | None:
    row = conn.execute(
        "SELECT case_id, effective_at, transport, premium_inr, endorsement_type "
        "FROM solutionai_cases WHERE json_extract(payload, '$.idempotency_key') = ? "
        "ORDER BY id DESC LIMIT 1",
        (key,),
    ).fetchone()
    if row is None:
        # SQLite without json_extract path on older builds: scan recent rows.
        rows = conn.execute(
            "SELECT case_id, effective_at, transport, premium_inr, endorsement_type, payload "
            "FROM solutionai_cases ORDER BY id DESC LIMIT 50"
        ).fetchall()
        for candidate in rows:
            body = db.from_json(candidate["payload"], {})
            if body.get("idempotency_key") == key:
                return SectionIIEndorsementResult(
                    case_id=candidate["case_id"],
                    effective_at=candidate["effective_at"],
                    transport=candidate["transport"],
                    premium_inr=int(candidate["premium_inr"]),
                    endorsement_type=candidate["endorsement_type"],
                    duplicate=True,
                )
        return None
    return SectionIIEndorsementResult(
        case_id=row["case_id"],
        effective_at=row["effective_at"],
        transport=row["transport"],
        premium_inr=int(row["premium_inr"]),
        endorsement_type=row["endorsement_type"],
        duplicate=True,
    )


class MockSolutionAIClient:
    """In-process SolutionAI stand-in: cases land in ``solutionai_cases`` (console inbox)."""

    def create_section_ii(
        self, conn: sqlite3.Connection, request: SectionIIEndorsementRequest
    ) -> SectionIIEndorsementResult:
        payload = request.payload()
        key = str(payload["idempotency_key"])
        prior = _existing(conn, key)
        if prior is not None:
            return prior
        serial = conn.execute("SELECT COALESCE(MAX(id), 0) + 1 FROM solutionai_cases").fetchone()[0]
        case_id = f"END-SII-{int(serial):06d}"
        _store_case(conn, case_id=case_id, request=request, transport="mock", payload=payload)
        audit.record(
            conn,
            request.renewal_id,
            "system",
            "solutionai_section_ii_created",
            {
                "case_id": case_id,
                "effective_at": request.effective_at,
                "premium_inr": request.premium_inr,
                "premium_source": request.premium_source,
                "insurer_code": request.insurer_code,
                "cover_kind": request.cover_kind,
                "transport": "mock",
                "whatsapp_mock_mode": whatsapp_in_mock_mode(),
            },
        )
        return SectionIIEndorsementResult(
            case_id=case_id,
            effective_at=request.effective_at,
            transport="mock",
            premium_inr=request.premium_inr,
        )


class HttpSolutionAIClient:
    """POST the Section II intake contract to a configured SolutionAI base URL."""

    def create_section_ii(
        self, conn: sqlite3.Connection, request: SectionIIEndorsementRequest
    ) -> SectionIIEndorsementResult:
        payload = request.payload()
        key = str(payload["idempotency_key"])
        prior = _existing(conn, key)
        if prior is not None:
            return prior
        base = (os.environ.get(BASE_URL_ENV) or "").strip().rstrip("/")
        if not base:
            raise RuntimeError(f"{BASE_URL_ENV} is required for the HTTP SolutionAI client.")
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
            with urllib.request.urlopen(req, timeout=_timeout()) as response:
                raw = response.read()
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", errors="replace")[:500]
            raise RuntimeError(f"SolutionAI refused Section II intake ({error.code}): {detail}") from error
        except urllib.error.URLError as error:
            raise RuntimeError(f"SolutionAI was unreachable: {error.reason}") from error
        try:
            answer = json.loads(raw.decode("utf-8") if raw else "{}")
        except ValueError as error:
            raise RuntimeError("SolutionAI returned unreadable JSON.") from error
        case_id = str(answer.get("case_id") or answer.get("endorsement_id") or "").strip()
        if not case_id:
            raise RuntimeError("SolutionAI answer had no case_id.")
        effective = str(answer.get("effective_at") or request.effective_at)
        stored = {**payload, "solutionai_response": answer}
        _store_case(conn, case_id=case_id, request=request, transport="http", payload=stored)
        audit.record(
            conn,
            request.renewal_id,
            "system",
            "solutionai_section_ii_created",
            {
                "case_id": case_id,
                "effective_at": effective,
                "premium_inr": request.premium_inr,
                "premium_source": request.premium_source,
                "insurer_code": request.insurer_code,
                "cover_kind": request.cover_kind,
                "transport": "http",
                "whatsapp_mock_mode": whatsapp_in_mock_mode(),
            },
        )
        return SectionIIEndorsementResult(
            case_id=case_id,
            effective_at=effective,
            transport="http",
            premium_inr=request.premium_inr,
            duplicate=bool(answer.get("duplicate")),
        )


def get_client() -> SolutionAIClient:
    """Mock unless ``RENEWALS_SOLUTIONAI_BASE_URL`` is set."""
    if (os.environ.get(BASE_URL_ENV) or "").strip():
        return HttpSolutionAIClient()
    return MockSolutionAIClient()


def create_section_ii_endorsement(
    conn: sqlite3.Connection, request: SectionIIEndorsementRequest
) -> SectionIIEndorsementResult:
    """Create the endorsement case through the active SolutionAI client."""
    return get_client().create_section_ii(conn, request)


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
