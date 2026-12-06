"""RR-178: import an OEM driving score and show the eligible own-damage benefit at renewal.

Rules decide in code; the model is never asked to invent a discount. The percentage range comes only from
``app/data/connected_car_programme.json`` (OEM / insurer programme terms), never from free text.

Gating:

* ``RENEWALS_CONNECTED_CAR_SCORE`` (default off) — the feature itself.
* ``RENEWALS_OEM_DATA_AGREEMENT`` — must be on before this is sold or demoed as live. Without it, any shown
  score is labelled as a mocked OEM import.

Score source (in order):

1. A top-level ``connected_car`` block on the RenewalDue record (proposed v2.0 / OEM feed extension).
2. Under the mock adapter only, ``_demo.connected_car`` (day offsets, like ``_demo.preissue``).

A real v2.0 never sends ``_demo``. No live OEM API is called from this module.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from datetime import date, datetime as datetime_type, timedelta
from pathlib import Path
from typing import Any, Mapping

from app import clock
from app.config import ROOT

FLAG_ENV = "RENEWALS_CONNECTED_CAR_SCORE"
AGREEMENT_ENV = "RENEWALS_OEM_DATA_AGREEMENT"
PROGRAMME_PATH: Path = ROOT / "app" / "data" / "connected_car_programme.json"

_ON = {"1", "true", "on", "yes"}
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


@dataclass(frozen=True)
class DrivingScore:
    """One imported OEM driving score, with provenance for the owner-facing label."""

    value: int
    oem: str | None
    programme_id: str | None
    as_of: date | None
    source: str  # "connected_car" | "mock_demo"
    mock_import: bool


@dataclass(frozen=True)
class OdBenefit:
    """The eligible own-damage benefit under the configured programme terms."""

    eligible: bool
    score: int
    pct_min: int | None
    pct_max: int | None
    range_label: str
    subject_to_insurer_label: str
    programme_id: str
    programme_name: str
    benefit_basis: str
    within_renewal_window: bool
    renewal_window_days: int
    band_label: str


@dataclass(frozen=True)
class ConnectedCarView:
    """What the renewal journey and console show for one record when the feature is on."""

    score: DrivingScore
    benefit: OdBenefit | None
    lines: tuple[str, ...]
    live_demo_allowed: bool
    mock_labelled: bool


def enabled(environ: Mapping[str, str] | None = None) -> bool:
    """True when RENEWALS_CONNECTED_CAR_SCORE is set on. Off by default."""
    value = (environ if environ is not None else os.environ).get(FLAG_ENV, "")
    return value.strip().lower() in _ON


def oem_agreement_in_place(environ: Mapping[str, str] | None = None) -> bool:
    """True when RENEWALS_OEM_DATA_AGREEMENT is set on.

    Acceptance: an OEM data agreement must be in place before this is sold or demoed as live. Without it,
    the journey still works for scaffolding, but every owner-facing line is labelled as a mocked import.
    """
    value = (environ if environ is not None else os.environ).get(AGREEMENT_ENV, "")
    return value.strip().lower() in _ON


def load_programme(path: Path | None = None) -> dict[str, Any]:
    """The configured programme terms. Callers must not invent bands beyond this file."""
    data = json.loads((path or PROGRAMME_PATH).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("bands"), list):
        raise ValueError("connected_car_programme.json must hold an object with a bands list")
    return data


def _section(record: Mapping[str, Any], *path: str) -> Mapping[str, Any]:
    node: Any = record
    for key in path:
        node = node.get(key) if isinstance(node, Mapping) else None
    return node if isinstance(node, Mapping) else {}


def _date(value: Any) -> date | None:
    if isinstance(value, date) and not isinstance(value, datetime_type):
        return value
    if not isinstance(value, str) or not _DATE.fullmatch(value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _int_score(value: Any, score_min: int, score_max: int) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if isinstance(value, float) and not value.is_integer():
        return None
    number = int(value)
    if number < score_min or number > score_max:
        return None
    return number


def _demo_section(record: Mapping[str, Any]) -> Mapping[str, Any]:
    """The mock block under either the wire name ``_demo`` or the model field name ``demo``."""
    block = _section(record, "_demo")
    return block if block else _section(record, "demo")


def _from_mock_block(record: Mapping[str, Any], today: date) -> dict[str, Any]:
    """The mock-only ``_demo.connected_car`` block, dated from ``today``. Empty unless the mock adapter is in use."""
    block = _section(_demo_section(record), "connected_car")
    if not block:
        return {}
    try:
        from app import v2
        from app.v2.mock import MockAdapter

        if not isinstance(v2.get_adapter(), MockAdapter):
            return {}
    except Exception:  # no adapter to ask: never trust the mock block
        return {}
    out = {key: value for key, value in block.items() if key != "score_as_of_days_ago"}
    ago = block.get("score_as_of_days_ago")
    if isinstance(ago, int) and not isinstance(ago, bool) and ago >= 0:
        out["score_as_of"] = (today - timedelta(days=ago)).isoformat()
    out.setdefault("source", "mock_oem_import")
    return out


def connected_car_block(record: Mapping[str, Any], today: date | None = None) -> Mapping[str, Any]:
    """The ``connected_car`` facts on the record, else the mock-only ``_demo.connected_car`` block."""
    today = today if today is not None else clock.today()
    if isinstance(record.get("connected_car"), Mapping):
        return _section(record, "connected_car")
    return _from_mock_block(record, today)


def imported_score(
    record: Mapping[str, Any],
    *,
    today: date | None = None,
    programme: Mapping[str, Any] | None = None,
) -> DrivingScore | None:
    """The imported OEM driving score, or None when missing / out of range / feature facts absent."""
    today = today if today is not None else clock.today()
    programme = programme if programme is not None else load_programme()
    score_min = int(programme.get("score_min", 0))
    score_max = int(programme.get("score_max", 100))
    top_level = isinstance(record.get("connected_car"), Mapping)
    block = connected_car_block(record, today)
    if not block:
        return None
    value = _int_score(block.get("driving_score"), score_min, score_max)
    if value is None:
        return None
    oem = block.get("oem")
    programme_id = block.get("programme_id")
    return DrivingScore(
        value=value,
        oem=str(oem).strip() if isinstance(oem, str) and oem.strip() else None,
        programme_id=str(programme_id).strip() if isinstance(programme_id, str) and programme_id.strip() else None,
        as_of=_date(block.get("score_as_of")),
        source="connected_car" if top_level else "mock_demo",
        mock_import=not top_level or str(block.get("source") or "").startswith("mock"),
    )


def _band_for(score: int, programme: Mapping[str, Any]) -> Mapping[str, Any] | None:
    for band in programme.get("bands") or []:
        if not isinstance(band, Mapping):
            continue
        try:
            low = int(band["min_score"])
            high = int(band["max_score"])
        except (KeyError, TypeError, ValueError):
            continue
        if low <= score <= high:
            return band
    return None


def _pct(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if isinstance(value, float) and not value.is_integer():
        return None
    number = int(value)
    return number if 0 <= number <= 100 else None


def _range_label(pct_min: int | None, pct_max: int | None, band_label: str) -> str:
    if band_label:
        return band_label
    if pct_max is None and pct_min is None:
        return "no own-damage benefit under these programme terms"
    if pct_min is None:
        return f"up to {pct_max}% of own-damage premium"
    if pct_max is None:
        return f"from {pct_min}% of own-damage premium"
    if pct_min == pct_max:
        return f"{pct_max}% of own-damage premium"
    return f"{pct_min}–{pct_max}% of own-damage premium"


def within_renewal_window(
    record: Mapping[str, Any],
    *,
    today: date | None = None,
    window_days: int,
) -> bool:
    """True when the policy expiry is within ``window_days`` of ``today`` (past or future)."""
    today = today if today is not None else clock.today()
    expiry = _date(_section(record, "policy").get("expiry_date"))
    if expiry is None or window_days < 0:
        return False
    return abs((expiry - today).days) <= window_days


def benefit_for(
    score: DrivingScore,
    record: Mapping[str, Any],
    *,
    today: date | None = None,
    programme: Mapping[str, Any] | None = None,
) -> OdBenefit:
    """Map an imported score to the programme's own-damage benefit. Never invents a percentage."""
    today = today if today is not None else clock.today()
    programme = programme if programme is not None else load_programme()
    window = int(programme.get("renewal_window_days") or 0)
    in_window = within_renewal_window(record, today=today, window_days=window)
    band = _band_for(score.value, programme) or {}
    pct_min = _pct(band.get("od_discount_pct_min"))
    pct_max = _pct(band.get("od_discount_pct_max"))
    eligible = bool(band.get("eligible")) and in_window and (pct_max is not None or pct_min is not None)
    band_label = str(band.get("label") or "").strip()
    if not in_window:
        band_label = (
            f"outside the {window}-day renewal window in these programme terms"
            if window
            else "outside the renewal window in these programme terms"
        )
        eligible = False
        pct_min = pct_max = None
    elif not eligible:
        band_label = band_label or "no own-damage benefit under these programme terms"
        pct_min = pct_max = None
    return OdBenefit(
        eligible=eligible,
        score=score.value,
        pct_min=pct_min,
        pct_max=pct_max,
        range_label=_range_label(pct_min, pct_max, band_label if eligible or not in_window else band_label),
        subject_to_insurer_label=str(programme.get("subject_to_insurer_label") or "Subject to the insurer"),
        programme_id=str(programme.get("programme_id") or ""),
        programme_name=str(programme.get("programme_name") or ""),
        benefit_basis=str(programme.get("benefit_basis") or "own_damage_premium"),
        within_renewal_window=in_window,
        renewal_window_days=window,
        band_label=band_label,
    )


