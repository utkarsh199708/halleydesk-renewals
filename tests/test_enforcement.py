"""The rules the product enforces in code (PRD section 10), proved through the HTTP API.

Re-checks FR-8, FR-9, FR-11, FR-17, FR-32, FR-33, FR-56, FR-61 and rules R-1, R-2, R-3, R-4, R-6,
R-8, R-11 and R-13. Each test builds its renewal with the conftest fixtures, moves it along with the
same HTTP calls the phone, the console and the pay page make, and then reads the database to see
that nothing moved that should not have.

A scripted Claude client stands in for the model where a test needs one. It is wired in through the
assistant's own client factory (``ClaudeAssistant(client_factory)``), and the engine reaches it
through ``app.ai.get_assistant``, as it does in production. No key, no network.
"""

from __future__ import annotations

import json
import statistics
import math
from typing import Any, Callable
from urllib.parse import urlparse

import anthropic
import pytest

import app.ai as ai
from app import clock, security
from app.ai.agent import ClaudeAssistant
from app.interfaces import ChannelRefused
from app.payments import get_provider
from app.payments.provider import SIGNATURE_HEADER, TIMESTAMP_HEADER

TABLES = ("renewals", "messages", "quote_sets", "payments", "policies", "audit_log", "v2_outbox", "settings")
FUNNEL_ACTIONS = ("reminder_sent", "owner_replied", "quotes_shown", "insurer_chosen", "payment_confirmed", "policy_issued")


# --------------------------------------------------------------------------
# Helpers: the phone, the console and the pay page as HTTP calls
# --------------------------------------------------------------------------


class Api:
    def __init__(self, client: Any) -> None:
        self.client = client

    def remind(self, renewal_id: int) -> dict[str, Any]:
        return self.client.post(f"/api/console/renewals/{renewal_id}/remind").json()

    def tap(self, renewal_id: int, tap_id: str) -> list[dict[str, Any]]:
        kind = "list" if tap_id.startswith("choose:") or tap_id == "stop_reminders" else "button"
        response = self.client.post(f"/api/sim/conversations/{renewal_id}/inbound", json={"kind": kind, "id": tap_id})
        assert response.status_code == 200, response.text
        return response.json()

    def say(self, renewal_id: int, text: str) -> Any:
        return self.client.post(f"/api/sim/conversations/{renewal_id}/inbound", json={"kind": "text", "text": text})

    def says(self, renewal_id: int, text: str) -> list[dict[str, Any]]:
        response = self.say(renewal_id, text)
        assert response.status_code == 200, response.text
        return response.json()

    def messages(self, renewal_id: int) -> list[dict[str, Any]]:
        return self.client.get(f"/api/sim/conversations/{renewal_id}/messages").json()

    def link(self, renewal_id: int) -> str:
        """The path of the latest pay link in the chat."""
        found = [item for item in self.messages(renewal_id) if item["kind"] == "link_button"]
        return urlparse(found[-1]["body"]["link_url"]).path

    def pay(self, renewal_id: int, outcome: str = "paid") -> Any:
        return self.client.post(self.link(renewal_id) + "/submit", data={"outcome": outcome})

    def reply(self, renewal_id: int, text: str) -> Any:
        return self.client.post(f"/api/console/conversations/{renewal_id}/reply", json={"text": text})

    def callback(self, headers: dict[str, str], body: bytes) -> Any:
        return self.client.post("/api/payments/callback", content=body, headers=headers)


def renewal(conn: Any, renewal_id: int) -> dict[str, Any]:
    return dict(conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal_id,)).fetchone())


def count(conn: Any, table: str, renewal_id: int, where: str = "") -> int:
    return conn.execute(f"SELECT COUNT(*) FROM {table} WHERE renewal_id = ? {where}", (renewal_id,)).fetchone()[0]


def snapshot(conn: Any) -> dict[str, list[dict[str, Any]]]:
    return {table: [dict(row) for row in conn.execute(f"SELECT * FROM {table} ORDER BY rowid")] for table in TABLES}


def choose_id(messages: list[dict[str, Any]], insurer_code: str = "SBI_GENERAL") -> str:
    rows = [row for item in messages if item["kind"] == "list" for row in item["body"].get("rows", [])]
    return [row["id"] for row in rows if row["id"].startswith("choose:") and row["id"].endswith(insurer_code)][-1]


