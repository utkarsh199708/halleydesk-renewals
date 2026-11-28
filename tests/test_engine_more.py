"""The other paths of the conversation engine (RR-19, PRD 4.7 and 4.9): remind later, change cover,
help me choose, the claim teaser and the Hinglish cards.

No key, no network: taps never reach the assistant, and a stub stands in for it on free text.
"""

from __future__ import annotations

import json
import re
from datetime import timedelta
from typing import Any

import pytest

from app import audit, clock
from app.channel.limits import validate
from app.engine import cards, cards_more, handlers_more, registry
from app.engine import send as outbound
from app.engine.conversation import handle_inbound
from app.engine.reminders import send_reminder
from app.interfaces import ChannelLimitError
from app.models import AssistantReply, InboundMessage, OutboundMessage
from app.quotes import store

WORDS_NOT_ALLOWED = re.compile(r"\b(best|recommended?|should buy)\b", re.IGNORECASE)


class Stub:
    """An assistant with one fixed answer; it records that it was called."""

    def __init__(self) -> None:
        self.calls = 0

    async def reply(self, ctx: Any) -> AssistantReply:
        self.calls += 1
        return AssistantReply(text="Here is what I can tell you.", answered_by="simulated")


from tests.test_rr_engine_bugs_optout import offer_card  # RR-102: a tap counts only from the last card


def tap(tap_id: str) -> InboundMessage:
    return InboundMessage(kind="list" if tap_id.startswith("choose:") else "button", id=tap_id, text="")


def say(text: str) -> InboundMessage:
    return InboundMessage(kind="text", text=text)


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


def choose_id(messages: list[dict], insurer_code: str) -> str:
    for message in reversed(messages):
        for item in message["body"].get("rows", []):
            if item["id"].startswith("choose:") and item["id"].endswith(f"-{insurer_code}"):
                return item["id"]
    raise AssertionError(f"no Choose row for {insurer_code}")


@pytest.fixture(autouse=True)
def hinglish_table_is_registered():
    """Another test file removes the Hinglish table when it finishes; put ours back before each test."""
    cards_more.register()
    yield


@pytest.fixture(autouse=True)
def every_card_passes_the_channel_limits(monkeypatch):
    """Check each message handed to the channel against app.channel.limits.validate."""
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


# ------------------------------------------------------------------ registration


def test_the_taps_are_registered_through_the_engine_package() -> None:
    import app.engine  # noqa: F401

    for tap_id in ("remind_later", "snooze:3d", "snooze:7d", "snooze:day_before", "stop_reminders", "change_cover",
                   "cover:no_zero_dep", "cover:same", "help_me_choose", "report_claim"):
        assert registry.is_registered(tap_id), tap_id
    assert handlers_more.SNOOZE_DAYS == 3  # the first of the three choices (RR-16); the others are in SNOOZE_CHOICES


# ------------------------------------------------------------------ remind me later


async def test_remind_later_sends_the_six_rows(conn, make_renewal) -> None:
    """Three snooze choices since RR-16 (one before), then the two closures and Stop reminders."""
    renewal_id = make_renewal()["id"]
    send_reminder(renewal_id, "operator")
    stub = Stub()
    sent = await handle_inbound(renewal_id, tap("remind_later"), assistant=stub)
    assert len(sent) == 1 and sent[0]["kind"] == "list"
    rows = sent[0]["body"]["rows"]
    assert [(item["id"], item["title"]) for item in rows] == [
        ("snooze:3d", "Remind me in 3 days"),
        ("snooze:7d", "Remind me in 7 days"),
        ("snooze:day_before", "A day before it ends"),
        ("renewed_elsewhere", "I already renewed"),
        ("sold", "I sold the car"),
        ("stop_reminders", "Stop reminders"),
    ]
    assert stub.calls == 0
    assert row(conn, renewal_id)["state"] == "engaged"  # the tap is a reply; nothing else moved


