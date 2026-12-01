"""RR-15: 'Help me choose' asks one question, then shows the same insurers sorted one of three ways (FR-31)."""

from __future__ import annotations

import re
from datetime import date

import pytest

from app.channel.limits import validate
from app.engine import cards_choose, registry
from app.engine.conversation import handle_inbound
from app.models import InboundMessage, PremiumBreakdown, Quote, QuoteSet, ServiceFigure
from app.quotes import compare, pricing

TODAY = date(2026, 11, 25)
BANNED = re.compile(r"\b(best|recommended?|should buy|top pick)\b", re.IGNORECASE)


def _quote(code: str, total: int, claims=None, garages=None) -> Quote:
    def fig(v):
        return None if v is None else ServiceFigure(value=v, label="sample figure")

    return Quote(
        quote_id=f"q-1-{code}", insurer_code=code, insurer_name=code.title(), cover_type="comprehensive",
        idv=500000, premium=PremiumBreakdown(own_damage=total, total=total),
        claims_paid=fig(claims), garages=fig(garages),
    )


def _set(*quotes: Quote) -> QuoteSet:
    return QuoteSet(cover_type="comprehensive", idv=500000, quotes=list(quotes))


def codes(ordered):
    return [q.insurer_code for q in ordered]


@pytest.fixture
def mixed():
    return _set(
        _quote("AAA", 9000, claims=95.0, garages=3000),
        _quote("BBB", 8000, claims=99.0, garages=None),
        _quote("CCC", 8000, claims=99.0, garages=7000),
        _quote("DDD", 12000, claims=None, garages=9000),
    )


def test_price_sort_lowest_first_ties_by_code(mixed):
    assert codes(cards_choose.sort_quotes(mixed, "price")) == ["BBB", "CCC", "AAA", "DDD"]


def test_claims_sort_highest_share_first_unknown_last(mixed):
    # BBB and CCC tie on 99: the lower premium, then the code, decide; DDD has no figure and goes last
    assert codes(cards_choose.sort_quotes(mixed, "claims")) == ["BBB", "CCC", "AAA", "DDD"]


def test_garages_sort_largest_first_missing_data_last(mixed):
    assert codes(cards_choose.sort_quotes(mixed, "garages")) == ["DDD", "CCC", "AAA", "BBB"]


@pytest.mark.parametrize("sort", cards_choose.SORTS)
def test_every_sort_keeps_every_insurer(mixed, sort):
    assert sorted(codes(cards_choose.sort_quotes(mixed, sort))) == ["AAA", "BBB", "CCC", "DDD"]


def test_unknown_sort_is_refused(mixed):
    with pytest.raises(ValueError):
        cards_choose.sort_quotes(mixed, "commission")


def test_ties_are_stable_across_input_order(mixed):
    shuffled = _set(*reversed(mixed.quotes))
    for sort in cards_choose.SORTS:
        assert codes(cards_choose.sort_quotes(shuffled, sort)) == codes(cards_choose.sort_quotes(mixed, sort))


def test_question_card_is_one_question_three_buttons():
    (message,) = cards_choose.question_card("en")
    assert message.kind == "buttons" and len(message.buttons) == 3
    assert [b.id for b in message.buttons] == ["sort:price", "sort:claims", "sort:garages"]
    assert message.text.count("?") == 1
    validate(message)


def test_card_lists_all_insurers_and_marks_missing_garage_data(mixed):
    messages = cards_choose.sorted_card(mixed, "garages")
    text = "\n".join(m.text for m in messages)
    for code in ("Aaa", "Bbb", "Ccc", "Ddd"):
        assert code in text
    assert "no garage figure available" in text
    assert text.index("Ddd") < text.index("Ccc") < text.index("Aaa") < text.index("Bbb")
    assert BANNED.search(text) is None
    assert "The choice is yours." in text
    for m in messages:
        validate(m)


def test_card_has_a_choose_row_for_each_insurer_and_other_two_sorts(mixed):
    messages = cards_choose.sorted_card(mixed, "price")
    rows = [r.id for m in messages for r in m.rows]
    assert [r for r in rows if r.startswith("choose:")] == [f"choose:q-1-{c}" for c in ("BBB", "CCC", "AAA", "DDD")]
    assert "sort:claims" in rows and "sort:garages" in rows and "sort:price" not in rows


def test_full_panel_of_ten_fits_the_channel(renewal_record):
    quote_set = pricing.price_renewal(renewal_record(), today=TODAY)
    for sort in cards_choose.SORTS:
        for m in cards_choose.sorted_card(quote_set, sort):
            validate(m)
        text = "\n".join(m.text for m in cards_choose.sorted_card(quote_set, sort))
        assert all(q.insurer_name in text for q in quote_set.quotes)


