"""RR-14 (FR-15): change cover by taps, for every add-on and for third party only.

The owner taps Change cover and gets one card with a row per add-on on offer (add it or remove it)
and a row for third party only (or back to comprehensive). Each tap re-prices through the standard
pricing code into a NEW quote set with a new hold; the card states the current insurer's earlier and
new figure, both read from stored quote sets. A row of an earlier card can no longer be chosen once
the cover has changed. Taps on add-ons that are not offered, a second tap of the same row and a tap
after the hold has ended are covered below.

No key, no network: taps never reach the assistant.

The full cover card answers Change cover while ``cards_cover.FULL_CARD_ON_CHANGE_COVER`` is on, which
is the default; ``test_the_full_card_is_on_by_default`` checks that.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest

from app import audit, clock
from app.channel.limits import validate
from app.channel.templates import rupees
from app.engine import cards_cover, registry
from app.engine import send as outbound
from app.engine.conversation import handle_inbound
from app.engine.reminders import send_reminder
from app.interfaces import ChannelLimitError
from app.models import AssistantReply, InboundMessage
from app.quotes import catalog, cover, pricing, store

CURRENT = "HDFC_ERGO"  # the current insurer of the test record
HOLD = timedelta(hours=168)


class Stub:
    def __init__(self) -> None:
        self.calls = 0

    async def reply(self, ctx: Any) -> AssistantReply:
        self.calls += 1
        return AssistantReply(text="Here is what I can tell you.", answered_by="simulated")


from tests.test_rr_engine_bugs_optout import offer_card  # RR-102: a tap counts only from the last card


def tap(tap_id: str) -> InboundMessage:
    return InboundMessage(kind="list" if tap_id.startswith(("choose:", "cover:")) else "button", id=tap_id, text="")


def row(conn, renewal_id: int) -> dict:
    return dict(conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal_id,)).fetchone())


def texts(messages: list[dict]) -> str:
    return "\n".join(item["body"].get("text", "") for item in messages)


def controls(messages: list[dict]) -> list[str]:
    ids: list[str] = []
    for item in messages:
        ids += [button["id"] for button in item["body"].get("buttons", [])]
        ids += [entry["id"] for entry in item["body"].get("rows", [])]
    return ids


def choose_ids(messages: list[dict]) -> list[str]:
    return [item for item in controls(messages) if item.startswith("choose:")]


def set_of(messages: list[dict]) -> int:
    ids = choose_ids(messages)
    assert ids, "no Choose rows on this card"
    sets = {int(item[len("choose:q-"):].split("-", 1)[0]) for item in ids}
    assert len(sets) == 1
    return sets.pop()


def choose_id(messages: list[dict], insurer_code: str) -> str:
    return next(item for item in choose_ids(messages) if item.endswith(f"-{insurer_code}"))


def quote_set_count(conn, renewal_id: int) -> int:
    return conn.execute("SELECT COUNT(*) FROM quote_sets WHERE renewal_id = ?", (renewal_id,)).fetchone()[0]


def total(quote_set, insurer_code: str) -> int:
    return int(next(q for q in quote_set.quotes if q.insurer_code == insurer_code).premium.total)


@pytest.fixture(autouse=True)
def fixed_clock():
    clock.set_fixed("2026-11-28T10:00:00+05:30")
    yield
    clock.reset()


def test_the_full_card_is_on_by_default() -> None:
    assert cards_cover.FULL_CARD_ON_CHANGE_COVER is True


@pytest.fixture(autouse=True)
def full_card(monkeypatch):
    monkeypatch.setattr(cards_cover, "FULL_CARD_ON_CHANGE_COVER", True)


@pytest.fixture(autouse=True)
def every_card_passes_the_channel_limits(monkeypatch):
    real = outbound.get_channel()
    problems: list[str] = []

    class Checking:
        def send(self, conn, renewal_id, message):
            try:
                validate(message)
            except ChannelLimitError as error:
                problems.append(str(error))
            return real.send(conn, renewal_id, message)

    monkeypatch.setattr(outbound, "get_channel", lambda: Checking())
    yield
    assert problems == []


async def to_prices(renewal_id: int, stub: Stub) -> list[dict]:
    send_reminder(renewal_id, "operator")
    return await handle_inbound(renewal_id, tap("see_options"), assistant=stub)


async def to_cover_card(renewal_id: int, stub: Stub) -> tuple[list[dict], list[dict]]:
    prices = await to_prices(renewal_id, stub)
    card = await handle_inbound(renewal_id, tap("change_cover"), assistant=stub)
    return prices, card


# ------------------------------------------------------------------ the rules (app/quotes/cover.py)


def test_every_offered_add_on_has_a_price_line_and_third_party_carries_none() -> None:
    offered = catalog.addons_offered("comprehensive")
    assert offered == list(pricing.ADDON_ORDER)
    assert all(code in pricing.ADDON_TABLE for code in offered)
    assert catalog.addons_offered("own_damage") == offered
    assert catalog.addons_offered("third_party") == []


def test_parse_tap_reads_only_the_cover_ids() -> None:
    assert cover.parse_tap("cover:add:zero_dep") == ("add", "zero_dep")
    assert cover.parse_tap("cover:drop:consumables") == ("drop", "consumables")
    assert cover.parse_tap("cover:tp_only") == ("third_party", None)
    assert cover.parse_tap("cover:comprehensive") == ("comprehensive", None)
    for other in ("cover:same", "cover:no_zero_dep", "cover:add:", "change_cover", "cover:drop"):
        assert cover.parse_tap(other) is None


def test_apply_changes_and_refusals(make_renewal) -> None:
    record = cover.record_of(make_renewal())
    today = cover.standard(record)
    assert today == cover.CoverChoice("comprehensive", ("zero_dep", "roadside_assistance"))
    assert cover.apply(record, today, ("drop", "zero_dep")).addons == ("roadside_assistance",)
    assert cover.apply(record, today, ("add", "consumables")).addons == ("zero_dep", "roadside_assistance", "consumables")
    tp = cover.apply(record, today, ("third_party", None))
    assert tp == cover.CoverChoice("third_party", ())
    assert cover.apply(record, tp, ("comprehensive", None)) == today

    for current, change, reason in (
        (today, ("add", "sunroof_cover"), "not_offered"),
        (today, ("add", "zero_dep"), "already"),
        (today, ("drop", "engine_protect"), "already"),
        (today, ("comprehensive", None), "already"),
        (tp, ("third_party", None), "already"),
        (tp, ("add", "zero_dep"), "third_party_no_addons"),
    ):
        with pytest.raises(cover.CoverRefused) as refused:
            cover.apply(record, current, change)
        assert refused.value.reason == reason, change


def test_third_party_only_is_not_offered_on_a_standalone_own_damage_policy(make_renewal) -> None:
    record = cover.record_of(make_renewal(policy={"cover_type": "own_damage"}))
    with pytest.raises(cover.CoverRefused) as refused:
        cover.apply(record, cover.standard(record), ("third_party", None))
    assert refused.value.reason == "own_damage_policy"


# ------------------------------------------------------------------ the card


def test_the_cover_taps_are_registered_and_change_cover_is_pinned() -> None:
    import app.engine  # noqa: F401

    for tap_id in ("cover:add:zero_dep", "cover:drop:zero_dep", "cover:tp_only", "cover:comprehensive"):
        assert registry.dispatch(tap_id) is not None, tap_id
    assert registry.dispatch("change_cover") is cards_cover.change_cover
    assert registry.dispatch("choose:q-1-SBI_GENERAL") is cards_cover.choose
    # The first build's two rows still answer old cards.
    assert registry.dispatch("cover:no_zero_dep") is not cards_cover.change_cover


async def test_change_cover_lists_every_add_on_and_third_party_only(conn, make_renewal) -> None:
    renewal_id = make_renewal()["id"]
    stub = Stub()
    _, card = await to_cover_card(renewal_id, stub)
    assert len(card) == 1 and card[-1]["kind"] == "list"
    rows = [(item["id"], item["title"]) for item in card[-1]["body"]["rows"]]
    assert rows == [
        ("cover:drop:zero_dep", "Remove zero dep"),
        ("cover:drop:roadside_assistance", "Remove roadside help"),
        ("cover:add:engine_protect", "Add engine protect"),
        ("cover:add:consumables", "Add consumables"),
        ("cover:tp_only", "Third party only"),
        ("talk_to_person", "Talk to a person"),
    ]
    text = texts(card)
    assert "zero depreciation and roadside assistance" in text
    assert "own damage" in text and "no-claim bonus" in text
    assert stub.calls == 0 and row(conn, renewal_id)["state"] == "quotes_shown"


async def test_with_the_switch_off_change_cover_is_the_first_build_card(conn, make_renewal, monkeypatch) -> None:
    monkeypatch.setattr(cards_cover, "FULL_CARD_ON_CHANGE_COVER", False)
    renewal_id = make_renewal()["id"]
    _, card = await to_cover_card(renewal_id, Stub())
    assert [item["id"] for item in card[0]["body"]["buttons"]] == ["cover:no_zero_dep", "cover:same"]


# ------------------------------------------------------------------ every add-on


@pytest.mark.parametrize("code", list(pricing.ADDON_ORDER))
async def test_every_add_on_toggles_into_a_new_quote_set_priced_by_the_rate_card(conn, make_renewal, code) -> None:
    renewal_id = make_renewal()["id"]
    stub = Stub()
    prices, card = await to_cover_card(renewal_id, stub)
    before = store.get_quote_set(conn, set_of(prices))
    has = code in before.addons
    tap_id = f"cover:{'drop' if has else 'add'}:{code}"
    assert tap_id in controls(card)

    sent = await handle_inbound(renewal_id, tap(tap_id), assistant=stub)
    after = store.get_quote_set(conn, set_of(sent))
    assert after.id > before.id
    assert (code in after.addons) is (not has)
    assert after.cover_type == "comprehensive"
    assert after.valid_until == clock.now() + HOLD  # a new hold, from now

    # Rules decide: every premium is the rate card's own figure for the new inputs.
    expected = pricing.price_renewal(
        cover.record_of(row(conn, renewal_id)), cover_type="comprehensive", addons=list(after.addons), today=clock.today()
    )
    assert {q.insurer_code: q.premium.total for q in after.quotes} == {q.insurer_code: q.premium.total for q in expected.quotes}
    for quote in after.quotes:
        old = next(q for q in before.quotes if q.insurer_code == quote.insurer_code)
        assert (code in quote.premium.addon_lines) is (not has)
        assert (quote.premium.total < old.premium.total) is has  # removing lowers, adding raises

    # The card states the current insurer's earlier and new figure, from the stored sets.
    old_total, new_total = total(before, CURRENT), total(after, CURRENT)
    text = texts(sent)
    word = "less" if has else "more"
    assert f"{rupees(old_total)}" in text and f"{rupees(new_total)}" in text
    assert f"{rupees(abs(old_total - new_total))} {word}" in text
    assert stub.calls == 0
    assert row(conn, renewal_id)["state"] == "quotes_shown"
    changes = audit.list(conn, renewal_id, action="cover_changed")
    assert changes and changes[-1]["detail"]["from_quote_set_id"] == before.id
    assert changes[-1]["detail"]["to_quote_set_id"] == after.id


async def test_an_old_row_can_no_longer_be_chosen_after_a_change(conn, make_renewal) -> None:
    renewal_id = make_renewal()["id"]
    stub = Stub()
    prices, _ = await to_cover_card(renewal_id, stub)
    sent = await handle_inbound(renewal_id, tap("cover:drop:zero_dep"), assistant=stub)

    refused = await handle_inbound(renewal_id, tap(choose_id(prices, "SBI_GENERAL")), assistant=stub)
    assert "earlier cover" in texts(refused)
    assert row(conn, renewal_id)["state"] == "quotes_shown" and row(conn, renewal_id)["chosen_quote_id"] is None

    chosen = await handle_inbound(renewal_id, tap(choose_id(sent, "SBI_GENERAL")), assistant=stub)
    assert row(conn, renewal_id)["state"] == "insurer_chosen"
    assert row(conn, renewal_id)["chosen_quote_id"] == choose_id(sent, "SBI_GENERAL")[len("choose:"):]
    assert "You chose SBI General" in texts(chosen)


async def test_a_change_after_a_choice_clears_it(conn, make_renewal) -> None:
    renewal_id = make_renewal()["id"]
    stub = Stub()
    prices, _ = await to_cover_card(renewal_id, stub)
    await handle_inbound(renewal_id, tap(choose_id(prices, "SBI_GENERAL")), assistant=stub)
    assert row(conn, renewal_id)["state"] == "insurer_chosen"
    offer_card(renewal_id, "cover:add:consumables")  # the cover card, still the owner's last card (RR-102)
    await handle_inbound(renewal_id, tap("cover:add:consumables"), assistant=stub)
    after = row(conn, renewal_id)
    assert after["state"] == "quotes_shown" and after["chosen_quote_id"] is None
    # Confirm on the old summary pays nothing.
    await handle_inbound(renewal_id, tap("confirm_pay"), assistant=stub)
    assert conn.execute("SELECT COUNT(*) FROM payments").fetchone()[0] == 0


async def test_going_back_prices_again_and_never_reuses_the_old_set(conn, make_renewal) -> None:
    renewal_id = make_renewal()["id"]
    stub = Stub()
    prices, _ = await to_cover_card(renewal_id, stub)
    first = set_of(prices)
    dropped = await handle_inbound(renewal_id, tap("cover:drop:zero_dep"), assistant=stub)
    card = await handle_inbound(renewal_id, tap("change_cover"), assistant=stub)
    assert "cover:add:zero_dep" in controls(card) and "cover:drop:zero_dep" not in controls(card)
    added = await handle_inbound(renewal_id, tap("cover:add:zero_dep"), assistant=stub)
    back = store.get_quote_set(conn, set_of(added))
    assert len({first, set_of(dropped), back.id}) == 3
    assert back.addons == store.get_quote_set(conn, first).addons
    refused = await handle_inbound(renewal_id, tap(choose_id(prices, CURRENT)), assistant=stub)
    assert "earlier cover" in texts(refused)


# ------------------------------------------------------------------ third party only


async def test_third_party_only_drops_own_damage_ncb_and_add_ons(conn, make_renewal) -> None:
    renewal_id = make_renewal()["id"]
    stub = Stub()
    prices, card = await to_cover_card(renewal_id, stub)
    before = store.get_quote_set(conn, set_of(prices))
    sent = await handle_inbound(renewal_id, tap("cover:tp_only"), assistant=stub)
    after = store.get_quote_set(conn, set_of(sent))

    assert after.cover_type == "third_party" and after.addons == [] and after.ncb_percent == 0
    for quote in after.quotes:
        line = quote.premium
        assert line.own_damage == 0 and line.ncb_discount == 0 and line.addons == 0 and line.addon_lines == {}
        assert line.third_party > 0 and line.total < total(before, quote.insurer_code)
    text = texts(sent)
    assert "own damage" in text and "no-claim bonus" in text and "add-ons" in text
    assert f"{before.ncb_percent}%" in text
    old_total, new_total = total(before, CURRENT), total(after, CURRENT)
    assert f"{rupees(old_total - new_total)} less" in text

    # On third party only, an add-on row is refused and nothing is priced.
    sets = quote_set_count(conn, renewal_id)
    cover_card = await handle_inbound(renewal_id, tap("change_cover"), assistant=stub)
    assert [item for item in controls(cover_card) if item.startswith("cover:")] == ["cover:comprehensive"]
    offer_card(renewal_id, "cover:add:engine_protect")  # the first cover card, tapped as if last (RR-102)
    refused = await handle_inbound(renewal_id, tap("cover:add:engine_protect"), assistant=stub)  # from the first card
    assert "third party only" in texts(refused).lower() and quote_set_count(conn, renewal_id) == sets

    # Back to comprehensive: the policy's own add-ons, in a new set.
    offer_card(renewal_id, "cover:comprehensive")  # the third-party cover card above (RR-102: the last card)
    back = await handle_inbound(renewal_id, tap("cover:comprehensive"), assistant=stub)
    again = store.get_quote_set(conn, set_of(back))
    assert again.cover_type == "comprehensive" and again.addons == before.addons and again.id not in (before.id, after.id)
    assert again.ncb_percent == before.ncb_percent


async def test_third_party_only_is_refused_for_an_own_damage_policy(conn, make_renewal) -> None:
    renewal_id = make_renewal(policy={"cover_type": "own_damage"})["id"]
    stub = Stub()
    _, card = await to_cover_card(renewal_id, stub)
    assert "cover:tp_only" not in controls(card)
    sets = quote_set_count(conn, renewal_id)
    refused = await handle_inbound(renewal_id, tap("cover:tp_only"), assistant=stub)
    assert quote_set_count(conn, renewal_id) == sets
    assert "talk_to_person" in controls(refused)


# ------------------------------------------------------------------ refusals


async def test_add_ons_not_offered_and_rows_never_shown_are_refused(conn, make_renewal) -> None:
    renewal_id = make_renewal()["id"]
    stub = Stub()
    await to_prices(renewal_id, stub)
    sets = quote_set_count(conn, renewal_id)
    # No cover card was sent yet: the row was never offered.
    never = await handle_inbound(renewal_id, tap("cover:drop:zero_dep"), assistant=stub)
    assert quote_set_count(conn, renewal_id) == sets and "cover:" not in "".join(choose_ids(never))
    await handle_inbound(renewal_id, tap("change_cover"), assistant=stub)
    for tap_id in ("cover:add:sunroof_cover", "cover:add:zero_dep", "cover:drop:engine_protect"):
        sent = await handle_inbound(renewal_id, tap(tap_id), assistant=stub)
        assert quote_set_count(conn, renewal_id) == sets, tap_id
        assert not choose_ids(sent), tap_id
    unknown = audit.list(conn, renewal_id, action="unknown_tap")
    assert any(item["detail"].get("tap_id") == "cover:add:sunroof_cover" for item in unknown)
    assert row(conn, renewal_id)["state"] == "quotes_shown"


async def test_a_double_tap_prices_once(conn, make_renewal) -> None:
    renewal_id = make_renewal()["id"]
    stub = Stub()
    await to_cover_card(renewal_id, stub)
    first = await handle_inbound(renewal_id, tap("cover:drop:zero_dep"), assistant=stub)
    sets = quote_set_count(conn, renewal_id)
    offer_card(renewal_id, "cover:drop:zero_dep")  # the cover card again (RR-102: else refused before the handler)
    second = await handle_inbound(renewal_id, tap("cover:drop:zero_dep"), assistant=stub)
    assert quote_set_count(conn, renewal_id) == sets
    assert "already" in texts(second) and not choose_ids(second)
    # The first card's rows can still be chosen.
    await handle_inbound(renewal_id, tap(choose_id(first, CURRENT)), assistant=stub)
    assert row(conn, renewal_id)["state"] == "insurer_chosen"
    assert len(audit.list(conn, renewal_id, action="cover_changed")) == 1


async def test_a_tap_after_the_hold_has_ended_prices_today_and_says_so(conn, make_renewal) -> None:
    renewal_id = make_renewal()["id"]
    stub = Stub()
    prices, _ = await to_cover_card(renewal_id, stub)
    old = store.get_quote_set(conn, set_of(prices))
    clock.advance(hours=169)
    assert store.hold_ended(old.valid_until)

    sent = await handle_inbound(renewal_id, tap("cover:drop:zero_dep"), assistant=stub)
    new = store.get_quote_set(conn, set_of(sent))
    assert new.id != old.id and not store.hold_ended(new.valid_until)
    assert new.valid_until == clock.now() + HOLD
    text = texts(sent)
    assert "have ended" in text
    # The earlier figure is today's price for the earlier cover, so the difference is the cover alone.
    record = cover.record_of(row(conn, renewal_id))
    today_old = pricing.price_renewal(record, cover_type=old.cover_type, addons=list(old.addons), today=clock.today())
    was, now = total(today_old, CURRENT), total(new, CURRENT)
    assert f"{rupees(was - now)} less" in text and rupees(was) in text and rupees(now) in text
    # The expired rows stay refused.
    refused = await handle_inbound(renewal_id, tap(choose_id(prices, CURRENT)), assistant=stub)
    assert row(conn, renewal_id)["state"] == "quotes_shown" and not choose_ids(refused)


async def test_cover_taps_are_refused_while_a_payment_link_is_open(conn, make_renewal) -> None:
    renewal_id = make_renewal()["id"]
    stub = Stub()
    prices, _ = await to_cover_card(renewal_id, stub)
    await handle_inbound(renewal_id, tap(choose_id(prices, "SBI_GENERAL")), assistant=stub)
    await handle_inbound(renewal_id, tap("confirm_pay"), assistant=stub)
    sets = quote_set_count(conn, renewal_id)
    for tap_id in ("change_cover", "cover:drop:zero_dep", "cover:tp_only"):
        sent = await handle_inbound(renewal_id, tap(tap_id), assistant=stub)
        assert "already open" in texts(sent), tap_id
    assert quote_set_count(conn, renewal_id) == sets
    assert row(conn, renewal_id)["state"] == "payment_pending"


async def test_a_lapsed_policy_gets_a_person_not_a_price(conn, make_renewal) -> None:
    expired = (clock.today() - timedelta(days=10)).isoformat()
    renewal_id = make_renewal(policy={"expiry_date": expired})["id"]
    stub = Stub()
    send_reminder(renewal_id, "operator")
    sets = quote_set_count(conn, renewal_id)
    await handle_inbound(renewal_id, tap("cover:tp_only"), assistant=stub)
    assert quote_set_count(conn, renewal_id) == sets


def _english_fragments() -> list[str]:
    """The fixed words of every English string of the cover card: the parts between placeholders."""
    import re

    fragments: list[str] = []
    for template in cards_cover.STRINGS["en"].values():
        fragments += [part.strip() for part in re.split(r"\{[a-z_]+\}", template) if len(part.strip()) >= 8]
    return fragments


def _words(messages: list[dict]) -> list[str]:
    """Every text, list button, row and button title of these messages."""
    found: list[str] = []
    for item in messages:
        body = item["body"]
        found.append(body.get("text", ""))
        found.append(body.get("list_button") or "")
        found += [entry["title"] for entry in body.get("rows", [])]
        found += [button["title"] for button in body.get("buttons", [])]
    return found


async def test_a_hinglish_owner_gets_every_cover_card_and_line_in_hinglish(conn, make_renewal) -> None:
    """FR-26: the live Change cover card, the change lines and every refusal follow the owner's language."""
    assert set(cards_cover.STRINGS["hinglish"]) == set(cards_cover.STRINGS["en"])
    renewal_id = make_renewal(language="hinglish")["id"]
    stub = Stub()
    prices, card = await to_cover_card(renewal_id, stub)
    seen = [card]
    assert [item["title"] for item in card[-1]["body"]["rows"]] == [
        "Zero dep hatayein", "Roadside help hatayein", "Engine protect jodein", "Consumables jodein",
        "Sirf third party", "Kisi se baat karein",
    ]
    assert card[-1]["body"]["list_button"] == "Cover badlein"
    assert "zero depreciation aur roadside assistance ke saath" in texts(card)

    dropped = await handle_inbound(renewal_id, tap("cover:drop:zero_dep"), assistant=stub)
    assert "aapka current insurer" in texts(dropped) and "hataya" in texts(dropped)
    seen.append(dropped)
    seen.append(await handle_inbound(renewal_id, tap("cover:drop:zero_dep"), assistant=stub))  # already
    old_row = await handle_inbound(renewal_id, tap(choose_id(prices, CURRENT)), assistant=stub)
    assert "pehle ke cover" in texts(old_row)
    seen.append(old_row)
    seen.append(await handle_inbound(renewal_id, tap("cover:tp_only"), assistant=stub))
    seen.append(await handle_inbound(renewal_id, tap("cover:add:engine_protect"), assistant=stub))  # no add-ons on TP
    seen.append(await handle_inbound(renewal_id, tap("change_cover"), assistant=stub))  # the card on TP
    clock.advance(hours=169)
    seen.append(await handle_inbound(renewal_id, tap("cover:comprehensive"), assistant=stub))  # hold had ended

    own_damage = make_renewal(language="hinglish", policy={"cover_type": "own_damage"})["id"]
    await to_cover_card(own_damage, stub)
    seen.append(await handle_inbound(own_damage, tap("cover:tp_only"), assistant=stub))

    words = [word for messages in seen for word in _words(messages)]
    for fragment in _english_fragments():
        hits = [word for word in words if fragment in word]
        assert hits == [], f"English left in a Hinglish card: {fragment!r}"
    for reason in cover.REASONS:
        assert cards_cover.text(f"refuse.{reason}", "hinglish") != cards_cover.text(f"refuse.{reason}", "en")


