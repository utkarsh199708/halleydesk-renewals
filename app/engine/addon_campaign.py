"""RR-168: four-layer Section II add-on campaign on WhatsApp.

Targets existing third-party-only customers of the issuing insurer. An offer
carries the insurer's Section II premium (Halley never prices). A YES reply
(or the Yes button) creates a Section II endorsement case in SolutionAI with
the endorsement date and time. Sends stay on the simulator / loopback Cloud
mock until WhatsApp leaves mock mode.
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any, Mapping

from app import audit, clock, db
from app.channel.templates import STOP_LINE, format_date, mask_registration, rupees
from app.config import ROOT
from app.engine import reminders
from app.engine import send as outbound
from app.engine.registry import on_tap
from app.models import Button, MessageMeta, OutboundMessage, SendOutcome
from app.quotes import catalog
from app.solutionai import (
    SectionIIEndorsementRequest,
    SectionIIEndorsementResult,
    deliver_section_ii,
    existing_section_ii,
    persist_section_ii,
    whatsapp_in_mock_mode,
)

log = logging.getLogger("renewals.engine.addon_campaign")

PREMIUMS_PATH = ROOT / "app" / "data" / "section_ii_premiums.json"
RULES_PATH = ROOT / "app" / "data" / "section_ii_rules.json"
TARGETS_PATH = ROOT / "app" / "data" / "section_ii_campaign_targets.json"

TEMPLATE_NAME = "section_ii_offer"
YES_TAP = "section_ii:yes"
NO_TAP = "section_ii:no"
COVER_OCCUPANT = "occupant"
COVER_PILLION = "pillion"
TWO_WHEELER_CC_MAX = 350  # scooters / bikes in the demo feed; configurable later
# EV two-wheelers often store cubic_capacity 0; passenger EVs sit well above this demo threshold.
TWO_WHEELER_EV_PRICE_MAX = 300_000
PREMIUM_SOURCE = "insurer_schedule:section_ii_premiums.json"

# Word-boundary tokens only (avoid flipping "Macaron" via "car" or similar).
_TWO_WHEELER_TOKENS = (
    "scooter",
    "activa",
    "motorcycle",
    "motorbike",
    "bike",
    "two wheeler",
    "2 wheeler",
)
# Unambiguous EV two-wheeler OEM makes (match against make only).
_TWO_WHEELER_EV_MAKES = (
    "ola",
    "ather",
    "okaya",
    "revolt",
    "ultraviolette",
)
# Product names that appear as model (or make+model), not as a generic English word.
_TWO_WHEELER_EV_MODELS = (
    "chetak",
    "iqube",
    "vida",
)
_PRIVATE_CAR_TOKENS = (
    "hatch",
    "hatchback",
    "sedan",
    "suv",
    "muv",
    "mpv",
    "nexon",
    "tiago",
    "punch",
    "altroz",
    "car",
)

OFFERED = "offered"
ACCEPTED = "accepted"
DECLINED = "declined"

ELIGIBLE_COVER = "third_party"


class CampaignError(RuntimeError):
    """A campaign send or accept could not proceed."""


def load_premiums() -> dict[str, Any]:
    return json.loads(PREMIUMS_PATH.read_text(encoding="utf-8"))


def load_rules() -> dict[str, Any]:
    return json.loads(RULES_PATH.read_text(encoding="utf-8"))


def _record(renewal: Mapping[str, Any]) -> dict[str, Any]:
    raw = renewal["record"]
    return json.loads(raw) if isinstance(raw, (str, bytes)) else dict(raw)


def _has_word_token(haystack: str, tokens: tuple[str, ...]) -> bool:
    """True when a whole word/phrase appears (not an unanchored substring)."""
    text = " ".join((haystack or "").lower().split())
    for token in tokens:
        needle = " ".join(token.lower().split())
        if " " in needle:
            if needle in text:
                return True
            continue
        if re.search(rf"(?<![a-z0-9]){re.escape(needle)}(?![a-z0-9])", text):
            return True
    return False


def vehicle_class_for(record: Mapping[str, Any]) -> str:
    """Map a vehicle to the schedule's vehicle class (private_car | two_wheeler)."""
    vehicle = record.get("vehicle") or {}
    explicit = str(vehicle.get("vehicle_class") or vehicle.get("category") or "").strip().lower()
    if explicit in {"two_wheeler", "2w", "scooter", "motorcycle", "bike", "pillion"}:
        return "two_wheeler"
    if explicit in {"private_car", "car", "four_wheeler", "4w", "occupant"}:
        return "private_car"

    fuel = str(vehicle.get("fuel") or "").strip().lower()
    make = str(vehicle.get("make") or "")
    model = str(vehicle.get("model") or "")
    label = f"{make} {model} {vehicle.get('variant') or ''}"
    cc = int(vehicle.get("cubic_capacity") or 0)
    price = int(vehicle.get("ex_showroom_price") or 0)

    looks_two_wheeler = (
        _has_word_token(label, _TWO_WHEELER_TOKENS)
        # OEM makes may land in make or model depending on the feed.
        or _has_word_token(label, _TWO_WHEELER_EV_MAKES)
        or _has_word_token(label, _TWO_WHEELER_EV_MODELS)
    )
    looks_car = _has_word_token(label, _PRIVATE_CAR_TOKENS)

    if looks_two_wheeler and not looks_car:
        return "two_wheeler"
    if looks_car and not looks_two_wheeler:
        return "private_car"
    if 0 < cc <= TWO_WHEELER_CC_MAX:
        return "two_wheeler"
    if cc > TWO_WHEELER_CC_MAX:
        return "private_car"
    # Electric two-wheelers often store cubic_capacity 0 (and sometimes omit price).
    if fuel == "electric" and cc == 0:
        if 0 < price <= TWO_WHEELER_EV_PRICE_MAX:
            return "two_wheeler"
        if price > TWO_WHEELER_EV_PRICE_MAX:
            return "private_car"
        # Missing/zero price: zero-cc electrics without a car token are two-wheelers.
        # Passenger EVs in this feed usually carry a high ex_showroom_price or a car token
        # (nexon, hatch, …); defaulting them to private_car misprices plain EV scooters.
        if not looks_car:
            return "two_wheeler"
    return "private_car"


