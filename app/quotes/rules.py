"""Renewal rules: No Claim Bonus, lapse, policy period and the insured value (PRD 4.9, 11.2).

All functions are pure. ``today`` defaults to the product clock.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from app import clock
from app.config import get_settings
from app.models import RenewalDue
from app.quotes import catalog

NCB_STEPS = (0, 20, 25, 35, 45, 50)
"""The bonus ladder, in percent."""


def as_record(record: RenewalDue | dict[str, Any]) -> RenewalDue:
    """A renewal record as a RenewalDue, whether it came as a dict or already as the model."""
    if isinstance(record, RenewalDue):
        return record
    return RenewalDue.model_validate(record)


def _today(today: date | None) -> date:
    return today if today is not None else clock.today()


def next_ncb(ncb_percent: int, claims_in_term: int, days_since_expiry: int, grace_days: int | None = None) -> int:
    """The bonus for the next policy.

    A claim in the term, or a gap longer than ``grace_days`` after expiry, resets it
    to 0. Otherwise it moves up one step (0, 20, 25, 35, 45, 50) and stays at 50.
    ``grace_days`` defaults to the car window (RENEWALS_NCB_GRACE_DAYS / _CAR). Prefer
    ``renewal_ncb(record)`` so the vehicle class picks the right window (RR-169).
    """
    if grace_days is None:
        grace_days = get_settings().ncb_grace_days
    if claims_in_term > 0 or days_since_expiry > grace_days:
        return 0
    for step in NCB_STEPS:
        if step > ncb_percent:
            return step
    return NCB_STEPS[-1]


def is_lapsed(record: RenewalDue | dict[str, Any], today: date | None = None) -> bool:
    """True when the policy has already ended (the day after its expiry date or later)."""
    return _today(today) > as_record(record).policy.expiry_date


def days_since_expiry(record: RenewalDue | dict[str, Any], today: date | None = None) -> int:
    """Whole days since the policy ended; 0 while it is still running."""
    return max(0, (_today(today) - as_record(record).policy.expiry_date).days)


def grace_days_for(record: RenewalDue | dict[str, Any]) -> int:
    """NCB grace for this record's vehicle class (RR-169)."""
    from app.quotes import ncb_rescue

    return ncb_rescue.grace_days_for(record)


def renewal_ncb(record: RenewalDue | dict[str, Any], today: date | None = None) -> int:
    """The bonus this renewal earns, from the record, the date and the class grace window."""
    rec = as_record(record)
    return next_ncb(
        rec.policy.ncb_percent,
        rec.policy.claims_in_term,
        days_since_expiry(rec, today),
        grace_days=grace_days_for(rec),
    )


def _one_year_on(start: date) -> date:
    """The last day of a one-year policy that starts on ``start``."""
    try:
        return start.replace(year=start.year + 1) - timedelta(days=1)
    except ValueError:  # 29 February
        return start.replace(year=start.year + 1, day=28)


def policy_period(record: RenewalDue | dict[str, Any], today: date | None = None) -> tuple[date, date]:
    """(start, end) of the new one-year policy.

    Cover starts the day after the old one ends, or today when it has lapsed.
    It is never backdated.
    """
    now = _today(today)
    start = max(as_record(record).policy.expiry_date + timedelta(days=1), now)
    return start, _one_year_on(start)


def vehicle_age(record: RenewalDue | dict[str, Any], on: date) -> int:
    """Age in whole calendar years, from the manufacture year to the year of ``on``."""
    return max(0, on.year - as_record(record).vehicle.manufacture_year)


def renewal_idv(record: RenewalDue | dict[str, Any], today: date | None = None) -> int:
    """The insured value for the new term, in rupees.

    Ex-showroom price less the age depreciation, rounded to the nearest 5,000. The
    price comes from the record, else the vehicle catalogue; when neither has one,
    the expiring policy's insured value is kept.
    """
    rec = as_record(record)
    start, _ = policy_period(rec, today)
    price = rec.vehicle.ex_showroom_price or catalog.vehicle_price(rec.vehicle.make, rec.vehicle.model)
    if not price:
        return rec.policy.idv
    value = price * (1 - catalog.depreciation(vehicle_age(rec, start)))
    return int(round(value / 5000.0) * 5000)
