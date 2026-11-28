"""RR-85: owner self-service after issue: policy copy, next year's renewal record, one-tap rating."""

from __future__ import annotations

from typing import Any

import pytest

from app import audit, clock
from app.engine import registry
from app.engine.conversation import handle_inbound, handle_payment_event
from app.models import AssistantReply, InboundMessage
from tests.test_engine import StubAssistant, choose_id, out_messages, paid_event, row, say, tap
from app.engine.reminders import send_reminder

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


async def _issued(conn, make_renewal) -> int:
    renewal = make_renewal()
    rid = renewal["id"]
    stub = StubAssistant()
    send_reminder(rid, "operator")
    prices = await handle_inbound(rid, tap("see_options"), assistant=stub)
    await handle_inbound(rid, tap(choose_id(prices, "SBI_GENERAL")), assistant=stub)
    await handle_inbound(rid, tap("confirm_pay"), assistant=stub)
    await handle_payment_event(paid_event(conn, rid))
    assert row(conn, rid)["state"] == "issued"
    return rid


def _policy(conn, rid):
    return dict(conn.execute("SELECT * FROM policies WHERE renewal_id = ?", (rid,)).fetchone())


async def test_next_renewal_is_30_days_before_the_issued_term_ends(conn, make_renewal) -> None:
    from datetime import date, timedelta
    from app.engine import self_service
    from app.policy.issue import get_policy
    rid = await _issued(conn, make_renewal)
    pol = get_policy(conn, _policy(conn, rid)["id"])
    end = date.fromisoformat(str(pol["end_date"])[:10])
    rec = self_service.next_renewal_of(conn, rid)
    assert rec["policy_end"] == end.isoformat()
    assert date.fromisoformat(rec["remind_on"]) == end - timedelta(days=30)


async def test_recording_twice_keeps_one_row(conn, make_renewal) -> None:
    from app.engine import self_service
    rid = await _issued(conn, make_renewal)
    from app.policy.issue import get_policy
    self_service.record_next_renewal(conn, rid, get_policy(conn, _policy(conn, rid)["id"]))
    assert conn.execute("SELECT COUNT(*) FROM settings WHERE key LIKE 'self_service.next_renewal.%'").fetchone()[0] == 1


async def test_policy_copy_on_request_uses_the_signed_link(conn, make_renewal) -> None:
    rid = await _issued(conn, make_renewal)
    from tests.test_rr_engine_bugs_optout import offer_card

    offer_card(rid, "policy_copy", kind="buttons")  # RR-102: no card offers the tap yet; a card that does
    before = len(out_messages(conn, rid))
    stub = StubAssistant()
    await handle_inbound(rid, tap("policy_copy"), assistant=stub)
    assert stub.calls == []
    new = out_messages(conn, rid)[before:]
    docs = [m for m in new if m["body"].get("document_url")]
    assert len(docs) == 1
    assert f"/api/policies/{_policy(conn, rid)['id']}/pdf?t=" in docs[0]["body"]["document_url"]


async def test_policy_copy_not_offered_before_issue(conn, make_renewal) -> None:
    renewal = make_renewal()
    send_reminder(renewal["id"], "operator")
    await handle_inbound(renewal["id"], tap("policy_copy"), assistant=StubAssistant())
    assert not [m for m in out_messages(conn, renewal["id"]) if m["body"].get("document_url")]


async def test_rating_card_offered_and_tap_stores_it(conn, make_renewal) -> None:
    from app.engine import self_service
    rid = await _issued(conn, make_renewal)
    await handle_inbound(rid, say("rate"), assistant=StubAssistant())
    card = [m for m in out_messages(conn, rid) if m["kind"] == "list" and any(r["id"].startswith("rate:") for r in m["body"].get("rows", []))]
    assert card and [r["id"] for r in card[-1]["body"]["rows"]] == [f"rate:{n}" for n in range(1, 6)]
    await handle_inbound(rid, tap("rate:4"), assistant=StubAssistant())
    assert self_service.rating_of(conn, rid) == 4
    await handle_inbound(rid, tap("rate:2"), assistant=StubAssistant())
    assert self_service.rating_of(conn, rid) == 2


