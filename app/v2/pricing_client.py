"""Prices from v2.0 behind the product's pricing interface (RR-20; proposed call ``get_renewal_quotes``).

The product never prices a policy itself in the pilot: v2.0 has the insurer tie-ups. This module

* asks v2.0 for the quotes the owner wants priced and checks the whole answer before using any of it;
* returns the same ``QuoteSet`` the sample rate card returns, with every price marked with its source
  (``v2.0``), the moment v2.0 priced it (``price_as_of``) and how long it holds (``price_valid_until``);
* refuses an answer that does not validate, as a whole, and writes a ``v2_response_refused`` audit row
  that names the fields and never repeats their values;
* falls back to the sample rate card, as today, when v2.0 cannot be reached or its answer is refused,
  and labels those prices as the sample rate card so nothing false is said about where they came from.

The proposed calls travel on RR-19's transport (``app/v2/client.py``): ``ProposedCallsHttpTransport``
is RR-19's ``HttpTransport`` with one more method, ``call``, and the errors are RR-19's
(``TransientError`` and ``V2Unavailable`` mean "not reached"; ``PermanentError`` means "refused";
``V2ResponseRefused`` is a ``PermanentError`` that names the fields at fault). The address check, the
token, the timeout and the shared signing secret are RR-19's too. This module adds only what the three
RR-20 clients share: the price-source setting, the link ceiling, the audit helpers.

Which backend is used is chosen by ``RENEWALS_PRICE_SOURCE`` (``demo``, the default, or ``v2``); see
``get_pricer``. Every v2.0 call here is a proposal (see docs/v2-adapter-contract.md, section 10).
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
import urllib.request
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Literal, Protocol, runtime_checkable
from urllib.parse import urlsplit

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictInt, StrictStr, ValidationError

from app import audit, clock
from app.models import PremiumBreakdown, Quote, QuoteSet, RenewalDue
from app.quotes import catalog, pricing, rules
from app.quotes.rules import as_record
from app.v2.client import (
    API_TOKEN_ENV,
    BASE_URL_ENV,
    TIMEOUT_ENV,
    WEBHOOK_SECRET_ENV,
    HttpTransport,
    PermanentError,
    TransientError,
    V2Unavailable,
    check_local_url,
)

log = logging.getLogger(__name__)

# The names of the settings. Only names live in the repository; values come from the environment.
PRICE_SOURCE_ENV = "RENEWALS_PRICE_SOURCE"
LINK_MAX_MINUTES_ENV = "RENEWALS_V2_LINK_MAX_MINUTES"
TOKEN_ENV = API_TOKEN_ENV  # RR-19's
CALLBACK_SECRET_ENV = WEBHOOK_SECRET_ENV  # RR-19's: v2.0 signs its result events like its webhook deliveries

PRICE_SOURCES = ("demo", "v2")
PROPOSED_CALLS = ("get_renewal_quotes", "request_issuance", "get_issuance_result")
DEFAULT_TIMEOUT_SECONDS = 10.0  # as RR-19's client
DEFAULT_LINK_MAX_MINUTES = 30  # placeholder for "a short expiry"; the real figure is an open item for v2.0
LINK_MAX_MINUTES_CEILING = 60  # a link that lives longer than an hour is not a short expiry
CLOCK_SKEW = timedelta(minutes=5)
PRICE_MAX_AGE = timedelta(hours=24)  # placeholder: a price older than this is not shown as current

SOURCE_V2 = "v2.0"
SOURCE_SAMPLE = "sample rate card"
ACTOR = "v2_adapter"
CALL = "get_renewal_quotes"

UNAVAILABLE = (TransientError, V2Unavailable)
"""RR-19's errors that mean v2.0 was not reached. Every other ``PermanentError`` means it refused."""


# --------------------------------------------------------------------------------------------------------- settings


