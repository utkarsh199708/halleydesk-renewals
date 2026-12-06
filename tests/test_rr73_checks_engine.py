"""RR-73: the pre-issue checks in the real engine, behind RENEWALS_PREISSUE_CHECKS (default off).

* Flag off: the journey is exactly what it was, even for a record on which every check would fail.
* Flag on: a check that fails or cannot be verified takes the existing person-handoff path at "Confirm and pay";
  no payment and no pay link exist until a person clears it. A lapsed policy beyond the break-in threshold gets
  the insurer's self-inspection link (simulated) before any payment link.
* An ID number planted on the record never reaches a message, the audit trail, the handoff or the outbox.
"""

from __future__ import annotations

import json
import re
from datetime import timedelta
from typing import Any

import pytest

from app import audit, clock
from app.channel.limits import validate
from app.engine import handlers
from app.engine import send as outbound
from app.engine.conversation import handle_inbound, release
from app.engine.reminders import send_reminder
from app.interfaces import ChannelLimitError
from app.models import AssistantReply, InboundMessage
from app.policy import checks, checks_data

PLANTED_ID = "ZZQPX9876K"
PLANTED_ID_2 = "2345 0000 0011"


class StubAssistant:
    def __init__(self) -> None:
        self.calls: list[Any] = []

    async def reply(self, ctx: Any) -> AssistantReply:
        self.calls.append(ctx)
        return AssistantReply(text="Here is what I can tell you.", answered_by="simulated")


def tap(tap_id: str) -> InboundMessage:
    return InboundMessage(kind="list" if tap_id.startswith("choose:") else "button", id=tap_id, text="")


def row(conn: Any, renewal_id: int) -> dict[str, Any]:
    return dict(conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal_id,)).fetchone())


def out_messages(conn: Any, renewal_id: int) -> list[dict[str, Any]]:
    rows = conn.execute("SELECT * FROM messages WHERE renewal_id = ? AND direction = 'out' ORDER BY id", (renewal_id,))
    return [outbound.message_dict(item) for item in rows]


def payments(conn: Any, renewal_id: int) -> int:
    return conn.execute("SELECT COUNT(*) FROM payments WHERE renewal_id = ?", (renewal_id,)).fetchone()[0]


def choose_id(messages: list[dict[str, Any]], insurer_code: str) -> str:
    for message in reversed(messages):
        for item in message["body"].get("rows", []):
            if item["id"].startswith("choose:") and item["id"].endswith(f"-{insurer_code}"):
                return item["id"]
    raise AssertionError(f"no Choose row for {insurer_code}")


def good_block(insurer: str = "SBI_GENERAL") -> dict[str, Any]:
    today = clock.today()
    return {
        "kyc": {"insurer_code": insurer, "status": "verified", "method": "insurer_link"},
        "ncb": {"declaration": "no_claim", "verification": "match", "verified_percent": 25,
                "checked_on": (today - timedelta(days=1)).isoformat()},
        "puc": {"valid_until": (today + timedelta(days=120)).isoformat()},
    }


def with_block(**changes: Any) -> dict[str, Any]:
    block = good_block()
    for key, value in changes.items():
        if value is None:
            block.pop(key, None)
        else:
            block[key] = value
    return block


@pytest.fixture(autouse=True)
def every_card_passes_the_channel_limits(monkeypatch: pytest.MonkeyPatch):
    real = outbound.get_channel()
    problems: list[str] = []

    class Checking:
        def send(self, conn: Any, renewal_id: int, message: Any) -> Any:
            try:
                validate(message)
            except ChannelLimitError as error:
                problems.append(str(error))
            return real.send(conn, renewal_id, message)

    monkeypatch.setattr(outbound, "get_channel", lambda: Checking())
    yield
    assert problems == []


@pytest.fixture
def flag_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(checks.FLAG_ENV, "1")


@pytest.fixture
def to_summary(conn: Any, make_renewal: Any):
    """Drive a new renewal to the summary (``insurer_chosen``) through the real engine; returns its id."""

    async def drive(insurer: str = "SBI_GENERAL", preissue: dict[str, Any] | None = None, **overrides: Any) -> int:
        record = dict(overrides.pop("record", {}))
        if preissue is not None:
            record["preissue"] = preissue
        renewal_id = make_renewal(record=record, **overrides)["id"]
        stub = StubAssistant()
        assert send_reminder(renewal_id, "operator").sent is True
        prices = await handle_inbound(renewal_id, tap("see_options"), assistant=stub)
        await handle_inbound(renewal_id, tap(choose_id(prices, insurer)), assistant=stub)
        assert row(conn, renewal_id)["state"] == "insurer_chosen"
        assert stub.calls == []
        return renewal_id

    return drive


