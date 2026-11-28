"""RR-13 gate findings, each pinned by a test that fails on the code before the fix. Clock-controlled.

1. One ended hold made two new quote sets: the assistant's price tools priced a held set through
   ``store.current_quote_set`` (no link to the expired set), then the card re-priced again through
   ``store.fresh_quote_set``. The assistant's figures and the card's rows came from different sets.
   Rule now: a set that replaces an expired one records ``repriced_from``, and re-pricing uses a held
   set of the same inputs made after the expired one instead of pricing again.
2. The re-priced card mixed English into a Hinglish card (FR-26).
a. ``confirm_pay`` read the clock twice; a tap at the last instant could raise instead of the fixed line.
b. The restart from an expired payment link works once ``("payment_pending", "reprice") -> "quotes_shown"`` is
   in app/engine/state.py (a founder decision, not on this branch); the tests here patch that row in.
"""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any, Callable

import pytest

from app import audit, clock
from app.ai.tools import ToolBox
from app.engine import cards, handlers, reprice, state
from app.engine.conversation import handle_inbound
from app.models import InboundMessage
from app.quotes import store

FIXED_LINE = "That price is no longer held. Tap View policy details for today's prices."


class Phone:
    """The owner's phone and the console as HTTP calls, with the app's own (simulated) assistant."""

    def __init__(self, client: Any) -> None:
        self.client = client

    def remind(self, renewal_id: int) -> dict[str, Any]:
        return self.client.post(f"/api/console/renewals/{renewal_id}/remind").json()

    def _inbound(self, renewal_id: int, body: dict[str, Any]) -> list[dict[str, Any]]:
        response = self.client.post(f"/api/sim/conversations/{renewal_id}/inbound", json=body)
        assert response.status_code == 200, response.text
        return response.json()

    def say(self, renewal_id: int, text: str) -> list[dict[str, Any]]:
        return self._inbound(renewal_id, {"kind": "text", "text": text})

    def tap(self, renewal_id: int, tap_id: str) -> list[dict[str, Any]]:
        return self._inbound(renewal_id, {"kind": "list" if ":" in tap_id else "button", "id": tap_id})


@pytest.fixture
def phone(client: Any) -> Phone:
    return Phone(client)


@pytest.fixture
def rohan(make_renewal: Callable[..., dict[str, Any]], client: Any) -> int:
    return make_renewal()["id"]


def sets(conn, renewal_id: int) -> list[dict]:
    rows = conn.execute("SELECT * FROM quote_sets WHERE renewal_id = ? ORDER BY id", (renewal_id,))
    return [{**dict(item), "inputs": json.loads(item["inputs"])} for item in rows]


def card_set_ids(messages: list[dict]) -> set[int]:
    ids = {item["id"] for message in messages for item in message["body"].get("rows", []) if item["id"].startswith("choose:")}
    return {int(tap_id.split("-")[1]) for tap_id in ids}


def to_hold_end(conn, renewal_id: int, delta: timedelta = timedelta(0)) -> None:
    clock.set_fixed(clock.parse(sets(conn, renewal_id)[0]["valid_until"]) + delta)


# ------------------------------------------------------------------ 1. one ended hold, one new quote set


def test_a_typed_price_request_after_the_hold_makes_one_new_set(phone, conn, rohan) -> None:
    assert phone.remind(rohan)["sent"] is True
    phone.tap(rohan, "see_options")
    to_hold_end(conn, rohan)
    replies = phone.say(rohan, "show me the prices")

    stored = sets(conn, rohan)
    assert len(stored) == 2, [(item["id"], item["inputs"].get("repriced_from")) for item in stored]
    old, new = stored
    assert new["inputs"]["repriced_from"] == old["id"]
    assert card_set_ids([item for item in replies if item["kind"] == "list"]) == {new["id"]}
    shown = audit.list(conn, rohan, action="quotes_shown")[-1]["detail"]
    assert shown["quote_set_id"] == new["id"] and shown["repriced_from"] == old["id"]
    assert "have ended" in [item for item in replies if item["kind"] == "list"][-1]["body"]["text"]