def test_taps_are_registered():
    assert registry.is_registered("choose_for") and registry.is_registered("sort:garages")


def test_sort_order_uses_figures_from_the_compare_tool(renewal_record):
    record = renewal_record()
    quote_set = pricing.price_renewal(record, today=TODAY)
    facts = compare.compare(quote_set, record)
    best = max(o["claims_paid"]["value"] for o in facts["options"] if "claims_paid" in o)
    first = cards_choose.sort_quotes(quote_set, "claims")[0]
    assert first.claims_paid.value == best


def test_compare_tool_accepts_the_chosen_sort(conn, make_renewal):
    from app.ai.tools import TOOL_SCHEMAS, ToolBox

    schema = next(t for t in TOOL_SCHEMAS if t["name"] == "compare_quotes")["input_schema"]
    assert schema["properties"]["sort"]["enum"] == ["price", "claims", "garages"]
    assert schema["required"] == []
    renewal = make_renewal()
    box = ToolBox(conn, renewal["id"])
    plain = box.call("compare_quotes", {"insurers": ["SBI General", "hdfc", "Bajaj Allianz"]})
    for sort in ("price", "claims", "garages"):
        result = box.call("compare_quotes", {"insurers": ["SBI General", "hdfc", "Bajaj Allianz"], "sort": sort})
        assert "error" not in result, result
        assert result["sorted_by"] == sort
        assert sorted(o["insurer_code"] for o in result["options"]) == sorted(o["insurer_code"] for o in plain["options"])
    by_price = box.call("compare_quotes", {"sort": "price"})["options"]
    assert [o["premium"] for o in by_price] == sorted(o["premium"] for o in by_price)
    assert "sorted_by" not in plain
    assert "error" in box.call("compare_quotes", {"sort": "commission"})


# ---- the taps, end to end (no key, no network)


class _Stub:
    calls = 0

    async def reply(self, ctx):  # pragma: no cover - taps never reach the assistant
        raise AssertionError("a tap must not call the assistant")


def _tap(tap_id):
    return InboundMessage(kind="button", id=tap_id, text="")


async def test_question_then_sort_taps_change_no_state(conn, make_renewal):
    from app.engine.reminders import send_reminder

    renewal_id = make_renewal()["id"]
    send_reminder(renewal_id, "operator")
    await handle_inbound(renewal_id, _tap("see_options"), assistant=_Stub())
    from tests.test_rr_engine_bugs_optout import offer_card

    before = dict(conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal_id,)).fetchone())
    offer_card(renewal_id, "choose_for")  # RR-102: the prices card's row when the flag is on
    question = await handle_inbound(renewal_id, _tap("choose_for"), assistant=_Stub())
    assert [b["id"] for b in question[0]["body"]["buttons"]] == ["sort:price", "sort:claims", "sort:garages"]
    for sort in cards_choose.SORTS:
        offer_card(renewal_id, "sort:price", "sort:claims", "sort:garages", kind="buttons")  # the question card
        sent = await handle_inbound(renewal_id, _tap(f"sort:{sort}"), assistant=_Stub())
        text = "\n".join(m["body"].get("text", "") for m in sent)
        assert text.count("\n1. ") + text.startswith("1. ") >= 1
        assert len(re.findall(r"^\d+\. ", text, re.M)) == 10
        assert BANNED.search(text) is None
    after = dict(conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal_id,)).fetchone())
    assert before == after


# ---- the row on the prices card (default off: the card and the demo script stay as they are)


async def _rows_after_see_options(conn, make_renewal):
    from app.engine.reminders import send_reminder

    renewal_id = make_renewal()["id"]
    send_reminder(renewal_id, "operator")
    sent = await handle_inbound(renewal_id, _tap("see_options"), assistant=_Stub())
    return renewal_id, [(r["id"], r["title"]) for r in sent[-1]["body"]["rows"]]


async def test_prices_card_is_unchanged_by_default(conn, make_renewal, monkeypatch):
    monkeypatch.delenv("RENEWALS_HELP_ME_CHOOSE_ROW", raising=False)
    _, rows = await _rows_after_see_options(conn, make_renewal)
    assert "choose_for" not in [i for i, _ in rows] and len(rows) == 10


