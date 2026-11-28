"""RR-88 / C-03: cost, cache share and latency figures of the eval report (tests/eval/pricing.py and tests/eval/report.py)."""

from __future__ import annotations

import math

import pytest

from eval import pricing, report
from app.config import DEFAULT_MODEL


def test_the_price_table_is_one_table_with_a_date_and_the_default_model() -> None:
    assert pricing.PRICES_AS_OF
    assert DEFAULT_MODEL in pricing.PRICES, "the model the app runs by default must be priced"
    for model, row in pricing.PRICES.items():
        assert set(row) >= {"input", "output", "cache_read", "cache_write"}, model
        assert all(isinstance(value, (int, float)) and value >= 0 for value in row.values()), model


def test_no_price_of_halley_desk_is_in_the_table() -> None:
    """The table holds list prices of a model's maker only; Halley Desk's own pricing stays private."""
    assert not [key for key in pricing.PRICES if "halley" in key.lower()]
    assert "halley" not in repr(pricing.PRICES).lower()


def test_cost_is_tokens_times_list_price_per_million(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pricing, "PRICES", {"m": {"input": 2.0, "output": 10.0, "cache_read": 0.5, "cache_write": 4.0}})
    cost = pricing.cost_usd("m", input_tokens=1_000_000, output_tokens=100_000, cache_read_tokens=2_000_000, cache_write_tokens=250_000)
    assert math.isclose(cost, 2.0 + 1.0 + 1.0 + 1.0)


def test_an_unknown_model_has_no_cost_and_never_a_guess() -> None:
    assert pricing.cost_usd("a-model-nobody-priced", 10, 10, 10, 10) is None
    assert pricing.cost_usd(None, 10, 10, 10, 10) is None


def test_zero_tokens_cost_nothing() -> None:
    assert pricing.cost_usd(DEFAULT_MODEL, 0, 0, 0, 0) == 0.0


def test_percentiles_are_nearest_rank_like_llm_smoke() -> None:
    values = [0.5, 0.1, 0.3, 0.2, 0.4, 0.9, 0.8, 0.7, 0.6, 1.0]
    assert report.percentile(values, 50) == 0.5
    assert report.percentile(values, 90) == 0.9
    assert report.percentile([], 50) == 0.0
    assert report.percentile([2.0], 90) == 2.0


def _turn(case: str, seconds: float, model_turn: bool, cost: float | None = None, **tokens: int) -> dict:
    base = {"input_tokens": 0, "output_tokens": 0, "cache_read_tokens": 0, "cache_write_tokens": 0, "requests": 1 if model_turn else 0}
    base.update(tokens)
    return {"case": case, "turn": 0, "answered_by": "model" if model_turn else "rules", "seconds": seconds, "cost_usd": cost,
            "failed_checks": [], **base}


def test_the_summary_gives_cost_per_turn_per_conversation_cache_share_and_latency() -> None:
    turns = [
        _turn("a", 1.0, True, 0.002, input_tokens=100, output_tokens=50, cache_read_tokens=700, cache_write_tokens=200),
        _turn("a", 3.0, True, 0.004, input_tokens=100, output_tokens=50, cache_read_tokens=800, cache_write_tokens=100),
        _turn("b", 0.1, False, 0.0),
        _turn("b", 2.0, True, 0.006, input_tokens=300, output_tokens=60, cache_read_tokens=0, cache_write_tokens=0),
    ]
    summary = report.summarise(turns, priced=True)
    assert summary["usage"]["input_tokens"] == 500
    assert summary["usage"]["cache_read_tokens"] == 1500
    assert math.isclose(summary["usage"]["cache_read_share"], 1500 / (500 + 1500 + 300))
    assert math.isclose(summary["cost"]["total_usd"], 0.012)
    assert math.isclose(summary["cost"]["per_turn_usd"], 0.003)
    assert math.isclose(summary["cost"]["per_model_turn_usd"], 0.004)
    assert math.isclose(summary["cost"]["per_conversation_usd"], 0.006)
    assert summary["latency"]["p50_s"] == 1.0 and summary["latency"]["p90_s"] == 3.0 and summary["latency"]["max_s"] == 3.0
    assert [c["case"] for c in summary["conversations"]] == ["a", "b"]
    assert math.isclose(summary["conversations"][0]["cost_usd"], 0.006)