def test_the_tools_and_the_card_read_the_same_new_set(conn, make_renewal) -> None:
    """The assistant's price tool first (as in the live run), then the card: one new set for both."""
    renewal = make_renewal(state="engaged", window_expires_at=clock.iso(clock.now() + timedelta(days=30)))
    assert handlers.show_options(conn, renewal["id"], via="tap", actor="owner") is True
    to_hold_end(conn, renewal["id"])

    tools = ToolBox(conn, renewal["id"], language="en")
    held_until = tools.call("get_quotes")["price_held_until"]
    assert handlers.show_options(conn, renewal["id"], via="assistant", actor="simulated_assistant") is True

    stored = sets(conn, renewal["id"])
    assert len(stored) == 2
    assert held_until == stored[1]["valid_until"]
    card = conn.execute(
        "SELECT body FROM messages WHERE renewal_id = ? AND kind = 'list' ORDER BY id DESC LIMIT 1", (renewal["id"],)
    ).fetchone()
    assert card_set_ids([{"body": json.loads(card["body"])}]) == {stored[1]["id"]}


def test_a_set_that_replaces_an_expired_one_says_so(conn, make_renewal) -> None:
    renewal = make_renewal()
    first = store.current_quote_set(conn, renewal["id"])
    clock.set_fixed(first.valid_until)
    second = store.current_quote_set(conn, renewal["id"])
    assert sets(conn, renewal["id"])[1]["inputs"]["repriced_from"] == first.id
    # Re-pricing the expired set now uses that held successor; nothing new is priced.
    assert store.fresh_quote_set(conn, renewal["id"], first).id == second.id
    assert len(sets(conn, renewal["id"])) == 2


def test_a_successor_with_other_inputs_is_not_used(conn, make_renewal) -> None:
    renewal = make_renewal()
    first = store.current_quote_set(conn, renewal["id"])
    clock.set_fixed(first.valid_until)
    other = store.current_quote_set(conn, renewal["id"], addons=["roadside_assistance"])
    assert "repriced_from" not in sets(conn, renewal["id"])[1]["inputs"]  # it replaced nothing
    again = store.fresh_quote_set(conn, renewal["id"], first)
    assert again.id not in (first.id, other.id) and len(sets(conn, renewal["id"])) == 3


def test_an_expired_successor_is_not_used(conn, make_renewal) -> None:
    renewal = make_renewal()
    first = store.current_quote_set(conn, renewal["id"])
    clock.set_fixed(first.valid_until)
    second = store.current_quote_set(conn, renewal["id"])
    clock.set_fixed(second.valid_until)
    third = store.fresh_quote_set(conn, renewal["id"], first)
    assert third.id not in (first.id, second.id)


# ------------------------------------------------------------------ 2. Hinglish


@pytest.fixture
def hinglish_journey(conn, make_renewal):
    async def drive(choose: str | None = None) -> dict:
        from app.engine.reminders import send_reminder

        renewal = make_renewal(language="hinglish")
        send_reminder(renewal["id"], "operator")
        prices = await handle_inbound(renewal["id"], InboundMessage(kind="button", id="see_options"), assistant=None)
        if choose:
            row_id = next(r["id"] for m in prices for r in m["body"].get("rows", []) if r["id"].endswith(f"-{choose}"))
            await handle_inbound(renewal["id"], InboundMessage(kind="list", id=row_id), assistant=None)
        return renewal

    return drive


async def test_the_repriced_card_is_all_hinglish_for_a_hinglish_owner(conn, hinglish_journey) -> None:
    renewal = await hinglish_journey()
    old = sets(conn, renewal["id"])[0]
    to_hold_end(conn, renewal["id"])
    (card,) = await handle_inbound(renewal["id"], InboundMessage(kind="button", id="see_options"), assistant=None)
    text = card["body"]["text"]
    assert f"{cards.hold_text(old['valid_until'])} tak ke prices ab held nahi hain" in text
    assert "aapka current insurer, aaj" in text and "pehle jitna hi." in text
    for english in ("have ended", "priced the renewal again", "today", "the same as before", "your current insurer"):
        assert english not in text, english


async def test_a_hinglish_earlier_choice_keeps_its_row_with_a_hinglish_footer(conn, hinglish_journey, monkeypatch) -> None:
    from app.quotes import catalog

    renewal = await hinglish_journey(choose="SBI_GENERAL")
    to_hold_end(conn, renewal["id"])
    real = catalog.insurers

    def dearer() -> list[dict]:
        rows = real()
        for item in rows:
            if item["code"] == "SBI_GENERAL":
                item["price_factor"] *= 1.10
        return rows

    monkeypatch.setattr(catalog, "insurers", dearer)
    sent = await handle_inbound(renewal["id"], InboundMessage(kind="button", id="see_options"), assistant=None)
    text = " ".join(item["body"]["text"] for item in sent)  # the longer card goes out as two messages
    card = sent[-1]
    assert card["kind"] == "list" and card["body"]["rows"][4]["id"].endswith("-SBI_GENERAL")
    assert "aur SBI General, aapki pehli choice." in text and "zyada." in text
    assert "your earlier choice" not in text