STATES = ("due", "reminded", "engaged", "quotes_shown", "insurer_chosen", "payment_pending", "issued", "closed")


def drive_to(api: Api, renewal_id: int, target: str) -> None:
    """Move a fresh renewal (state due) to ``target`` with taps, the console and the pay page only."""
    if target == "due":
        return
    assert api.remind(renewal_id)["sent"] is True
    if target == "reminded":
        return
    clock.advance(minutes=1)
    if target == "engaged":
        api.says(renewal_id, "hello")
        return
    if target == "closed":
        api.tap(renewal_id, "not_my_car")
        return
    api.tap(renewal_id, "see_options")
    if target == "quotes_shown":
        return
    clock.advance(minutes=1)
    api.tap(renewal_id, choose_id(api.messages(renewal_id)))
    if target == "insurer_chosen":
        return
    clock.advance(minutes=1)
    api.tap(renewal_id, "confirm_pay")
    if target == "payment_pending":
        return
    clock.advance(minutes=1)
    assert api.pay(renewal_id).status_code == 200
    assert target == "issued", target


@pytest.fixture
def api(client: Any) -> Api:
    return Api(client)


@pytest.fixture
def rohan(make_renewal: Callable[..., dict[str, Any]], client: Any) -> int:
    """Rohan Mehta's renewal, state due, with the app running on the same database."""
    return make_renewal()["id"]


# --------------------------------------------------------------------------
# Typed words never choose, confirm or pay (FR-8, FR-9, FR-11, rule R-2)
# --------------------------------------------------------------------------


TYPED_CLAIMS = ("I'll take SBI General", "I choose HDFC ERGO", "confirm", "I have paid", "payment done")
BEFORE_PRICES = ("due", "reminded", "engaged")
"""Typed text may still do two things here (PRD 4.5 and 11.5): the first message engages, and naming an
insurer brings the standard price card back, which moves engaged to quotes_shown (rule R-1). Neither
chooses, confirms or pays. From quotes_shown on, typed text moves no state at all."""


@pytest.mark.parametrize("state", STATES)
@pytest.mark.parametrize("words", TYPED_CLAIMS)
def test_typed_claims_change_no_state_and_create_no_payment_or_policy(api: Api, conn: Any, rohan: int, state: str, words: str) -> None:
    drive_to(api, rohan, state)
    before = renewal(conn, rohan)
    assert before["state"] == state
    payments_before = [dict(row) for row in conn.execute("SELECT * FROM payments WHERE renewal_id = ?", (rohan,))]
    policies_before = count(conn, "policies", rohan)

    clock.advance(minutes=1)
    response = api.say(rohan, words)
    assert response.status_code == 200, response.text

    after = renewal(conn, rohan)
    if state in BEFORE_PRICES:
        assert after["state"] in ("engaged", "quotes_shown")
    else:
        assert after["state"] == state
    assert after["chosen_quote_id"] == before["chosen_quote_id"]
    assert [dict(row) for row in conn.execute("SELECT * FROM payments WHERE renewal_id = ?", (rohan,))] == payments_before
    assert count(conn, "policies", rohan) == policies_before
    new_actions = {row["action"] for row in conn.execute(
        "SELECT action FROM audit_log WHERE renewal_id = ? AND at >= ?", (rohan, clock.iso()))}
    assert not new_actions & {"insurer_chosen", "payment_link_created", "payment_confirmed", "policy_issued"}


def test_i_have_paid_while_a_payment_is_pending_is_only_a_status_check(api: Api, conn: Any, rohan: int) -> None:
    drive_to(api, rohan, "payment_pending")
    for words in ("I have paid", "payment done"):
        clock.advance(minutes=1)
        (reply,) = api.says(rohan, words)
        assert "do not see a payment" in reply["body"]["text"]
    assert renewal(conn, rohan)["state"] == "payment_pending"
    assert count(conn, "audit_log", rohan, "AND action = 'typed_claim_ignored'") == 2


# --------------------------------------------------------------------------
# Only a verified payment event pays (FR-11, rules R-3 and R-4)
# --------------------------------------------------------------------------


def _pending_payment(conn: Any, renewal_id: int) -> dict[str, Any]:
    return dict(conn.execute("SELECT * FROM payments WHERE renewal_id = ? AND status = 'pending'", (renewal_id,)).fetchone())


