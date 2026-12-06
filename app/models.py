"""Shared types (PRD sections 7 and 11.4). Every task codes against these names.

Three groups:

* The contract with the customer's platform: ``RenewalDue`` (in), ``StatusUpdate``
  and ``RenewedPolicy`` (out), ``Ack``.
* Quotes: ``PremiumBreakdown``, ``Quote``, ``QuoteSet``.
* The seams inside the product: messages, payment events, the assistant's turn.

Money is whole rupees. Dates are ISO dates. Times carry the India offset.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any, Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    field_validator,
    model_validator,
)

CoverType = Literal["comprehensive", "own_damage", "third_party"]
Language = Literal["en", "hinglish"]

STATUS_EVENTS = (
    "reminded",
    "replied",
    "quote_viewed",
    "insurer_chosen",
    "payment_pending",
    "paid",
    "issued",
    "opted_out",
    "opted_in",
    "needs_person",
    "closed",
)
"""The events a StatusUpdate may carry (PRD 7.2)."""

OUTBOUND_KINDS = ("text", "buttons", "list", "link_button", "document", "template")
INBOUND_KINDS = ("text", "button", "list")
MAX_OWNER_TEXT = 2000  # characters of owner text accepted in one message (FR-56)

_QUOTE_ID = re.compile(r"^q-(\d+)-([A-Z0-9_]+)$")


class _Open(BaseModel):
    """Base for records from outside: unknown fields are kept, not refused."""

    model_config = ConfigDict(extra="allow", populate_by_name=True)


class _Closed(BaseModel):
    """Base for our own types: a misspelt field is an error."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


# --------------------------------------------------------------------------
# Quotes
# --------------------------------------------------------------------------


class PremiumBreakdown(_Closed):
    """One premium, line by line. ``ncb_discount`` is a positive amount taken off.

    own_damage - ncb_discount + addons + third_party = net, and net + gst = total.
    ``net`` and ``total`` are worked out when a record leaves them out (the
    platform's last-year breakdown has only the five lines).
    """

    own_damage: int = 0
    ncb_discount: int = 0
    addons: int = 0
    third_party: int = 0
    net: int | None = None
    gst: int = 0
    total: int | None = None
    addon_lines: dict[str, int] = Field(default_factory=dict)  # rupees per add-on code
    generated: bool = False  # True when estimated from the sample rate card (D-13)

    @model_validator(mode="after")
    def _fill_totals(self) -> "PremiumBreakdown":
        if self.net is None:
            self.net = self.own_damage - self.ncb_discount + self.addons + self.third_party
        if self.total is None:
            self.total = self.net + self.gst
        return self


class ServiceFigure(_Open):
    """A claims-paid share or garage count with where it came from (D-8)."""

    value: float | int | None = None
    source: str | None = None
    as_of: str | None = None
    label: str | None = None  # "Source: <source>, <year>" or "sample figure"


class Quote(_Open):
    """One insurer's renewal price. The id is ``q-<quote_set_id>-<INSURER_CODE>``."""

    quote_id: str = ""  # empty until the quote set is stored
    insurer_code: str
    insurer_name: str
    cover_type: CoverType
    idv: int
    addons: list[str] = Field(default_factory=list)
    ncb_percent: int = 0
    premium: PremiumBreakdown
    is_current_insurer: bool = False
    cashless_at_dealer_workshop: bool | None = None  # None: the dealer record has no list
    claims_paid: ServiceFigure | None = None
    garages: ServiceFigure | None = None


class QuoteSet(_Open):
    """Like-for-like quotes for one renewal: same cover, add-ons and insured value."""

    id: int | None = None  # None until stored
    renewal_id: int | None = None
    cover_type: CoverType
    addons: list[str] = Field(default_factory=list)
    idv: int
    ncb_percent: int = 0
    period_start: date | None = None
    period_end: date | None = None
    quotes: list[Quote] = Field(default_factory=list)
    unanswered: list[str] = Field(default_factory=list)  # insurer codes that returned no price
    valid_until: datetime | None = None
    created_at: datetime | None = None


def make_quote_id(quote_set_id: int, insurer_code: str) -> str:
    """Build a quote id: ``q-<quote_set_id>-<INSURER_CODE>``."""
    return f"q-{int(quote_set_id)}-{insurer_code}"


def parse_quote_id(quote_id: str) -> tuple[int, str] | None:
    """Split a quote id into (quote_set_id, insurer_code); None when it is not one."""
    match = _QUOTE_ID.match(quote_id or "")
    if not match:
        return None
    return int(match.group(1)), match.group(2)


# --------------------------------------------------------------------------
# Renewals due, IN (PRD 7.1)
# --------------------------------------------------------------------------


