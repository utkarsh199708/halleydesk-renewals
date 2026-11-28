"""Billing settings, read from environment variables here (app/config.py is not touched).

RENEWALS_BILLING_FLAT_FEE_INR   flat fee per renewed case in rupees. Halley Desk's real price is private
                                and is never committed; the default is a fake DEMO placeholder.
RENEWALS_BILLING_RATES_PATH     optional path to a rate table file (default: rates.json beside this module).
RENEWALS_REMINDER_STYLE         'marketing' prices the four reminder templates at the marketing rate,
                                the same switch the channel uses.
"""
from __future__ import annotations

import json
import os
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from typing import Any

DEFAULT_FLAT_FEE_PAISE = 100  # DEMO placeholder, Rs 1.00: not a real price
FEE_ENV = "RENEWALS_BILLING_FLAT_FEE_INR"
RATES_ENV = "RENEWALS_BILLING_RATES_PATH"
DEFAULT_RATES_PATH = Path(__file__).with_name("rates.json")


def rupees_to_paise(value: str | int | Decimal) -> int:
    """Rupees as text or Decimal to whole paise. Floats and amounts finer than a paisa are refused."""
    if isinstance(value, float):
        raise TypeError("money is never a float")
    try:
        amount = Decimal(str(value).strip())
    except InvalidOperation as error:
        raise ValueError(f"not an amount in rupees: {value!r}") from error
    if not amount.is_finite() or amount < 0:
        raise ValueError(f"not an amount in rupees: {value!r}")
    paise = amount * 100
    if paise != paise.to_integral_value():
        raise ValueError(f"an amount in rupees has at most 2 decimal places (whole paise), got {value!r}")
    return int(paise.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def flat_fee_paise(argument: str | int | Decimal | None = None) -> tuple[int, bool]:
    """(fee in paise, is_demo_placeholder). Argument first, then the environment, then the DEMO default."""
    if argument is not None:
        return rupees_to_paise(argument), False
    text = os.environ.get(FEE_ENV, "").strip()
    if text:
        return rupees_to_paise(text), False
    return DEFAULT_FLAT_FEE_PAISE, True


def load_rates(path: str | Path | None = None) -> dict[str, Any]:
    """The rate table (data, with its source note)."""
    target = Path(path or os.environ.get(RATES_ENV) or DEFAULT_RATES_PATH)
    return json.loads(target.read_text(encoding="utf-8"))


def reminder_style() -> str:
    return os.environ.get("RENEWALS_REMINDER_STYLE", "").strip().lower()