def cover_kind_for(record: Mapping[str, Any]) -> str:
    """Pick occupant vs pillion from the schedule's vehicle_classes, not a bare cc cutoff."""
    vehicle_class = vehicle_class_for(record)
    kinds = load_premiums().get("cover_kinds") or {}
    for kind, meta in kinds.items():
        classes = (meta or {}).get("vehicle_classes") or []
        if vehicle_class in classes:
            return str(kind)
    return COVER_PILLION if vehicle_class == "two_wheeler" else COVER_OCCUPANT


def insurer_premium(insurer_code: str, cover_kind: str) -> int:
    """The insurer's figure only. Raises when the schedule has no amount (never invent one)."""
    table = load_premiums().get("by_insurer") or {}
    row = table.get(insurer_code) or {}
    amount = row.get(cover_kind)
    if amount is None:
        raise CampaignError(
            f"No insurer Section II premium for {insurer_code}/{cover_kind}. "
            "Halley does not invent premiums — add the insurer figure to section_ii_premiums.json."
        )
    value = int(amount)
    if value <= 0:
        raise CampaignError(f"Insurer Section II premium for {insurer_code}/{cover_kind} must be positive.")
    return value


def cover_label(cover_kind: str) -> str:
    kinds = (load_premiums().get("cover_kinds") or {}).get(cover_kind) or {}
    return str(kinds.get("label") or cover_kind)


def short_cover_label(cover_kind: str) -> str:
    kinds = (load_premiums().get("cover_kinds") or {}).get(cover_kind) or {}
    return str(kinds.get("short_label") or cover_kind)