async def test_snooze_stores_the_date_and_the_reminder_gate_refuses(conn, make_renewal) -> None:
    renewal_id = make_renewal()["id"]
    assert send_reminder(renewal_id, "operator").sent is True
    await handle_inbound(renewal_id, tap("remind_later"), assistant=Stub())  # RR-102: the row is on that list
    sent = await handle_inbound(renewal_id, tap("snooze:3d"), assistant=Stub())

    assert len(sent) == 1 and "\n" not in sent[0]["body"]["text"]
    assert "remind you again on" in sent[0]["body"]["text"]
    until = clock.parse(row(conn, renewal_id)["snooze_until"])
    assert until == clock.now() + timedelta(days=3)
    snoozed = [item for item in audit.list(conn, renewal_id) if item["action"] == "snoozed"]
    assert len(snoozed) == 1

    clock.advance(days=2)
    result = send_reminder(renewal_id, "operator")
    assert result.sent is False and "remind" in (result.reason or "").lower()
    refused = [item for item in audit.list(conn, renewal_id) if item["action"] == "reminder_refused"]
    assert refused and "later" in refused[-1]["detail"]["reason"]

    clock.advance(days=2)
    assert send_reminder(renewal_id, "operator").sent is True  # the date has passed


async def test_stop_reminders_opts_out_with_exactly_one_confirmation(conn, make_renewal) -> None:
    renewal_id = make_renewal()["id"]
    send_reminder(renewal_id, "operator")
    sent = await handle_inbound(renewal_id, tap("stop_reminders"), assistant=Stub())
    assert len(sent) == 1 and sent[0]["body"]["text"].startswith("Done. You will not get renewal messages")
    after = row(conn, renewal_id)
    assert after["opted_out_at"]
    assert [item["action"] for item in audit.list(conn, renewal_id)].count("opted_out") == 1

    # The typed word does the same through the same code; a second opt-out sends nothing more.
    again = await handle_inbound(renewal_id, say("STOP"), assistant=Stub())
    assert all("not get renewal messages" not in item["body"].get("text", "") for item in again)
    assert send_reminder(renewal_id, "operator").sent is False


async def test_the_closure_rows_close_the_renewal(conn, make_renewal) -> None:
    for tap_id, reason in (("sold", "sold"), ("renewed_elsewhere", "renewed_elsewhere")):
        renewal_id = make_renewal()["id"]
        send_reminder(renewal_id, "operator")
        await handle_inbound(renewal_id, tap("remind_later"), assistant=Stub())  # RR-102: the rows are on that list
        await handle_inbound(renewal_id, tap(tap_id), assistant=Stub())
        after = row(conn, renewal_id)
        assert after["state"] == "closed" and after["closed_reason"] == reason


async def test_remind_later_on_a_finished_renewal_changes_nothing(conn, make_renewal) -> None:
    renewal_id = make_renewal(state="closed", closed_reason="sold")["id"]
    sent = await handle_inbound(renewal_id, tap("snooze:3d"), assistant=Stub())
    assert row(conn, renewal_id)["snooze_until"] is None
    assert "closed" in texts(sent)


# ------------------------------------------------------------------ change cover


async def to_prices(renewal_id: int, stub: Stub) -> list[dict]:
    send_reminder(renewal_id, "operator")
    return await handle_inbound(renewal_id, tap("see_options"), assistant=stub)


async def test_the_prices_card_offers_the_two_rows(conn, make_renewal) -> None:
    renewal_id = make_renewal()["id"]
    prices = await to_prices(renewal_id, Stub())
    ids = controls(prices)
    assert "change_cover" in ids and "help_me_choose" in ids


async def test_change_cover_shows_the_two_buttons(conn, make_renewal) -> None:
    # RR-14 (FR-15): Change cover is now the full cover card (tests/test_rr14_cover_taps.py); the first
    # build's two buttons still answer from old cards.
    renewal_id = make_renewal()["id"]
    stub = Stub()
    await to_prices(renewal_id, stub)
    sent = await handle_inbound(renewal_id, tap("change_cover"), assistant=stub)
    assert len(sent) == 1 and sent[0]["kind"] == "list"
    assert "cover:drop:zero_dep" in controls(sent) and "cover:tp_only" in controls(sent)
    assert [(item.id, item.title) for item in cards_more.cover_choice_card()[0].buttons] == [
        ("cover:no_zero_dep", "Without zero dep"),
        ("cover:same", "Keep as is"),
    ]
    assert row(conn, renewal_id)["state"] == "quotes_shown"