def test_a_simulated_run_reports_no_cost_and_says_why() -> None:
    summary = report.summarise([_turn("a", 0.2, False), _turn("a", 0.3, False)], priced=False)
    assert summary["cost"] is None
    assert summary["usage"]["cache_read_share"] is None


def test_the_markdown_names_the_mode_and_never_a_reply() -> None:
    result = {
        "mode": "simulated", "date": "2026-11-28", "sha": "abc1234", "dirty": False, "model": None, "priced": False,
        "prices_as_of": "2026-11-03", "cases": 1, "owner_turns": 2, "model_only_skipped": 1, "passed": False,
        "checks": {"grounding": {"passed": 1, "failed": 1, "not_applicable": 0, "skipped": 0}},
        "failures": [{"case": "c1", "turn": 3, "check": "grounding", "message": "figures not in any tool result: ₹1"}],
        "usage": {"input_tokens": 0, "output_tokens": 0, "cache_read_tokens": 0, "cache_write_tokens": 0, "requests": 0, "cache_read_share": None},
        "cost": None, "latency": {"p50_s": 0.1, "p90_s": 0.2, "max_s": 0.3},
        "conversations": [{"case": "c1", "turns": 2, "cost_usd": None, "seconds": 0.3}], "turns": [],
    }
    text = report.render_markdown(result)
    assert "not for committing" in text.lower()
    assert "simulated" in text.lower() and "FAIL" in text and "grounding" in text and "c1" in text
    assert "no model call" in text.lower(), "a simulated run must say that no tokens or money were spent"


# ------------------------------------------------------------------------------------------------ the price table is labelled


def test_every_price_carries_the_assumption_label() -> None:
    assert pricing.LABEL == f"list-price assumption dated {pricing.PRICES_AS_OF}, verify before quoting"
    assert pricing.PRICES_AS_OF == "2026-11-03"
    source = open(pricing.__file__, encoding="utf-8").read()
    for model in pricing.PRICES:
        line = next(row for row in source.splitlines() if f'"{model}": {{"input"' in row)
        assert "list-price assumption" in line, f"the row of {model} is not labelled"
    for model, fields in pricing.ASSUMED.items():
        assert model in pricing.PRICES and set(fields) <= {"cache_read", "cache_write"}
    assert all("cache_write" in fields for fields in pricing.ASSUMED.values()), "cache write is 1.25 x input everywhere: assumed"


def test_the_report_labels_the_cost_and_names_the_assumed_fields() -> None:
    result = {
        "mode": "model", "date": "2026-11-28", "sha": "abc1234", "dirty": False, "model": "claude-haiku-5-5", "priced": True,
        "prices_as_of": pricing.PRICES_AS_OF, "cases": 1, "owner_turns": 1, "model_only_skipped": 0, "passed": True, "checks": {},
        "failures": [], "usage": {"input_tokens": 1, "output_tokens": 1, "cache_read_tokens": 1, "cache_write_tokens": 1, "requests": 1,
                                  "cache_read_share": 0.3},
        "cost": {"total_usd": 0.1, "per_turn_usd": 0.1, "per_model_turn_usd": 0.1, "per_conversation_usd": 0.1},
        "latency": {"p50_s": 1.0, "p90_s": 1.0, "max_s": 1.0}, "conversations": [], "turns": [],
    }
    text = report.render_markdown(result)
    assert pricing.LABEL in text
    assert "assumed" in text and "cache_read" in text and "cache_write" in text


def test_the_readme_and_gitignore_follow_the_orchestrator_rulings() -> None:
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    readme = (root / "docs" / "eval" / "README.md").read_text(encoding="utf-8")
    assert pricing.LABEL in readme and "1.25" in readme and "0.1" in readme and "assumed" in readme
    assert "temporary database" in readme and "audit row" in readme
    assert "titled" in readme and "not caught" in readme
    assert "not for committing" in readme.lower()
    assert "docs/eval" not in (root / ".gitignore").read_text(encoding="utf-8"), ".gitignore is not in this ticket's file list"