def is_third_party_only(record: Mapping[str, Any]) -> bool:
    policy = record.get("policy") or {}
    return str(policy.get("cover_type") or "") == ELIGIBLE_COVER


def open_offer_for(renewal_id: int, conn: sqlite3.Connection) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM addon_campaign_offers WHERE renewal_id = ? AND status = ? ORDER BY id DESC LIMIT 1",
        (renewal_id, OFFERED),
    ).fetchone()
    return dict(row) if row is not None else None


def has_accepted(renewal_id: int, conn: sqlite3.Connection) -> bool:
    row = conn.execute(
        "SELECT 1 FROM addon_campaign_offers WHERE renewal_id = ? AND status = ? LIMIT 1",
        (renewal_id, ACCEPTED),
    ).fetchone()
    return row is not None


def eligible(
    conn: sqlite3.Connection, renewal: Mapping[str, Any], *, insurer_code: str | None = None
) -> tuple[bool, str]:
    """Whether this renewal may receive the Section II campaign. Returns (ok, reason)."""
    rules = (load_rules().get("rules") or {})
    if not rules.get("mid_term_add_allowed", True):
        return False, "Mid-term Section II add-on is disabled in the configurable rules."
    if renewal.get("opted_out_at"):
        return False, "Opted out"
    if not renewal.get("consent_opted_in"):
        return False, "No consent, not contacted"
    if renewal.get("state") in ("paid", "issued", "closed"):
        return False, f"State {renewal['state']} is not campaign-eligible"
    record = _record(renewal)
    if not is_third_party_only(record):
        return False, "Not third-party-only"
    policy = record.get("policy") or {}
    code = str(policy.get("insurer_code") or "")
    if insurer_code and code != insurer_code:
        return False, "Different issuing insurer"
    if rules.get("same_issuing_insurer_only", True) and not code:
        return False, "Missing issuing insurer"
    if open_offer_for(renewal["id"], conn) is not None:
        return False, "Offer already open"
    if has_accepted(renewal["id"], conn):
        return False, "Section II already accepted"
    try:
        insurer_premium(code, cover_kind_for(record))
    except CampaignError as error:
        return False, str(error)
    return True, "ok"


def can_accept_offer(conn: sqlite3.Connection, renewal: Mapping[str, Any]) -> tuple[bool, str]:
    """Eligibility to complete an open offer (offer already open is required, not a block)."""
    rules = (load_rules().get("rules") or {})
    if not rules.get("mid_term_add_allowed", True):
        return False, "Mid-term Section II add-on is disabled in the configurable rules."
    if renewal.get("opted_out_at"):
        return False, "Opted out"
    if not renewal.get("consent_opted_in"):
        return False, "No consent, not contacted"
    if renewal.get("state") in ("paid", "issued", "closed"):
        return False, f"State {renewal['state']} is not campaign-eligible"
    record = _record(renewal)
    if not is_third_party_only(record):
        return False, "Not third-party-only"
    if open_offer_for(renewal["id"], conn) is None:
        return False, "No open Section II offer"
    return True, "ok"