async def confirm(renewal_id: int) -> list[dict[str, Any]]:
    return await handle_inbound(renewal_id, tap("confirm_pay"), assistant=StubAssistant())


def assert_held_for_a_person(conn: Any, renewal_id: int, sent: list[dict[str, Any]], words: str) -> dict[str, Any]:
    """The existing handoff path: a person holds it, no payment, no pay link, the owner is told a person helps."""
    current = row(conn, renewal_id)
    assert current["state"] == "insurer_chosen"
    assert current["handled_by"] == "operator"
    assert current["handoff_reason"] and words.lower() in current["handoff_reason"].lower()
    assert payments(conn, renewal_id) == 0
    assert not any("/pay/" in (m["body"].get("link_url") or "") for m in out_messages(conn, renewal_id))
    text = " ".join(m["body"].get("text", "") for m in sent)
    assert "asked a member of the" in text and "payment link" in text
    actions = [item["action"] for item in audit.list(conn, renewal_id)]
    assert "handoff_raised" in actions and "payment_link_created" not in actions
    statuses = [json.loads(r["payload"])["event"] for r in
                conn.execute("SELECT payload FROM v2_outbox WHERE renewal_id = ? AND kind = 'status'", (renewal_id,))]
    assert statuses[-1] == "needs_person" and "payment_pending" not in statuses
    return current


# ------------------------------------------------------------------ flag off: nothing changes


async def test_flag_off_a_record_that_fails_every_check_still_gets_its_pay_link(conn: Any, to_summary: Any) -> None:
    bad = {"kyc": {"insurer_code": "SBI_GENERAL", "status": "failed"}, "puc": {"valid_until": "2020-01-01"},
           "ncb": {"declaration": "claim_made"}}
    renewal_id = await to_summary(preissue=bad)
    sent = await confirm(renewal_id)
    assert row(conn, renewal_id)["state"] == "payment_pending"
    assert sent[-1]["kind"] == "link_button" and "/pay/" in sent[-1]["body"]["link_url"]


async def test_flag_off_the_messages_are_byte_identical_with_and_without_the_checks_block(
    conn: Any, to_summary: Any
) -> None:
    plain = await to_summary()
    plain_sent = await confirm(plain)
    marked = await to_summary(preissue={"kyc": {"insurer_code": "SBI_GENERAL", "status": "failed"}},
                              renewal_id="V2-RNW-000077")
    marked_sent = await confirm(marked)
    def strip(items: list[dict[str, Any]]) -> list[tuple[str, str, str]]:
        """Each message without what must differ between two renewals: the pay token and the quote-set id."""
        out = []
        for m in items:
            body = json.dumps(m["body"], sort_keys=True)
            if m["body"].get("link_url"):
                body = body.replace(m["body"]["link_url"], "<link>")
            out.append((m["kind"], m["category"], re.sub(r"q-\d+-", "q-N-", body)))
        return out

    assert strip(out_messages(conn, plain)) == strip(out_messages(conn, marked))
    assert strip(plain_sent) == strip(marked_sent)


async def test_flag_off_a_lapsed_policy_with_ncb_still_keepable_offers_rescue_prices(
    conn: Any, make_renewal: Any
) -> None:
    """RR-169: while the No Claim Bonus can still be kept, a lapsed owner gets prices (and can pay),
    not an automatic person handoff. Beyond the NCB window the lapsed handoff still applies."""
    expiry = clock.today() - timedelta(days=checks_data.BREAK_IN_THRESHOLD_DAYS + 10)
    renewal_id = make_renewal(policy={"expiry_date": expiry.isoformat(), "ncb_percent": 25})["id"]
    send_reminder(renewal_id, "operator")
    sent = await handle_inbound(renewal_id, tap("see_options"), assistant=StubAssistant())
    assert row(conn, renewal_id)["handled_by"] != "operator"
    assert any(m["kind"] == "list" for m in sent)  # prices card

