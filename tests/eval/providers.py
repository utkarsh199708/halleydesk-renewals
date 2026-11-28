"""RR-97 / C-12: test helpers and price table for the model bake-off harness. Synthetic data only; nothing here calls a provider.

The challenger prices are LIST-PRICE ASSUMPTIONS dated 2026-11-03 from the ticket text, verify before quoting. The cached-input rate of
a challenger is ASSUMED to be 0.1 times its input rate (not read off a price page). Nothing here is a Halley Desk price.
"""

from __future__ import annotations

from typing import Any

from . import pricing

CHALLENGER_PRICES: dict[str, dict[str, float]] = {
    "gpt-6-luna": {"input": 0.10, "output": 0.50, "cache_read": 0.01, "cache_write": 0.10},  # ASSUMED equal to the baseline, verify
    "gemini-2.5-flash-lite": {"input": 0.10, "output": 0.40, "cache_read": 0.01, "cache_write": 0.10},  # verify before quoting
    "sarvam-105b": {"input": 0.11, "output": 0.27, "cache_read": 0.011, "cache_write": 0.11},  # introductory to end-2026, verify
}


def all_prices() -> dict[str, dict[str, float]]:
    """The baseline and Anthropic rows of the main table plus the challenger rows."""
    return {**pricing.PRICES, **CHALLENGER_PRICES}


def synthetic_cases() -> list[dict[str, Any]]:
    """Three synthetic conversations: two English, one Hinglish. The text is invented; no real person appears."""
    return [
        {"id": "case-en-1", "language": "en", "prompt": "Why did my premium go up, Rohan Mehta here?"},
        {"id": "case-en-2", "language": "en", "prompt": "What does zero depreciation cover?"},
        {"id": "case-hi-1", "language": "hinglish", "prompt": "Mera premium kyun badha, thoda samjhao?"},
    ]


def good_reply(text: str = "ok", *, tokens_in: int = 1000, tokens_out: int = 100, latency_s: float = 1.0) -> dict[str, Any]:
    """A scripted reply dict for ``MockClient``."""
    return {"text": text, "tool_calls": [], "input_tokens": tokens_in, "output_tokens": tokens_out, "cache_read_tokens": 0,
            "cache_write_tokens": 0, "latency_s": latency_s}