def list_targets(
    conn: sqlite3.Connection, *, insurer_code: str | None = None
) -> list[dict[str, Any]]:
    """Third-party-only customers of the issuing insurer (optionally filtered)."""
    rows = conn.execute(
        "SELECT * FROM renewals WHERE consent_opted_in = 1 AND opted_out_at IS NULL "
        "AND state NOT IN ('paid', 'issued', 'closed') ORDER BY id"
    ).fetchall()
    out: list[dict[str, Any]] = []
    for row in rows:
        renewal = dict(row)
        record = _record(renewal)
        if not is_third_party_only(record):
            continue
        policy = record.get("policy") or {}
        code = str(policy.get("insurer_code") or "")
        if insurer_code and code != insurer_code:
            continue
        kind = cover_kind_for(record)
        try:
            premium = insurer_premium(code, kind)
        except CampaignError:
            continue
        ok, reason = eligible(conn, renewal, insurer_code=insurer_code)
        vehicle = record.get("vehicle") or {}
        customer = record.get("customer") or {}
        out.append(
            {
                "renewal_id": renewal["id"],
                "v2_renewal_id": renewal["v2_renewal_id"],
                "owner_name": renewal["owner_name"],
                "mobile": renewal["mobile"],
                "insurer_code": code,
                "insurer_name": catalog.insurer_name(code),
                "cover_type": policy.get("cover_type"),
                "cover_kind": kind,
                "cover_label": cover_label(kind),
                "premium_inr": premium,
                "premium_source": PREMIUM_SOURCE,
                "registration": vehicle.get("registration_number"),
                "vehicle": f"{vehicle.get('make')} {vehicle.get('model')}".strip(),
                "policy_number": policy.get("policy_number"),
                "can_send": ok,
                "blocked_reason": None if ok else reason,
                "open_offer": open_offer_for(renewal["id"], conn) is not None,
                "whatsapp_mock_mode": whatsapp_in_mock_mode(),
                "preferred_language": customer.get("preferred_language"),
            }
        )
    return out


def build_offer_message(
    renewal: Mapping[str, Any], *, cover_kind: str, premium_inr: int
) -> OutboundMessage:
    """Template offer: insurer premium only, Yes / Not now buttons."""
    record = _record(renewal)
    policy = record["policy"]
    vehicle = record["vehicle"]
    insurer_name = catalog.insurer_name(policy["insurer_code"])
    short = short_cover_label(cover_kind)
    vehicle_line = f"{vehicle['make']} {vehicle['model']} ({mask_registration(vehicle['registration_number'])})"
    text = "\n".join(
        [
            f"Hi {renewal['owner_first_name']}, this is Ria.",
            f"Your {vehicle_line} is on third-party cover with {insurer_name} today.",
            f"You can add {short} (Section II) mid-term for {rupees(premium_inr)} "
            "(premium set by your insurer; Halley does not price this).",
            "Reply YES to add it from the time of your reply, or tap Not now.",
            STOP_LINE,
        ]
    )
    return OutboundMessage(
        kind="template",
        category="template",
        text=text,
        buttons=[
            Button(id=YES_TAP, title="Yes, add cover"),
            Button(id=NO_TAP, title="Not now"),
        ],
        meta=MessageMeta(answered_by="system", template_name=TEMPLATE_NAME),
    )


def send_offer(
    conn: sqlite3.Connection, renewal_id: int, *, actor: str = "operator"
) -> dict[str, Any]:
    """Send one Section II offer through the channel. Never invents a premium."""
    renewal = conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal_id,)).fetchone()
    if renewal is None:
        return {"sent": False, "reason": "There is no such renewal."}
    renewal = dict(renewal)
    ok, reason = eligible(conn, renewal)
    if ok:
        # section_ii_offer is a marketing template (RR-168): it honours quiet hours like the reminders do.
        quiet = reminders.quiet_hours_reason()
        if quiet is not None:
            ok, reason = False, quiet
    if not ok:
        audit.record(
            conn,
            renewal_id,
            actor,
            "section_ii_campaign_refused",
            {"reason": reason, "whatsapp_mock_mode": whatsapp_in_mock_mode()},
        )
        return {"sent": False, "reason": reason, "whatsapp_mock_mode": whatsapp_in_mock_mode()}

    record = _record(renewal)
    policy = record["policy"]
    kind = cover_kind_for(record)
    premium = insurer_premium(policy["insurer_code"], kind)
    message = build_offer_message(renewal, cover_kind=kind, premium_inr=premium)
    mock = whatsapp_in_mock_mode()
    outcome: SendOutcome = outbound.send(
        conn,
        renewal_id,
        message,
        detail={
            "campaign": "section_ii",
            "cover_kind": kind,
            "premium_inr": premium,
            "premium_source": PREMIUM_SOURCE,
            "insurer_code": policy["insurer_code"],
            "whatsapp_mock_mode": mock,
        },
    )
    if not outcome.ok:
        return {
            "sent": False,
            "reason": outcome.reason or "The channel refused the send.",
            "whatsapp_mock_mode": mock,
        }

    offered_at = clock.iso()
    cursor = conn.execute(
        "INSERT INTO addon_campaign_offers ("
        "renewal_id, insurer_code, cover_kind, premium_inr, premium_source, status, "
        "offered_at, message_id"
        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (
            renewal_id,
            policy["insurer_code"],
            kind,
            premium,
            PREMIUM_SOURCE,
            OFFERED,
            offered_at,
            outcome.message_id,
        ),
    )
    audit.record(
        conn,
        renewal_id,
        actor,
        "section_ii_campaign_sent",
        {
            "offer_id": int(cursor.lastrowid),
            "message_id": outcome.message_id,
            "cover_kind": kind,
            "premium_inr": premium,
            "premium_source": PREMIUM_SOURCE,
            "insurer_code": policy["insurer_code"],
            "whatsapp_mock_mode": mock,
            "live_meta": not mock,
        },
    )
    return {
        "sent": True,
        "offer_id": int(cursor.lastrowid),
        "message_id": outcome.message_id,
        "cover_kind": kind,
        "premium_inr": premium,
        "premium_source": PREMIUM_SOURCE,
        "insurer_code": policy["insurer_code"],
        "whatsapp_mock_mode": mock,
    }