def _mock_needed(score: DrivingScore, environ: Mapping[str, str] | None) -> bool:
    """Label as mocked when there is no OEM agreement, or the score itself came from the mock path."""
    return score.mock_import or not oem_agreement_in_place(environ)


def owner_lines(
    score: DrivingScore,
    benefit: OdBenefit,
    *,
    mock_labelled: bool,
) -> tuple[str, ...]:
    """Owner-facing lines for the renewal message / prices card. Discount text always cites the insurer caveat."""
    lines: list[str] = []
    oem = f" ({score.oem})" if score.oem else ""
    if mock_labelled:
        lines.append(
            f"Your connected-car driving score is {score.value}{oem}. "
            "(Demo: mocked OEM score import — not a live OEM feed.)"
        )
    else:
        lines.append(f"Your connected-car driving score is {score.value}{oem}.")
    if benefit.eligible:
        lines.append(
            f"Under the programme terms, the eligible own-damage benefit is {benefit.range_label} "
            f"({benefit.subject_to_insurer_label.lower()})."
        )
    else:
        lines.append(
            f"Under the programme terms, there is no eligible own-damage benefit for this score "
            f"({benefit.subject_to_insurer_label.lower()})."
        )
        if benefit.band_label and "outside the" in benefit.band_label:
            lines[-1] = (
                f"Under the programme terms, no own-damage benefit is shown because the policy is "
                f"{benefit.band_label} ({benefit.subject_to_insurer_label.lower()})."
            )
    return tuple(lines)