def price_source() -> str:
    """``demo`` (the default: the sample rate card, the simulator) or ``v2`` (the v2.0 clients)."""
    value = (os.environ.get(PRICE_SOURCE_ENV) or "demo").strip().lower()
    if value not in PRICE_SOURCES:
        raise ValueError(f"{PRICE_SOURCE_ENV} must be demo or v2, not {value!r}.")
    return value


def v2_selected() -> bool:
    """True when ``RENEWALS_PRICE_SOURCE`` is ``v2``."""
    return price_source() == "v2"


def host_of(url: str) -> str | None:
    """``host:port`` of an address, as compared between a base address and a link.

    None when the address has no host or a port that cannot be read (out of range, not a number): such an
    address matches nothing, so it is refused, never a crash.
    """
    try:
        parts = urlsplit(url)
        port = parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError:
        return None
    if not parts.hostname:
        return None
    return f"{parts.hostname}:{port}"


@dataclass(frozen=True)
class V2Config:
    """The v2.0 settings. ``base_url`` None means v2.0 is not configured (every call is then unavailable)."""

    base_url: str | None = None
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
    link_max_minutes: int = DEFAULT_LINK_MAX_MINUTES

    def __post_init__(self) -> None:
        if self.base_url is not None:
            try:
                check_local_url(self.base_url)  # RR-19's rule: plain http on loopback, never the demo's port
            except ValueError as error:
                raise ValueError(f"{BASE_URL_ENV}: {error}") from None
            object.__setattr__(self, "base_url", self.base_url.rstrip("/"))
        if not 1 <= int(self.link_max_minutes) <= LINK_MAX_MINUTES_CEILING:
            raise ValueError(f"{LINK_MAX_MINUTES_ENV} must be from 1 to {LINK_MAX_MINUTES_CEILING} minutes.")

    @classmethod
    def from_env(cls) -> "V2Config":
        """Read the settings from the environment. Raises ValueError for a value that cannot be used."""
        base = (os.environ.get(BASE_URL_ENV) or "").strip() or None
        try:
            timeout = float(os.environ.get(TIMEOUT_ENV) or DEFAULT_TIMEOUT_SECONDS)
        except ValueError:
            raise ValueError(f"{TIMEOUT_ENV} must be a number of seconds.") from None
        if not 0 < timeout <= 60:
            raise ValueError(f"{TIMEOUT_ENV} must be more than 0 and at most 60 seconds.")
        try:
            minutes = int(os.environ.get(LINK_MAX_MINUTES_ENV) or DEFAULT_LINK_MAX_MINUTES)
        except ValueError:
            raise ValueError(f"{LINK_MAX_MINUTES_ENV} must be a whole number of minutes.") from None
        return cls(base_url=base, timeout_seconds=timeout, link_max_minutes=minutes)


# ----------------------------------------------------------------------------------------------------------- errors


class V2ResponseRefused(PermanentError):
    """RR-19's ``PermanentError`` for an answer that does not validate. Nothing of it is used.

    ``call`` names the call, ``reason`` is short and ``problems`` names the fields at fault, never their values.
    """

    def __init__(self, call: str, reason: str, problems: list[str] | None = None) -> None:
        super().__init__(f"{call}: {reason}")
        self.call = call
        self.reason = reason
        self.problems = list(problems or [])


def as_unavailable(call: str, error: Exception) -> V2Unavailable:
    """RR-19's ``V2Unavailable`` for a call that was not reached (one attempt; the proposed calls are not retried)."""
    if isinstance(error, V2Unavailable):
        return error
    return V2Unavailable(f"{call}: {error}", attempts=1)


# -------------------------------------------------------------------------------------------------------- transport


@runtime_checkable
class ProposedCalls(Protocol):
    """What the RR-20 clients need from a transport, beside RR-19's ``Transport``: one proposed call.

    Raw JSON in and out; the client does every check. Raise RR-19's ``TransientError`` (or ``V2Unavailable``)
    when v2.0 is not reached and ``PermanentError`` when it refuses.
    """

    def call(self, operation: str, payload: dict[str, Any]) -> Any: ...