def send_campaign(
    conn: sqlite3.Connection,
    *,
    insurer_code: str | None = None,
    renewal_ids: list[int] | None = None,
    actor: str = "operator",
    limit: int = 25,
) -> dict[str, Any]:
    """Send offers to eligible third-party-only customers, routed by issuing insurer."""
    quiet = reminders.quiet_hours_reason()
    if quiet is not None:  # marketing template: one refusal for the batch, no per-customer audit rows
        return {
            "whatsapp_mock_mode": whatsapp_in_mock_mode(),
            "insurer_code": insurer_code,
            "attempted": 0,
            "sent": 0,
            "results": [],
            "refused_reason": quiet,
        }
    targets = list_targets(conn, insurer_code=insurer_code)
    if renewal_ids is not None:
        wanted = set(int(x) for x in renewal_ids)
        targets = [row for row in targets if row["renewal_id"] in wanted]
    targets = [row for row in targets if row["can_send"]][: max(0, min(int(limit), 25))]
    results = []
    for row in targets:
        results.append({"renewal_id": row["renewal_id"], **send_offer(conn, row["renewal_id"], actor=actor)})
    return {
        "whatsapp_mock_mode": whatsapp_in_mock_mode(),
        "insurer_code": insurer_code,
        "attempted": len(results),
        "sent": sum(1 for item in results if item.get("sent")),
        "results": results,
    }


@dataclass(frozen=True)
class PendingSectionIIAccept:
    """Prepared YES acceptance; SolutionAI delivery happens outside the inbound write lock."""

    offer_id: int
    renewal_id: int
    request: SectionIIEndorsementRequest
    via: str
    text: str | None = None


_pending_accept: ContextVar[PendingSectionIIAccept | None] = ContextVar(
    "section_ii_pending_accept", default=None
)


def take_pending_accept() -> PendingSectionIIAccept | None:
    pending = _pending_accept.get()
    _pending_accept.set(None)
    return pending


def _clear_pending() -> None:
    _pending_accept.set(None)