async def test_prices_card_gets_the_row_when_switched_on(conn, make_renewal, monkeypatch):
    monkeypatch.setenv("RENEWALS_HELP_ME_CHOOSE_ROW", "true")
    renewal_id, rows = await _rows_after_see_options(conn, make_renewal)
    ids = [i for i, _ in rows]
    assert len(rows) == 10 and "choose_for" in ids and ids.count("help_me_choose") == 1
    assert dict(rows)["choose_for"] == "What matters most?"
    assert sum(i.startswith("choose:") for i in ids) == 4 and ids[-1] == "talk_to_person"
    sent = await handle_inbound(renewal_id, _tap("choose_for"), assistant=_Stub())
    assert [b["id"] for b in sent[0]["body"]["buttons"]] == ["sort:price", "sort:claims", "sort:garages"]


async def test_the_four_facts_card_offers_the_question_as_a_third_button(conn, make_renewal, monkeypatch):
    monkeypatch.setenv("RENEWALS_HELP_ME_CHOOSE_ROW", "true")
    from app.engine.reminders import send_reminder

    renewal_id = make_renewal()["id"]
    send_reminder(renewal_id, "operator")
    await handle_inbound(renewal_id, _tap("see_options"), assistant=_Stub())
    (card,) = await handle_inbound(renewal_id, _tap("help_me_choose"), assistant=_Stub())
    assert [b["id"] for b in card["body"]["buttons"]] == ["see_options", "choose_for", "talk_to_person"]
    assert "?" not in card["body"]["text"] and card["body"]["text"].rstrip().endswith("The choice is yours.")
    sent = await handle_inbound(renewal_id, _tap("choose_for"), assistant=_Stub())
    assert [b["id"] for b in sent[0]["body"]["buttons"]] == ["sort:price", "sort:claims", "sort:garages"]


async def test_four_facts_card_gets_the_third_button_only_with_the_flag_and_english(conn, make_renewal, monkeypatch):
    from app.engine.reminders import send_reminder

    async def buttons(language, flag):
        if flag:
            monkeypatch.setenv("RENEWALS_HELP_ME_CHOOSE_ROW", "true")
        else:
            monkeypatch.delenv("RENEWALS_HELP_ME_CHOOSE_ROW", raising=False)
        renewal_id = make_renewal()["id"]
        conn.execute("UPDATE renewals SET language = ? WHERE id = ?", (language, renewal_id))
        send_reminder(renewal_id, "operator")
        await handle_inbound(renewal_id, _tap("see_options"), assistant=_Stub())
        (card,) = await handle_inbound(renewal_id, _tap("help_me_choose"), assistant=_Stub())
        return [b["id"] for b in card["body"]["buttons"]]

    assert await buttons("en", False) == ["see_options", "talk_to_person"]
    assert await buttons("hinglish", False) == ["see_options", "talk_to_person"]
    assert await buttons("en", True) == ["see_options", "choose_for", "talk_to_person"]
    assert await buttons("hinglish", True) == ["see_options", "talk_to_person"]


def test_ten_insurers_keep_the_other_sorts_and_the_person_row(renewal_record):
    quote_set = pricing.price_renewal(renewal_record(), today=TODAY)
    assert len(quote_set.quotes) == 10
    for sort in cards_choose.SORTS:
        messages = cards_choose.sorted_card(quote_set, sort)
        rows = [r.id for m in messages for r in m.rows]
        assert len(rows) == 10 and rows[-1] == "talk_to_person"
        assert all(f"sort:{o}" in rows for o in cards_choose.SORTS if o != sort)
        assert [r for r in rows if r.startswith("choose:")] == [
            f"choose:{q.quote_id}" for q in cards_choose.sort_quotes(quote_set, sort)][:7]
        text = "\n".join(m.text for m in messages)
        assert all(q.insurer_name in text for q in quote_set.quotes)  # every insurer still listed in the text


def test_sorted_by_says_price_when_service_facts_are_off(conn, make_renewal, monkeypatch):
    from app.ai.tools import ToolBox

    monkeypatch.setenv("RENEWALS_SHOW_SERVICE_FACTS", "false")
    box = ToolBox(conn, make_renewal()["id"])
    for sort in ("claims", "garages"):
        result = box.call("compare_quotes", {"sort": sort})
        assert result["sorted_by"] == "price"
        assert [o["premium"] for o in result["options"]] == sorted(o["premium"] for o in result["options"])


def test_taps_register_without_importing_cards_choose():
    import subprocess
    import sys
    from pathlib import Path

    code = (
        "import sys\n"
        "from app.engine import registry\n"
        "assert 'app.engine.cards_choose' not in sys.modules\n"
        "assert registry.is_registered('choose_for') and registry.is_registered('sort:price')\n"
        "import app.engine.cards_choose\n"
    )
    done = subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).resolve().parent.parent,
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
