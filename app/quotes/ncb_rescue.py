"""RR-169: No Claim Bonus rescue countdown — date, days left, rupee stake, and outcome.

Pure helpers over a renewal record and (when present) the owner's own quote. Car and
two-wheeler grace windows come from ``app/data/ncb_windows.json`` and the matching
settings; they are configurable placeholders until confirmed against IRDAI text.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Any, Literal, Mapping

from app import clock
from app.config import ROOT, get_settings
from app.models import QuoteSet
from app.quotes import pricing, rules
from app.quotes.rules import as_record

WINDOWS_PATH = ROOT / "app" / "data" / "ncb_windows.json"
VEHICLE_CLASSES = ("car", "two_wheeler")
DEFAULT_WINDOWS = {"car": 90, "two_wheeler": 120}
"""Fallback only when the windows file is missing; same numbers as the file's defaults."""

RescueOutcome = Literal["renewed", "lapsed", "recovered", "at_risk", "none"]

OUTCOME_RENEWED = "renewed"
OUTCOME_LAPSED = "lapsed"
OUTCOME_RECOVERED = "recovered"
OUTCOME_AT_RISK = "at_risk"
OUTCOME_NONE = "none"
"""``at_risk``: still open, NCB can still be kept. ``none``: no NCB on the policy to rescue."""

AUDIT_ACTION = "ncb_rescue_outcome"
"""Audit action written when a rescue ends in renewed or recovered (issue) or is marked lapsed."""


def load_windows() -> dict[str, int]:
    """The configured grace windows from the data file (car / two_wheeler)."""
    try:
        data = json.loads(WINDOWS_PATH.read_text(encoding="utf-8"))
        raw = data.get("windows") or {}
    except (OSError, ValueError, TypeError):
        raw = {}
    out: dict[str, int] = {}
    for key in VEHICLE_CLASSES:
        try:
            value = int(raw.get(key, DEFAULT_WINDOWS[key]))
        except (TypeError, ValueError):
            value = DEFAULT_WINDOWS[key]
        out[key] = max(0, value)
    return out


def vehicle_class(record: Mapping[str, Any] | Any) -> str:
    """``car`` or ``two_wheeler``. From the record, else the catalogue, else car.

    Unknown classes fall back to car so a missing label never invents a two-wheeler window.
    """
    rec = as_record(record) if not isinstance(record, Mapping) else record
    vehicle = rec.get("vehicle") if isinstance(rec, Mapping) else getattr(rec, "vehicle", None)
    if vehicle is None:
        return "car"
    if not isinstance(vehicle, Mapping):
        vehicle = vehicle.model_dump() if hasattr(vehicle, "model_dump") else {}
    labelled = str(vehicle.get("vehicle_class") or "").strip().lower().replace("-", "_").replace(" ", "_")
    if labelled in ("two_wheeler", "twowheeler", "2w", "two_wheel"):
        return "two_wheeler"
    if labelled == "car":
        return "car"
    make = str(vehicle.get("make") or "")
    model = str(vehicle.get("model") or "")
    try:
        from app.quotes import catalog

        for row in catalog.vehicles():
            if row.get("make") == make and row.get("model") == model:
                kind = str(row.get("vehicle_class") or "car").strip().lower()
                return "two_wheeler" if kind == "two_wheeler" else "car"
    except Exception:
        pass
    return "car"


def grace_days_for(record: Mapping[str, Any] | Any) -> int:
    """Grace days for this renewal's vehicle class (settings override the data file)."""
    settings = get_settings()
    kind = vehicle_class(record)
    if kind == "two_wheeler":
        return int(settings.ncb_grace_days_two_wheeler)
    return int(settings.ncb_grace_days_car)


def ncb_loss_date(record: Mapping[str, Any] | Any) -> date:
    """The last calendar day the No Claim Bonus can still be kept (expiry + grace)."""
    rec = as_record(record)
    return rec.policy.expiry_date + timedelta(days=grace_days_for(rec))


