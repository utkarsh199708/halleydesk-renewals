"""RR-13 (FR-14): re-pricing when a price hold ends. Every test holds the product clock.

The hold is 7 days (RENEWALS_QUOTE_VALID_HOURS). When it has ended, the owner gets today's prices
from the chat with the button the fixed line names (View policy details), and also from Compare and
See all on an old card. Code re-runs the quote set through the standard pricing path into a NEW quote
set with a new hold; the expired set is never reused or changed. A tap on a row of the expired set, or
on a row that was never offered, changes nothing. The prices card says what the earlier price was and
what it is today.

While a payment link is open, the move back to the prices is the state-table row
``("payment_pending", "reprice") -> "quotes_shown"`` in app/engine/state.py. It reverses PRD review
decision 11 and waits for the founder's yes, so it is not on this branch: the tests pin today's answer
(a person) and prove the engine side with the row patched in for the test only.
"""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any

import pytest

from app import audit, clock
from app.channel.limits import validate
from app.engine import cards, reprice, state
from app.engine import send as outbound
from app.engine.conversation import handle_inbound
from app.engine.reminders import send_reminder
from app.interfaces import ChannelLimitError
from app.models import AssistantReply, InboundMessage, OutboundMessage
from app.quotes import catalog, compare, store

FIXED_LINE = "That price is no longer held. Tap View policy details for today's prices."
HOLD = timedelta(hours=168)


# ------------------------------------------------------------------ helpers


class StubAssistant:
    def __init__(self, show_options: bool = False) -> None:
        self.calls: list[Any] = []
        self.show_options = show_options

    async def reply(self, ctx: Any) -> AssistantReply:
        self.calls.append(ctx)
        return AssistantReply(text="Here is what I can tell you.", answered_by="simulated", show_options=self.show_options)


def tap(tap_id: str) -> InboundMessage:
    return InboundMessage(kind="list" if tap_id.startswith("choose:") else "button", id=tap_id, text="")


def row(conn, renewal_id: int) -> dict:
    return dict(conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal_id,)).fetchone())


def quote_set_rows(conn, renewal_id: int) -> list[dict]:
    return [dict(item) for item in conn.execute("SELECT * FROM quote_sets WHERE renewal_id = ? ORDER BY id", (renewal_id,))]


def count(conn, table: str) -> int:
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def out_messages(conn, renewal_id: int) -> list[dict]:
    rows = conn.execute("SELECT * FROM messages WHERE renewal_id = ? AND direction = 'out' ORDER BY id", (renewal_id,))
    return [outbound.message_dict(item) for item in rows]


def choose_id(messages: list[dict], insurer_code: str) -> str:
    for message in reversed(messages):
        for item in message["body"].get("rows", []):
            if item["id"].startswith("choose:") and item["id"].endswith(f"-{insurer_code}"):
                return item["id"]
    raise AssertionError(f"no Choose row for {insurer_code}")


def choose_ids(message: dict) -> list[str]:
    return [item["id"] for item in message["body"].get("rows", []) if item["id"].startswith("choose:")]


def set_of(tap_id: str) -> int:
    return int(tap_id.split(":", 1)[1].split("-")[1])


def premium(conn, quote_set_id: int, insurer_code: str) -> int:
    quote = store.get_quote(conn, f"q-{quote_set_id}-{insurer_code}")
    assert quote is not None
    return int(quote.premium.total)


def rupees(amount: int) -> str:
    from app.channel.templates import rupees as fmt

    return fmt(amount)


def actions(conn, renewal_id: int) -> list[str]:
    return [item["action"] for item in audit.list(conn, renewal_id)]


@pytest.fixture(autouse=True)
def every_card_passes_the_channel_limits(monkeypatch):
    real = outbound.get_channel()
    problems: list[str] = []

    class Checking:
        def send(self, conn, renewal_id, message: OutboundMessage):
            try:
                validate(message)
            except ChannelLimitError as error:
                problems.append(str(error))
            return real.send(conn, renewal_id, message)

    monkeypatch.setattr(outbound, "get_channel", lambda: Checking())
    yield
    assert problems == []