async def test_without_zero_dep_reprices_and_states_the_engine_difference(conn, make_renewal) -> None:
    renewal_id = make_renewal()["id"]
    stub = Stub()
    before = await to_prices(renewal_id, stub)
    offer_card(renewal_id, "cover:no_zero_dep", "cover:same", kind="buttons")  # the earlier cover card (RR-102, RR-14)
    sent = await handle_inbound(renewal_id, tap("cover:no_zero_dep"), assistant=stub)

    standard = store.current_quote_set(conn, renewal_id)
    reduced = store.current_quote_set(conn, renewal_id, addons=["roadside_assistance"])
    assert reduced.id != standard.id
    code = "HDFC_ERGO"
    old = next(q for q in standard.quotes if q.insurer_code == code).premium.total
    new = next(q for q in reduced.quotes if q.insurer_code == code).premium.total
    assert new < old

    # Every premium shown is lower than the same insurer's premium with zero dep.
    shown_codes = [item[len("choose:q-"):].split("-", 1)[1] for item in controls(sent) if item.startswith("choose:")]
    assert shown_codes
    for insurer_code in shown_codes:
        assert next(q for q in reduced.quotes if q.insurer_code == insurer_code).premium.total < \
            next(q for q in standard.quotes if q.insurer_code == insurer_code).premium.total
    assert all(f"choose:q-{reduced.id}-" in item for item in controls(sent) if item.startswith("choose:"))

    text = texts(sent)
    from app.channel.templates import rupees

    assert f"costs {rupees(old - new)} less" in text and f"{rupees(new)} instead of {rupees(old)}" in text
    assert "zero depreciation" in text
    # Same state, no insurer chosen, one more card.
    after = row(conn, renewal_id)
    assert after["state"] == "quotes_shown" and after["chosen_quote_id"] is None
    assert stub.calls == 0
    assert len(before) == 1 and len(sent) == 1


async def test_a_new_choose_tap_is_needed_either_way(conn, make_renewal) -> None:
    renewal_id = make_renewal()["id"]
    stub = Stub()
    prices = await to_prices(renewal_id, stub)
    await handle_inbound(renewal_id, tap(choose_id(prices, "SBI_GENERAL")), assistant=stub)
    assert row(conn, renewal_id)["state"] == "insurer_chosen"

    # RR-102: no card offers the cover rows next to the summary; a stored cover card keeps the handler's
    # clearing of the choice covered.
    offer_card(renewal_id, "cover:no_zero_dep", "cover:same", kind="buttons")
    reduced = await handle_inbound(renewal_id, tap("cover:no_zero_dep"), assistant=stub)
    after = row(conn, renewal_id)
    assert after["state"] == "quotes_shown" and after["chosen_quote_id"] is None

    chosen = await handle_inbound(renewal_id, tap(choose_id(reduced, "SBI_GENERAL")), assistant=stub)
    assert row(conn, renewal_id)["state"] == "insurer_chosen"
    assert "You chose SBI General" in texts(chosen)

    # 'Keep as is' goes back to the standard card and clears the choice again.
    offer_card(renewal_id, "cover:no_zero_dep", "cover:same", kind="buttons")
    standard = await handle_inbound(renewal_id, tap("cover:same"), assistant=stub)
    after = row(conn, renewal_id)
    assert after["state"] == "quotes_shown" and after["chosen_quote_id"] is None
    assert "same cover as today" in texts(standard).lower() or "Same cover as today" in texts(standard)
    assert "instead of" not in texts(standard)