def prepare_accept(
    conn: sqlite3.Connection, renewal_id: int, *, via: str, text: str | None = None
) -> PendingSectionIIAccept | None:
    """Validate and stage a YES. Does not call SolutionAI and does not mutate the offer yet."""
    offer = conn.execute(
        "SELECT * FROM addon_campaign_offers WHERE renewal_id = ? AND status = ? ORDER BY id DESC LIMIT 1",
        (renewal_id, OFFERED),
    ).fetchone()
    if offer is None:
        return None
    offer = dict(offer)
    renewal = dict(conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal_id,)).fetchone())
    ok, reason = can_accept_offer(conn, renewal)
    if not ok:
        audit.record(
            conn,
            renewal_id,
            "owner",
            "section_ii_campaign_accept_refused",
            {"offer_id": offer["id"], "reason": reason, "via": via, "text": (text or "")[:200]},
        )
        outbound.send(
            conn,
            renewal_id,
            OutboundMessage(
                kind="text",
                category="session",
                text=f"Section II could not be added right now ({reason}). Ask for a person if you still want the cover.",
                meta=MessageMeta(answered_by="system"),
            ),
            detail={"campaign": "section_ii", "accept_refused": reason},
        )
        return None
    record = _record(renewal)
    policy = record["policy"]
    vehicle = record["vehicle"]
    customer = record.get("customer") or {}
    effective_at = clock.iso()
    premium = int(offer["premium_inr"])
    if premium <= 0 or offer.get("premium_source") != PREMIUM_SOURCE:
        raise CampaignError("Offer premium is missing or was not taken from the insurer schedule.")
    request = SectionIIEndorsementRequest(
        renewal_id=renewal_id,
        v2_renewal_id=renewal["v2_renewal_id"],
        policy_number=str(policy["policy_number"]),
        insurer_code=str(offer["insurer_code"]),
        insurer_name=catalog.insurer_name(offer["insurer_code"]),
        customer_name=renewal["owner_name"],
        mobile_e164=str(customer.get("mobile_e164") or renewal["mobile"]),
        vehicle_registration=str(vehicle.get("registration_number") or ""),
        vehicle_make_model=f"{vehicle.get('make')} {vehicle.get('model')}".strip(),
        cover_kind=str(offer["cover_kind"]),
        cover_label=cover_label(str(offer["cover_kind"])),
        premium_inr=premium,
        premium_source=str(offer["premium_source"]),
        effective_at=effective_at,
        idempotency_key=f"section-ii-{renewal['v2_renewal_id']}-{offer['id']}",
        command_id=f"section-ii-{renewal['v2_renewal_id']}-{offer['id']}",
    )
    return PendingSectionIIAccept(
        offer_id=int(offer["id"]),
        renewal_id=renewal_id,
        request=request,
        via=via,
        text=text,
    )


def complete_accept(
    conn: sqlite3.Connection, pending: PendingSectionIIAccept, result: SectionIIEndorsementResult
) -> None:
    """Persist the SolutionAI case and close the offer after delivery outside the write lock."""
    stored = persist_section_ii(conn, pending.request, result)
    conn.execute(
        "UPDATE addon_campaign_offers SET status = ?, responded_at = ?, "
        "endorsement_case_id = ?, endorsement_effective_at = ? WHERE id = ? AND status = ?",
        (
            ACCEPTED,
            pending.request.effective_at,
            stored.case_id,
            stored.effective_at,
            pending.offer_id,
            OFFERED,
        ),
    )
    short = short_cover_label(pending.request.cover_kind)
    confirm = OutboundMessage(
        kind="text",
        category="session",
        text=(
            f"Thanks — {short} (Section II) is requested with {pending.request.insurer_name} "
            f"from {format_date(clock.today())} at {pending.request.effective_at[11:19]} IST. "
            f"Premium {rupees(pending.request.premium_inr)} (insurer figure). "
            f"Endorsement case {stored.case_id} is in the SolutionAI inbox."
        ),
        meta=MessageMeta(answered_by="system"),
    )
    outbound.send(
        conn,
        pending.renewal_id,
        confirm,
        detail={
            "campaign": "section_ii",
            "case_id": stored.case_id,
            "effective_at": stored.effective_at,
            "premium_inr": pending.request.premium_inr,
        },
    )
    audit.record(
        conn,
        pending.renewal_id,
        "owner",
        "section_ii_campaign_accepted",
        {
            "offer_id": pending.offer_id,
            "via": pending.via,
            "text": (pending.text or "")[:200],
            "case_id": stored.case_id,
            "effective_at": stored.effective_at,
            "premium_inr": pending.request.premium_inr,
            "premium_source": pending.request.premium_source,
            "transport": stored.transport,
            "duplicate": stored.duplicate,
        },
    )