async def test_flag_off_past_ncb_window_still_hands_off(conn: Any, make_renewal: Any) -> None:
    expiry = clock.today() - timedelta(days=100)  # past the default 90-day car window
    renewal_id = make_renewal(policy={"expiry_date": expiry.isoformat(), "ncb_percent": 25})["id"]
    send_reminder(renewal_id, "operator")
    sent = await handle_inbound(renewal_id, tap("see_options"), assistant=StubAssistant())
    assert row(conn, renewal_id)["handoff_reason"] == handlers.REASON_LAPSED
    assert "inspect the car first" in sent[-1]["body"]["text"]
    assert not any(m["kind"] == "link_button" for m in out_messages(conn, renewal_id))


# ------------------------------------------------------------------ flag on: every check passes


async def test_flag_on_a_switch_with_every_check_passing_gets_the_pay_link(conn: Any, to_summary: Any, flag_on: None) -> None:
    renewal_id = await to_summary(preissue=good_block())
    sent = await confirm(renewal_id)
    assert row(conn, renewal_id)["state"] == "payment_pending"
    assert row(conn, renewal_id)["handled_by"] != "operator"
    assert sent[-1]["kind"] == "link_button" and "/pay/" in sent[-1]["body"]["link_url"]


async def test_flag_on_staying_with_the_insurer_needs_no_kyc_link(conn: Any, to_summary: Any, flag_on: None) -> None:
    renewal_id = await to_summary(insurer="HDFC_ERGO", preissue=with_block(kyc=None))
    await confirm(renewal_id)
    assert row(conn, renewal_id)["state"] == "payment_pending"


# ------------------------------------------------------------------ flag on: KYC on switch


async def test_flag_on_a_switch_without_kyc_sends_the_insurer_link_and_a_person(
    conn: Any, to_summary: Any, flag_on: None
) -> None:
    renewal_id = await to_summary(preissue=with_block(kyc=None))
    sent = await confirm(renewal_id)
    assert_held_for_a_person(conn, renewal_id, sent, "KYC")
    links = [m for m in sent if m["kind"] == "link_button"]
    assert len(links) == 1
    assert links[0]["body"]["link_url"].startswith(checks_data.DEFAULT_KYC_LINK_BASE + "/")
    assert "simulated" in links[0]["body"]["text"]


async def test_flag_on_a_rejected_kyc_hands_off_without_a_link(conn: Any, to_summary: Any, flag_on: None) -> None:
    renewal_id = await to_summary(preissue=with_block(kyc={"insurer_code": "SBI_GENERAL", "status": "failed"}))
    sent = await confirm(renewal_id)
    assert_held_for_a_person(conn, renewal_id, sent, "KYC")
    assert not any(m["kind"] == "link_button" for m in sent)


# ------------------------------------------------------------------ flag on: NCB


@pytest.mark.parametrize("ncb", [
    None,
    {"declaration": "no_claim", "verification": "mismatch", "verified_percent": 25, "checked_on": "2026-11-24"},
    {"declaration": "claim_made", "verification": "match", "verified_percent": 25, "checked_on": "2026-11-24"},
])
async def test_flag_on_an_ncb_mismatch_or_missing_check_hands_off(
    conn: Any, to_summary: Any, flag_on: None, ncb: Any
) -> None:
    renewal_id = await to_summary(preissue=with_block(ncb=ncb))
    sent = await confirm(renewal_id)
    assert_held_for_a_person(conn, renewal_id, sent, "bonus")


# ------------------------------------------------------------------ flag on: PUC


@pytest.mark.parametrize("puc", [None, {"valid_until": "2026-11-24"}])
async def test_flag_on_an_expired_or_missing_puc_hands_off(conn: Any, to_summary: Any, flag_on: None, puc: Any) -> None:
    renewal_id = await to_summary(preissue=with_block(puc=puc))
    sent = await confirm(renewal_id)
    assert_held_for_a_person(conn, renewal_id, sent, "pollution")
    assert "DL3CAB1234" in sent[-1]["body"]["text"]


async def test_flag_on_a_puc_valid_through_today_passes(conn: Any, to_summary: Any, flag_on: None) -> None:
    renewal_id = await to_summary(preissue=with_block(puc={"valid_until": clock.today().isoformat()}))
    await confirm(renewal_id)
    assert row(conn, renewal_id)["state"] == "payment_pending"