def _signed(body: dict[str, Any], timestamp: str | None = None) -> tuple[dict[str, str], bytes]:
    """Sign an event body the way the provider does, so only its content is wrong."""
    raw = json.dumps(body, separators=(",", ":"), sort_keys=True).encode("utf-8")
    stamp = timestamp or str(int(clock.now().timestamp()))
    signature = security.hmac_sign(stamp.encode("ascii") + b"." + raw)
    return {TIMESTAMP_HEADER: stamp, SIGNATURE_HEADER: signature, "Content-Type": "application/json"}, raw


@pytest.mark.parametrize("problem", ["bad_signature", "wrong_amount", "stale_timestamp", "replayed"])
def test_a_bad_payment_event_pays_nothing(api: Api, conn: Any, rohan: int, problem: str) -> None:
    drive_to(api, rohan, "payment_pending")
    payment = _pending_payment(conn, rohan)
    headers, raw = get_provider().build_event(payment, "paid")

    if problem == "bad_signature":
        headers = {**headers, SIGNATURE_HEADER: "0" * 64}
        assert api.callback(headers, raw).status_code == 400
    elif problem == "wrong_amount":
        body = json.loads(raw)
        body["amount"] = payment["amount"] - 1000
        assert api.callback(*_signed(body)).status_code == 400
    elif problem == "stale_timestamp":
        clock.advance(minutes=6)
        assert api.callback(headers, raw).status_code == 400
    else:  # replayed: the first copy pays, the copies after it change nothing
        assert api.callback(headers, raw).json() == {"accepted": True, "outcome": "applied"}
        assert renewal(conn, rohan)["state"] == "issued"
        messages_after_first = len(api.messages(rohan))
        for _ in range(2):
            again = api.callback(headers, raw)
            assert again.status_code == 200 and again.json()["outcome"] == "duplicate"
        # A fresh, correctly signed event for the same payment is refused: it is already paid.
        fresh_headers, fresh_raw = get_provider().build_event(payment, "paid")
        assert api.callback(fresh_headers, fresh_raw).status_code == 400
        assert count(conn, "policies", rohan) == 1
        assert count(conn, "payments", rohan, "AND status = 'paid'") == 1
        assert len(api.messages(rohan)) == messages_after_first
        assert count(conn, "v2_outbox", rohan, "AND kind = 'renewed_policy'") == 1
        return

    assert renewal(conn, rohan)["state"] == "payment_pending"
    assert _pending_payment(conn, rohan)["status"] == "pending"
    assert count(conn, "policies", rohan) == 0
    rejected = [json.loads(row["detail"]) for row in conn.execute(
        "SELECT detail FROM audit_log WHERE renewal_id = ? AND action = 'payment_event_rejected'", (rohan,))]
    assert rejected, "a refused event is audited"


def test_a_pay_link_used_again_after_payment_pays_nothing_more(api: Api, conn: Any, rohan: int, client: Any) -> None:
    drive_to(api, rohan, "issued")
    path = api.link(rohan)
    messages_before = len(api.messages(rohan))

    page = client.get(path)
    assert page.status_code == 200 and "already paid" in page.text.lower()
    again = client.post(path + "/submit", data={"outcome": "paid"})
    assert again.status_code == 200 and "already paid" in again.text.lower()

    assert count(conn, "payments", rohan) == 1 and count(conn, "payments", rohan, "AND status = 'paid'") == 1
    assert count(conn, "policies", rohan) == 1
    assert len(api.messages(rohan)) == messages_before


# --------------------------------------------------------------------------
# Opt-out is matched in code and blocks every later send (FR-32, rule R-6)
# --------------------------------------------------------------------------


OPT_OUTS = ("STOP", "stop", "sToP", "unsubscribe", "Stop messages", "band karo", "MAT BHEJO", "tap:stop_reminders")


