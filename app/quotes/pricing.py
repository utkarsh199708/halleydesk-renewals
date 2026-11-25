"""The sample rate card (stand-in for v2.0's prices): one premium per insurer, line by line (D-12).

Own damage     = insured value x rate(engine band, age band) x insurer price factor x fuel factor
NCB discount   = own damage x bonus percent
Add-ons        = from the add-on table (roadside, zero depreciation, engine protect, consumables)
Third party    = from the third-party table
Net            = own damage - NCB discount + add-ons + third party
GST            = 18 percent of the net; total = net + GST, in whole rupees

Add-on prices are rounded to the nearest 50 rupees so that taking an add-on away
lowers the total by exactly its price plus its GST. All quotes in a set share
one insured value, cover type and add-on list (like for like).
"""

from __future__ import annotations

from datetime import date
from typing import Any

from app.models import PremiumBreakdown, Quote, QuoteSet, ServiceFigure
from app.quotes import catalog, rules
from app.quotes.rules import as_record

GST_RATE = 0.18

ADDON_TABLE: dict[str, dict[str, Any]] = {
    "zero_dep": {"label": "Zero depreciation", "percent_of_idv": 0.0030},
    "roadside_assistance": {"label": "Roadside assistance", "flat": 600},
    "engine_protect": {"label": "Engine protect", "percent_of_idv": 0.0020},
    "consumables": {"label": "Consumables cover", "percent_of_idv": 0.0008},
}
ADDON_ORDER = ("zero_dep", "roadside_assistance", "engine_protect", "consumables")

# Own damage rate as a share of the insured value. Rows: engine band; columns: age band 0-2, 3-5, 6-9, 10+.
OD_RATES = {
    "electric": (0.0120, 0.0125, 0.0132, 0.0140),
    "small": (0.0125, 0.0130, 0.0138, 0.0145),
    "mid": (0.0130, 0.0134, 0.0142, 0.0150),
    "large": (0.0145, 0.0150, 0.0158, 0.0166),
}
FUEL_FACTOR = {"petrol": 1.0, "diesel": 1.06, "cng": 1.03, "electric": 0.92}


def engine_band(cubic_capacity: int, fuel: str) -> str:
    """electric, small (under 1000 cc), mid (1000 to 1500 cc) or large (over 1500 cc)."""
    if fuel.lower() == "electric" or cubic_capacity <= 0:
        return "electric"
    if cubic_capacity < 1000:
        return "small"
    return "mid" if cubic_capacity <= 1500 else "large"


def age_band(age_years: int) -> int:
    """Column of the rate table: 0 for 0 to 2 years, 1 for 3 to 5, 2 for 6 to 9, 3 for 10 and over."""
    return 0 if age_years <= 2 else 1 if age_years <= 5 else 2 if age_years <= 9 else 3


def resolve_addons(rec, cover_type: str, addons: list[str] | None) -> list[str]:
    """The add-ons to price: the expiring policy's own when none are named. Third party carries none."""
    chosen = list(rec.policy.addons if addons is None else addons)
    unknown = [code for code in chosen if code not in ADDON_TABLE]
    if unknown:
        raise ValueError(f"Unknown add-on: {', '.join(unknown)}")
    if cover_type == "third_party":
        return []
    return [code for code in ADDON_ORDER if code in chosen]


def addon_price(code: str, idv: int) -> int:
    """One add-on's price in rupees before GST, to the nearest 50."""
    row = ADDON_TABLE[code]
    raw = row["flat"] if "flat" in row else idv * row["percent_of_idv"]
    return int(round(raw / 50.0) * 50)