async def test_rating_refused_before_issue_and_out_of_range(conn, make_renewal) -> None:
    renewal = make_renewal()
    send_reminder(renewal["id"], "operator")
    await handle_inbound(renewal["id"], tap("rate:5"), assistant=StubAssistant())
    assert conn.execute("SELECT COUNT(*) FROM settings WHERE key LIKE 'self_service.rating.%'").fetchone()[0] == 0
    rid = await _issued(conn, make_renewal)
    await handle_inbound(rid, tap("rate:9"), assistant=StubAssistant())
    assert conn.execute("SELECT COUNT(*) FROM settings WHERE key LIKE 'self_service.rating.%'").fetchone()[0] == 0


async def test_issue_messages_stay_the_same_and_one_rating_card_follows(conn, make_renewal) -> None:
    rid = await _issued(conn, make_renewal)
    msgs = out_messages(conn, rid)
    # RR-96: the policy was issued in the same minute as the payment, so receipt and policy are one message.
    assert [m["template_name"] for m in msgs[-2:-1]] == ["payment_received_policy_issued"]
    assert not [m for m in msgs if m["template_name"] in ("payment_received", "policy_issued")]
    assert msgs[-1]["kind"] == "list" and msgs[-1]["body"]["rows"][0]["id"] == "rate:1"


async def test_opted_out_owner_gets_no_copy(conn, make_renewal) -> None:
    rid = await _issued(conn, make_renewal)
    await handle_inbound(rid, say("STOP"), assistant=StubAssistant())
    n = len(out_messages(conn, rid))
    await handle_inbound(rid, tap("policy_copy"), assistant=StubAssistant())
    assert not [m for m in out_messages(conn, rid)[n:] if m["body"].get("document_url")]


def test_rating_ids_registered() -> None:
    import app.engine  # noqa: F401
    assert registry.is_registered("rate:3") and registry.is_registered("policy_copy")


@pytest.mark.parametrize("bad", ["rate:\u00b2", "rate:05", "rate:\u0663", "rate:0", "rate:6", "rate:-1", "rate:abc", "rate:",
                                 "rate:99999999999999999999", "rate:1 ", "rate:\uff13"])
async def test_odd_rating_ids_store_nothing_and_never_crash(conn, make_renewal, bad) -> None:
    rid = await _issued(conn, make_renewal)
    await handle_inbound(rid, tap(bad), assistant=StubAssistant())
    assert conn.execute("SELECT COUNT(*) FROM settings WHERE key LIKE 'self_service.rating.%'").fetchone()[0] == 0
    # RR-102: an id that was not on the last card (the rating list offers rate:1 to rate:5) is refused before
    # the handler, audited as unknown_tap, and answered with the fixed line
    assert audit.list(conn, rid, action="unknown_tap")[-1]["detail"]["tap_id"] == bad[:120]


@pytest.mark.parametrize("words", ["policy copy", "Please send the policy document again", "policy pdf", "send again",
                                   "send my policy copy again"])
def test_typed_copy_words_are_recognised(words) -> None:  # the engine test below drives the real path
    from app.engine import self_service
    assert self_service.wants_policy_copy(words)


def test_a_question_about_the_policy_document_is_not_a_copy_request() -> None:
    from app.engine import self_service
    assert not self_service.wants_policy_copy("what does my policy document cover?")


@pytest.mark.parametrize("words,stars", [("rate 5", 5), ("Rate 3 stars", 3), ("I want to rate you 4", 4)])
async def test_typed_rate_n_stores_the_rating(conn, make_renewal, words, stars) -> None:
    from app.engine import self_service
    rid = await _issued(conn, make_renewal)
    stub = StubAssistant()
    await handle_inbound(rid, say(words), assistant=stub)
    assert self_service.rating_of(conn, rid) == stars and stub.calls == []
    assert row(conn, rid)["handled_by"] == "assistant"