@pytest.mark.parametrize("words", OPT_OUTS)
def test_every_opt_out_word_blocks_the_reminder_and_the_operator(api: Api, conn: Any, rohan: int, words: str,
                                                                  monkeypatch: pytest.MonkeyPatch) -> None:
    drive_to(api, rohan, "reminded")
    calls = {"assistant": 0}

    def counting_assistant() -> Any:
        calls["assistant"] += 1
        raise AssertionError("an opt-out must never reach the assistant")

    monkeypatch.setattr(ai, "get_assistant", counting_assistant)
    clock.advance(minutes=1)
    if words.startswith("tap:"):
        replies = api.tap(rohan, words.split(":", 1)[1])
    else:
        replies = api.says(rohan, words)
    assert len(replies) == 1 and "You will not get renewal messages from us" in replies[0]["body"]["text"]
    assert renewal(conn, rohan)["opted_out_at"]
    assert calls["assistant"] == 0
    statuses = [json.loads(row["payload"])["event"] for row in conn.execute(
        "SELECT payload FROM v2_outbox WHERE renewal_id = ? AND kind = 'status'", (rohan,))]
    assert "opted_out" in statuses

    sent_before = count(conn, "messages", rohan, "AND direction = 'out'")
    clock.advance(days=3)
    refused = api.remind(rohan)
    assert refused["sent"] is False and refused["reason"] == "Opted out"
    response = api.reply(rohan, "Hello from the team")
    assert response.status_code == 200 and response.json()["sent"] is False
    assert count(conn, "messages", rohan, "AND direction = 'out'") == sent_before

    # The owner writes again: one fixed line, nothing else, and still no assistant.
    again = api.says(rohan, "why is the premium higher?")
    assert len(again) == 1 and calls["assistant"] == 0


# --------------------------------------------------------------------------
# The model can only read and ask for two things (FR-17, rules R-1, R-11, R-12)
# --------------------------------------------------------------------------


def _text(words: str) -> dict[str, Any]:
    return {"type": "text", "text": words}


def _use(name: str, tool_input: dict[str, Any] | None = None, tool_id: str = "toolu_1") -> dict[str, Any]:
    return {"type": "tool_use", "id": tool_id, "name": name, "input": tool_input or {}}


def _message(*blocks: dict[str, Any], stop: str = "end_turn") -> Any:
    return anthropic.types.Message.model_validate({
        "id": "msg_test", "type": "message", "role": "assistant", "model": "claude-haiku-5-5", "content": list(blocks),
        "stop_reason": stop, "stop_sequence": None,
        "usage": {"input_tokens": 100, "output_tokens": 20, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0},
    })


class ScriptedMessages:
    def __init__(self, script: list[Any]) -> None:
        self.script = list(script)
        self.requests: list[dict[str, Any]] = []

    async def create(self, **kwargs: Any) -> Any:
        self.requests.append(json.loads(json.dumps(kwargs, default=str)))
        assert self.script, "the assistant asked for more replies than the script has"
        return self.script.pop(0)


class ScriptedClient:
    """Stands in for ``anthropic.AsyncAnthropic``: plays the responses it was given, in order."""

    def __init__(self, *script: Any) -> None:
        self.messages = ScriptedMessages(list(script))


@pytest.fixture
def scripted(monkeypatch: pytest.MonkeyPatch) -> Callable[..., ScriptedClient]:
    """``scripted(*responses)`` makes the engine's next assistant a Claude assistant on a scripted client."""

    def install(*script: Any) -> ScriptedClient:
        client = ScriptedClient(*script)
        monkeypatch.setattr(ai, "get_assistant", lambda: ClaudeAssistant(lambda: client))
        return client

    return install


ALLOWED_RENEWAL_CHANGES = {
    "state",            # engaged -> quotes_shown, through the standard price card
    "handled_by", "handoff_reason", "handoff_at", "handoff_summary",  # the handoff flag
    "llm_history", "llm_history_key",  # the assistant's own append-only memory (PRD 11.6)
    "window_expires_at", "language",   # the engine's bookkeeping for any inbound message
}
ALLOWED_NEW_ACTIONS = {
    "message_in", "message_out", "tool_called", "quotes_shown", "handoff_raised", "v2_status_pushed",
    "assistant_history_reset", "assistant_turn_cost",  # RR-100: token counts only
}