def build_breakdown(
    *, rec, insurer_row: dict[str, Any], cover_type: str, idv: int, addons: list[str], ncb_percent: int, age_years: int
) -> PremiumBreakdown:
    """Work out one premium from its inputs. Every line is a whole rupee."""
    vehicle = rec.vehicle
    electric = vehicle.fuel.lower() == "electric" or vehicle.cubic_capacity <= 0
    own_damage = ncb_discount = 0
    if cover_type != "third_party":
        rate = OD_RATES[engine_band(vehicle.cubic_capacity, vehicle.fuel)][age_band(age_years)]
        fuel = FUEL_FACTOR.get(vehicle.fuel.lower(), 1.0)
        own_damage = int(round(idv * rate * insurer_row["price_factor"] * fuel))
        ncb_discount = int(round(own_damage * ncb_percent / 100.0))
    addon_lines = {code: addon_price(code, idv) for code in addons}
    third_party = 0 if cover_type == "own_damage" else catalog.third_party_premium(vehicle.cubic_capacity, electric)
    addon_total = sum(addon_lines.values())
    net = own_damage - ncb_discount + addon_total + third_party
    gst = int(round(net * GST_RATE))
    return PremiumBreakdown(
        own_damage=own_damage, ncb_discount=ncb_discount, addons=addon_total, third_party=third_party,
        net=net, gst=gst, total=net + gst, addon_lines=addon_lines,
    )


def _figure(row: dict[str, Any] | None) -> ServiceFigure | None:
    """A panel figure with its label: 'Source: <source>, <year>' or 'sample figure'."""
    if not row:
        return None
    source, as_of = row.get("source"), row.get("as_of")
    label = f"Source: {source}, {str(as_of)[:4]}" if source and as_of else "sample figure"
    return ServiceFigure(value=row.get("value"), source=source, as_of=as_of, label=label)


def price_renewal(
    record, *, cover_type: str | None = None, addons: list[str] | None = None, today: date | None = None
) -> QuoteSet:
    """One quote per insurer on the panel, like for like. Pure: nothing is stored.

    ``cover_type`` and ``addons`` default to the expiring policy's. An insurer whose highest
    insured value is below the insured value returns no price and is listed in ``unanswered``.
    """
    rec = as_record(record)
    cover = cover_type or rec.policy.cover_type
    chosen = resolve_addons(rec, cover, addons)
    start, end = rules.policy_period(rec, today)
    idv = rules.renewal_idv(rec, today)
    ncb = rules.renewal_ncb(rec, today) if cover != "third_party" else 0
    age = rules.vehicle_age(rec, start)
    cashless = rec.dealer.workshop_cashless_insurers

    quotes: list[Quote] = []
    unanswered: list[str] = []
    for row in catalog.insurers():
        max_idv = row.get("max_idv")
        if cover != "third_party" and max_idv is not None and max_idv < idv:
            unanswered.append(row["code"])
            continue
        breakdown = build_breakdown(
            rec=rec, insurer_row=row, cover_type=cover, idv=idv, addons=chosen, ncb_percent=ncb, age_years=age
        )
        quotes.append(Quote(
            insurer_code=row["code"], insurer_name=row["name"], cover_type=cover, idv=idv, addons=list(chosen),
            ncb_percent=ncb, premium=breakdown, is_current_insurer=row["code"] == rec.policy.insurer_code,
            cashless_at_dealer_workshop=None if cashless is None else row["code"] in cashless,
            claims_paid=_figure(row.get("claims_paid")), garages=_figure(row.get("cashless_garages")),
        ))
    return QuoteSet(
        renewal_id=None, cover_type=cover, addons=list(chosen), idv=idv, ncb_percent=ncb,
        period_start=start, period_end=end, quotes=quotes, unanswered=unanswered,
    )


def price_previous_term(record) -> PremiumBreakdown:
    """Last year's premium for the current insurer, worked out from the rate card (D-13).

    Uses last year's insured value, add-ons, cover type, bonus and vehicle age. The result
    is marked ``generated``. Raises ValueError when the current insurer is not on the panel.
    """
    rec = as_record(record)
    row = catalog.insurer(rec.policy.insurer_code)
    if row is None:
        raise ValueError(f"{rec.policy.insurer_code} is not on the panel")
    cover = rec.policy.cover_type
    breakdown = build_breakdown(
        rec=rec, insurer_row=row, cover_type=cover, idv=rec.policy.idv,
        addons=resolve_addons(rec, cover, list(rec.policy.addons)), ncb_percent=rec.policy.ncb_percent,
        age_years=rules.vehicle_age(rec, rec.policy.start_date),
    )
    breakdown.generated = True
    return breakdown