@pytest.fixture
def journey(conn, make_renewal):
    """``await journey("insurer_chosen")`` drives a new renewal to that state through the real engine."""

    async def drive(target: str = "quotes_shown", insurer: str = "SBI_GENERAL", **overrides: Any) -> dict:
        renewal = make_renewal(**overrides)
        renewal_id = renewal["id"]
        stub = StubAssistant()
        send_reminder(renewal_id, "operator")
        prices = await handle_inbound(renewal_id, tap("see_options"), assistant=stub)
        if target in ("insurer_chosen", "payment_pending"):
            await handle_inbound(renewal_id, tap(choose_id(prices, insurer)), assistant=stub)
        if target == "payment_pending":
            await handle_inbound(renewal_id, tap("confirm_pay"), assistant=stub)
        assert stub.calls == [] and row(conn, renewal_id)["state"] == target
        return row(conn, renewal_id)

    return drive


def first_set(conn, renewal_id: int) -> dict:
    return quote_set_rows(conn, renewal_id)[0]


def to_hold_end(conn, renewal_id: int, delta: timedelta = timedelta(0)) -> None:
    """Move the clock to the moment the first quote set's hold ends, plus ``delta``."""
    clock.set_fixed(clock.parse(first_set(conn, renewal_id)["valid_until"]) + delta)


def raise_price(monkeypatch, insurer_code: str, factor: float) -> None:
    """Change one insurer's price factor on the sample rate card, as a new rate card would."""
    real = catalog.insurers

    def changed() -> list[dict]:
        rows = real()
        for item in rows:
            if item["code"] == insurer_code:
                item["price_factor"] = item["price_factor"] * factor
        return rows

    monkeypatch.setattr(catalog, "insurers", changed)


@pytest.fixture
def restart_row(monkeypatch):
    """The state-table row the restart needs (a founder decision, not on this branch), patched in for one test."""
    monkeypatch.setitem(state.TABLE, ("payment_pending", reprice.REPRICE_EVENT), "quotes_shown")
    monkeypatch.setitem(state.ACTORS_FOR, reprice.REPRICE_EVENT, ("owner",))
    monkeypatch.setitem(state.AUDIT_FOR, reprice.REPRICE_EVENT, ("choice_cleared", ("payment_id",)))


# ------------------------------------------------------------------ the gate is the clock


def test_the_hold_ends_at_valid_until_exactly() -> None:
    now = clock.now()
    assert store.hold_ended(now) is True
    assert store.hold_ended(now - timedelta(seconds=1)) is True
    assert store.hold_ended(now + timedelta(seconds=1)) is False
    assert store.hold_ended(clock.iso(now)) is True  # stored text reads the same
    assert store.hold_ended(None) is False


async def test_one_second_before_the_end_the_held_prices_are_shown_again(conn, journey) -> None:
    renewal = await journey("quotes_shown")
    to_hold_end(conn, renewal["id"], -timedelta(seconds=1))
    (card,) = await handle_inbound(renewal["id"], tap("see_options"), assistant=StubAssistant())
    assert count(conn, "quote_sets") == 1
    assert {set_of(item) for item in choose_ids(card)} == {first_set(conn, renewal["id"])["id"]}
    assert "priced" not in card["body"]["text"]


async def test_at_the_end_of_the_hold_view_policy_details_makes_a_new_quote_set(conn, journey) -> None:
    renewal = await journey("quotes_shown")
    old = first_set(conn, renewal["id"])
    to_hold_end(conn, renewal["id"])
    (card,) = await handle_inbound(renewal["id"], tap("see_options"), assistant=StubAssistant())

    sets = quote_set_rows(conn, renewal["id"])
    assert len(sets) == 2 and sets[0] == old  # the expired set is kept as it was, byte for byte
    new = sets[1]
    assert clock.parse(new["valid_until"]) == clock.now() + HOLD  # a new hold of 7 days from now
    assert json.loads(new["inputs"])["repriced_from"] == old["id"]
    assert {set_of(item) for item in choose_ids(card)} == {new["id"]}

    text = card["body"]["text"]
    assert f"The prices held until {cards.hold_text(old['valid_until'])} have ended" in text
    assert f"held until {cards.hold_text(new['valid_until'])}" in text
    current = premium(conn, new["id"], "HDFC_ERGO")
    assert f"HDFC ERGO, your current insurer, is {rupees(current)} today, the same as before." in text

    shown = [item for item in audit.list(conn, renewal["id"], action="quotes_shown")]
    assert shown[-1]["detail"] == {
        "quote_set_id": new["id"], "via": "tap", "repriced_from": old["id"], "reason": "price_hold_ended",
    }
    assert row(conn, renewal["id"])["state"] == "quotes_shown"