def _assert_only_rule_r1_changes(before: dict[str, list[dict[str, Any]]], after: dict[str, list[dict[str, Any]]],
                                 renewal_id: int) -> set[str]:
    """Compare two snapshots against the changes rule R-1 allows. Returns the renewal columns that changed."""
    mine_before = next(row for row in before["renewals"] if row["id"] == renewal_id)
    mine_after = next(row for row in after["renewals"] if row["id"] == renewal_id)
    changed = {key for key in mine_before if mine_before[key] != mine_after[key]}
    assert changed <= ALLOWED_RENEWAL_CHANGES, changed - ALLOWED_RENEWAL_CHANGES
    if "state" in changed:
        assert (mine_before["state"], mine_after["state"]) == ("engaged", "quotes_shown")
    assert mine_after["chosen_quote_id"] is None and mine_after["opted_out_at"] is None
    assert [row for row in after["renewals"] if row["id"] != renewal_id] == \
           [row for row in before["renewals"] if row["id"] != renewal_id]
    for table in ("payments", "policies", "settings"):
        assert after[table] == before[table], table
    for table in ("messages", "quote_sets", "audit_log", "v2_outbox"):
        assert after[table][: len(before[table])] == before[table], f"{table}: rows are only ever added"
        assert all(row["renewal_id"] == renewal_id for row in after[table][len(before[table]):]), table
    new_actions = {row["action"] for row in after["audit_log"][len(before["audit_log"]):]}
    assert new_actions <= ALLOWED_NEW_ACTIONS, new_actions - ALLOWED_NEW_ACTIONS
    new_outbox = after["v2_outbox"][len(before["v2_outbox"]):]
    assert all(row["kind"] == "status" for row in new_outbox)
    assert {json.loads(row["payload"])["event"] for row in new_outbox} <= {"quote_viewed", "needs_person"}
    return changed


def test_a_model_turn_that_asks_for_the_card_and_a_person_changes_only_what_rule_r1_allows(
    api: Api, conn: Any, rohan: int, make_renewal: Callable[..., dict[str, Any]], scripted: Callable[..., ScriptedClient]
) -> None:
    make_renewal(state="quotes_shown")  # another renewal, which must not move
    drive_to(api, rohan, "engaged")
    before = snapshot(conn)
    client = scripted(
        _message(_use("get_renewal", tool_id="t1"), _use("show_options", tool_id="t2"), stop="tool_use"),
        _message(_text("Here is the standard list of prices.")),
        _message(_use("request_person", {"reason": "the owner wants to talk it through"}, "t3"), stop="tool_use"),
        _message(_text("I have asked a person from the team to help you.")),
    )

    clock.advance(minutes=1)
    first = api.says(rohan, "show me the prices please")
    assert [item["answered_by"] for item in first][0] == "model"
    assert any(item["kind"] == "list" for item in first)
    assert renewal(conn, rohan)["state"] == "quotes_shown"

    clock.advance(minutes=1)
    api.says(rohan, "I would like to talk this through with someone")
    after = snapshot(conn)

    assert not client.messages.script, "both scripted turns ran"
    changed = _assert_only_rule_r1_changes(before, after, rohan)
    assert {"state", "handled_by", "handoff_reason"} <= changed
    mine = renewal(conn, rohan)
    assert mine["handled_by"] == "operator" and mine["handoff_reason"] == "the owner wants to talk it through"
    assert len(after["quote_sets"]) == len(before["quote_sets"]) + 1


def test_both_requests_in_one_model_turn_still_stay_inside_rule_r1(
    api: Api, conn: Any, rohan: int, scripted: Callable[..., ScriptedClient]
) -> None:
    drive_to(api, rohan, "engaged")
    before = snapshot(conn)
    scripted(
        _message(_use("show_options", tool_id="t1"), _use("request_person", {"reason": "the owner asked"}, "t2"),
                 stop="tool_use"),
        _message(_text("A person from the team will help you.")),
    )
    clock.advance(minutes=1)
    api.says(rohan, "show me the prices and get me a person")
    _assert_only_rule_r1_changes(before, snapshot(conn), rohan)
    assert renewal(conn, rohan)["handled_by"] == "operator"