async def test_keep_as_is_shows_the_standard_card(conn, make_renewal) -> None:
    renewal_id = make_renewal()["id"]
    stub = Stub()
    first = await to_prices(renewal_id, stub)
    offer_card(renewal_id, "cover:no_zero_dep", "cover:same", kind="buttons")  # the earlier cover card (RR-102, RR-14)
    again = await handle_inbound(renewal_id, tap("cover:same"), assistant=stub)
    assert texts(again) == texts(first)
    assert row(conn, renewal_id)["state"] == "quotes_shown"


async def test_no_zero_dep_on_the_policy_says_nothing_to_change_and_offers_a_person(conn, make_renewal) -> None:
    renewal_id = make_renewal(policy={"addons": ["roadside_assistance"]})["id"]
    stub = Stub()
    await to_prices(renewal_id, stub)
    cover = await handle_inbound(renewal_id, tap("change_cover"), assistant=stub)  # RR-14: zero dep can be added
    assert "cover:add:zero_dep" in controls(cover) and "talk_to_person" in controls(cover)
    for tap_id in ("cover:no_zero_dep",):
        offer_card(renewal_id, "cover:no_zero_dep", "cover:same", kind="buttons")  # an older cover card (RR-102)
        sent = await handle_inbound(renewal_id, tap(tap_id), assistant=stub)
        assert "nothing to change" in texts(sent)
        assert "talk_to_person" in controls(sent)
        assert row(conn, renewal_id)["state"] == "quotes_shown"


async def test_change_cover_is_refused_while_a_payment_link_is_open(conn, make_renewal) -> None:
    renewal_id = make_renewal()["id"]
    stub = Stub()
    prices = await to_prices(renewal_id, stub)
    await handle_inbound(renewal_id, tap(choose_id(prices, "SBI_GENERAL")), assistant=stub)
    await handle_inbound(renewal_id, tap("confirm_pay"), assistant=stub)
    assert row(conn, renewal_id)["state"] == "payment_pending"
    sent = await handle_inbound(renewal_id, tap("cover:no_zero_dep"), assistant=stub)
    assert "already open" in texts(sent)
    assert row(conn, renewal_id)["state"] == "payment_pending"


# ------------------------------------------------------------------ help me choose


async def test_help_me_choose_is_one_fixed_card_with_no_pick(conn, make_renewal) -> None:
    renewal_id = make_renewal()["id"]
    stub = Stub()
    await to_prices(renewal_id, stub)
    before = row(conn, renewal_id)
    sent = await handle_inbound(renewal_id, tap("help_me_choose"), assistant=stub)
    after = row(conn, renewal_id)

    assert len(sent) == 1 and stub.calls == 0
    text = sent[0]["body"]["text"]
    quote_set = store.current_quote_set(conn, renewal_id)
    cheapest = min(quote_set.quotes, key=lambda q: (q.premium.total, q.insurer_code))
    from app.channel.templates import rupees

    assert f"Lowest premium: {cheapest.insurer_name}, {rupees(cheapest.premium.total)}" in text
    assert "Cashless at Demo Motors Dwarka (sample dealer)'s workshop" in text
    assert "Highest share of claims paid" in text and "sample figure" in text
    assert "Your current insurer: HDFC ERGO" in text
    assert text.rstrip().endswith("The choice is yours.")
    assert WORDS_NOT_ALLOWED.search(text) is None
    assert "?" not in text
    assert [key for key in before if before[key] != after[key]] == []
    assert not any(item.startswith("choose:") for item in controls(sent))


async def test_help_me_choose_uses_the_prices_the_owner_is_looking_at(conn, make_renewal) -> None:
    renewal_id = make_renewal()["id"]
    stub = Stub()
    await to_prices(renewal_id, stub)
    offer_card(renewal_id, "cover:no_zero_dep", "cover:same", kind="buttons")  # the earlier cover card (RR-102, RR-14)
    reduced = await handle_inbound(renewal_id, tap("cover:no_zero_dep"), assistant=stub)
    sent = await handle_inbound(renewal_id, tap("help_me_choose"), assistant=stub)
    set_id = re.search(r"choose:q-(\d+)-", controls(reduced)[0]).group(1)
    quote_set = store.get_quote_set(conn, int(set_id))
    cheapest = min(quote_set.quotes, key=lambda q: (q.premium.total, q.insurer_code))
    from app.channel.templates import rupees

    assert rupees(cheapest.premium.total) in sent[0]["body"]["text"]