async def test_a_double_tap_makes_one_new_quote_set(conn, journey) -> None:
    renewal = await journey("quotes_shown")
    to_hold_end(conn, renewal["id"], timedelta(days=1))
    (first,) = await handle_inbound(renewal["id"], tap("see_options"), assistant=StubAssistant())
    (second,) = await handle_inbound(renewal["id"], tap("see_options"), assistant=StubAssistant())
    assert count(conn, "quote_sets") == 2
    assert choose_ids(first) == choose_ids(second)
    assert "have ended" in first["body"]["text"] and "have ended" not in second["body"]["text"]
    repriced = [item for item in audit.list(conn, renewal["id"], action="quotes_shown") if "repriced_from" in item["detail"]]
    assert len(repriced) == 1


async def test_a_tap_on_an_old_row_after_repricing_changes_nothing(conn, journey) -> None:
    renewal = await journey("quotes_shown")
    old_card = out_messages(conn, renewal["id"])
    old_row = choose_id(old_card, "SBI_GENERAL")
    to_hold_end(conn, renewal["id"])
    (card,) = await handle_inbound(renewal["id"], tap("see_options"), assistant=StubAssistant())
    new_row = next(item for item in choose_ids(card) if item.endswith("-SBI_GENERAL"))
    assert new_row != old_row

    before = row(conn, renewal["id"])
    (reply,) = await handle_inbound(renewal["id"], tap(old_row), assistant=StubAssistant())
    assert reply["body"]["text"] == FIXED_LINE
    assert [button["id"] for button in reply["body"]["buttons"]] == ["see_options"]
    after = row(conn, renewal["id"])
    assert after["state"] == "quotes_shown" and after["chosen_quote_id"] is None
    assert {key for key in before if before[key] != after[key]} <= {"window_expires_at"}

    await handle_inbound(renewal["id"], tap(new_row), assistant=StubAssistant())
    assert row(conn, renewal["id"])["chosen_quote_id"] == new_row.split(":", 1)[1]
    assert row(conn, renewal["id"])["state"] == "insurer_chosen"


async def test_a_row_of_the_new_set_that_was_never_offered_chooses_nothing(conn, journey) -> None:
    renewal = await journey("quotes_shown")
    to_hold_end(conn, renewal["id"])
    (card,) = await handle_inbound(renewal["id"], tap("see_options"), assistant=StubAssistant())
    new_id = set_of(choose_ids(card)[0])
    offered = {item.rsplit("-", 1)[1] for item in choose_ids(card)}
    hidden = next(item["code"] for item in catalog.insurers() if item["code"] not in offered)
    assert store.get_quote(conn, f"q-{new_id}-{hidden}") is not None  # stored, but not on any card

    (reply,) = await handle_inbound(renewal["id"], tap(f"choose:q-{new_id}-{hidden}"), assistant=StubAssistant())
    assert "not available" in reply["body"]["text"]
    assert row(conn, renewal["id"])["state"] == "quotes_shown" and row(conn, renewal["id"])["chosen_quote_id"] is None