def test_every_reprice_string_has_a_hinglish_version_with_the_same_placeholders() -> None:
    import string

    from app.engine import cards_reprice

    english, hinglish = cards_reprice.STRINGS["en"], cards_reprice.STRINGS["hinglish"]
    assert set(hinglish) == set(english)
    names = lambda text: {field for _, field, _, _ in string.Formatter().parse(text) if field}  # noqa: E731
    for key, text in english.items():
        assert names(hinglish[key]) == names(text), key
    assert "Options dekhein" in hinglish["pay.expired_restart"]  # the Hinglish title of the View policy details button


# ------------------------------------------------------------------ a. confirm at the last instant


async def test_a_confirm_that_loses_the_race_with_the_hold_gets_the_fixed_line(conn, make_renewal, monkeypatch) -> None:
    from app.engine.reminders import send_reminder

    renewal = make_renewal()
    send_reminder(renewal["id"], "operator")
    prices = await handle_inbound(renewal["id"], InboundMessage(kind="button", id="see_options"), assistant=None)
    row_id = next(r["id"] for m in prices for r in m["body"].get("rows", []) if r["id"].endswith("-SBI_GENERAL"))
    await handle_inbound(renewal["id"], InboundMessage(kind="list", id=row_id), assistant=None)
    to_hold_end(conn, renewal["id"])
    monkeypatch.setattr(handlers, "_expired", lambda quote_set: False)  # the first read of the clock was a moment earlier
    (reply,) = await handle_inbound(renewal["id"], InboundMessage(kind="button", id="confirm_pay"), assistant=None)
    assert reply["body"]["text"] == FIXED_LINE
    assert conn.execute("SELECT COUNT(*) FROM payments").fetchone()[0] == 0
    assert conn.execute("SELECT state FROM renewals WHERE id = ?", (renewal["id"],)).fetchone()[0] == "insurer_chosen"


# ------------------------------------------------------------------ b. the restart, with the state row patched in


@pytest.fixture
def restart_row(monkeypatch):
    """The state-table row the restart needs (a founder decision, not on this branch), patched in for one test."""
    monkeypatch.setitem(state.TABLE, ("payment_pending", reprice.REPRICE_EVENT), "quotes_shown")
    monkeypatch.setitem(state.ACTORS_FOR, reprice.REPRICE_EVENT, ("owner",))
    monkeypatch.setitem(state.AUDIT_FOR, reprice.REPRICE_EVENT, ("choice_cleared", ("payment_id",)))


def test_the_restart_needs_the_state_row(restart_row) -> None:
    assert reprice.restart_after_payment_allowed() is True


def test_without_the_state_row_the_restart_is_dormant() -> None:
    assert ("payment_pending", reprice.REPRICE_EVENT) not in state.TABLE
    assert reprice.restart_after_payment_allowed() is False


async def test_an_expired_payment_link_restarts_from_the_chat(phone, conn, client, rohan, restart_row) -> None:
    assert phone.remind(rohan)["sent"] is True
    phone.tap(rohan, "see_options")
    choose = next(
        r["id"] for m in client.get(f"/api/sim/conversations/{rohan}/messages").json()
        for r in m["body"].get("rows", []) if r["id"].endswith("-SBI_GENERAL")
    )
    phone.tap(rohan, choose)
    phone.tap(rohan, "confirm_pay")
    to_hold_end(conn, rohan)
    (line,) = phone.tap(rohan, "compare")
    assert [button["id"] for button in line["body"]["buttons"]] == ["see_options", "talk_to_person"]
    replies = phone.tap(rohan, "see_options")
    assert replies[-1]["kind"] == "list" and "has expired" in replies[-1]["body"]["text"]
    assert conn.execute("SELECT state FROM renewals WHERE id = ?", (rohan,)).fetchone()[0] == "quotes_shown"
    assert len(sets(conn, rohan)) == 2
