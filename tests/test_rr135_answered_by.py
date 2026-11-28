"""RR-135: every reply and event records who answered, ``rules`` or ``model``. Synthetic data, no key, no network."""

from __future__ import annotations

import pytest

from app import audit
from app.engine import send as outbound


def test_one_constant_pair_in_one_place() -> None:
    assert (audit.AnsweredBy.RULES, audit.AnsweredBy.MODEL) == ("rules", "model")
    assert audit.AnsweredBy.PAIR == outbound.ANSWERED_BY == ("rules", "model")


@pytest.mark.parametrize(
    ("column", "direction", "expected"),
    [
        ("model", "out", "model"),
        ("system", "out", "rules"),      # fixed cards, taps, opt-out lines, reminders
        ("simulated", "out", "rules"),   # the rule-based assistant, and a model draft replaced by a rule
        ("owner", "in", None),           # the owner's own words are nobody's answer
        ("operator", "out", None),       # a person, not rules and not model
        ("weird-old-value", "out", "rules"),  # an old or unknown row reads as rules
        (None, "out", "rules"),
    ],
)
def test_reply_kind(column, direction, expected) -> None:
    assert audit.AnsweredBy.reply(column, direction) == expected


def test_message_dict_carries_the_kind(conn, make_renewal) -> None:
    renewal = make_renewal()
    for who, kind in (("model", "model"), ("system", "rules"), ("simulated", "rules")):
        conn.execute(
            "INSERT INTO messages (renewal_id, direction, kind, category, body, answered_by, status, at)"
            " VALUES (?, 'out', 'text', 'session', '{\"text\": \"x\"}', ?, 'sent', '2026-11-28T10:00:00+05:30')",
            (renewal["id"], who),
        )
    rows = conn.execute("SELECT * FROM messages WHERE renewal_id = ? ORDER BY id", (renewal["id"],)).fetchall()
    assert [outbound.message_dict(r)["answered_by_kind"] for r in rows] == ["model", "rules", "rules"]
    assert all(outbound.message_dict(r)["answered_by"] in ("model", "system", "simulated") for r in rows)


def test_audit_rows_read_rules_for_rule_decided_events(client, conn, make_renewal) -> None:
    rid = make_renewal()["id"]
    actions = ("opted_out", "opted_in", "handoff_raised", "sends_paused", "send_refused", "reminder_refused",
               "opt_out_confirm_offered", "unknown_tap", "assistant_fallback")
    for action in actions:
        audit.record(conn, rid, "system", action, {})
    audit.record(conn, rid, "assistant", "message_out", {"message_id": 1})
    audit.record(conn, rid, "simulated_assistant", "message_out", {"message_id": 2})
    audit.record(conn, rid, "system", "message_out", {"message_id": 3})
    audit.record(conn, rid, "operator", "message_out", {"message_id": 4})
    audit.record(conn, rid, "payment_provider", "payment_confirmed", {})
    conn.commit()
    got = [row["answered_by"] for row in client.get(f"/api/console/audit?renewal_id={rid}&limit=100").json()["rows"]][::-1]
    assert got == ["rules"] * len(actions) + ["model", "rules", "rules", None, None]
    shown = client.get(f"/api/console/renewals/{rid}").json()["audit"]
    assert [row["answered_by"] for row in shown][: len(actions)] == ["rules"] * len(actions)
    assert all(row["detail"]["answered_by"] == "rules" for row in shown[: len(actions)])  # new rows store it


def test_event_keeps_a_recorded_value() -> None:
    assert audit.AnsweredBy.event("simulated_assistant", "reply_by_rules", {"answered_by": "rules"}) == "rules"
    assert audit.AnsweredBy.event("assistant", "tool_called", {"answered_by": "model"}) == "model"


def test_old_rows_without_the_field_read_fine(client, make_renewal, conn) -> None:
    renewal = make_renewal()
    conn.execute(
        "INSERT INTO messages (renewal_id, direction, kind, category, body, answered_by, status, at)"
        " VALUES (?, 'out', 'text', 'session', '{\"text\": \"x\"}', 'system', 'sent', '2026-11-28T10:00:00+05:30')",
        (renewal["id"],),
    )
    conn.commit()
    thread = client.get(f"/api/sim/conversations/{renewal['id']}/messages").json()
    assert thread and all("answered_by_kind" in m for m in thread)
    detail = client.get(f"/api/console/renewals/{renewal['id']}").json()
    assert detail["conversation"][-1]["answered_by_kind"] == "rules"


