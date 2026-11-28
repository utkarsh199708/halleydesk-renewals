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
    assert all(row["detail"].get("answered_by") is None for row in shown[: len(actions)])  # stored rows are untouched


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
