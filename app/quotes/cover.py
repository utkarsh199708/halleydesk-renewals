"""Change cover by taps (FR-15): add or remove each add-on, or switch to third party only. Rules decide.

A cover is a cover type and a list of add-ons (``CoverChoice``). ``apply`` works out the cover a tap
asks for from the cover the owner is looking at, or refuses with a reason in ``CoverRefused``:

* ``not_offered``: the add-on is not on ``catalog.ADDONS_OFFERED`` (or has no price line);
* ``third_party_no_addons``: third party only carries no add-ons;
* ``own_damage_policy``: a standalone own damage policy has its third party cover elsewhere, so
  third party only is not offered on it (a person can help);
* ``already``: the cover already is what the tap asks for (a double tap).

Third party only drops the own damage cover, the no-claim bonus discount and every add-on; the
rate card then prices the third-party premium alone (``pricing.build_breakdown``).

``new_quote_set`` prices the new cover through the standard pricing path into a NEW stored quote set
with a hold that starts now, the same store path as re-pricing after a hold ends (FR-14): an earlier
set is never reused, even one for the same inputs that is still held. Functions here never commit.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from app import clock, db
from app.models import QuoteSet
from app.quotes import catalog, pricing, store
from app.quotes.rules import as_record

THIRD_PARTY = "third_party"
COMPREHENSIVE = "comprehensive"

TAP_ADD = "cover:add:"
TAP_DROP = "cover:drop:"
TAP_THIRD_PARTY = "cover:tp_only"
TAP_COMPREHENSIVE = "cover:comprehensive"

REASONS = ("not_offered", "third_party_no_addons", "own_damage_policy", "already")


class CoverRefused(ValueError):
    """A tap that changes nothing; ``reason`` is one of ``REASONS``."""

    def __init__(self, reason: str, code: str | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.code = code


@dataclass(frozen=True)
class CoverChoice:
    cover_type: str
    addons: tuple[str, ...] = ()


def record_of(renewal_row: Mapping[str, Any]) -> Any:
    """The renewal record of a ``renewals`` row."""
    return as_record(db.from_json(renewal_row["record"], {}))


def _ordered(codes: list[str] | tuple[str, ...]) -> tuple[str, ...]:
    return tuple(code for code in pricing.ADDON_ORDER if code in codes)


def standard(record: Any) -> CoverChoice:
    """The expiring policy's own cover (what the standard prices card is for)."""
    rec = as_record(record)
    cover = rec.policy.cover_type
    return CoverChoice(cover, tuple(pricing.resolve_addons(rec, cover, None)))


def of_set(quote_set: QuoteSet) -> CoverChoice:
    """The cover a stored quote set was priced for."""
    return CoverChoice(quote_set.cover_type, _ordered(list(quote_set.addons)))


def parse_tap(tap_id: str | None) -> tuple[str, str | None] | None:
    """('add' | 'drop', code), ('third_party', None) or ('comprehensive', None); None for any other id."""
    tap_id = tap_id or ""
    for prefix, kind in ((TAP_ADD, "add"), (TAP_DROP, "drop")):
        if tap_id.startswith(prefix):
            code = tap_id[len(prefix):]
            return (kind, code) if code else None
    if tap_id == TAP_THIRD_PARTY:
        return ("third_party", None)
    if tap_id == TAP_COMPREHENSIVE:
        return ("comprehensive", None)
    return None


def is_offered(code: str) -> bool:
    return code in catalog.ADDONS_OFFERED and code in pricing.ADDON_TABLE


def third_party_offered(record: Any) -> bool:
    """Third party only is offered unless the policy is a standalone own damage policy."""
    return as_record(record).policy.cover_type != "own_damage"


def _full_cover(record: Any) -> CoverChoice:
    """Where 'Comprehensive cover' goes back to: the policy's own cover, or plain comprehensive for a
    third-party-only policy."""
    own = standard(record)
    return own if own.cover_type != THIRD_PARTY else CoverChoice(COMPREHENSIVE, ())


def apply(record: Any, current: CoverChoice, change: tuple[str, str | None]) -> CoverChoice:
    """The cover a tap asks for, from the cover the owner is looking at. Raises CoverRefused."""
    kind, code = change
    if kind in ("add", "drop"):
        if not code or not is_offered(code):
            raise CoverRefused("not_offered", code)
        if current.cover_type == THIRD_PARTY:
            raise CoverRefused("third_party_no_addons", code)
        has = code in current.addons
        if (kind == "add") == has:
            raise CoverRefused("already", code)
        addons = [*current.addons, code] if kind == "add" else [item for item in current.addons if item != code]
        return CoverChoice(current.cover_type, _ordered(addons))
    if kind == "third_party":
        if not third_party_offered(record):
            raise CoverRefused("own_damage_policy")
        if current.cover_type == THIRD_PARTY:
            raise CoverRefused("already")
        return CoverChoice(THIRD_PARTY, ())
    if kind == "comprehensive":
        if current.cover_type != THIRD_PARTY:
            raise CoverRefused("already")
        return _full_cover(record)
    raise CoverRefused("not_offered")


def rows_for(record: Any, current: CoverChoice) -> list[tuple[str, str, str | None]]:
    """The cover card's rows for this cover: (tap id, kind, add-on code), in card order."""
    if current.cover_type == THIRD_PARTY:
        return [(TAP_COMPREHENSIVE, "comprehensive", None)]
    rows: list[tuple[str, str, str | None]] = []
    for code in catalog.addons_offered(current.cover_type):
        if not is_offered(code):
            continue
        kind = "drop" if code in current.addons else "add"
        rows.append((f"{TAP_DROP if kind == 'drop' else TAP_ADD}{code}", kind, code))
    if third_party_offered(record):
        rows.append((TAP_THIRD_PARTY, "third_party", None))
    return rows


def price_today(record: Any, choice: CoverChoice) -> QuoteSet:
    """Today's prices for a cover, worked out and NOT stored (to compare with after a hold has ended)."""
    return pricing.price_renewal(record, cover_type=choice.cover_type, addons=list(choice.addons), today=clock.today())


def new_quote_set(conn: Any, renewal_id: int, choice: CoverChoice) -> QuoteSet:
    """Price ``choice`` into a NEW stored quote set with a hold from now. Does not commit.

    The same store path as ``store.fresh_quote_set`` (FR-14); an earlier set is never reused.
    """
    record = store._renewal_record(conn, renewal_id)
    addons = pricing.resolve_addons(record, choice.cover_type, list(choice.addons))  # unknown codes raise
    return store._price_and_store(conn, renewal_id, record, choice.cover_type, addons, clock.now())


def total_of(quote_set: QuoteSet, insurer_code: str) -> int | None:
    """One insurer's premium total in a quote set, or None when it gave no price."""
    quote = next((item for item in quote_set.quotes if item.insurer_code == insurer_code), None)
    return int(quote.premium.total or 0) if quote is not None else None