class ProposedCallsHttpTransport(HttpTransport):
    """RR-19's ``HttpTransport`` (same address check, token, timeout, no proxy), plus ``POST <base>/v2/<call>``."""

    def call(self, operation: str, payload: dict[str, Any]) -> Any:
        if operation not in PROPOSED_CALLS:
            raise PermanentError(f"Unknown proposed call {operation!r}.")
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        request = urllib.request.Request(
            f"{self.base_url}/v2/{operation}", data=body, method="POST",
            headers=self._headers({"Content-Type": "application/json"}),
        )
        answer = self._call(request, f"the {operation} call")
        if answer.get("_unreadable_answer"):
            raise V2ResponseRefused(operation, "the answer is not a JSON object")
        return answer


class _NotConfigured:
    """The transport when ``RENEWALS_V2_BASE_URL`` is unset: every call is unavailable."""

    name = "not configured"

    def call(self, operation: str, payload: dict[str, Any]) -> Any:
        raise V2Unavailable(f"v2.0 is not configured: {BASE_URL_ENV} is not set.", attempts=0)


def transport_for(config: V2Config) -> ProposedCalls:
    """RR-19's HTTP transport for the configured address, or the not-configured one."""
    if not config.base_url:
        return _NotConfigured()
    return ProposedCallsHttpTransport(config.base_url, timeout=config.timeout_seconds)


# ------------------------------------------------------------------------------------------------------------ audit


def renewal_row_id(conn: sqlite3.Connection | None, v2_renewal_id: str) -> int | None:
    """The ``renewals.id`` for a v2.0 renewal reference, or None."""
    if conn is None:
        return None
    row = conn.execute("SELECT id FROM renewals WHERE v2_renewal_id = ?", (v2_renewal_id,)).fetchone()
    return int(row["id"]) if row is not None else None


def record_failure(conn: sqlite3.Connection | None, renewal_id: int | None, call: str, error: Exception) -> None:
    """Audit a call that gave nothing usable (``v2_unavailable`` or ``v2_response_refused``). Never commits.

    The detail names the call, the reason and the fields at fault; it never repeats a value from the answer.
    RR-19's error messages name the call and the HTTP status only.
    """
    action = "v2_unavailable" if isinstance(error, UNAVAILABLE) else "v2_response_refused"
    reason = getattr(error, "reason", None) or str(error)
    log.warning("v2.0 %s: %s (%s)", call, action, reason)
    if conn is None:
        return
    detail: dict[str, Any] = {"call": call, "reason": reason}
    problems = getattr(error, "problems", None)
    if problems:
        detail["problems"] = list(problems)[:10]
    audit.record(conn, renewal_id, ACTOR, action, detail)


def problems_of(error: ValidationError) -> list[str]:
    """``field.path: message`` for each problem, without the input values."""
    return [f"{'.'.join(str(part) for part in item['loc']) or 'answer'}: {item['msg']}" for item in error.errors()[:10]]


# ------------------------------------------------------------------------------------------------- the answer's shape


class _Answer(BaseModel):
    """v2.0 answers: unknown extra fields are ignored (as for the IN record); known ones are strict."""

    model_config = ConfigDict(extra="ignore")


class V2Premium(_Answer):
    own_damage: StrictInt = Field(ge=0)
    ncb_discount: StrictInt = Field(ge=0)  # a positive amount taken off, never a negative line (rr-19's rule)
    addons: StrictInt = Field(ge=0)
    third_party: StrictInt = Field(ge=0)
    net: StrictInt
    gst: StrictInt = Field(ge=0)
    total: StrictInt = Field(gt=0)