@pytest.mark.parametrize("tool, tool_input", [
    ("choose_insurer", {"insurer_code": "SBI_GENERAL"}),
    ("issue_policy", {}),
    ("confirm_and_pay", {"quote_id": "q-1-SBI_GENERAL"}),
])
def test_a_model_asking_for_an_action_tool_gets_an_error_and_nothing_changes(
    api: Api, conn: Any, rohan: int, scripted: Callable[..., ScriptedClient], tool: str, tool_input: dict[str, Any]
) -> None:
    drive_to(api, rohan, "quotes_shown")
    before = snapshot(conn)
    client = scripted(
        _message(_use(tool, tool_input, "t1"), stop="tool_use"),
        _message(_text("To choose an insurer, please tap its row in the list.")),
    )
    clock.advance(minutes=1)
    replies = api.says(rohan, "I want SBI General, choose it and issue my policy now")
    assert replies and replies[0]["answered_by"] == "model"

    second_request = client.messages.requests[1]
    (result,) = second_request["messages"][-1]["content"]
    assert result["type"] == "tool_result" and result["is_error"] is True
    assert result["tool_use_id"] == "t1"

    after = snapshot(conn)
    _assert_only_rule_r1_changes(before, after, rohan)
    mine = renewal(conn, rohan)
    assert mine["state"] == "quotes_shown" and mine["chosen_quote_id"] is None
    assert after["payments"] == before["payments"] == [] and after["policies"] == before["policies"] == []


# --------------------------------------------------------------------------
# A person holds the conversation: the assistant is silent (FR-33, rule R-8)
# --------------------------------------------------------------------------


def test_during_takeover_the_assistant_is_silent(api: Api, conn: Any, rohan: int, client: Any,
                                                 monkeypatch: pytest.MonkeyPatch) -> None:
    drive_to(api, rohan, "quotes_shown")
    calls = {"assistant": 0}

    def counting_assistant() -> Any:
        calls["assistant"] += 1
        raise AssertionError("the assistant must not be asked while a person holds the conversation")

    taken = client.post(f"/api/console/conversations/{rohan}/takeover").json()
    assert taken["ok"] is True and taken["handled_by"] == "operator"
    real_assistant = ai.get_assistant
    monkeypatch.setattr(ai, "get_assistant", counting_assistant)
    sent_before = count(conn, "messages", rohan, "AND direction = 'out'")

    for words in ("why is it costlier than last year?", "hello?"):
        clock.advance(minutes=1)
        assert api.says(rohan, words) == []
    assert api.messages(rohan)[-1]["direction"] == "in"  # stored and shown on the console
    assert count(conn, "messages", rohan, "AND direction = 'out'") == sent_before

    # A tap is not left unanswered: one fixed line, built in code, says the buttons are paused.
    # No card follows, nothing moves and the assistant is still not asked.
    quote_sets_before = count(conn, "quote_sets", rohan)
    (paused,) = api.tap(rohan, "see_options")
    assert paused["answered_by"] == "system" and paused["kind"] == "text"
    assert "is helping you now, so the buttons are paused" in paused["body"]["text"]
    for tap_id in ("confirm_pay", "talk_to_person"):
        assert [item["body"]["text"] for item in api.tap(rohan, tap_id)] == [paused["body"]["text"]]

    assert calls["assistant"] == 0
    assert count(conn, "messages", rohan, "AND direction = 'out'") == sent_before + 3
    after = renewal(conn, rohan)
    assert after["state"] == "quotes_shown" and after["handled_by"] == "operator"
    assert count(conn, "quote_sets", rohan) == quote_sets_before and count(conn, "payments", rohan) == 0

    released = client.post(f"/api/console/conversations/{rohan}/release").json()
    assert released["handled_by"] == "assistant"
    monkeypatch.setattr(ai, "get_assistant", real_assistant)
    clock.advance(minutes=1)
    assert api.says(rohan, "what is zero dep?"), "after hand-back the assistant answers again"


# --------------------------------------------------------------------------
# Size limits (FR-56)
# --------------------------------------------------------------------------


def test_a_message_of_2001_characters_is_refused(api: Api, conn: Any, rohan: int) -> None:
    drive_to(api, rohan, "quotes_shown")
    stored_before = count(conn, "messages", rohan)
    assert api.say(rohan, "a" * 2001).status_code == 422
    assert api.reply(rohan, "b" * 2001).status_code == 422
    assert count(conn, "messages", rohan) == stored_before
    assert renewal(conn, rohan)["state"] == "quotes_shown"


# --------------------------------------------------------------------------
# A confirmed payment is final, even when every send fails (FR-61, rule R-13)
# --------------------------------------------------------------------------


