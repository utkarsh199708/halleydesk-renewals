"""Prices from v2.0 behind the product's pricing interface (RR-20; proposed call ``get_renewal_quotes``).

The product never prices a policy itself in the pilot: v2.0 has the insurer tie-ups. This module

* asks v2.0 for the quotes the owner wants priced and checks the whole answer before using any of it;
* returns the same ``QuoteSet`` the sample rate card returns, with every price marked with its source
  (``v2.0``), the moment v2.0 priced it (``price_as_of``) and how long it holds (``price_valid_until``);
* refuses an answer that does not validate, as a whole, and writes a ``v2_response_refused`` audit row
  that names the fields and never repeats their values;
* falls back to the sample rate card, as today, when v2.0 cannot be reached or its answer is refused,
  and labels those prices as the sample rate card so nothing false is said about where they came from.

It also holds what the three v2.0 clients share: the settings (environment variable NAMES only), the
errors, the loopback-only JSON transport and the audit helpers. Which backend is used is chosen by
``RENEWALS_PRICE_SOURCE`` (``demo``, the default, or ``v2``); see ``get_pricer``.

Every v2.0 call here is a proposal (see docs/v2-adapter-contract.md). In this build the only v2.0 is the
local stub in ``app/v2/transport_stub.py``; any other address is refused.
"""

from __future__ import annotations

import logging
import os
import sqlite3
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Literal, Protocol, runtime_checkable
from urllib.parse import urlsplit

import httpx
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictInt, StrictStr, ValidationError

from app import audit, clock
from app.models import PremiumBreakdown, Quote, QuoteSet, RenewalDue
from app.quotes import catalog, pricing, rules
from app.quotes.rules import as_record
from app.v2.client import API_TOKEN_ENV, BASE_URL_ENV, LOOPBACK_HOSTS, TIMEOUT_ENV, WEBHOOK_SECRET_ENV, check_local_url

log = logging.getLogger(__name__)

# The names of the settings. Only names live in the repository; values come from the environment.
# The address, the token, the timeout and the shared signing secret are RR-19's (app/v2/client.py).
PRICE_SOURCE_ENV = "RENEWALS_PRICE_SOURCE"
LINK_MAX_MINUTES_ENV = "RENEWALS_V2_LINK_MAX_MINUTES"
TOKEN_ENV = API_TOKEN_ENV
CALLBACK_SECRET_ENV = WEBHOOK_SECRET_ENV  # v2.0 signs its result events like its webhook deliveries

PRICE_SOURCES = ("demo", "v2")
DEFAULT_TIMEOUT_SECONDS = 10.0  # as RR-19's client
DEFAULT_LINK_MAX_MINUTES = 30  # placeholder for "a short expiry"; the real figure is an open item for v2.0
MAX_RESPONSE_BYTES = 512 * 1024
CLOCK_SKEW = timedelta(minutes=5)

SOURCE_V2 = "v2.0"
SOURCE_SAMPLE = "sample rate card"
ACTOR = "v2_adapter"
CALL = "get_renewal_quotes"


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


def _check_base_url(text: str) -> str:
    try:
        check_local_url(text)  # RR-19's rule: plain http on loopback, never the demo's port
    except ValueError as error:
        raise ValueError(f"{BASE_URL_ENV}: {error}") from None
    if urlsplit(text).path not in ("", "/"):
        raise ValueError(f"{BASE_URL_ENV} must be the address of the local v2.0 stub, with no path.")
    return text.rstrip("/")


def host_of(url: str) -> str:
    """``host:port`` of an address, as compared between a base address and a link."""
    parts = urlsplit(url)
    port = parts.port or (443 if parts.scheme == "https" else 80)
    return f"{parts.hostname}:{port}"


@dataclass(frozen=True)
class V2Config:
    """The v2.0 settings. ``base_url`` None means v2.0 is not configured (every call is then unavailable)."""

    base_url: str | None = None
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
    link_max_minutes: int = DEFAULT_LINK_MAX_MINUTES

    def __post_init__(self) -> None:
        if self.base_url is not None:
            object.__setattr__(self, "base_url", _check_base_url(self.base_url))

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
        if not 1 <= minutes <= 24 * 60:
            raise ValueError(f"{LINK_MAX_MINUTES_ENV} must be from 1 to 1440 minutes.")
        return cls(base_url=base, timeout_seconds=timeout, link_max_minutes=minutes)


# ----------------------------------------------------------------------------------------------------------- errors


class V2CallError(Exception):
    """A v2.0 call that gave nothing usable. ``call`` names the call; ``reason`` is short and holds no values."""

    def __init__(self, call: str, reason: str, problems: list[str] | None = None) -> None:
        super().__init__(f"{call}: {reason}")
        self.call = call
        self.reason = reason
        self.problems = list(problems or [])


class V2Unavailable(V2CallError):
    """v2.0 was not reached, timed out, is not configured or answered with a server error."""


class V2ResponseRefused(V2CallError):
    """v2.0 answered, but the answer does not validate (or is an error v2.0 named). Nothing of it is used."""


# -------------------------------------------------------------------------------------------------------- transport


@runtime_checkable
class Transport(Protocol):
    """How a v2.0 call travels: one JSON object in, one JSON object out."""

    def call(self, operation: str, payload: dict[str, Any]) -> Any:
        """The decoded answer. Raises V2Unavailable or V2ResponseRefused."""
        ...


