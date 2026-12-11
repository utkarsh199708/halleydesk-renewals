"""RR-333 (drill finding F-RESTART-1): a payment committed just before a crash is finished after the restart.

The crash states are built the way the restart drill (``scripts/drills/restart.py``) leaves them, in process:

* "committed, engine never told" (R1, and R2, whose issue transaction rolled back): the signed paid event is
  applied and committed with ``apply_event``, exactly as ``process_callback`` does before it tells the engine;
* "issued, never announced" (R3): the engine runs, but ``_announce_issue`` does nothing, as if the process
  died right after the issue transaction committed.

What must hold: a duplicate paid event for a paid payment reaches the engine (``process_callback`` still
answers ``duplicate``), and repeats change nothing; one start-up pass finishes every such renewal whether or
not the scheduler is on; a refused issue stops at ``paid`` with the receipt and a person; a held conversation
follows ``policy_issue_held``; what the owner is told is true. R-13 (no policy without a confirmed payment),
the signature check and the policy_without_payment stop condition are unchanged.
"""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any
from urllib.parse import urlparse

import pytest
from fastapi.testclient import TestClient

from app import audit, clock, db
from app.engine import conversation
from app.engine.conversation import handle_inbound, handle_payment_event, release, takeover
from app.engine.reminders import send_reminder
from app.models import AssistantReply, InboundMessage
from app.payments import get_provider
from app.payments.service import apply_event

RECEIPTS = ("payment_received", "payment_received_policy_issued")
POLICY_MESSAGES = ("policy_issued", "payment_received_policy_issued")


# ------------------------------------------------------------------ helpers


class StubAssistant:
    """Never expected to be called on these paths; records it if it is."""

    def __init__(self) -> None:
        self.calls: list[Any] = []

    async def reply(self, ctx: Any) -> AssistantReply:
        self.calls.append(ctx)
        return AssistantReply(text="Here is what I can tell you.", answered_by="simulated")


def _tap(tap_id: str) -> InboundMessage:
    return InboundMessage(kind="list" if tap_id.startswith("choose:") else "button", id=tap_id, text="")


def _row(conn: Any, renewal_id: int) -> dict[str, Any]:
    return dict(conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal_id,)).fetchone())


def _payment(conn: Any, renewal_id: int) -> dict[str, Any]:
    return dict(conn.execute("SELECT * FROM payments WHERE renewal_id = ? ORDER BY id DESC", (renewal_id,)).fetchone())


def _count(conn: Any, sql: str, *args: Any) -> int:
    return conn.execute(sql, args).fetchone()[0]


def _facts(conn: Any, renewal_id: int) -> dict[str, Any]:
    """The rows the restart drill counts, plus the audit trail's length, so 'nothing changed' is exact."""
    marks = lambda names: ", ".join("?" for _ in names)  # noqa: E731
    return {
        "state": _row(conn, renewal_id)["state"],
        "handled_by": _row(conn, renewal_id)["handled_by"],
        "paid_payments": _count(conn, "SELECT COUNT(*) FROM payments WHERE renewal_id = ? AND status = 'paid'", renewal_id),
        "policies": _count(conn, "SELECT COUNT(*) FROM policies WHERE renewal_id = ?", renewal_id),
        "receipts": _count(conn, f"SELECT COUNT(*) FROM messages WHERE renewal_id = ? AND template_name IN ({marks(RECEIPTS)})",
                           renewal_id, *RECEIPTS),
        "policy_messages": _count(
            conn, f"SELECT COUNT(*) FROM messages WHERE renewal_id = ? AND template_name IN ({marks(POLICY_MESSAGES)})",
            renewal_id, *POLICY_MESSAGES),
        "messages": _count(conn, "SELECT COUNT(*) FROM messages WHERE renewal_id = ?", renewal_id),
        "outbox": _count(conn, "SELECT COUNT(*) FROM v2_outbox WHERE renewal_id = ?", renewal_id),
        "audit": _count(conn, "SELECT COUNT(*) FROM audit_log WHERE renewal_id = ?", renewal_id),
    }