def resolve_pending_accept_delivery(
    conn: sqlite3.Connection, pending: PendingSectionIIAccept
) -> SectionIIEndorsementResult:
    """Return a prior local case when present; otherwise deliver outside the caller's write lock.

    Call this after the inbound ``BEGIN IMMEDIATE`` commits so HTTP never holds that lock.
    Prefer ``existing_section_ii`` so a repeated YES does not POST again.
    """
    prior = existing_section_ii(conn, pending.request)
    if prior is not None:
        return prior
    return deliver_section_ii(pending.request)


def finish_pending_accept(conn: sqlite3.Connection, pending: PendingSectionIIAccept) -> None:
    """Deliver to SolutionAI (no caller lock required) then persist under ``conn``'s transaction."""
    result = resolve_pending_accept_delivery(conn, pending)
    complete_accept(conn, pending, result)


def _accept(
    conn: sqlite3.Connection, renewal_id: int, *, via: str, text: str | None = None
) -> bool:
    """Stage a YES acceptance for completion after the inbound write transaction commits."""
    pending = prepare_accept(conn, renewal_id, via=via, text=text)
    if pending is None:
        return False
    _pending_accept.set(pending)
    return True


def _decline(conn: sqlite3.Connection, renewal_id: int, *, via: str, text: str | None = None) -> bool:
    offer = conn.execute(
        "SELECT * FROM addon_campaign_offers WHERE renewal_id = ? AND status = ? ORDER BY id DESC LIMIT 1",
        (renewal_id, OFFERED),
    ).fetchone()
    if offer is None:
        return False
    now = clock.iso()
    conn.execute(
        "UPDATE addon_campaign_offers SET status = ?, responded_at = ? WHERE id = ?",
        (DECLINED, now, offer["id"]),
    )
    outbound.send(
        conn,
        renewal_id,
        OutboundMessage(
            kind="text",
            category="session",
            text=(
                "No problem — Section II was not added. "
                "If you change your mind, ask for a person or wait for a fresh offer."
            ),
            meta=MessageMeta(answered_by="system"),
        ),
        detail={"campaign": "section_ii", "declined": True},
    )
    audit.record(
        conn,
        renewal_id,
        "owner",
        "section_ii_campaign_declined",
        {"offer_id": offer["id"], "via": via, "text": (text or "")[:200]},
    )
    return True


def is_clear_section_ii_yes(text: str | None) -> bool:
    """Strict YES for the campaign only — not the broad renewal go-ahead matcher."""
    plain = " ".join((text or "").strip().lower().split())
    return plain in {
        "yes",
        "yeah",
        "yep",
        "yup",
        "haan",
        "haanji",
        "hanji",
        "haaji",  # common misspelling of haanji
        "haa",
        "ji haan",
        "yes please",
        "yes pls",
        "yes add",
        "yes add cover",
        "yes, add cover",
    }


def is_clear_section_ii_no(text: str | None) -> bool:
    plain = " ".join((text or "").strip().lower().split())
    return plain in {
        "no",
        "n",
        "nope",
        "nah",
        "not now",
        "no thanks",
        "no thank you",
        "later",
        "no please",
    }


def handle_yes_no_text(conn: sqlite3.Connection, renewal_id: int, text: str) -> bool:
    """Clear YES / NO against an open Section II offer. Returns True when the campaign handled the turn."""
    if open_offer_for(renewal_id, conn) is None:
        return False
    if is_clear_section_ii_yes(text):
        _accept(conn, renewal_id, via="text", text=text)
        return True
    if is_clear_section_ii_no(text):
        _decline(conn, renewal_id, via="text", text=text)
        return True
    return False