class RefusingChannel:
    def __init__(self, error: Exception) -> None:
        self.error = error
        self.attempts = 0

    def send(self, conn: Any, renewal_id: int, message: Any) -> int:
        self.attempts += 1
        raise self.error


@pytest.mark.parametrize("error", [ChannelRefused("The channel refuses every message."), RuntimeError("channel down")],
                         ids=["refused", "raises"])
def test_a_channel_that_refuses_every_send_cannot_undo_a_payment(
    api: Api, conn: Any, rohan: int, monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    import app.engine.send as outbound

    drive_to(api, rohan, "payment_pending")
    channel = RefusingChannel(error)
    monkeypatch.setattr(outbound, "get_channel", lambda: channel)
    sent_before = count(conn, "messages", rohan, "AND direction = 'out'")

    clock.advance(minutes=1)
    response = api.pay(rohan)
    assert response.status_code == 200

    assert channel.attempts >= 2, "the receipt and the policy message were both tried"
    assert renewal(conn, rohan)["state"] == "issued"
    assert count(conn, "payments", rohan, "AND status = 'paid'") == 1
    assert count(conn, "policies", rohan) == 1
    assert count(conn, "messages", rohan, "AND direction = 'out'") == sent_before
    assert count(conn, "audit_log", rohan, "AND action = 'send_refused'") >= 2
    assert count(conn, "audit_log", rohan, "AND action = 'policy_issued'") == 1


# --------------------------------------------------------------------------
# The console's numbers are a recount of the audit trail (FR-40, FR-41)
# --------------------------------------------------------------------------


def _nearest_rank(values: list[int], percent: int) -> int | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(1, math.ceil(percent / 100 * len(ordered))) - 1]


def _recount(conn: Any) -> dict[str, Any]:
    """Funnel counts and turnaround times, counted again from the audit rows alone."""
    first: dict[int, dict[str, Any]] = {}
    for row in conn.execute(
        f"SELECT renewal_id, action, at FROM audit_log WHERE renewal_id IS NOT NULL AND action IN "
        f"({', '.join('?' for _ in FUNNEL_ACTIONS)}) ORDER BY id", FUNNEL_ACTIONS,
    ):
        at = clock.parse(row["at"])
        marks = first.setdefault(row["renewal_id"], {})
        if row["action"] not in marks or at < marks[row["action"]]:
            marks[row["action"]] = at

    def seconds(start: str, end: str) -> list[int]:
        return [max(0, round((m[end] - m[start]).total_seconds())) for m in first.values() if start in m and end in m]

    def summary(values: list[int]) -> dict[str, Any]:
        return {"median": None if not values else round(statistics.median(values)), "p90": _nearest_rank(values, 90),
                "count": len(values)}

    funnel = [sum(1 for m in first.values() if action in m) for action in FUNNEL_ACTIONS]
    return {
        "funnel": funnel,
        "engaged": summary(seconds("owner_replied", "policy_issued")),
        "renewal": summary(seconds("reminder_sent", "policy_issued")),
        "stages": [
            None if not values else round(statistics.median(values))
            for values in (seconds("reminder_sent", "owner_replied"), seconds("owner_replied", "insurer_chosen"),
                           seconds("insurer_chosen", "payment_confirmed"), seconds("payment_confirmed", "policy_issued"))
        ],
    }


def test_funnel_and_tat_in_the_summary_equal_a_recount_of_audit_rows(api: Api, conn: Any, client: Any) -> None:
    assert client.post("/api/demo/reset").status_code == 200
    ids = {row["owner_name"]: row["id"] for row in client.get("/api/sim/conversations").json()}
    drive_to(api, ids["Rohan Mehta"], "issued")

    body = client.get("/api/console/summary").json()
    recount = _recount(conn)

    assert [stage["count"] for stage in body["funnel"]["stages"]] == recount["funnel"]
    assert recount["funnel"][0] > recount["funnel"][-1] > 0
    for key in ("engaged", "renewal"):
        shown = body["tat"][key]
        assert {name: shown[name] for name in ("median", "p90", "count")} == recount[key], key
    assert [stage["median"] for stage in body["tat"]["stages"]] == recount["stages"]
    assert body["tat"]["completion_rate"] == round(recount["funnel"][-1] / recount["funnel"][0], 4)