async def test_a_changed_price_is_shown_with_the_old_and_the_new_figure(conn, journey, monkeypatch) -> None:
    renewal = await journey("insurer_chosen", insurer="SBI_GENERAL")
    old = first_set(conn, renewal["id"])
    was = premium(conn, old["id"], "SBI_GENERAL")
    to_hold_end(conn, renewal["id"], timedelta(hours=2))

    # Confirm on the summary of the expired price: the fixed line, and no payment.
    (reply,) = await handle_inbound(renewal["id"], tap("confirm_pay"), assistant=StubAssistant())
    assert reply["body"]["text"] == FIXED_LINE and count(conn, "payments") == 0

    raise_price(monkeypatch, "SBI_GENERAL", 1.03)  # still one of the three lowest
    (card,) = await handle_inbound(renewal["id"], tap("see_options"), assistant=StubAssistant())
    new = quote_set_rows(conn, renewal["id"])[-1]
    now = premium(conn, new["id"], "SBI_GENERAL")
    assert now > was
    text = card["body"]["text"]
    assert f"SBI General, your earlier choice, was {rupees(was)} and is {rupees(now)} today: {rupees(now - was)} more." in text
    assert row(conn, renewal["id"])["state"] == "quotes_shown" and row(conn, renewal["id"])["chosen_quote_id"] is None

    # The new price is chosen with a new tap, and the payment is for the new figure and the new hold.
    await handle_inbound(renewal["id"], tap(choose_id([card], "SBI_GENERAL")), assistant=StubAssistant())
    await handle_inbound(renewal["id"], tap("confirm_pay"), assistant=StubAssistant())
    payment = dict(conn.execute("SELECT * FROM payments WHERE renewal_id = ?", (renewal["id"],)).fetchone())
    assert payment["quote_set_id"] == new["id"] and payment["amount"] == now
    assert payment["link_expires_at"] == new["valid_until"]


async def test_a_lower_price_says_how_much_less(conn, journey, monkeypatch) -> None:
    renewal = await journey("insurer_chosen", insurer="SBI_GENERAL")
    was = premium(conn, first_set(conn, renewal["id"])["id"], "SBI_GENERAL")
    to_hold_end(conn, renewal["id"])
    raise_price(monkeypatch, "SBI_GENERAL", 0.9)
    (card,) = await handle_inbound(renewal["id"], tap("change"), assistant=StubAssistant())
    now = premium(conn, quote_set_rows(conn, renewal["id"])[-1]["id"], "SBI_GENERAL")
    assert f"was {rupees(was)} and is {rupees(now)} today: {rupees(was - now)} less." in card["body"]["text"]


async def test_compare_and_see_all_on_an_old_card_give_todays_prices_first(conn, journey) -> None:
    for tap_id in ("compare", "see_all"):
        renewal = await journey("quotes_shown", customer={"customer_id": f"V2-CUS-{tap_id[:3].upper()}"})
        old = first_set(conn, renewal["id"])
        to_hold_end(conn, renewal["id"])
        (card,) = await handle_inbound(renewal["id"], tap(tap_id), assistant=StubAssistant())
        assert "have ended" in card["body"]["text"], tap_id
        new = quote_set_rows(conn, renewal["id"])[-1]
        assert new["id"] != old["id"] and {set_of(item) for item in choose_ids(card)} == {new["id"]}
        clock.set_fixed(clock.parse(old["created_at"]))  # the next renewal starts at the same moment


async def test_the_assistant_asking_for_the_card_after_the_hold_gets_the_same_rule(conn, journey) -> None:
    renewal = await journey("quotes_shown")
    to_hold_end(conn, renewal["id"])
    stub = StubAssistant(show_options=True)
    replies = await handle_inbound(renewal["id"], InboundMessage(kind="text", text="show me the prices"), assistant=stub)
    assert len(stub.calls) == 1
    assert "have ended" in replies[-1]["body"]["text"]
    assert count(conn, "quote_sets") == 2
    detail = audit.list(conn, renewal["id"], action="quotes_shown")[-1]["detail"]
    assert detail["via"] == "assistant" and detail["reason"] == "price_hold_ended"
    assert row(conn, renewal["id"])["state"] == "quotes_shown"