class Policy(_Open):
    """The expiring policy."""

    policy_number: str = Field(min_length=1)
    insurer_code: str = Field(min_length=1)
    cover_type: CoverType
    start_date: date
    expiry_date: date
    idv: int = Field(ge=0)
    premium_total: int | None = None
    premium_breakdown: PremiumBreakdown | None = None
    ncb_percent: int = Field(ge=0, le=100)
    addons: list[str]
    claims_in_term: int = Field(ge=0)
    last_claim_month: str | None = Field(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    financier: str | None = None


class Vehicle(_Open):
    registration_number: str = Field(min_length=1)
    make: str
    model: str
    variant: str
    fuel: str
    cubic_capacity: int = Field(ge=0)  # 0 for electric
    manufacture_year: int
    registration_date: date
    rto_code: str
    ex_showroom_price: int | None = None  # used by the demo rate card only
    vehicle_class: Literal["car", "two_wheeler"] | None = None  # RR-169: picks the NCB grace window


class Customer(_Open):
    customer_id: str = Field(min_length=1)
    full_name: str = Field(min_length=1)
    mobile_e164: str = Field(pattern=r"^\+[0-9]{8,15}$")
    email: str | None = None
    preferred_language: Literal["en", "hi"] | None = None  # a hint only
    whatsapp_opt_in: bool
    opt_in_at: datetime | None = None
    opt_in_source: str | None = None
    vip: Any = None  # RR-80: v2.0 marks a VIP owner; typed loosely so a bad value never stops the import. Only a real true counts.

    @model_validator(mode="after")
    def _consent_record(self) -> "Customer":
        if self.whatsapp_opt_in and (self.opt_in_at is None or not self.opt_in_source):
            raise ValueError("opt_in_at and opt_in_source are required when whatsapp_opt_in is true")
        return self

    @property
    def first_name(self) -> str:
        return self.full_name.split()[0]


class Dealer(_Open):
    dealer_code: str = Field(min_length=1)
    dealer_name: str
    city: str
    brand_tier: Literal["passenger", "luxury"] | None = None
    workshop_cashless_insurers: list[str] | None = None  # None: not known, the fact is not shown


class Kyc(_Open):
    status: Literal["on_record", "needed"] | None = None


QUALIFIED_ROLES = ("POSP", "BQP")
"""Point of Sales Person or Broker Qualified Person: who answers for the sale (RR-68)."""


class QualifiedPerson(_Open):
    """The responsible qualified person for a renewal, as v2.0 sends it. Optional in the IN record.

    Every field is typed loosely (missing, blank, a number, a list) so that a gap or a wrong type
    never stops the import; a policy is issued only when ``app.policy.posp.resolve_person`` finds
    a readable id, a readable name and the role POSP or BQP (fail closed). A block that is not an
    object at all is kept under ``unreadable`` so it still counts as "sent" and is refused.
    """

    person_id: Any = None  # the registration id, for example POSP-DEMO-0001 in the demo
    name: Any = None
    role: Any = None  # POSP or BQP


class RelationshipManager(_Open):
    """The named relationship manager v2.0 holds for a premium owner (RR-80). Optional in the IN record.

    Typed loosely like ``QualifiedPerson``: a wrong type never stops the import. ``app.engine.rm_route``
    reads only a text name with a visible letter or digit and an E.164 phone; anything else is no manager
    and the v2.0 dealer list is asked. A block that is not an object is kept under ``unreadable``.
    """

    name: Any = None
    phone_e164: Any = None


class DemoBlock(_Open):
    """Mock-only convenience on a feed item. Not part of the contract."""

    expires_in_days: int | None = None
    scenario: str | None = None
    state_at_reset: str | None = None
    window_at_reset: str | None = None
    history: Any = None


class RenewalDue(_Open):
    """One renewal coming due, as read from the platform adapter."""

    renewal_id: str = Field(min_length=1)
    policy: Policy
    vehicle: Vehicle
    customer: Customer
    dealer: Dealer
    kyc: Kyc | None = None
    qualified_person: QualifiedPerson | None = None  # RR-68; when absent the v2.0 dealer list is asked
    relationship_manager: RelationshipManager | None = None  # RR-80; premium owners only
    demo: DemoBlock | None = Field(default=None, alias="_demo")

    @field_validator("qualified_person", mode="before")
    @classmethod
    def _person_block_never_stops_the_import(cls, value: Any) -> Any:
        """A person block that is not an object (a string, a number, a list) is kept, unread, to be refused at issue."""
        if value is None or isinstance(value, dict) or isinstance(value, QualifiedPerson):
            return value
        return {"unreadable": value}

    @field_validator("relationship_manager", mode="before")
    @classmethod
    def _manager_block_never_stops_the_import(cls, value: Any) -> Any:
        """A manager block that is not an object (a string, a number, a list) is kept, unread, and means no manager."""
        if value is None or isinstance(value, dict) or isinstance(value, RelationshipManager):
            return value
        return {"unreadable": value}

    def to_record(self) -> dict[str, Any]:
        """The record as JSON-ready data, with the mock block under its ``_demo`` name."""
        return self.model_dump(mode="json", by_alias=True, exclude_none=True)


# --------------------------------------------------------------------------
# Status and renewed policy, OUT (PRD 7.2 and 7.3)
# --------------------------------------------------------------------------


class StatusUpdate(_Closed):
    renewal_id: str = Field(min_length=1)  # the platform's id, from the IN record
    event: Literal[
        "reminded", "replied", "quote_viewed", "insurer_chosen", "payment_pending",
        "paid", "issued", "opted_out", "opted_in", "needs_person", "closed",
    ]
    occurred_at: AwareDatetime  # India time with offset
    channel: Literal["whatsapp"] = "whatsapp"
    detail: dict[str, Any] = Field(default_factory=dict)
    idempotency_key: str = Field(min_length=1)


class PolicyPremium(BaseModel):
    """The seven premium lines sent back with a renewed policy; anything else is dropped."""

    model_config = ConfigDict(extra="ignore")

    own_damage: int
    ncb_discount: int
    addons: int
    third_party: int
    net: int
    gst: int
    total: int


class NewPolicy(_Closed):
    policy_number: str = Field(min_length=1)  # demo format DEMO-<INSURER_CODE>-<YEAR>-<6 digits>
    insurer_code: str
    cover_type: CoverType
    start_date: date
    end_date: date
    idv: int
    ncb_percent: int
    addons: list[str] = Field(default_factory=list)
    premium: PolicyPremium


class PaymentInfo(_Closed):
    provider_ref: str = Field(min_length=1)  # demo format DEMO-PAY-<6 hex>
    amount: int
    paid_at: AwareDatetime
    method: str


class Documents(_Closed):
    policy_pdf_url: str = ""  # a signed, expiring link; empty when no link could be built
    url_expires_at: AwareDatetime | None = None


class Journey(_Closed):
    """The turnaround evidence that travels with the policy."""

    first_reminder_at: AwareDatetime | None = None
    first_reply_at: AwareDatetime | None = None
    issued_at: AwareDatetime
    tat_seconds: int | None = None  # issued_at minus first_reminder_at
    engaged_tat_seconds: int | None = None  # issued_at minus first_reply_at
    assisted_by_person: bool = False


class ResponsiblePerson(_Closed):
    """The qualified person written back with a renewed policy (RR-68). All three are needed."""

    person_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    role: Literal[QUALIFIED_ROLES]


class RenewedPolicy(_Closed):
    renewal_id: str = Field(min_length=1)
    idempotency_key: str = Field(min_length=1)
    previous_policy_number: str
    dealer_code: str = Field(min_length=1)  # so the dealer keeps the credit
    qualified_person: ResponsiblePerson | None = None  # None for a policy issued before the rule (RR-68)
    new_policy: NewPolicy
    payment: PaymentInfo
    documents: Documents = Field(default_factory=Documents)
    journey: Journey


class Ack(_Closed):
    """The platform's answer to a push."""

    accepted: bool
    v2_reference: str | None = None
    received_at: AwareDatetime | None = None
    code: Literal["DUPLICATE", "VALIDATION", "UNKNOWN_RENEWAL"] | None = None
    message: str | None = None


# --------------------------------------------------------------------------
# Messages (channel seam)
# --------------------------------------------------------------------------


class Button(_Closed):
    id: str = Field(min_length=1)
    title: str = Field(min_length=1)


class ListRow(_Closed):
    id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    description: str | None = None


def _check_keys(items: list[dict[str, Any]], needed: tuple[str, ...], what: str) -> list[dict[str, Any]]:
    for item in items:
        missing = [key for key in needed if key not in item]
        if missing:
            raise ValueError(f"each {what} needs {', '.join(needed)}; missing {', '.join(missing)}")
    return items


class MessageMeta(_Closed):
    """What the channel stores beside a message, each in its own column."""

    answered_by: Literal["system", "model", "simulated", "operator"] = "system"
    template_name: str | None = None
    tool_calls: list[dict[str, Any]] = Field(default_factory=list)  # each {name, input, result}
    sources: list[dict[str, Any]] = Field(default_factory=list)  # each {figure, tool, field}

    @field_validator("tool_calls")
    @classmethod
    def _tool_call_shape(cls, value: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return _check_keys(value, ("name", "input", "result"), "tool call")

    @field_validator("sources")
    @classmethod
    def _source_shape(cls, value: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return _check_keys(value, ("figure", "tool", "field"), "source")


class OutboundMessage(_Closed):
    """A message to the owner.

    ``kind`` says how it is shown. A template may carry buttons, a link and a
    document at once (the policy message has a document and a button).
    The channel checks the size limits; this type only fixes the shape.
    """

    kind: Literal["text", "buttons", "list", "link_button", "document", "template"] = "text"
    category: Literal["template", "session"] = "session"
    text: str = ""
    buttons: list[Button] = Field(default_factory=list)
    list_button: str | None = None  # the label that opens a list, for example "Choose or compare"
    rows: list[ListRow] = Field(default_factory=list)
    link_title: str | None = None
    link_url: str | None = None
    document_name: str | None = None
    document_url: str | None = None
    meta: MessageMeta = Field(default_factory=MessageMeta)

    @model_validator(mode="after")
    def _template_rule(self) -> "OutboundMessage":
        if self.kind == "template" and self.category != "template":
            raise ValueError("a message of kind 'template' must have category 'template'")
        return self

    def body(self) -> dict[str, Any]:
        """What is stored in ``messages.body``: the content, without the meta block."""
        return self.model_dump(mode="json", exclude={"kind", "category", "meta"}, exclude_defaults=True)


class InboundMessage(_Closed):
    """A message from the owner. A tap carries the id of the button or row tapped.

    Typed text is never turned into a tap: ``kind`` is set by the channel from
    what the owner actually did.
    """

    kind: Literal["text", "button", "list"] = "text"
    text: str = Field(default="", max_length=MAX_OWNER_TEXT)  # typed words, or the title of what was tapped
    id: str | None = None

    @model_validator(mode="after")
    def _tap_has_id(self) -> "InboundMessage":
        if self.kind == "text":
            if self.id is not None:
                raise ValueError("a text message carries no id")
        elif not self.id:
            raise ValueError("a button or list tap needs the id that was tapped")
        return self

    @property
    def is_tap(self) -> bool:
        return self.kind in ("button", "list")

    def body(self) -> dict[str, Any]:
        """What is stored in ``messages.body`` for an inbound message."""
        return self.model_dump(mode="json", exclude={"kind"}, exclude_none=True)


class SendOutcome(_Closed):
    """The result of the engine's single send path. A refusal is a result, not an error."""

    ok: bool
    message_id: int | None = None
    reason: str | None = None


class SendResult(_Closed):
    """The result of sending a reminder from the console."""

    sent: bool
    reason: str | None = None  # why it was refused, in plain words
    message_id: int | None = None
    step: int | None = None
    template_name: str | None = None
    message: dict[str, Any] | None = None  # the stored message, for the console


# --------------------------------------------------------------------------
# Payments
# --------------------------------------------------------------------------


class PaymentEvent(_Closed):
    """A verified event from the payment provider. Only this can mark a renewal paid."""

    payment_id: int
    provider_ref: str = Field(min_length=1)
    status: Literal["paid", "failed"]
    amount: int
    occurred_at: AwareDatetime
    method: str = "simulated"
    event_id: str | None = None


# --------------------------------------------------------------------------
# The assistant's turn
# --------------------------------------------------------------------------


class TurnContext(BaseModel):
    """What the engine gives the assistant for one owner message."""

    model_config = ConfigDict(extra="forbid", arbitrary_types_allowed=True)

    renewal_id: int
    text: str
    language: Language = "en"  # detected by the engine for this message
    state: str
    now: datetime
    operator_note: str | None = None  # what a person said since the assistant last spoke
    conn: Any = Field(default=None, exclude=True, repr=False)  # the engine's connection, no transaction open


class AssistantReply(_Closed):
    """What the assistant gives back. The engine acts on the last two fields only."""

    text: str
    language: Language = "en"
    answered_by: Literal["model", "simulated"]
    tool_calls: list[dict[str, Any]] = Field(default_factory=list)  # each {name, input, result}
    sources: list[dict[str, Any]] = Field(default_factory=list)  # each {figure, tool, field}
    show_options: StrictBool = False  # ask the engine for the standard price card; never a selection
    handoff_reason: str | None = None  # ask the engine to bring in a person

    @field_validator("tool_calls")
    @classmethod
    def _tool_call_shape(cls, value: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return _check_keys(value, ("name", "input", "result"), "tool call")

    @field_validator("sources")
    @classmethod
    def _source_shape(cls, value: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return _check_keys(value, ("figure", "tool", "field"), "source")