def _statuses(conn: Any, renewal_id: int) -> list[str]:
    rows = conn.execute("SELECT payload FROM v2_outbox WHERE renewal_id = ? AND kind = 'status' ORDER BY id", (renewal_id,))
    return [json.loads(item["payload"])["event"] for item in rows]


def _signed(payment: dict[str, Any], outcome: str = "paid") -> tuple[dict[str, str], bytes]:
    return get_provider().build_event(payment, outcome)


def _commit_without_the_engine(headers: dict[str, str], raw: bytes) -> None:
    """What a process that dies right after the payment commit leaves behind (drill R1; R2 leaves the same rows)."""
    event = get_provider().verify_callback(headers, raw)
    conn = db.connect()
    try:
        with db.transaction(conn):
            assert apply_event(conn, event)["outcome"] == "applied"
    finally:
        conn.close()


async def _issue_without_the_announcement(monkeypatch: pytest.MonkeyPatch, headers: dict[str, str], raw: bytes) -> None:
    """What a process that dies right after the issue transaction commits leaves behind (drill R3)."""
    with monkeypatch.context() as patch:
        patch.setattr(conversation, "_announce_issue", lambda *args, **kwargs: None)
        from app.api.pay import process_callback

        assert (await process_callback(headers, raw))["outcome"] == "applied"


def _run_start_up(monkeypatch: pytest.MonkeyPatch | None = None, *, scheduler: bool = False) -> None:
    """Start the app on the same database, as a restart does (the demo seed is off: the book is the test's)."""
    from app.main import create_app

    if monkeypatch is not None:
        monkeypatch.setenv("RENEWALS_SCHEDULER", "1" if scheduler else "0")
    with TestClient(create_app(seed_on_start=False), follow_redirects=False):
        pass


@pytest.fixture
def pending(conn, make_renewal):
    """``await pending()``: a new renewal driven through the real engine to payment_pending, and its payment."""

    async def drive(**overrides: Any) -> tuple[int, dict[str, Any]]:
        renewal_id = make_renewal(**overrides)["id"]
        stub = StubAssistant()
        send_reminder(renewal_id, "operator")
        prices = await handle_inbound(renewal_id, _tap("see_options"), assistant=stub)
        choose = next(item["id"] for message in prices for item in message["body"].get("rows", [])
                      if str(item["id"]).startswith("choose:"))
        await handle_inbound(renewal_id, _tap(choose), assistant=stub)
        await handle_inbound(renewal_id, _tap("confirm_pay"), assistant=stub)
        assert _row(conn, renewal_id)["state"] == "payment_pending" and stub.calls == []
        return renewal_id, _payment(conn, renewal_id)

    return drive


def _finished(facts: dict[str, Any]) -> bool:
    return (facts["state"] == "issued" and facts["policies"] == 1 and facts["paid_payments"] == 1
            and facts["receipts"] == 1 and facts["policy_messages"] == 1)


# ------------------------------------------------------------------ a duplicate paid event reaches the engine


async def test_a_duplicate_paid_event_reaches_the_engine_and_finishes_a_payment_committed_before_a_crash(
    conn, pending
) -> None:
    from app.api.pay import process_callback

    renewal_id, payment = await pending()
    headers, raw = _signed(payment)
    _commit_without_the_engine(headers, raw)
    assert _facts(conn, renewal_id)["state"] == "payment_pending" and _facts(conn, renewal_id)["policies"] == 0

    result = await process_callback(headers, raw)  # the provider retries the same event

    assert result["outcome"] == "duplicate"  # the answer to the provider does not change (C3, I1-I3 rely on it)
    assert _finished(_facts(conn, renewal_id)), _facts(conn, renewal_id)
    assert _statuses(conn, renewal_id)[-2:] == ["paid", "issued"]


async def test_a_duplicate_paid_event_for_a_finished_payment_changes_nothing(conn, pending) -> None:
    from app.api.pay import process_callback

    renewal_id, payment = await pending()
    headers, raw = _signed(payment)
    assert (await process_callback(headers, raw))["outcome"] == "applied"
    before = _facts(conn, renewal_id)
    assert _finished(before)

    for _ in range(3):
        assert (await process_callback(headers, raw))["outcome"] == "duplicate"
    assert _facts(conn, renewal_id) == before