async def test_a_policy_that_lapsed_during_the_hold_gets_rescue_prices_while_ncb_keepable(conn, journey) -> None:
    """RR-169: if the policy lapses during the hold but NCB is still keepable, re-price (do not hand off)."""
    expiry = (clock.today() + timedelta(days=5)).isoformat()
    renewal = await journey("quotes_shown", policy={"expiry_date": expiry})
    to_hold_end(conn, renewal["id"])
    await handle_inbound(renewal["id"], tap("see_options"), assistant=StubAssistant())
    assert count(conn, "quote_sets") == 2  # new set from reprice
    assert row(conn, renewal["id"])["handled_by"] != "operator"


def test_the_ended_hold_is_read_from_the_last_card(conn, make_renewal) -> None:
    renewal = make_renewal(state="engaged")
    assert reprice.ended_hold(conn, renewal["id"]) is None  # no prices yet: nothing to re-price


# ------------------------------------------------------------------ a payment link of an ended hold


async def test_without_the_state_row_an_expired_payment_link_points_to_a_person(conn, journey) -> None:
    """Without the state-table row the engine changes nothing and says what PRD 4.9 says: a person."""
    renewal = await journey("payment_pending")
    to_hold_end(conn, renewal["id"])
    assert reprice.restart_after_payment_allowed() is False
    before = row(conn, renewal["id"])
    (reply,) = await handle_inbound(renewal["id"], tap("see_options"), assistant=StubAssistant())
    assert "has expired, and that price is no longer held" in reply["body"]["text"]
    assert [button["id"] for button in reply["body"]["buttons"]] == ["talk_to_person"]
    assert row(conn, renewal["id"])["state"] == "payment_pending" == before["state"]
    assert count(conn, "quote_sets") == 1


async def test_with_the_state_row_an_expired_link_restarts_at_todays_prices(conn, journey, client, restart_row, monkeypatch) -> None:
    renewal = await journey("payment_pending", insurer="SBI_GENERAL")
    old_payment = dict(conn.execute("SELECT * FROM payments WHERE renewal_id = ?", (renewal["id"],)).fetchone())
    old_link = out_messages(conn, renewal["id"])[-1]["body"]["link_url"]
    token = old_link.rsplit("/", 1)[1]

    # Still held: the link is open and View policy details cannot restart anything.
    (reply,) = await handle_inbound(renewal["id"], tap("see_options"), assistant=StubAssistant())
    assert "already open" in reply["body"]["text"] and count(conn, "quote_sets") == 1

    to_hold_end(conn, renewal["id"])
    (reply,) = await handle_inbound(renewal["id"], tap("compare"), assistant=StubAssistant())
    assert reply["body"]["text"].endswith("Tap View policy details for today's prices.")
    assert [button["id"] for button in reply["body"]["buttons"]] == ["see_options", "talk_to_person"]
    assert row(conn, renewal["id"])["state"] == "payment_pending" and count(conn, "quote_sets") == 1

    raise_price(monkeypatch, "SBI_GENERAL", 1.03)
    (card,) = await handle_inbound(renewal["id"], tap("see_options"), assistant=StubAssistant())
    after = row(conn, renewal["id"])
    assert after["state"] == "quotes_shown" and after["chosen_quote_id"] is None
    new = quote_set_rows(conn, renewal["id"])[-1]
    now = premium(conn, new["id"], "SBI_GENERAL")
    assert (
        f"The payment link for {rupees(old_payment['amount'])} to SBI General has expired. "
        f"SBI General is {rupees(now)} today: {rupees(now - old_payment['amount'])} more."
    ) in card["body"]["text"]
    cancelled = audit.list(conn, renewal["id"], action="payment_link_cancelled")[-1]["detail"]
    assert cancelled == {"payment_id": old_payment["id"], "amount": old_payment["amount"], "reason": "price_hold_ended"}
    assert "choice_cleared" in actions(conn, renewal["id"])
    # The old payment row is left as it was: never reused, never marked paid.
    assert dict(conn.execute("SELECT * FROM payments WHERE id = ?", (old_payment["id"],)).fetchone()) == old_payment

    # The old link stays refused, before and after a new payment exists.
    assert client.get(f"/pay/{token}").status_code == 410
    await handle_inbound(renewal["id"], tap(choose_id([card], "SBI_GENERAL")), assistant=StubAssistant())
    await handle_inbound(renewal["id"], tap("confirm_pay"), assistant=StubAssistant())
    payments = [dict(item) for item in conn.execute("SELECT * FROM payments WHERE renewal_id = ? ORDER BY id", (renewal["id"],))]
    assert len(payments) == 2 and payments[1]["amount"] == now and payments[1]["quote_set_id"] == new["id"]
    old_page = client.get(f"/pay/{token}")
    assert old_page.status_code == 410 and "This payment link has expired" in old_page.text
    submit = client.post(f"/pay/{token}/submit", content="outcome=paid", headers={"content-type": "application/x-www-form-urlencoded"})
    assert submit.status_code == 410
    assert conn.execute("SELECT status FROM payments WHERE id = ?", (old_payment["id"],)).fetchone()[0] == "pending"
    new_token = out_messages(conn, renewal["id"])[-1]["body"]["link_url"].rsplit("/", 1)[1]
    assert client.get(f"/pay/{new_token}").status_code == 200


