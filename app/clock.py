"""The product's clock: India time at a fixed +05:30 offset.

Every timestamp in the product comes from ``now()``. Tests and the seeder can
hold the clock at a chosen moment with ``set_fixed()`` and let go with ``reset()``.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from typing import Iterator

IST = timezone(timedelta(hours=5, minutes=30), "IST")

_fixed: datetime | None = None


def to_ist(moment: datetime | str) -> datetime:
    """Any datetime (or ISO text) as an aware India-time datetime.

    A value with no offset is taken to be India time already.
    """
    if isinstance(moment, str):
        moment = datetime.fromisoformat(moment)
    if moment.tzinfo is None:
        return moment.replace(tzinfo=IST)
    return moment.astimezone(IST)


def now() -> datetime:
    """The current moment in India time (or the fixed moment, when one is set)."""
    if _fixed is not None:
        return _fixed
    return datetime.now(IST)


def today() -> date:
    """Today's date in India."""
    return now().date()


def iso(moment: datetime | None = None) -> str:
    """A timestamp as stored in the database: ISO text with the +05:30 offset, to the second."""
    return to_ist(moment or now()).isoformat(timespec="seconds")


def parse(text: str | None) -> datetime | None:
    """Read a stored timestamp back. None stays None."""
    if not text:
        return None
    return to_ist(text)


def set_fixed(moment: datetime | str) -> datetime:
    """Hold the clock at this moment until ``reset()`` or the next ``set_fixed()``."""
    global _fixed
    _fixed = to_ist(moment)
    return _fixed


def advance(**delta: float) -> datetime:
    """Move a fixed clock forward, for example ``advance(minutes=5)``."""
    if _fixed is None:
        raise RuntimeError("The clock is not fixed. Call set_fixed() first.")
    return set_fixed(_fixed + timedelta(**delta))


def reset() -> None:
    """Let the clock run on real time again."""
    global _fixed
    _fixed = None


def is_fixed() -> bool:
    """True while the clock is held by ``set_fixed()``."""
    return _fixed is not None


@contextmanager
def fixed(moment: datetime | str) -> Iterator[datetime]:
    """Hold the clock inside a ``with`` block, then put back what was there before."""
    global _fixed
    before = _fixed
    try:
        yield set_fixed(moment)
    finally:
        _fixed = before
