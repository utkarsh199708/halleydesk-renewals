"""RR-100: cost per turn and per renewal (LLM + WhatsApp), numbers only. No key, no network."""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

import pytest

from app import audit, clock, db, metrics
from app.config import PRICE_TABLE, get_settings

ROOT = Path(__file__).resolve().parents[1]

# The RR-20b live gate, 22 prompts (logs/renewals/cost-reduction.md section 1.1): the ticket's $0.0357.
RR20B = {"input_tokens": 299533, "output_tokens": 5979, "cache_read_tokens": 207864, "cache_write_tokens": 5774}
# The totals of the 22-prompt run in the current docs/llm-smoke.md ("Behind the numbers").
SMOKE = {"input_tokens": 375982, "output_tokens": 9869, "cache_read_tokens": 268213, "cache_write_tokens": 7249}


# ------------------------------------------------------------------ the price table


def test_price_table_is_versioned_and_labelled() -> None:
    assert PRICE_TABLE["effective"] and PRICE_TABLE["version"]
    assert PRICE_TABLE["label"] == "Estimate from list prices"
    haiku = PRICE_TABLE["llm_usd_per_million"]["claude-haiku-5-5"]
    assert haiku == {"input": 0.10, "cache_read": 0.01, "cache_write": 0.125, "output": 0.50}


# ------------------------------------------------------------------ LLM cost maths


def test_turn_cost_from_each_token_class() -> None:
    one_million = {"input_tokens": 10**6, "output_tokens": 0, "cache_read_tokens": 0, "cache_write_tokens": 0}
    assert metrics.turn_cost_usd(one_million) == pytest.approx(0.10)
    assert metrics.turn_cost_usd({**one_million, "input_tokens": 0, "output_tokens": 10**6}) == pytest.approx(0.50)
    assert metrics.turn_cost_usd({**one_million, "input_tokens": 0, "cache_read_tokens": 10**6}) == pytest.approx(0.01)
    assert metrics.turn_cost_usd({**one_million, "input_tokens": 0, "cache_write_tokens": 10**6}) == pytest.approx(0.125)
    assert metrics.turn_cost_usd({}) == 0.0


def test_the_rr20b_22_turn_run_is_0357() -> None:
    # 299533*0.10 + 5979*0.50 + 207864*0.01 + 5774*0.125, per million = 0.035743
    assert round(metrics.turn_cost_usd(RR20B), 4) == 0.0357


def test_the_current_smoke_log_totals() -> None:
    # 0.0376 input + 0.0049 output + 0.0027 cache read + 0.0009 cache write, from the list prices.
    assert round(metrics.turn_cost_usd(SMOKE), 4) == 0.0461


def test_unknown_model_uses_the_default_model_prices() -> None:
    assert metrics.turn_cost_usd(SMOKE, model="some-other-model") == metrics.turn_cost_usd(SMOKE)


def test_cache_read_share() -> None:
    assert metrics.cache_read_share(SMOKE) == pytest.approx(268213 / (375982 + 268213 + 7249), abs=1e-4)
    assert metrics.cache_read_share({}) is None


# ------------------------------------------------------------------ WhatsApp cost maths


def test_whatsapp_rates_and_markup(monkeypatch) -> None:
    assert metrics.template_rate_inr("renewal_first") == 0.115
    assert metrics.service_rate_inr() == 0.115
    monkeypatch.setenv("RENEWALS_BSP_MARKUP_INR", "0.05")
    assert metrics.template_rate_inr("renewal_first") == pytest.approx(0.165)
    assert metrics.service_rate_inr() == pytest.approx(0.165)
    monkeypatch.setenv("RENEWALS_BSP_MARKUP_INR", "junk")
    assert metrics.template_rate_inr("renewal_first") == 0.115


def test_template_rate_reuses_the_template_table(monkeypatch) -> None:
    from app.channel import templates

    # No second marketing/utility table: the price table holds only the service rate.
    assert set(PRICE_TABLE) .isdisjoint({"whatsapp_inr"}) and "marketing" not in str(PRICE_TABLE)
    monkeypatch.setenv("RENEWALS_REMINDER_STYLE", "marketing")
    assert metrics.template_rate_inr("renewal_first") == templates.rate_for("renewal_first") == 0.8631
    # Changing the one table moves the metric with it.
    monkeypatch.setitem(templates.CATEGORY_RATE_INR, "marketing", 1.0)
    assert metrics.template_rate_inr("renewal_first") == 1.0


def _message(conn, renewal_id, *, direction="out", category="session", template=None, by="system", at=None, status="sent"):
    conn.execute(
        "INSERT INTO messages (renewal_id, direction, kind, category, body, answered_by, template_name, status, at)"
        " VALUES (?, ?, 'text', ?, 'x', ?, ?, ?, ?)",
        (renewal_id, direction, category, by, template, status, at or clock.iso(clock.now())),
    )


def _turn(conn, renewal_id, **tokens):
    detail = {"model": "claude-haiku-5-5", "outcome": "ok", "requests": 1, **{**SMOKE, **tokens}}
    audit.record(conn, renewal_id, "assistant", "assistant_turn_cost", detail)


def test_free_service_messages_then_paid(conn, make_renewal) -> None:
    renewal = make_renewal(state="engaged")
    with db.transaction(conn):
        for _ in range(1003):
            _message(conn, renewal["id"], by="model")
    cost = metrics.cost_summary(conn)
    assert cost["whatsapp"]["messages"]["service"] == 1003
    assert cost["whatsapp"]["free_service_messages"] == 1000
    assert cost["whatsapp"]["total_inr"] == pytest.approx(3 * 0.115, abs=1e-4)