class V2Quote(_Answer):
    v2_quote_ref: StrictStr = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9._:\-]+$")
    insurer_code: StrictStr
    cover_type: Literal["comprehensive", "own_damage", "third_party"]
    idv: StrictInt = Field(gt=0)
    addons: list[StrictStr]
    ncb_percent: StrictInt | None = Field(default=None, ge=0, le=100)
    premium: V2Premium
    valid_until: AwareDatetime


class V2QuotesAnswer(_Answer):
    renewal_id: StrictStr
    priced_at: AwareDatetime
    quotes: list[V2Quote]
    unanswered: list[StrictStr] = Field(default_factory=list)


def _check_answer(answer: V2QuotesAnswer, *, rec: RenewalDue, cover: str, addons: list[str]) -> list[str]:
    """The rules a whole answer must meet beyond its shape. An empty list means it validates.

    Like for like: one cover, one add-on list, one insured value and one bonus for the whole set, and every
    panel insurer either quoted or named as unanswered. Plausible: priced recently, an insured value no
    higher than the car's (ex-showroom price, or last year's insured value), a total no higher than the
    insured value, GST on every quote, and the lines the cover type needs.
    """
    problems: list[str] = []
    now = clock.now()
    panel = [row["code"] for row in catalog.insurers()]
    if answer.renewal_id != rec.renewal_id:
        problems.append("renewal_id: not the renewal that was asked for")
    if answer.priced_at > now + CLOCK_SKEW:
        problems.append("priced_at: later than now")
    elif answer.priced_at < now - PRICE_MAX_AGE:
        problems.append(f"priced_at: more than {int(PRICE_MAX_AGE.total_seconds() // 3600)} hours ago")
    idv_ceiling = max(rec.vehicle.ex_showroom_price or 0, rec.policy.idv)
    seen_codes: set[str] = set()
    seen_refs: set[str] = set()
    for index, quote in enumerate(answer.quotes):
        at = f"quotes.{index}"
        if quote.insurer_code not in panel:
            problems.append(f"{at}.insurer_code: not on the panel")
        if quote.insurer_code in seen_codes:
            problems.append(f"{at}.insurer_code: quoted twice")
        if quote.v2_quote_ref in seen_refs:
            problems.append(f"{at}.v2_quote_ref: used twice")
        seen_codes.add(quote.insurer_code)
        seen_refs.add(quote.v2_quote_ref)
        if quote.cover_type != cover:
            problems.append(f"{at}.cover_type: not the cover that was asked for")
        unknown = [code for code in quote.addons if code not in pricing.ADDON_TABLE]
        if unknown:
            problems.append(f"{at}.addons: an add-on the product does not know")
        elif sorted(set(quote.addons)) != sorted(addons) or len(quote.addons) != len(set(quote.addons)):
            problems.append(f"{at}.addons: not the add-ons that were asked for")
        if quote.idv != answer.quotes[0].idv:
            problems.append(f"{at}.idv: insured values differ within one set (not like for like)")
        if quote.idv > idv_ceiling:
            problems.append(f"{at}.idv: higher than the car's value on record")
        if quote.ncb_percent != answer.quotes[0].ncb_percent:
            problems.append(f"{at}.ncb_percent: bonuses differ within one set (not like for like)")
        p = quote.premium
        if p.net != p.own_damage - p.ncb_discount + p.addons + p.third_party:
            problems.append(f"{at}.premium.net: not the sum of the lines")
        if p.total != p.net + p.gst:
            problems.append(f"{at}.premium.total: not net plus GST")
        if p.total > quote.idv:
            problems.append(f"{at}.premium.total: higher than the insured value")
        if p.gst <= 0:
            problems.append(f"{at}.premium.gst: no GST")
        if cover in ("comprehensive", "third_party") and p.third_party <= 0:
            problems.append(f"{at}.premium.third_party: missing for this cover")
        if cover in ("comprehensive", "own_damage") and p.own_damage <= 0:
            problems.append(f"{at}.premium.own_damage: missing for this cover")
        if cover == "third_party" and (p.own_damage or p.ncb_discount or p.addons):
            problems.append(f"{at}.premium: own damage, bonus or add-ons on a third-party cover")
        if cover == "own_damage" and p.third_party:
            problems.append(f"{at}.premium.third_party: on an own-damage cover")
        if quote.valid_until <= now:
            problems.append(f"{at}.valid_until: already passed")
    for index, code in enumerate(answer.unanswered):
        if code not in panel:
            problems.append(f"unanswered.{index}: not on the panel")
        elif code in seen_codes:
            problems.append(f"unanswered.{index}: also quoted")
    if len(set(answer.unanswered)) != len(answer.unanswered):
        problems.append("unanswered: an insurer listed twice")
    missing = [code for code in panel if code not in seen_codes and code not in answer.unanswered]
    if missing:
        problems.append(f"unanswered: {len(missing)} panel insurer(s) neither quoted nor named as unanswered")
    return problems