async def test_flag_on_the_check_uses_the_day_of_the_tap(conn: Any, to_summary: Any, flag_on: None) -> None:
    """The PUC runs out between the choice and the tap: the tap is held."""
    renewal_id = await to_summary(preissue=with_block(puc={"valid_until": clock.today().isoformat()}))
    clock.advance(days=1)
    sent = await confirm(renewal_id)
    current = row(conn, renewal_id)
    assert payments(conn, renewal_id) == 0
    assert current["handled_by"] == "operator"
    assert sent  # the owner was told something; either the expired-price line or the handoff, never a pay link
    assert not any("/pay/" in (m["body"].get("link_url") or "") for m in out_messages(conn, renewal_id))


# ------------------------------------------------------------------ the person clears it


async def test_flag_on_the_pay_link_waits_until_a_person_clears_the_check(
    conn: Any, to_summary: Any, flag_on: None
) -> None:
    renewal_id = await to_summary(preissue=with_block(kyc=None))
    await confirm(renewal_id)
    assert row(conn, renewal_id)["handled_by"] == "operator"

    # Handed back without clearing: the next tap is held again; still no payment.
    assert release(renewal_id)["ok"] is True
    sent = await confirm(renewal_id)
    assert_held_for_a_person(conn, renewal_id, sent, "KYC")

    # A person clears the KYC for this insurer, then hands back: the pay link is issued.
    checks.record_clearance(conn, renewal_id, "kyc", insurer_code="SBI_GENERAL")
    assert release(renewal_id)["ok"] is True
    sent = await confirm(renewal_id)
    assert row(conn, renewal_id)["state"] == "payment_pending"
    assert sent[-1]["kind"] == "link_button" and "/pay/" in sent[-1]["body"]["link_url"]
    cleared = audit.list(conn, renewal_id, action=checks.CLEARED_ACTION)
    assert [(item["actor"], item["detail"]) for item in cleared] == [
        ("operator", {"check": "kyc", "insurer_code": "SBI_GENERAL"})
    ]


def test_a_clearance_names_a_known_check(conn: Any, make_renewal: Any) -> None:
    renewal_id = make_renewal()["id"]
    with pytest.raises(ValueError):
        checks.record_clearance(conn, renewal_id, "everything")
    with pytest.raises(ValueError):
        checks.record_clearance(conn, renewal_id, "kyc")  # KYC is cleared for one insurer
    assert audit.list(conn, renewal_id, action=checks.CLEARED_ACTION) == []


async def test_a_tap_while_a_person_holds_it_creates_no_payment(conn: Any, to_summary: Any, flag_on: None) -> None:
    renewal_id = await to_summary(preissue=with_block(puc=None))
    await confirm(renewal_id)
    await confirm(renewal_id)  # tapped again while the person holds the conversation
    assert payments(conn, renewal_id) == 0


# ------------------------------------------------------------------ flag on: break-in


async def test_flag_on_a_lapse_beyond_the_threshold_gets_the_self_inspection_link_before_any_pay_link(
    conn: Any, make_renewal: Any, flag_on: None
) -> None:
    days = checks_data.BREAK_IN_THRESHOLD_DAYS + 1
    expiry = clock.today() - timedelta(days=days)
    renewal_id = make_renewal(policy={"expiry_date": expiry.isoformat()}, record={"preissue": good_block()})["id"]
    send_reminder(renewal_id, "operator")
    sent = await handle_inbound(renewal_id, tap("see_options"), assistant=StubAssistant())
    current = row(conn, renewal_id)
    assert current["handled_by"] == "operator" and "inspection" in current["handoff_reason"]
    links = [m for m in sent if m["kind"] == "link_button"]
    assert len(links) == 1 and links[0]["body"]["link_url"].startswith(checks_data.DEFAULT_INSPECTION_LINK_BASE + "/")
    assert "simulated" in links[0]["body"]["text"] and "asked a member of the" in links[0]["body"]["text"]
    assert payments(conn, renewal_id) == 0
    assert not any(m["kind"] == "list" for m in out_messages(conn, renewal_id))  # no prices for a lapsed policy


async def test_flag_on_a_lapse_within_the_threshold_offers_rescue_prices(
    conn: Any, make_renewal: Any, flag_on: None
) -> None:
    """RR-169: within the break-in threshold and NCB window, prices (then pay) are offered."""
    expiry = clock.today() - timedelta(days=max(1, checks_data.BREAK_IN_THRESHOLD_DAYS))
    renewal_id = make_renewal(policy={"expiry_date": expiry.isoformat(), "ncb_percent": 25})["id"]
    send_reminder(renewal_id, "operator")
    sent = await handle_inbound(renewal_id, tap("see_options"), assistant=StubAssistant())
    assert row(conn, renewal_id)["handled_by"] != "operator"
    assert any(m["kind"] == "list" for m in sent)
    assert not any(m["kind"] == "link_button" and "self-inspection" in (m["body"].get("link_url") or "") for m in sent)