def days_until_ncb_loss(record: Mapping[str, Any] | Any, today: date | None = None) -> int:
    """Whole days left to renew and keep the bonus. 0 on the loss day; negative after it is gone."""
    now = today if today is not None else clock.today()
    return (ncb_loss_date(record) - now).days


def still_keepable(record: Mapping[str, Any] | Any, today: date | None = None) -> bool:
    """True when the policy still carries a keepable No Claim Bonus under today's grace window."""
    rec = as_record(record)
    if rec.policy.ncb_percent <= 0:
        return False
    if rec.policy.claims_in_term > 0:
        return False
    return days_until_ncb_loss(rec, today) >= 0 and rules.renewal_ncb(rec, today) > 0


def rupee_stake(
    record: Mapping[str, Any] | Any,
    quote_set: QuoteSet | None = None,
    today: date | None = None,
) -> int:
    """Rupees of No Claim Bonus discount at stake on the owner's own renewal quote.

    Uses only the current insurer's quote (the owner's own quote). Never falls back to another
    insurer's discount. When the bonus is already lost, or that quote has no positive discount,
    returns 0. Prices the record when no quote set is passed (demo / console path).
    """
    rec = as_record(record)
    now = today if today is not None else clock.today()
    if not still_keepable(rec, now) and rules.renewal_ncb(rec, now) <= 0:
        # Already lost, or a claim reset: nothing at stake.
        if rules.days_since_expiry(rec, now) > grace_days_for(rec) or rec.policy.claims_in_term > 0:
            return 0
    if quote_set is None:
        quote_set = pricing.price_renewal(rec, today=now)
    if quote_set.ncb_percent <= 0:
        return 0
    current = next((q for q in quote_set.quotes if q.is_current_insurer), None)
    if current is not None and current.premium.ncb_discount > 0:
        return int(current.premium.ncb_discount)
    return 0


def facts(
    record: Mapping[str, Any] | Any,
    *,
    quote_set: QuoteSet | None = None,
    today: date | None = None,
    state: str | None = None,
) -> dict[str, Any]:
    """Everything the console, reminders and rescue path need for one customer."""
    rec = as_record(record)
    now = today if today is not None else clock.today()
    grace = grace_days_for(rec)
    loss = ncb_loss_date(rec)
    days_left = (loss - now).days
    keepable = still_keepable(rec, now)
    stake = rupee_stake(rec, quote_set, now) if keepable or days_left >= 0 else 0
    if not keepable and days_left < 0:
        stake = 0
    elif not keepable and rec.policy.ncb_percent <= 0:
        stake = 0
    outcome = classify_outcome(rec, state=state, today=now)
    return {
        "vehicle_class": vehicle_class(rec),
        "grace_days": grace,
        "ncb_percent": int(rec.policy.ncb_percent),
        "ncb_loss_date": loss.isoformat(),
        "days_until_ncb_loss": days_left,
        "ncb_rupees_at_stake": int(stake),
        "still_keepable": keepable,
        "lapsed": rules.is_lapsed(rec, now),
        "outcome": outcome,
        "windows_confirmed_against_irdai": False,
    }