async def test_with_the_state_row_a_double_tap_restarts_once(conn, journey, restart_row) -> None:
    renewal = await journey("payment_pending")
    to_hold_end(conn, renewal["id"])
    await handle_inbound(renewal["id"], tap("see_options"), assistant=StubAssistant())
    await handle_inbound(renewal["id"], tap("see_options"), assistant=StubAssistant())
    assert count(conn, "quote_sets") == 2
    assert actions(conn, renewal["id"]).count("payment_link_cancelled") == 1
    assert row(conn, renewal["id"])["state"] == "quotes_shown"


def test_the_reprice_event_is_not_in_the_state_table_of_this_branch() -> None:
    """The founder decision for app/engine/state.py; until it is made, the restart stays dormant."""
    assert reprice.REPRICE_EVENT == "reprice"
    assert state.can("payment_pending", reprice.REPRICE_EVENT) is False


async def test_the_assistant_hook_only_offers_the_fixed_line_once_a_hold_has_ended(conn, journey) -> None:
    """``reprice.offer`` is what a later assistant tool would call: it re-prices nothing and chooses nothing."""
    renewal = await journey("quotes_shown")
    sent = len(out_messages(conn, renewal["id"]))
    assert reprice.offer(conn, renewal["id"]) is False  # still held: nothing to offer
    assert len(out_messages(conn, renewal["id"])) == sent

    to_hold_end(conn, renewal["id"])
    conn.execute("UPDATE renewals SET window_expires_at = ? WHERE id = ?", (clock.iso(clock.now() + timedelta(hours=1)), renewal["id"]))
    assert reprice.offer(conn, renewal["id"]) is True
    line = out_messages(conn, renewal["id"])[-1]
    assert line["body"]["text"] == FIXED_LINE and [b["id"] for b in line["body"]["buttons"]] == ["see_options"]
    assert count(conn, "quote_sets") == 1 and row(conn, renewal["id"])["state"] == "quotes_shown"


async def test_the_assistant_hook_stays_quiet_on_an_expired_payment_without_the_state_row(conn, journey, monkeypatch) -> None:
    renewal = await journey("payment_pending")
    to_hold_end(conn, renewal["id"])
    conn.execute("UPDATE renewals SET window_expires_at = ? WHERE id = ?", (clock.iso(clock.now() + timedelta(hours=1)), renewal["id"]))
    assert reprice.ended_hold(conn, renewal["id"]) is not None
    assert reprice.offer(conn, renewal["id"]) is False
    monkeypatch.setitem(state.TABLE, ("payment_pending", reprice.REPRICE_EVENT), "quotes_shown")
    assert reprice.offer(conn, renewal["id"]) is True  # with the row: the fixed line with View policy details


# ------------------------------------------------------------------ orchestrator answers: extra row, status push, late payment


def statuses(conn, renewal_id: int) -> list[dict]:
    rows = conn.execute("SELECT payload FROM v2_outbox WHERE renewal_id = ? AND kind = 'status' ORDER BY id", (renewal_id,))
    return [json.loads(item["payload"]) for item in rows]