async def test_a_duplicate_paid_event_is_never_applied_twice(conn, pending) -> None:
    """The retry of a crashed payment is finished once; the payment row and its confirmation stay single."""
    from app.api.pay import process_callback

    renewal_id, payment = await pending()
    headers, raw = _signed(payment)
    _commit_without_the_engine(headers, raw)
    for _ in range(3):
        assert (await process_callback(headers, raw))["outcome"] == "duplicate"
    facts = _facts(conn, renewal_id)
    assert _finished(facts)
    assert len(audit.list(conn, renewal_id, action="payment_confirmed")) == 1
    assert len(audit.list(conn, renewal_id, action="policy_issued")) == 1
    paid = _payment(conn, renewal_id)
    assert (paid["status"], paid["attempts"]) == ("paid", 1)


async def test_a_duplicate_paid_event_on_a_closed_renewal_changes_nothing(conn, pending) -> None:
    from app.api.pay import process_callback

    renewal_id, payment = await pending()
    with db.transaction(conn):
        assert conversation.close_renewal(conn, renewal_id, "sold", "owner")
    headers, raw = _signed(payment)
    assert (await process_callback(headers, raw))["outcome"] == "applied"
    before = _facts(conn, renewal_id)
    assert before["state"] == "closed" and before["handled_by"] == "operator" and before["policies"] == 0

    for _ in range(2):
        assert (await process_callback(headers, raw))["outcome"] == "duplicate"
    assert _facts(conn, renewal_id) == before  # no second no-policy receipt, no second handoff row


async def test_a_duplicate_paid_event_after_the_hold_ended_changes_nothing(conn, pending) -> None:
    from app.api.pay import process_callback

    renewal_id, payment = await pending()
    clock.set_fixed(clock.parse(payment["link_expires_at"]) + timedelta(minutes=30))
    headers, raw = _signed(payment)
    assert (await process_callback(headers, raw))["outcome"] == "applied"
    before = _facts(conn, renewal_id)
    assert before["state"] == "payment_pending" and before["policies"] == 0
    assert len(audit.list(conn, renewal_id, action="paid_after_hold")) == 1

    assert (await process_callback(headers, raw))["outcome"] == "duplicate"
    assert _facts(conn, renewal_id) == before
    assert len(audit.list(conn, renewal_id, action="paid_after_hold")) == 1


async def test_a_duplicate_paid_event_while_a_person_holds_the_payment_changes_nothing(conn, pending) -> None:
    from app.api.pay import process_callback

    renewal_id, payment = await pending()
    takeover(renewal_id)
    headers, raw = _signed(payment)
    assert (await process_callback(headers, raw))["outcome"] == "applied"
    before = _facts(conn, renewal_id)
    assert before["state"] == "paid" and before["policies"] == 0

    assert (await process_callback(headers, raw))["outcome"] == "duplicate"
    assert _facts(conn, renewal_id) == before


async def test_a_badly_signed_retry_never_reaches_the_engine(conn, pending, monkeypatch) -> None:
    """The signature check comes first, for a retry too: nothing is resumed on an event that does not verify."""
    from app.api import pay

    renewal_id, payment = await pending()
    headers, raw = _signed(payment)
    _commit_without_the_engine(headers, raw)
    told: list[Any] = []

    async def notify(event: Any) -> None:
        told.append(event)

    monkeypatch.setattr(pay, "_notify_engine", notify)
    forged = dict(headers)
    signature_header = next(name for name in forged if "signature" in name.lower())
    forged[signature_header] = "0" * len(forged[signature_header])
    assert (await pay.process_callback(forged, raw))["outcome"] == "rejected"
    assert told == [] and _facts(conn, renewal_id)["policies"] == 0