# ---------------------------------------------------------------------------------------------------------- pricers


@runtime_checkable
class PricingSource(Protocol):
    """What prices a renewal: the sample rate card in the demo, v2.0 in the pilot."""

    def price_renewal(
        self, record: Any, *, cover_type: str | None = None, addons: list[str] | None = None,
        today: date | None = None, conn: sqlite3.Connection | None = None,
    ) -> QuoteSet:
        """One like-for-like quote set. ``conn`` is only for audit rows; nothing is committed."""
        ...


class DemoRateCard:
    """The sample rate card, exactly as the demo prices today (``app.quotes.pricing.price_renewal``)."""

    def price_renewal(
        self, record: Any, *, cover_type: str | None = None, addons: list[str] | None = None,
        today: date | None = None, conn: sqlite3.Connection | None = None,
    ) -> QuoteSet:
        return pricing.price_renewal(record, cover_type=cover_type, addons=addons, today=today)


class V2PricingClient:
    """Prices from v2.0's proposed ``get_renewal_quotes``; the sample rate card, labelled, when v2.0 gives nothing usable."""

    def __init__(self, transport: ProposedCalls | None = None, config: V2Config | None = None) -> None:
        self.config = config or V2Config.from_env()
        self.transport = transport or transport_for(self.config)
        self.last_outcome: dict[str, str] | None = None

    def price_renewal(
        self, record: Any, *, cover_type: str | None = None, addons: list[str] | None = None,
        today: date | None = None, conn: sqlite3.Connection | None = None,
    ) -> QuoteSet:
        """The quote set from v2.0, or from the sample rate card when v2.0 gives nothing usable.

        Pure apart from the audit rows written to ``conn`` (when given). Never commits.
        """
        rec = as_record(record)
        cover = cover_type or rec.policy.cover_type
        wanted = pricing.resolve_addons(rec, cover, addons)
        payload = {"renewal_id": rec.renewal_id, "cover_type": cover, "addons": list(wanted)}
        try:
            answer = self._validated(self.transport.call(CALL, payload), rec, cover, wanted)
        except (*UNAVAILABLE, PermanentError) as error:
            record_failure(conn, renewal_row_id(conn, rec.renewal_id), CALL, error)
            outcome = "v2_unavailable" if isinstance(error, UNAVAILABLE) else "v2_response_refused"
            self.last_outcome = {"call": CALL, "outcome": outcome}
            return _sample_fallback(rec, cover, wanted, today, outcome)
        self.last_outcome = {"call": CALL, "outcome": "priced"}
        return _to_quote_set(rec, answer, cover, wanted, today)

    def _validated(self, body: Any, rec: RenewalDue, cover: str, wanted: list[str]) -> V2QuotesAnswer:
        if not isinstance(body, dict):
            raise V2ResponseRefused(CALL, "the answer does not validate", ["answer: not an object"])
        try:
            answer = V2QuotesAnswer.model_validate(body)
        except ValidationError as error:
            raise V2ResponseRefused(CALL, "the answer does not validate", problems_of(error)) from None
        problems = _check_answer(answer, rec=rec, cover=cover, addons=wanted)
        if problems:
            raise V2ResponseRefused(CALL, "the answer does not validate", problems)
        return answer