def view_for(
    record: Mapping[str, Any],
    *,
    today: date | None = None,
    environ: Mapping[str, str] | None = None,
    programme: Mapping[str, Any] | None = None,
) -> ConnectedCarView | None:
    """The connected-car view for a renewal record when the feature is on and a score can be imported."""
    if not enabled(environ):
        return None
    programme = programme if programme is not None else load_programme()
    score = imported_score(record, today=today, programme=programme)
    if score is None:
        return None
    benefit = benefit_for(score, record, today=today, programme=programme)
    mock_labelled = _mock_needed(score, environ)
    return ConnectedCarView(
        score=score,
        benefit=benefit,
        lines=owner_lines(score, benefit, mock_labelled=mock_labelled),
        live_demo_allowed=oem_agreement_in_place(environ) and not score.mock_import,
        mock_labelled=mock_labelled,
    )


def case_view(
    record: Mapping[str, Any],
    *,
    today: date | None = None,
    environ: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Console-facing summary. Empty when the feature is off or no score is imported."""
    viewed = view_for(record, today=today, environ=environ)
    if viewed is None:
        return {
            "enabled": enabled(environ),
            "oem_agreement_in_place": oem_agreement_in_place(environ),
            "score": None,
            "benefit": None,
            "lines": [],
            "live_demo_allowed": False,
        }
    benefit = viewed.benefit
    return {
        "enabled": True,
        "oem_agreement_in_place": oem_agreement_in_place(environ),
        "score": {
            "value": viewed.score.value,
            "oem": viewed.score.oem,
            "programme_id": viewed.score.programme_id,
            "as_of": viewed.score.as_of.isoformat() if viewed.score.as_of else None,
            "source": viewed.score.source,
            "mock_import": viewed.score.mock_import,
        },
        "benefit": None
        if benefit is None
        else {
            "eligible": benefit.eligible,
            "range_label": benefit.range_label,
            "pct_min": benefit.pct_min,
            "pct_max": benefit.pct_max,
            "subject_to_insurer_label": benefit.subject_to_insurer_label,
            "programme_id": benefit.programme_id,
            "programme_name": benefit.programme_name,
            "benefit_basis": benefit.benefit_basis,
            "within_renewal_window": benefit.within_renewal_window,
            "renewal_window_days": benefit.renewal_window_days,
        },
        "lines": list(viewed.lines),
        "live_demo_allowed": viewed.live_demo_allowed,
        "mock_labelled": viewed.mock_labelled,
    }