def test_console_page_loads_the_label_script(client) -> None:
    assert 'src="/js/answered-by.js"' in client.get("/console.html").text or 'src="/js/answered-by.js"' in client.get("/console").text
    assert client.get("/js/answered-by.js").status_code == 200


# ------------------------------------------------------------------ RR-135 gate: persons, stored rows, real paths


def test_a_person_is_neither_rules_nor_model() -> None:
    for action in ("stop_condition_found", "sends_paused", "sends_resumed", "handoff_raised", "opted_out"):
        assert audit.AnsweredBy.event("operator", action, {}) is None, action
    for action in ("send_refused", "reminder_refused", "transition_rejected"):  # a rule refused the person
        assert audit.AnsweredBy.event("operator", action, {}) == "rules", action
    assert audit.AnsweredBy.event("system", "sends_paused", {}) == "rules"


def test_a_resume_by_a_named_person_reads_none(client, conn, make_renewal) -> None:
    rid = make_renewal()["id"]
    audit.record(conn, rid, "operator", "sends_resumed", {"reviewer": "Gate Reviewer"})
    conn.commit()
    rows = client.get(f"/api/console/audit?renewal_id={rid}").json()["rows"]
    assert rows[0]["answered_by"] is None


def test_audit_record_stores_answered_by_and_the_csv_has_the_column(client, conn, make_renewal) -> None:
    rid = make_renewal()["id"]
    audit.record(conn, rid, "owner", "unknown_tap", {"tap_id": "x"})
    audit.record(conn, rid, "assistant", "message_out", {"message_id": 1})
    audit.record(conn, rid, "operator", "sends_resumed", {})
    conn.commit()
    stored = {r["action"]: r["detail"] for r in audit.list(conn, rid)}
    assert stored["unknown_tap"]["answered_by"] == "rules"
    assert stored["message_out"]["answered_by"] == "model"
    assert "answered_by" not in stored["sends_resumed"]
    header, *lines = client.get(f"/api/console/audit.csv?renewal_id={rid}").text.strip().splitlines()
    assert header.split(",")[-1] == "answered_by"
    assert any(line.endswith(",rules") for line in lines) and any(line.endswith(",model") for line in lines)


# Real engine paths. The stored value is what the phone, the console and the log read.

import asyncio  # noqa: E402

from app.engine.conversation import handle_inbound  # noqa: E402
from app.models import InboundMessage  # noqa: E402
from tests.test_agent import FakeClient, assistant_for, message, text, use  # noqa: E402


def _say(renewal, words, kind="text", assistant=None, **fields):
    from app.ai.simulated import SimulatedAssistant

    inbound = InboundMessage(kind=kind, text=words, **fields)
    return asyncio.run(handle_inbound(renewal["id"], inbound, assistant=assistant or SimulatedAssistant()))


def _kinds(replies):
    return [m["answered_by_kind"] for m in replies if m["direction"] == "out"]


def test_stop_and_start_are_rules(conn, make_renewal) -> None:
    renewal = make_renewal(state="reminded")
    assert set(_kinds(_say(renewal, "STOP"))) == {"rules"}
    assert set(_kinds(_say(renewal, "START"))) == {"rules"}


def test_an_unknown_tap_and_a_handoff_are_rules(conn, make_renewal) -> None:
    renewal = make_renewal(state="quotes_shown")
    assert set(_kinds(_say(renewal, "x", kind="button", id="issue_policy_now"))) == {"rules"}
    assert set(_kinds(_say(renewal, "talk to a person", kind="button", id="talk_to_person"))) == {"rules"}


def test_a_grounded_model_answer_is_model_and_a_replaced_draft_is_rules(conn, make_renewal) -> None:
    renewal = make_renewal(state="engaged")
    ok = assistant_for(FakeClient(message(text("Happy to help with your renewal. What would you like to know?"))))
    assert _kinds(_say(renewal, "can you explain what third party cover means?", assistant=ok)) == ["model"]
    other = make_renewal(state="engaged")
    loop = [message(use("get_status", tool_id=f"t{i}"), stop="tool_use") for i in range(8)]
    replaced = assistant_for(FakeClient(*loop))
    assert _kinds(_say(other, "what is my status?", assistant=replaced)) == ["rules"]