def _sample_fallback(rec: RenewalDue, cover: str, wanted: list[str], today: date | None, reason: str) -> QuoteSet:
    """The sample rate card, as today, with every price labelled as the sample rate card."""
    priced = pricing.price_renewal(rec, cover_type=cover, addons=wanted, today=today)
    for quote in priced.quotes:
        quote.price_source = SOURCE_SAMPLE
        quote.price_as_of = None
    priced.price_source = SOURCE_SAMPLE
    priced.price_as_of = None
    priced.fallback_reason = reason
    return priced


def _to_quote_set(rec: RenewalDue, answer: V2QuotesAnswer, cover: str, wanted: list[str], today: date | None) -> QuoteSet:
    """The validated answer as the product's QuoteSet. The panel facts (claims paid, garages) stay ours, labelled."""
    start, end = rules.policy_period(rec, today)
    rule_ncb = rules.renewal_ncb(rec, today) if cover != "third_party" else 0
    cashless = rec.dealer.workshop_cashless_insurers
    as_of = clock.iso(answer.priced_at)
    quotes: list[Quote] = []
    for item in answer.quotes:
        row = catalog.insurer(item.insurer_code) or {}
        p = item.premium
        breakdown = PremiumBreakdown(
            own_damage=p.own_damage, ncb_discount=p.ncb_discount, addons=p.addons, third_party=p.third_party,
            net=p.net, gst=p.gst, total=p.total,
        )
        quote = Quote(
            insurer_code=item.insurer_code, insurer_name=row.get("name", item.insurer_code), cover_type=cover,
            idv=item.idv, addons=list(wanted), ncb_percent=item.ncb_percent if item.ncb_percent is not None else rule_ncb,
            premium=breakdown, is_current_insurer=item.insurer_code == rec.policy.insurer_code,
            cashless_at_dealer_workshop=None if cashless is None else item.insurer_code in cashless,
            claims_paid=pricing._figure(row.get("claims_paid")), garages=pricing._figure(row.get("cashless_garages")),
        )
        quote.v2_quote_ref = item.v2_quote_ref
        quote.price_source = SOURCE_V2
        quote.price_as_of = as_of
        quote.price_valid_until = clock.iso(item.valid_until)
        quotes.append(quote)
    idv = answer.quotes[0].idv if answer.quotes else rules.renewal_idv(rec, today)
    ncb = quotes[0].ncb_percent if quotes else rule_ncb
    quote_set = QuoteSet(
        renewal_id=None, cover_type=cover, addons=list(wanted), idv=idv, ncb_percent=ncb,
        period_start=start, period_end=end, quotes=quotes, unanswered=list(answer.unanswered),
    )
    quote_set.price_source = SOURCE_V2
    quote_set.price_as_of = as_of
    quote_set.v2_valid_until = min((q.price_valid_until for q in quotes), key=clock.parse, default=None)
    return quote_set


def get_pricer() -> PricingSource:
    """The pricing backend chosen by ``RENEWALS_PRICE_SOURCE``: the sample rate card unless it says ``v2``."""
    if v2_selected():
        return V2PricingClient()
    return DemoRateCard()


__all__ = [
    "CALLBACK_SECRET_ENV", "BASE_URL_ENV", "PRICE_SOURCE_ENV", "SOURCE_SAMPLE", "SOURCE_V2",
    "DemoRateCard", "PricingSource", "ProposedCalls", "ProposedCallsHttpTransport", "V2Config",
    "V2PricingClient", "V2ResponseRefused", "get_pricer", "price_source", "transport_for", "v2_selected",
]