# ------------------------------------------------------------------ the claim teaser


async def test_report_claim_is_the_one_teaser_and_one_control(conn, make_renewal) -> None:
    from app.engine.conversation import handle_payment_event
    from app.payments import get_provider

    renewal_id = make_renewal()["id"]
    stub = Stub()
    prices = await to_prices(renewal_id, stub)
    await handle_inbound(renewal_id, tap(choose_id(prices, "SBI_GENERAL")), assistant=stub)
    await handle_inbound(renewal_id, tap("confirm_pay"), assistant=stub)
    payment = dict(conn.execute("SELECT * FROM payments WHERE renewal_id = ?", (renewal_id,)).fetchone())
    provider = get_provider()
    headers, raw = provider.build_event(payment, "paid")
    await handle_payment_event(provider.verify_callback(headers, raw))
    assert row(conn, renewal_id)["state"] == "issued"

    sent = await handle_inbound(renewal_id, tap("report_claim"), assistant=stub)
    assert len(sent) == 1
    assert "planned for the next phase and is not live in this demo" in sent[0]["body"]["text"]
    assert controls(sent) == []
    assert row(conn, renewal_id)["state"] == "issued"

    # Across every message of the renewal, and every card of the other paths, one control only.
    every = [outbound.message_dict(item) for item in conn.execute(
        "SELECT * FROM messages WHERE renewal_id = ? AND direction = 'out' ORDER BY id", (renewal_id,))]
    assert controls(every).count("report_claim") == 1
    built = [
        *cards_more.remind_later_card(), *cards_more.cover_choice_card(), *cards_more.nothing_to_change_card(),
        cards_more.claim_teaser(),
    ]
    assert sum(1 for message in built for button in message.buttons if button.id == "report_claim") == 0
    assert sum(1 for message in built for entry in message.rows if entry.id == "report_claim") == 0
    for lang in ("en", "hinglish"):
        assert "report_claim" not in json.dumps([m.model_dump(mode="json") for m in cards_more.cover_choice_card(lang)])


# ------------------------------------------------------------------ Hinglish


def test_the_hinglish_table_covers_every_english_key_and_keeps_placeholders() -> None:
    assert cards.language_of({"language": "hinglish"}) == "hinglish"
    assert tuple(cards_more.missing_keys("hinglish")) == cards_more.KEPT_IN_ENGLISH
    english = cards.STRINGS["en"]
    for key, line in cards.STRINGS["hinglish"].items():
        assert key in english, key
        assert set(re.findall(r"\{(\w+)\}", line)) == set(re.findall(r"\{(\w+)\}", english[key])), key


def test_a_missing_key_falls_back_to_english(monkeypatch) -> None:
    monkeypatch.setitem(cards.STRINGS, "hinglish", {k: v for k, v in cards.STRINGS["hinglish"].items() if k != "line.expired"})
    assert cards.text_for("line.expired", "hinglish") == cards.STRINGS["en"]["line.expired"]


def test_hinglish_titles_fit_the_channel_limits() -> None:
    for key, line in cards.STRINGS["hinglish"].items():
        if key.startswith("button.") or key in ("list.button", "list.remind_button"):
            assert len(line) <= 20, key
        if key.startswith("row.") and key != "row.choose":
            assert len(line.format(count=10)) <= 24, key


