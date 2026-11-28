"""Reference data for the sample rate card: the insurer panel, vehicles and the premium tables.

The panel and vehicle lists are read from ``app/data``. The tables below are
sample figures (a stand-in for v2.0's prices).
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.config import get_settings

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
PANEL_FILE = DATA_DIR / "insurer_panel.json"
VEHICLES_FILE = DATA_DIR / "vehicles.json"

# Depreciation of the insured value by age in whole years; older than the table is 75%.
DEPRECIATION_BY_AGE = {0: 0.05, 1: 0.15, 2: 0.20, 3: 0.30, 4: 0.40, 5: 0.50, 6: 0.55, 7: 0.60, 8: 0.65, 9: 0.70}
DEPRECIATION_OLDER = 0.75


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


@lru_cache(maxsize=16)
def _panel_for_file(path: str) -> tuple[dict[str, Any], ...]:
    """One tenant's insurer panel, checked for duplicate codes and aliases."""
    panel_path = Path(path)
    rows = tuple(_read_json(panel_path)["insurers"])
    codes: set[str] = set()
    aliases: dict[str, str] = {}
    for row in rows:
        if row["code"] in codes:
            raise ValueError(f"{panel_path.name}: duplicate code {row['code']}")
        codes.add(row["code"])
        for alias in row["aliases"]:
            if alias in aliases:
                raise ValueError(f"{panel_path.name}: alias {alias!r} names {aliases[alias]} and {row['code']}")
            aliases[alias] = row["code"]
    return rows


def _panel() -> tuple[dict[str, Any], ...]:
    """The active tenant's insurer panel. The demo tenant retains its original file."""
    return _panel_for_file(str(get_settings().insurer_panel_path))


def insurers() -> list[dict[str, Any]]:
    """Every insurer on the panel, in file order. Each call gives copies."""
    return [dict(row) for row in _panel()]


def insurer(code: str) -> dict[str, Any] | None:
    """One insurer by code, or None."""
    for row in _panel():
        if row["code"] == code:
            return dict(row)
    return None


def insurer_name(code: str) -> str:
    """The insurer's name as shown to the owner (the code itself if unknown)."""
    row = insurer(code)
    return row["name"] if row else code


def insurer_codes() -> list[str]:
    """Panel codes in file order."""
    return [row["code"] for row in _panel()]


def _normal(text: str) -> str:
    return " " + re.sub(r"[^a-z0-9 ]+", " ", (text or "").lower()) + " "


def insurer_by_alias(text: str) -> str | None:
    """The code of the insurer named anywhere in free text ('hdfc', 'new india', 'show me tata aig').

    The longest matching alias wins, so 'new india assurance' beats 'india'. None when no insurer is named.
    """
    padded = _normal(text)
    best: tuple[int, int, str] | None = None
    for row in _panel():
        for alias in row["aliases"]:
            position = padded.find(f" {_normal(alias).strip()} ")
            if position < 0:
                continue
            candidate = (-len(alias), position, row["code"])
            if best is None or candidate < best:
                best = candidate
    return best[2] if best else None


@lru_cache(maxsize=16)
def _vehicles_for_file(path: str) -> tuple[dict[str, Any], ...]:
    """One tenant's OEM vehicle catalogue."""
    return tuple(_read_json(Path(path))["vehicles"])


def _vehicles() -> tuple[dict[str, Any], ...]:
    """The active tenant's OEM catalogue. The demo tenant retains its original file."""
    return _vehicles_for_file(str(get_settings().vehicle_catalog_path))


def vehicles() -> list[dict[str, Any]]:
    """The vehicle catalogue (names and sample prices)."""
    return [dict(row) for row in _vehicles()]


def vehicle_price(make: str, model: str) -> int | None:
    """The sample ex-showroom price for a make and model, or None when the catalogue lacks it."""
    for row in _vehicles():
        if row["make"].lower() == (make or "").lower() and row["model"].lower() == (model or "").lower():
            return int(row["ex_showroom_price"])
    return None


def third_party_premium(cubic_capacity: int, electric: bool = False) -> int:
    """The yearly third-party premium by engine size, in rupees before GST (sample of the published slabs)."""
    if electric or cubic_capacity <= 0:
        return 2904
    if cubic_capacity < 1000:
        return 2094
    if cubic_capacity <= 1500:
        return 3416
    return 7897


ADDONS_OFFERED = ("zero_dep", "roadside_assistance", "engine_protect", "consumables")
"""The add-ons the owner can add or remove by taps (FR-15), in card order. Each has a line in
``app.quotes.pricing.ADDON_TABLE``. Third party only carries none."""

ADDON_SHORT = {
    "zero_dep": "zero dep", "roadside_assistance": "roadside help",
    "engine_protect": "engine protect", "consumables": "consumables",
}
"""Short add-on names for a list row title (at most 24 characters with 'Remove ')."""


def addons_offered(cover_type: str) -> list[str]:
    """The add-ons on offer for a cover type: none on third party only, every listed one otherwise."""
    return [] if cover_type == "third_party" else list(ADDONS_OFFERED)


def depreciation(age_years: int) -> float:
    """Share of the ex-showroom price lost by this age."""
    return DEPRECIATION_BY_AGE.get(max(0, age_years), DEPRECIATION_OLDER)