def classify_outcome(
    record: Mapping[str, Any] | Any,
    *,
    state: str | None = None,
    today: date | None = None,
    was_lapsed_at_issue: bool | None = None,
) -> RescueOutcome:
    """``renewed`` / ``recovered`` / ``lapsed`` / ``at_risk`` / ``none``.

    * renewed — issued (or paid) before expiry
    * recovered — issued after the policy had already lapsed, while NCB was still keepable
    * lapsed — past the NCB loss date with no issue
    * at_risk — open renewal, NCB still keepable
    * none — no NCB on the policy, or closed for another reason
    """
    rec = as_record(record)
    now = today if today is not None else clock.today()
    if rec.policy.ncb_percent <= 0 and rec.policy.claims_in_term == 0:
        # Third-party / zero bonus: nothing to rescue.
        if state not in ("issued", "paid"):
            return OUTCOME_NONE
    if state == "issued" or state == "paid":
        if was_lapsed_at_issue is True:
            # Recovery only while the No Claim Bonus was still keepable at issue.
            return OUTCOME_RECOVERED if still_keepable(rec, now) else OUTCOME_RENEWED
        if was_lapsed_at_issue is False:
            return OUTCOME_RENEWED
        # Do not infer recovered from today's calendar. After expiry every on-time issued
        # policy still has a past expiry date and would look "lapsed" even when the owner
        # renewed before the end date. Prefer renewed unless the caller (or audit) says
        # it was a late rescue.
        return OUTCOME_RENEWED
    if state == "closed":
        return OUTCOME_NONE
    if still_keepable(rec, now):
        return OUTCOME_AT_RISK
    if days_until_ncb_loss(rec, now) < 0 and rec.policy.ncb_percent > 0:
        return OUTCOME_LAPSED
    return OUTCOME_NONE


def record_issue_outcome(conn: Any, renewal_id: int, record: Mapping[str, Any] | Any, *, was_lapsed: bool) -> str:
    """Audit renewed vs recovered when a policy is issued (RR-169). Returns the outcome label.

    ``recovered`` only when the policy had already lapsed *and* the No Claim Bonus was still
    keepable. An issue after the grace window is ``renewed`` (policy issued, bonus already gone).
    """
    from app import audit

    keepable = still_keepable(record)
    outcome = OUTCOME_RECOVERED if was_lapsed and keepable else OUTCOME_RENEWED
    view = facts(record, state="issued", today=clock.today())
    audit.record(
        conn,
        renewal_id,
        "system",
        AUDIT_ACTION,
        {
            "outcome": outcome,
            "was_lapsed": was_lapsed,
            "still_keepable": keepable,
            "days_until_ncb_loss": view["days_until_ncb_loss"],
            "ncb_rupees_at_stake": view["ncb_rupees_at_stake"],
            "ncb_percent": view["ncb_percent"],
            "vehicle_class": view["vehicle_class"],
            "grace_days": view["grace_days"],
        },
    )
    return outcome


def reminder_params(
    record: Mapping[str, Any] | Any,
    today: date | None = None,
    *,
    countdown: bool | None = None,
) -> dict[str, Any]:
    """Parameters the lapsed / last-week templates need for the NCB line.

    ``countdown`` defaults to True when the bonus can still be kept *and* the owner's own
    quote has a positive rupee stake. The Cloud countdown templates always include the
    ``(about … on your renewal quote)`` clause, so a zero-stake countdown would be refused.
    Keepable-but-zero-stake falls back to the grace-period sentence. Callers can pass
    ``countdown=True/False`` to override. RR-142: when the bonus is already gone,
    ``ncb_percent`` is forced to 0 so copy never claims it is kept.
    """
    view = facts(record, today=today)
    keepable = bool(
        view["still_keepable"]
        or (
            view["ncb_percent"] > 0
            and view["days_until_ncb_loss"] >= 0
            and as_record(record).policy.claims_in_term == 0
        )
    )
    stake = int(view["ncb_rupees_at_stake"])
    # Countdown Cloud templates require the rupee clause; only default on when stake > 0.
    use_countdown = (keepable and stake > 0) if countdown is None else countdown
    params: dict[str, Any] = {
        "grace_days": view["grace_days"],
        "vehicle_class": view["vehicle_class"],
        "ncb_loss_date": view["ncb_loss_date"],
        "ncb_rupees_at_stake": stake,
    }
    if keepable:
        params["ncb_percent"] = view["ncb_percent"]
        if use_countdown:
            params["days_left_for_bonus"] = max(0, int(view["days_until_ncb_loss"]))
    else:
        params["ncb_percent"] = 0
        params["ncb_already_lost"] = True
        if use_countdown:
            params["days_left_for_bonus"] = 0
    return params