async def test_cards_follow_the_language_of_each_inbound_text(conn, make_renewal) -> None:
    renewal_id = make_renewal()["id"]
    stub = Stub()
    send_reminder(renewal_id, "operator")
    await handle_inbound(renewal_id, say("premium itna zyada kyun hai is baar? aur zero dep kya hota hai?"), assistant=stub)
    assert row(conn, renewal_id)["language"] == "hinglish"

    prices = await handle_inbound(renewal_id, tap("see_options"), assistant=stub)
    hinglish_text = texts(prices)
    assert "Mere record mein yeh hai" in hinglish_text and "salah nahi" in hinglish_text
    assert "Cover badlein" in [item["title"] for item in prices[-1]["body"]["rows"]]

    await handle_inbound(renewal_id, tap("remind_later"), assistant=stub)  # RR-102: the row is on that list
    snooze = await handle_inbound(renewal_id, tap("snooze:3d"), assistant=stub)
    assert "yaad dilaungi" in texts(snooze)
    offer_card(renewal_id, "report_claim", kind="buttons")  # the policy message's button (RR-102)
    claim = await handle_inbound(renewal_id, tap("report_claim"), assistant=stub)
    assert "agle phase" in texts(claim)

    await handle_inbound(renewal_id, say("ok show me all insurers"), assistant=stub)
    assert row(conn, renewal_id)["language"] == "en"
    offer_card(renewal_id, "see_options", "remind_later", "not_my_car", kind="buttons")  # a later reminder (RR-102)
    again = await handle_inbound(renewal_id, tap("see_options"), assistant=stub)
    assert "Here is what I have on record" in texts(again)
    assert "Change cover" in [item["title"] for item in again[-1]["body"]["rows"]]


async def test_hinglish_for_the_other_paths_and_the_core_cards(conn, make_renewal) -> None:
    renewal_id = make_renewal(language="hinglish")["id"]
    stub = Stub()
    send_reminder(renewal_id, "operator")
    await handle_inbound(renewal_id, tap("see_options"), assistant=stub)
    cover = await handle_inbound(renewal_id, tap("change_cover"), assistant=stub)
    # RR-14 (FR-15): the live Change cover card is the full cover card, in Hinglish.
    assert [item["title"] for item in cover[-1]["body"]["rows"]][:2] == ["Zero dep hatayein", "Roadside help hatayein"]
    assert cover[-1]["body"]["list_button"] == "Cover badlein" and "ke saath" in texts(cover)
    offer_card(renewal_id, "cover:no_zero_dep", "cover:same", kind="buttons")  # the earlier cover card (RR-102, RR-14)
    reduced = await handle_inbound(renewal_id, tap("cover:no_zero_dep"), assistant=stub)
    assert "sasta hai" in texts(reduced)
    helped = await handle_inbound(renewal_id, tap("help_me_choose"), assistant=stub)
    assert helped[0]["body"]["text"].rstrip().endswith("Faisla aapka hai.")
    assert WORDS_NOT_ALLOWED.search(helped[0]["body"]["text"]) is None
    await handle_inbound(renewal_id, tap("see_options"), assistant=stub)  # RR-102: back to the prices card
    compared = await handle_inbound(renewal_id, tap("compare"), assistant=stub)
    assert "Sabhi" in texts(compared)
    every = await handle_inbound(renewal_id, tap("see_all"), assistant=stub)
    assert "Same cover ke liye" in texts(every)
    chosen = await handle_inbound(renewal_id, tap(choose_id(every, "SBI_GENERAL")), assistant=stub)
    assert "Aapne SBI General chuna hai" in texts(chosen)
    link = await handle_inbound(renewal_id, tap("confirm_pay"), assistant=stub)
    assert "payment link" in texts(link) and link[0]["kind"] == "link_button"
    stopped = await handle_inbound(renewal_id, tap("stop_reminders"), assistant=stub)
    assert texts(stopped).startswith("Done. You will not get renewal messages") and len(stopped) == 1


def test_every_card_builder_output_passes_the_limits_in_both_languages() -> None:
    for lang in ("en", "hinglish"):
        for message in [
            *cards_more.remind_later_card(lang), *cards_more.cover_choice_card(lang),
            *cards_more.nothing_to_change_card(lang), cards_more.claim_teaser(lang),
        ]:
            assert isinstance(message, OutboundMessage)
            validate(message)