async def test_a_changed_cover_row_is_refused_after_going_back_to_the_standard_prices(conn, make_renewal) -> None:
    """Gate finding 2: view prices (set 1), drop zero dep (set 2), View policy details (set 1 again),
    then tap the set-2 row. The last card is for the policy's own cover, so the set-2 row is refused."""
    renewal_id = make_renewal()["id"]
    stub = Stub()
    prices, _ = await to_cover_card(renewal_id, stub)
    dropped = await handle_inbound(renewal_id, tap("cover:drop:zero_dep"), assistant=stub)
    assert set_of(dropped) != set_of(prices)
    standard = await handle_inbound(renewal_id, tap("see_options"), assistant=stub)
    assert set_of(standard) == set_of(prices)  # still held, so the standard card shows set 1 again

    refused = await handle_inbound(renewal_id, tap(choose_id(dropped, "SBI_GENERAL")), assistant=stub)
    assert "earlier cover" in texts(refused)
    assert row(conn, renewal_id)["state"] == "quotes_shown" and row(conn, renewal_id)["chosen_quote_id"] is None

    await handle_inbound(renewal_id, tap(choose_id(standard, "SBI_GENERAL")), assistant=stub)
    assert row(conn, renewal_id)["chosen_quote_id"] == choose_id(standard, "SBI_GENERAL")[len("choose:"):]