async def test_a_duplicate_failed_event_is_not_passed_to_the_engine(conn, pending, monkeypatch) -> None:
    from app.api import pay

    renewal_id, payment = await pending()
    headers, raw = _signed(payment, "failed")
    assert (await pay.process_callback(headers, raw))["outcome"] == "applied"
    told: list[Any] = []

    async def notify(event: Any) -> None:
        told.append(event)

    monkeypatch.setattr(pay, "_notify_engine", notify)
    assert (await pay.process_callback(headers, raw))["outcome"] == "duplicate"
    assert told == []


# ------------------------------------------------------------------ the start-up pass


@pytest.mark.parametrize("scheduler", [False, True], ids=["scheduler off", "scheduler on"])
async def test_the_start_up_pass_finishes_a_paid_payment_with_no_policy(conn, pending, monkeypatch, scheduler) -> None:
    import app.scheduler

    class Runner:  # the real scheduler would tick; only whether it is on matters here
        interval = 60

        def start(self) -> None:
            pass

        async def stop(self) -> None:
            pass

    monkeypatch.setattr(app.scheduler, "Runner", Runner)
    renewal_id, payment = await pending()
    _commit_without_the_engine(*_signed(payment))

    _run_start_up(monkeypatch, scheduler=scheduler)

    facts = _facts(conn, renewal_id)
    assert _finished(facts), facts
    assert len(audit.list(conn, renewal_id, action="payment_resumed")) == 1


async def test_the_start_up_pass_sends_the_receipt_and_policy_message_of_an_issue_that_was_never_announced(
    conn, pending, monkeypatch
) -> None:
    renewal_id, payment = await pending()
    await _issue_without_the_announcement(monkeypatch, *_signed(payment))
    crashed = _facts(conn, renewal_id)
    assert (crashed["state"], crashed["policies"], crashed["receipts"], crashed["policy_messages"]) == ("issued", 1, 0, 0)

    _run_start_up()

    facts = _facts(conn, renewal_id)
    assert _finished(facts), facts
    assert _statuses(conn, renewal_id)[-2:] == ["paid", "issued"]
    assert _count(conn, "SELECT COUNT(*) FROM v2_outbox WHERE renewal_id = ? AND kind = 'renewed_policy'", renewal_id) == 1


async def test_a_second_start_up_changes_nothing(conn, pending, monkeypatch) -> None:
    first_id, first = await pending()
    _commit_without_the_engine(*_signed(first))
    second_id, second = await pending()
    await _issue_without_the_announcement(monkeypatch, *_signed(second))
    _run_start_up()
    before = (_facts(conn, first_id), _facts(conn, second_id))
    assert _finished(before[0]) and _finished(before[1])

    _run_start_up()
    assert (_facts(conn, first_id), _facts(conn, second_id)) == before


async def test_the_start_up_pass_leaves_finished_and_unpaid_renewals_alone(conn, pending) -> None:
    from app.api.pay import process_callback

    unpaid_id, _ = await pending()
    paid_id, payment = await pending()
    assert (await process_callback(*_signed(payment)))["outcome"] == "applied"
    before = (_facts(conn, unpaid_id), _facts(conn, paid_id))
    from app.engine import payment_resume

    assert payment_resume.run_start_up_pass() == {"finished": 0, "announced": 0}
    assert (_facts(conn, unpaid_id), _facts(conn, paid_id)) == before
    assert before[0]["state"] == "payment_pending" and before[0]["policies"] == 0  # R-13: no payment, no policy


async def test_the_start_up_pass_finishes_a_payment_confirmed_in_time_after_the_hold_has_ended(conn, pending) -> None:
    """The hold is judged at the moment the payment was confirmed, not at the restart: a restart a day later
    must not turn a payment made in time into a 'paid after the hold ended'."""
    renewal_id, payment = await pending()
    _commit_without_the_engine(*_signed(payment))
    clock.set_fixed(clock.parse(payment["link_expires_at"]) + timedelta(days=1))

    _run_start_up()

    assert _finished(_facts(conn, renewal_id)), _facts(conn, renewal_id)
    assert audit.list(conn, renewal_id, action="paid_after_hold") == []