@on_tap(YES_TAP)
def tap_yes(conn: sqlite3.Connection, renewal_id: int, tap_id: str) -> None:
    if not _accept(conn, renewal_id, via="tap", text=tap_id):
        # prepare_accept already sent a refusal when eligibility failed; only the missing-offer case is silent.
        if open_offer_for(renewal_id, conn) is None and not has_accepted(renewal_id, conn):
            outbound.send(
                conn,
                renewal_id,
                OutboundMessage(
                    kind="text",
                    category="session",
                    text="There is no open Section II offer on this chat right now.",
                    meta=MessageMeta(answered_by="system"),
                ),
            )


@on_tap(NO_TAP)
def tap_no(conn: sqlite3.Connection, renewal_id: int, tap_id: str) -> None:
    if not _decline(conn, renewal_id, via="tap", text=tap_id):
        outbound.send(
            conn,
            renewal_id,
            OutboundMessage(
                kind="text",
                category="session",
                text="There is no open Section II offer on this chat right now.",
                meta=MessageMeta(answered_by="system"),
            ),
        )


def import_demo_targets(conn: sqlite3.Connection) -> int:
    """Insert the campaign demo TP-only renewals when missing. Returns how many were added."""
    from datetime import date as date_cls

    from app.models import RenewalDue

    items = json.loads(TARGETS_PATH.read_text(encoding="utf-8")).get("items") or []
    added = 0
    for raw in items:
        v2_id = raw.get("renewal_id")
        if not v2_id:
            continue
        exists = conn.execute("SELECT 1 FROM renewals WHERE v2_renewal_id = ?", (v2_id,)).fetchone()
        if exists is not None:
            continue
        demo = raw.get("_demo") or {}
        days = demo.get("expires_in_days")
        item = json.loads(json.dumps(raw))
        if days is not None:
            expiry_date = date_cls.fromordinal(clock.today().toordinal() + int(days))
            try:
                start = date_cls(expiry_date.year - 1, expiry_date.month, expiry_date.day)
            except ValueError:
                start = date_cls(expiry_date.year - 1, expiry_date.month, 28)
            item["policy"]["expiry_date"] = expiry_date.isoformat()
            item["policy"]["start_date"] = start.isoformat()
        due = RenewalDue.model_validate(item)
        customer = due.customer
        opted_in = bool(customer.whatsapp_opt_in)
        new_id = conn.execute(
            "INSERT INTO renewals (v2_renewal_id, record, state, expiry_date, owner_name, owner_first_name,"
            " mobile, dealer_code, language, consent_opted_in, consent_at, consent_source, scenario)"
            " VALUES (?, ?, 'due', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                due.renewal_id,
                db.to_json(due.to_record()),
                due.policy.expiry_date.isoformat(),
                customer.full_name,
                customer.first_name,
                customer.mobile_e164,
                due.dealer.dealer_code,
                "hinglish" if customer.preferred_language == "hi" else "en",
                int(opted_in),
                clock.iso(customer.opt_in_at) if opted_in and customer.opt_in_at else None,
                customer.opt_in_source if opted_in else None,
                due.demo.scenario if due.demo else None,
            ),
        ).lastrowid
        audit.record(
            conn,
            new_id,
            "system",
            "record_imported",
            {"v2_renewal_id": due.renewal_id, "campaign": "section_ii_demo_target"},
        )
        added += 1
    return added


def rules_summary() -> dict[str, Any]:
    data = load_rules()
    return {
        "circular_ref": data.get("circular_ref"),
        "effective_from": data.get("effective_from"),
        "confirmed_against_official_pdf": bool(data.get("confirmed_against_official_pdf")),
        "rules": data.get("rules") or {},
        "whatsapp_mock_mode": whatsapp_in_mock_mode(),
        "premium_source_file": str(PREMIUMS_PATH.relative_to(ROOT)),
    }