def test_inbound_is_free_and_templates_use_their_category(conn, make_renewal) -> None:
    renewal = make_renewal(state="reminded")
    with db.transaction(conn):
        _message(conn, renewal["id"], direction="in", by="owner")
        _message(conn, renewal["id"], category="template", template="renewal_first")
        _message(conn, renewal["id"], category="template", template="payment_received")
    cost = metrics.cost_summary(conn)
    assert cost["whatsapp"]["messages"] == {"utility": 2, "marketing": 0, "service": 0}
    assert cost["whatsapp"]["total_inr"] == pytest.approx(0.23)


def test_failed_sends_are_not_costed(conn, make_renewal) -> None:
    renewal = make_renewal(state="reminded")
    with db.transaction(conn):
        _message(conn, renewal["id"], category="template", template="renewal_first", status="failed")
    assert metrics.cost_summary(conn)["whatsapp"]["total_inr"] == 0


# ------------------------------------------------------------------ the console figures


def test_cost_summary_per_renewal_per_day_and_per_thousand(conn, make_renewal) -> None:
    one, two = make_renewal(state="engaged"), make_renewal(state="engaged")
    with db.transaction(conn):
        _turn(conn, one["id"])
        _turn(conn, one["id"], output_tokens=0)
        _turn(conn, two["id"])
        _message(conn, one["id"], category="template", template="renewal_first")
        _message(conn, one["id"], by="model")
        _message(conn, one["id"], by="simulated")
        _message(conn, two["id"], by="operator")
        _message(conn, two["id"], by="model")
    cost = metrics.cost_summary(conn)
    assert cost["label"] == "Estimate from list prices"
    assert cost["price_table"]["effective"] == PRICE_TABLE["effective"]
    assert cost["llm"]["turns"] == 3
    assert cost["llm"]["total_usd"] == pytest.approx(3 * metrics.turn_cost_usd(SMOKE) - 9869 * 0.5 / 1e6, abs=1e-5)
    assert cost["answered_by"] == {"model": 2, "rules": 1, "simulated": 1, "operator": 1}
    assert cost["cache_read_share"] == pytest.approx(metrics.cache_read_share(
        {k: 3 * v for k, v in SMOKE.items()}), abs=1e-4)
    assert cost["conversations"] == 2
    assert len(cost["per_renewal"]) == 2 and cost["per_renewal"][0]["renewal_id"] == one["id"]
    assert len(cost["per_day"]) == 1 and cost["per_day"][0]["date"] == clock.now().date().isoformat()
    total = cost["total_inr"]
    assert total == pytest.approx(cost["llm"]["total_usd"] * cost["price_table"]["usd_inr"] + cost["whatsapp"]["total_inr"], abs=1e-3)
    assert cost["per_1000_conversations_inr"] == pytest.approx(total / 2 * 1000, rel=1e-3)
    assert cost["simulated_channel"] is True


def test_cost_summary_with_no_data(conn) -> None:
    cost = metrics.cost_summary(conn)
    assert cost["total_inr"] == 0 and cost["per_1000_conversations_inr"] is None
    assert cost["cache_read_share"] is None and cost["per_renewal"] == [] and cost["per_day"] == []


def test_dealer_filter_limits_the_figures(conn, make_renewal) -> None:
    one = make_renewal(state="engaged")
    with db.transaction(conn):
        _turn(conn, one["id"])
    assert metrics.cost_summary(conn, "NO-SUCH-DEALER")["llm"]["turns"] == 0


def test_summary_api_carries_the_cost_block(client, conn, make_renewal) -> None:
    renewal = make_renewal(state="engaged")
    with db.transaction(conn):
        _turn(conn, renewal["id"])
    body = client.get("/api/console/summary").json()
    assert body["cost"]["llm"]["turns"] == 1 and body["cost"]["label"] == "Estimate from list prices"


# ------------------------------------------------------------------ the turn is stored, numbers only


def test_a_model_turn_stores_its_token_counts_and_no_text(conn, make_renewal) -> None:
    from test_agent import FakeClient, ask, assistant_for, message, text

    renewal = make_renewal(state="quotes_shown")
    words = "zebra umbrella question"
    ask(conn, renewal, assistant_for(FakeClient(message(text("Hello Rohan.")))), words)
    rows = audit.list(conn, renewal["id"], action="assistant_turn_cost")
    assert len(rows) == 1
    detail = rows[0]["detail"]
    assert detail["input_tokens"] == 1200 and detail["output_tokens"] == 80
    assert detail["cache_read_tokens"] == 900 and detail["cache_write_tokens"] == 0
    assert all(isinstance(value, (int, str)) for value in detail.values())
    stored = str(rows[0])
    assert words not in stored and "Hello Rohan" not in stored


# ------------------------------------------------------------------ the console page


def _console_source() -> str:
    parts = [ROOT / "web" / "console.html", ROOT / "web" / "js" / "console.js", ROOT / "web" / "css" / "console.css"]
    return "".join(p.read_text(encoding="utf-8") for p in parts)


def test_cost_panel_is_on_the_page_with_its_labels() -> None:
    html = (ROOT / "web" / "console.html").read_text(encoding="utf-8")
    assert 'id="cost"' in html
    source = _console_source()
    for label in ("Estimate from list prices", "Cost per renewal", "Cost per day", "Per 1,000 conversations",
                  "Cache-read share", "Answered by", "Simulated"):
        assert label in source, label
    js = (ROOT / "web" / "js" / "console.js").read_text(encoding="utf-8")
    assert "summary.cost" in js and not re.search(r"innerHTML|insertAdjacentHTML", js)