async def test_an_earlier_choice_that_left_the_top_four_gets_its_own_row(conn, journey, monkeypatch) -> None:
    renewal = await journey("insurer_chosen", insurer="SBI_GENERAL")
    to_hold_end(conn, renewal["id"])
    raise_price(monkeypatch, "SBI_GENERAL", 1.10)  # no longer one of the three lowest
    (card,) = await handle_inbound(renewal["id"], tap("see_options"), assistant=StubAssistant())
    new = quote_set_rows(conn, renewal["id"])[-1]
    standard = compare.shortlist(store.get_quote_set(conn, new["id"]), "HDFC_ERGO")
    assert all(quote.insurer_code != "SBI_GENERAL" for quote in standard)

    rows = choose_ids(card)
    assert rows == [f"choose:{quote.quote_id}" for quote in standard] + [f"choose:q-{new['id']}-SBI_GENERAL"]
    text = card["body"]["text"]
    assert (
        "I am showing 5 of 10 insurers by a fixed rule: your current insurer, then the three lowest premiums, "
        "and SBI General, your earlier choice."
    ) in text
    assert "because you named it" not in text

    await handle_inbound(renewal["id"], tap(rows[-1]), assistant=StubAssistant())
    assert row(conn, renewal["id"])["chosen_quote_id"] == f"q-{new['id']}-SBI_GENERAL"


async def test_an_earlier_choice_still_in_the_top_four_gets_no_extra_row(conn, journey) -> None:
    renewal = await journey("insurer_chosen", insurer="SBI_GENERAL")
    to_hold_end(conn, renewal["id"])
    (card,) = await handle_inbound(renewal["id"], tap("see_options"), assistant=StubAssistant())
    assert len(choose_ids(card)) == 4 and "your earlier choice." not in card["body"]["text"]


async def test_a_restart_from_an_expired_payment_tells_the_platform(conn, journey, restart_row) -> None:
    renewal = await journey("payment_pending")
    to_hold_end(conn, renewal["id"])
    before = len(statuses(conn, renewal["id"]))
    await handle_inbound(renewal["id"], tap("see_options"), assistant=StubAssistant())
    new = quote_set_rows(conn, renewal["id"])[-1]
    pushed = statuses(conn, renewal["id"])[before:]
    assert [item["event"] for item in pushed] == ["quote_viewed"]
    assert row(conn, renewal["id"])["state"] == "quotes_shown"
    old = quote_set_rows(conn, renewal["id"])[0]
    assert pushed[0]["detail"] == {"quote_set_id": new["id"], "repriced_from": old["id"], "reason": "price_hold_ended"}


async def test_a_repricing_before_payment_pushes_no_status(conn, journey) -> None:
    renewal = await journey("quotes_shown")
    to_hold_end(conn, renewal["id"])
    before = len(statuses(conn, renewal["id"]))
    await handle_inbound(renewal["id"], tap("see_options"), assistant=StubAssistant())
    assert len(statuses(conn, renewal["id"])) == before  # the platform already has quote_viewed


async def test_a_late_signed_payment_on_the_old_link_is_recorded_and_a_person_takes_it(conn, journey, restart_row) -> None:
    """Kept as it is: money that moved is recorded, but no policy is issued on a price that is no longer held."""
    from app.engine.conversation import handle_payment_event
    from app.payments import get_provider

    renewal = await journey("payment_pending")
    old_payment = dict(conn.execute("SELECT * FROM payments WHERE renewal_id = ?", (renewal["id"],)).fetchone())
    to_hold_end(conn, renewal["id"])
    await handle_inbound(renewal["id"], tap("see_options"), assistant=StubAssistant())
    provider = get_provider()
    headers, raw = provider.build_event(old_payment, "paid")
    await handle_payment_event(provider.verify_callback(headers, raw))
    assert conn.execute("SELECT status FROM payments WHERE id = ?", (old_payment["id"],)).fetchone()[0] == "paid"
    assert count(conn, "policies") == 0
    after = row(conn, renewal["id"])
    assert after["state"] == "quotes_shown" and after["handled_by"] == "operator"
    assert "transition_rejected" in actions(conn, renewal["id"])