async def test_rate_6_is_not_stored(conn, make_renewal) -> None:
    from app.engine import self_service
    rid = await _issued(conn, make_renewal)
    await handle_inbound(rid, say("rate 6"), assistant=StubAssistant())
    assert self_service.rating_of(conn, rid) is None


async def test_rating_card_is_offered_once_with_copies(conn, make_renewal) -> None:
    rid = await _issued(conn, make_renewal)
    for _ in range(3):
        await handle_inbound(rid, tap("policy_copy"), assistant=StubAssistant())
    cards_sent = [m for m in out_messages(conn, rid) if m["kind"] == "list"
                  and any(r["id"].startswith("rate:") for r in m["body"].get("rows", []))]
    assert len(cards_sent) == 1


async def test_rating_offer_after_issue_follows_the_flag(conn, make_renewal, monkeypatch) -> None:
    def rating_cards(rid):
        return [m for m in out_messages(conn, rid) if m["kind"] == "list"
                and any(r["id"].startswith("rate:") for r in m["body"].get("rows", []))]
    rid = await _issued(conn, make_renewal)  # default: on
    assert len(rating_cards(rid)) == 1
    monkeypatch.setenv("RENEWALS_OFFER_RATING", "0")
    rid2 = await _issued(conn, make_renewal)
    assert rating_cards(rid2) == []
    assert [m["template_name"] for m in out_messages(conn, rid2)[-1:]] == ["payment_received_policy_issued"]  # RR-96


@pytest.mark.parametrize("words", ["send my policy copy again", "Please send the policy document again", "policy pdf"])
async def test_typed_policy_copy_resends_the_signed_link(conn, make_renewal, words) -> None:
    rid = await _issued(conn, make_renewal)
    n = len(out_messages(conn, rid))
    stub = StubAssistant()
    await handle_inbound(rid, say(words), assistant=stub)
    assert stub.calls == []
    docs = [m for m in out_messages(conn, rid)[n:] if m["body"].get("document_url")]
    assert len(docs) == 1 and "/pdf?t=" in docs[0]["body"]["document_url"]
    assert len(out_messages(conn, rid)) == n + 1  # the rating card was offered at issue: not again


@pytest.mark.parametrize("words", ["rate 0", "rate 6", "rate \uff15", "rate 5/5", "5 stars", "rate 99"])
async def test_odd_typed_ratings_never_escalate(conn, make_renewal, words) -> None:
    from app.engine import self_service
    rid = await _issued(conn, make_renewal)
    stub = StubAssistant()
    for _ in range(3):
        await handle_inbound(rid, say(words), assistant=stub)
    assert row(conn, rid)["handled_by"] == "assistant" and stub.calls == []
    stored = self_service.rating_of(conn, rid)
    assert stored == (5 if words in ("rate 5/5", "5 stars") else None)


@pytest.mark.parametrize("words", ["rate", "feedback", "rating", "review", "rate 10", "100 stars", "rate 0"])
async def test_a_typed_rating_request_after_a_rating_still_gets_a_reply(conn, make_renewal, words) -> None:
    rid = await _issued(conn, make_renewal)
    await handle_inbound(rid, tap("rate:4"), assistant=StubAssistant())
    n = len(out_messages(conn, rid))
    await handle_inbound(rid, say(words), assistant=StubAssistant())
    new = out_messages(conn, rid)[n:]
    assert len(new) == 1 and new[0]["kind"] == "list"


def test_a_negated_copy_request_is_not_a_request() -> None:
    from app.engine import self_service
    assert not self_service.wants_policy_copy("I don't need the policy copy")


async def test_a_refused_offer_does_not_use_up_the_once(conn, make_renewal) -> None:
    from app.engine import self_service
    rid = await _issued(conn, make_renewal)
    conn.execute("DELETE FROM settings WHERE key LIKE 'self_service.rating_offered.%'")
    conn.execute("UPDATE renewals SET opted_out_at = ? WHERE id = ?", (clock.iso(clock.now()), rid))
    self_service.offer_rating(conn, rid, once=True)
    assert conn.execute("SELECT COUNT(*) FROM settings WHERE key LIKE 'self_service.rating_offered.%'").fetchone()[0] == 0