class HttpJsonTransport:
    """``POST <base>/v2/<operation>`` with a JSON body, to the loopback stub only.

    An Authorization header is sent when ``RENEWALS_V2_API_TOKEN`` is set; its value is never logged.
    """

    def __init__(self, config: V2Config) -> None:
        self.config = config

    def call(self, operation: str, payload: dict[str, Any]) -> Any:
        if not self.config.base_url:
            raise V2Unavailable(operation, "not configured")
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        token = os.environ.get(TOKEN_ENV)
        if token:
            headers["Authorization"] = f"Bearer {token}"
        url = f"{self.config.base_url}/v2/{operation}"
        try:
            with httpx.Client(timeout=self.config.timeout_seconds, follow_redirects=False, trust_env=False) as client:
                response = client.post(url, json=payload, headers=headers)
        except httpx.TimeoutException:
            raise V2Unavailable(operation, "timed out") from None
        except httpx.HTTPError:
            raise V2Unavailable(operation, "not reached") from None
        if response.status_code >= 500:
            raise V2Unavailable(operation, f"server error {response.status_code}")
        if len(response.content) > MAX_RESPONSE_BYTES:
            raise V2ResponseRefused(operation, "the answer is too large")
        try:
            body = response.json()
        except ValueError:
            raise V2ResponseRefused(operation, "the answer is not JSON") from None
        if response.status_code != 200:
            code = body.get("error", {}).get("code") if isinstance(body, dict) and isinstance(body.get("error"), dict) else None
            code = code if isinstance(code, str) and code.isascii() and len(code) <= 40 else "unnamed"
            raise V2ResponseRefused(operation, f"v2.0 refused the call ({response.status_code} {code})")
        return body


# ------------------------------------------------------------------------------------------------------------ audit


def renewal_row_id(conn: sqlite3.Connection | None, v2_renewal_id: str) -> int | None:
    """The ``renewals.id`` for a v2.0 renewal reference, or None."""
    if conn is None:
        return None
    row = conn.execute("SELECT id FROM renewals WHERE v2_renewal_id = ?", (v2_renewal_id,)).fetchone()
    return int(row["id"]) if row is not None else None


def record_failure(conn: sqlite3.Connection | None, renewal_id: int | None, error: V2CallError) -> None:
    """Audit a call that gave nothing usable (``v2_unavailable`` or ``v2_response_refused``). Never commits.

    The detail names the call, the reason and the fields at fault; it never repeats a value from the answer.
    """
    action = "v2_unavailable" if isinstance(error, V2Unavailable) else "v2_response_refused"
    log.warning("v2.0 %s: %s (%s)", error.call, action, error.reason)
    if conn is None:
        return
    detail: dict[str, Any] = {"call": error.call, "reason": error.reason}
    if error.problems:
        detail["problems"] = error.problems[:10]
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
    ncb_discount: StrictInt = Field(le=0)  # v2.0 writes the bonus as a negative line (an assumption)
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


def _check_answer(answer: V2QuotesAnswer, *, renewal_id: str, cover: str, addons: list[str]) -> list[str]:
    """The rules a whole answer must meet beyond its shape. An empty list means it validates."""
    problems: list[str] = []
    now = clock.now()
    panel = {row["code"] for row in catalog.insurers()}
    if answer.renewal_id != renewal_id:
        problems.append("renewal_id: not the renewal that was asked for")
    if answer.priced_at > now + CLOCK_SKEW:
        problems.append("priced_at: later than now")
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
        p = quote.premium
        if p.net != p.own_damage + p.ncb_discount + p.addons + p.third_party:
            problems.append(f"{at}.premium.net: not the sum of the lines")
        if p.total != p.net + p.gst:
            problems.append(f"{at}.premium.total: not net plus GST")
        if quote.valid_until <= now:
            problems.append(f"{at}.valid_until: already passed")
    for index, code in enumerate(answer.unanswered):
        if code not in panel:
            problems.append(f"unanswered.{index}: not on the panel")
        elif code in seen_codes:
            problems.append(f"unanswered.{index}: also quoted")
    if len(set(answer.unanswered)) != len(answer.unanswered):
        problems.append("unanswered: an insurer listed twice")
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

    def __init__(self, transport: Transport | None = None, config: V2Config | None = None) -> None:
        self.config = config or V2Config.from_env()
        self.transport = transport or HttpJsonTransport(self.config)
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
            answer = self._validated(self.transport.call(CALL, payload), rec.renewal_id, cover, wanted)
        except V2CallError as error:
            record_failure(conn, renewal_row_id(conn, rec.renewal_id), error)
            outcome = "v2_unavailable" if isinstance(error, V2Unavailable) else "v2_response_refused"
            self.last_outcome = {"call": CALL, "outcome": outcome}
            return _sample_fallback(rec, cover, wanted, today, outcome)
        self.last_outcome = {"call": CALL, "outcome": "priced"}
        return _to_quote_set(rec, answer, cover, wanted, today)

    def _validated(self, body: Any, renewal_id: str, cover: str, wanted: list[str]) -> V2QuotesAnswer:
        if not isinstance(body, dict):
            raise V2ResponseRefused(CALL, "the answer does not validate", ["answer: not an object"])
        try:
            answer = V2QuotesAnswer.model_validate(body)
        except ValidationError as error:
            raise V2ResponseRefused(CALL, "the answer does not validate", problems_of(error)) from None
        problems = _check_answer(answer, renewal_id=renewal_id, cover=cover, addons=wanted)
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
            own_damage=p.own_damage, ncb_discount=-p.ncb_discount, addons=p.addons, third_party=p.third_party,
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
    "DemoRateCard", "HttpJsonTransport", "PricingSource", "Transport", "V2CallError", "V2Config",
    "V2PricingClient", "V2ResponseRefused", "V2Unavailable", "get_pricer", "price_source", "v2_selected",
]