async def test_when_issuance_is_refused_the_resume_stops_at_paid_sends_the_receipt_and_brings_in_a_person(
    conn, pending, monkeypatch
) -> None:
    import app.policy.issue

    renewal_id, payment = await pending()
    _commit_without_the_engine(*_signed(payment))

    def refuse(conn: Any, payment_id: int) -> Any:
        raise app.policy.issue.PolicyRefused("the insurer is down")

    monkeypatch.setattr(app.policy.issue, "issue_policy", refuse)
    _run_start_up()

    facts = _facts(conn, renewal_id)
    assert (facts["state"], facts["policies"], facts["paid_payments"], facts["receipts"]) == ("paid", 0, 1, 1)
    renewal = _row(conn, renewal_id)
    assert renewal["handled_by"] == "operator" and renewal["handoff_reason"] == conversation.REASON_PAID_NOT_ISSUED
    assert "paid" in _statuses(conn, renewal_id)

    monkeypatch.undo()
    _run_start_up()  # the refusal is a person's now: a second start-up neither retries nor repeats
    assert _facts(conn, renewal_id) == facts


async def test_a_held_conversation_follows_policy_issue_held(conn, pending) -> None:
    renewal_id, payment = await pending()
    takeover(renewal_id)
    _commit_without_the_engine(*_signed(payment))

    _run_start_up()

    facts = _facts(conn, renewal_id)
    assert (facts["state"], facts["policies"], facts["receipts"], facts["policy_messages"]) == ("paid", 0, 1, 0)
    (held,) = audit.list(conn, renewal_id, action="policy_issue_held")
    assert held["detail"]["payment_id"] == payment["id"]

    assert release(renewal_id)["policy"] == "issued"  # the hand-back issues it, as for any held payment
    assert _finished(_facts(conn, renewal_id))


async def test_after_the_resume_no_stop_condition_is_found(conn, pending, monkeypatch) -> None:
    """The policy_without_payment check still reads every issued policy; a resumed issue satisfies it."""
    from app.engine import stopguard

    first_id, first = await pending()
    _commit_without_the_engine(*_signed(first))
    second_id, second = await pending()
    await _issue_without_the_announcement(monkeypatch, *_signed(second))
    _run_start_up()
    assert stopguard.find(conn) == []


async def test_the_start_up_pass_runs_once_per_tenant_book_that_exists(conn, pending, monkeypatch) -> None:
    from app import main
    from app.engine import payment_resume

    calls: list[str] = []
    real = payment_resume.run_start_up_pass

    def counting() -> dict[str, int]:
        from app.tenancy import current_tenant_id

        calls.append(current_tenant_id())
        return real()

    monkeypatch.setattr(payment_resume, "run_start_up_pass", counting)
    renewal_id, payment = await pending()
    _commit_without_the_engine(*_signed(payment))
    _run_start_up()
    assert calls == ["demo"]  # the other tenants have no database here, and none is created
    assert _finished(_facts(conn, renewal_id))
    assert main  # the start-up is app.main's


# ------------------------------------------------------------------ what the owner is told


async def test_i_have_paid_on_a_paid_payment_never_says_i_do_not_see_a_payment(conn, pending) -> None:
    renewal_id, payment = await pending()
    _commit_without_the_engine(*_signed(payment))
    stub = StubAssistant()

    replies = await handle_inbound(renewal_id, InboundMessage(kind="text", text="I have paid"), assistant=stub)

    texts = " ".join(str(item["body"].get("text", "")) for item in replies)
    assert "do not see a payment" not in texts and "don't see" not in texts
    assert "is confirmed" in texts and "not been issued yet" in texts
    assert stub.calls == []
    assert [item["template_name"] for item in replies][0] == "payment_received"  # the receipt is owed
    facts = _facts(conn, renewal_id)
    assert (facts["state"], facts["handled_by"], facts["policies"], facts["receipts"]) == ("paid", "operator", 0, 1)
    (held,) = audit.list(conn, renewal_id, action="policy_issue_held")
    assert held["detail"]["payment_id"] == payment["id"]

    assert release(renewal_id)["policy"] == "issued"  # the person's hand-back finishes it
    assert _finished(_facts(conn, renewal_id))