async def test_flag_on_an_approved_inspection_offers_rescue_prices_while_ncb_keepable(
    conn: Any, make_renewal: Any, flag_on: None
) -> None:
    """RR-169: once break-in is cleared and NCB is still keepable, prices are offered (rescue / one-tap pay)."""
    expiry = clock.today() - timedelta(days=checks_data.BREAK_IN_THRESHOLD_DAYS + 3)
    block = dict(good_block(), inspection={"status": "approved"})
    renewal_id = make_renewal(
        policy={"expiry_date": expiry.isoformat(), "ncb_percent": 25}, record={"preissue": block}
    )["id"]
    send_reminder(renewal_id, "operator")
    sent = await handle_inbound(renewal_id, tap("see_options"), assistant=StubAssistant())
    assert row(conn, renewal_id)["handled_by"] != "operator"
    assert any(m["kind"] == "list" for m in sent)


# ------------------------------------------------------------------ no ID numbers, ever


async def test_a_planted_id_number_is_never_echoed_or_stored(conn: Any, to_summary: Any, flag_on: None) -> None:
    block = with_block(kyc={"insurer_code": "SBI_GENERAL", "status": "pending", "document_number": PLANTED_ID,
                            "id_number": PLANTED_ID_2})
    renewal_id = await to_summary(preissue=block, kyc={"status": "on_record", "id_number": PLANTED_ID})
    await confirm(renewal_id)
    assert row(conn, renewal_id)["handled_by"] == "operator"  # the check did run and held the pay link

    tables = {
        "messages": "SELECT body, tool_calls, sources FROM messages",
        "audit_log": "SELECT detail FROM audit_log",
        "v2_outbox": "SELECT payload FROM v2_outbox",
        "handoff": "SELECT handoff_reason, handoff_summary FROM renewals",
    }
    for name, sql in tables.items():
        dump = json.dumps([list(item) for item in conn.execute(sql).fetchall()])
        for planted in (PLANTED_ID, PLANTED_ID_2, PLANTED_ID_2.replace(" ", "")):
            assert planted not in dump, f"{planted!r} found in {name}"


async def test_an_id_number_the_owner_types_is_never_echoed_back(conn: Any, make_renewal: Any, flag_on: None) -> None:
    """With the simulated assistant: no outbound message, tool call or source carries a typed or recorded ID number.

    The owner's own inbound message is stored as they typed it (app/engine/conversation.py, outside this ticket):
    see the RR-73 report for the follow-up that would mask it.
    """
    renewal_id = make_renewal(kyc={"status": "on_record", "id_number": PLANTED_ID})["id"]
    send_reminder(renewal_id, "operator")
    for text in ("what is my kyc status", f"my PAN is {PLANTED_ID}, is that ok?", "tell me about my policy and my id"):
        await handle_inbound(renewal_id, InboundMessage(kind="text", text=text))
    rows = conn.execute(
        "SELECT body, tool_calls, sources FROM messages WHERE renewal_id = ? AND direction = 'out'", (renewal_id,)
    ).fetchall()
    assert rows
    assert PLANTED_ID not in json.dumps([list(item) for item in rows])
    tool_rows = conn.execute("SELECT tool_calls FROM messages WHERE renewal_id = ?", (renewal_id,)).fetchall()
    assert PLANTED_ID not in json.dumps([item["tool_calls"] for item in tool_rows])


async def test_the_chat_never_asks_for_an_id_number(conn: Any, to_summary: Any, flag_on: None) -> None:
    renewal_id = await to_summary(preissue=with_block(kyc=None))
    await confirm(renewal_id)
    for message in out_messages(conn, renewal_id):
        text = message["body"].get("text", "").lower()
        for word in ("aadhaar", "pan number", "pan card", "your id number", "upload"):
            assert word not in text


# ------------------------------------------------------------------ hinglish


async def test_flag_on_the_handoff_speaks_hinglish_to_a_hinglish_owner(conn: Any, to_summary: Any, flag_on: None) -> None:
    renewal_id = await to_summary(preissue=with_block(puc=None), language="hinglish")
    sent = await confirm(renewal_id)
    assert checks_data.OWNER_TEXT["puc"]["hinglish"].split("{")[0][:20] in sent[-1]["body"]["text"]
