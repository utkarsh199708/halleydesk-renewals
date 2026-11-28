"""The pilot config file: baseline figures, region, hold-out share, minimum group size.

All values in the shipped file are FAKE placeholders under a "sample baseline" label.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

DEFAULT_PATH = Path(__file__).with_name("pilot_config.json")


class PilotConfigError(ValueError):
    """The pilot config is unusable."""


def load(path: str | Path | None = None) -> dict[str, Any]:
    """Read and validate the config. Raises PilotConfigError with a plain message."""
    try:
        cfg = json.loads(Path(path or DEFAULT_PATH).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise PilotConfigError(f"Cannot read the pilot config: {exc}") from exc
    return validate(cfg)


def validate(cfg: dict[str, Any]) -> dict[str, Any]:
    share = cfg.get("holdout_share")
    if isinstance(share, bool) or not isinstance(share, (int, float)) or not 0 <= share <= 1:
        raise PilotConfigError("holdout_share must be a number from 0 to 1.")
    minimum = cfg.get("min_group_size")
    if isinstance(minimum, bool) or not isinstance(minimum, int) or minimum < 1:
        raise PilotConfigError("min_group_size must be a whole number of at least 1.")
    if not str(cfg.get("holdout_salt", "")):
        raise PilotConfigError("holdout_salt must not be empty.")
    try:
        date.fromisoformat(str(cfg.get("pilot_start_date")))
    except ValueError as exc:
        raise PilotConfigError("pilot_start_date must be a date like 2026-11-02.") from exc
    if cfg.get("sample_baseline") is not False and not cfg.get("sample_label"):
        raise PilotConfigError("A sample baseline needs a sample_label.")
    return cfg


def start_date(cfg: dict[str, Any]) -> date:
    return date.fromisoformat(cfg["pilot_start_date"])