async def test_check_again_on_a_paid_payment_never_says_i_do_not_see_a_payment(conn, pending) -> None:
    renewal_id, payment = await pending()
    first = await handle_inbound(renewal_id, InboundMessage(kind="text", text="I have paid"), assistant=StubAssistant())
    assert "check_again" in [button["id"] for button in first[-1]["body"]["buttons"]]  # not confirmed yet
    _commit_without_the_engine(*_signed(payment))  # then it is, and the process dies before the engine is told

    replies = await handle_inbound(renewal_id, _tap("check_again"), assistant=StubAssistant())

    texts = " ".join(str(item["body"].get("text", "")) for item in replies)
    assert "do not see a payment" not in texts and "is confirmed" in texts
    assert _facts(conn, renewal_id)["state"] == "paid"


async def test_i_have_paid_in_hinglish_on_a_paid_payment_says_it_is_confirmed(conn, pending) -> None:
    renewal_id, payment = await pending()
    _commit_without_the_engine(*_signed(payment))
    replies = await handle_inbound(renewal_id, InboundMessage(kind="text", text="payment ho gaya"),
                                   assistant=StubAssistant())
    texts = " ".join(str(item["body"].get("text", "")) for item in replies)
    from app.engine import cards

    assert cards.text_for("pay.not_seen", "hinglish") not in texts and "confirm" in texts


async def test_i_have_paid_on_an_unpaid_link_still_says_it_is_not_seen(conn, pending) -> None:
    renewal_id, _ = await pending()
    replies = await handle_inbound(renewal_id, InboundMessage(kind="text", text="I have paid"), assistant=StubAssistant())
    assert "I do not see a payment on this link yet" in replies[0]["body"]["text"]
    assert _facts(conn, renewal_id)["state"] == "payment_pending"


async def test_the_pay_page_says_closed_first_only_when_the_renewal_was_closed(conn, pending, client) -> None:
    from app.api.pay import process_callback

    closed_id, closed_payment = await pending()
    with db.transaction(conn):
        assert conversation.close_renewal(conn, closed_id, "sold", "owner")
    assert (await process_callback(*_signed(closed_payment)))["outcome"] == "applied"
    page = client.get(urlparse(get_provider().create_link(closed_payment["id"])).path)
    assert page.status_code == 200 and "because the renewal was closed first" in page.text

    open_id, open_payment = await pending()
    _commit_without_the_engine(*_signed(open_payment))
    page = client.get(urlparse(get_provider().create_link(open_payment["id"])).path)
    assert page.status_code == 200 and "Already paid" in page.text
    assert "closed first" not in page.text and "Your policy is in the chat" not in page.text
    assert "has not been issued yet" in page.text


async def test_the_pay_page_for_a_renewal_no_longer_waiting_does_not_say_closed(conn, pending, client) -> None:
    renewal_id, payment = await pending()
    _commit_without_the_engine(*_signed(payment))
    conn.execute("UPDATE renewals SET state = 'quotes_shown' WHERE id = ?", (renewal_id,))  # moved on, not closed
    page = client.get(urlparse(get_provider().create_link(payment["id"])).path)
    assert page.status_code == 200 and "Already paid" in page.text
    assert "closed" not in page.text and "no longer waiting for this payment" in page.text


def test_the_start_up_pass_leaves_the_seeded_demo_book_alone(conn) -> None:
    """The pass runs at every start-up of the demo: on the seeded book (two cast members paid and issued through the
    engine, one waiting for a payment) it finds nothing to finish and writes nothing."""
    from app import seed
    from app.engine import payment_resume

    seed.seed_if_empty()
    counts = "SELECT (SELECT COUNT(*) FROM messages), (SELECT COUNT(*) FROM audit_log), (SELECT COUNT(*) FROM policies)"
    before = tuple(conn.execute(counts).fetchone())
    assert payment_resume.run_start_up_pass() == {"finished": 0, "announced": 0}
    assert tuple(conn.execute(counts).fetchone()) == before
