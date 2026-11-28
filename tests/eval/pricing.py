"""LIST-PRICE ASSUMPTION dated 2026-11-03, verify before quoting.

List prices of the models, in one table, for the cost lines of the eval report (RR-88 / C-03).

US dollars per million tokens, as the model maker lists them. This is the only place a price stands: change the table, not the
code. The report says "as of" this date, and the cost of a run is only as good as the table is current: check the maker's price
page before quoting a figure outside the team.

* ``input``: tokens that were not read from or written to the cache. ``output``: tokens the model wrote.
* ``cache_read``: input tokens served from the cache. ``cache_write``: input tokens written to the cache.
* Every price here is a list-price assumption dated 2026-11-03: verify before quoting. The cache write price is ASSUMED to be 1.25
  times the input price (the five-minute cache) for every model, and the cache read price of the model where ``ASSUMED`` lists it is
  ASSUMED to be 0.1 times the input price; the other read prices are the maker's listed ones as read on that date.
* Prompts of more than 100 000 tokens are priced higher on some models. A turn of this app is far below that, so one row is kept.

Nothing here is a price of Halley Desk itself. Those are private and never written into the repository.
"""

from __future__ import annotations

PRICES_AS_OF = "2026-11-03"
LABEL = f"list-price assumption dated {PRICES_AS_OF}, verify before quoting"
"""Printed beside every cost the report shows. Every number in ``PRICES`` is this: an assumption, not a bill."""

PRICES: dict[str, dict[str, float]] = {
    "claude-haiku-5-5": {"input": 0.10, "output": 0.50, "cache_read": 0.01, "cache_write": 0.125},  # list-price assumption dated 2026-11-03, verify before quoting
    "claude-sonnet-5-5": {"input": 2.00, "output": 10.00, "cache_read": 0.10, "cache_write": 2.50},  # list-price assumption dated 2026-11-03, verify before quoting
    "claude-opus-5-5": {"input": 4.00, "output": 20.00, "cache_read": 0.20, "cache_write": 5.00},  # list-price assumption dated 2026-11-03, verify before quoting
    "claude-fable-5-2": {"input": 8.00, "output": 40.00, "cache_read": 0.20, "cache_write": 10.00},  # list-price assumption dated 2026-11-03, verify before quoting
}

ASSUMED = {
    "claude-haiku-5-5": ("cache_read", "cache_write"),
    "claude-sonnet-5-5": ("cache_write",),
    "claude-opus-5-5": ("cache_write",),
    "claude-fable-5-2": ("cache_write",),
}
"""For each model, the price fields that are the 0.1 / 1.25 rule above and not read off the list."""

PER = 1_000_000


def cost_usd(model: str | None, input_tokens: int, output_tokens: int, cache_read_tokens: int, cache_write_tokens: int) -> float | None:
    """The dollars for one turn's logged token counts, or None when the model is not in the table (never a guess)."""
    row = PRICES.get(model or "")
    if row is None:
        return None
    return (
        input_tokens * row["input"] + output_tokens * row["output"]
        + cache_read_tokens * row["cache_read"] + cache_write_tokens * row["cache_write"]
    ) / PER
