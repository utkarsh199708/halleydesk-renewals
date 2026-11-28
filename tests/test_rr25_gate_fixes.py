"""RR-25 gate findings (round 1): the holes the independent gate found in the stop conditions.

1. A resume, and an incident report, must carry a reviewer and a note a person can read: format and
   invisible characters (Unicode category Cf, such as U+200B, U+2060, U+FEFF) do not count.
2. An opt-out recorded only in ``renewals.opted_out_at`` (no audit row) still makes a later message
   a stop condition: the opt-out starts at ``opted_out_at``.
4. A policy issued before its payment was paid is a policy without confirmed payment, even once the
   payment is marked paid later.
5. A pause row that cannot be read keeps sending paused until a reviewer resumes: it never fails open.

No key, no network; the clock is held still by the fixtures.
"""

from __future__ import annotations

from datetime import timedelta

import pytest

from app import audit, clock, db, runtime
from app.engine import pause, stopguard
from app.engine import send as outbound
from app.models import MessageMeta, OutboundMessage

ROUTE = "/api/console/pause"
INVISIBLE = ("​", "⁠", "﻿", "​⁠ ﻿", "‍‌", "­")
FAKE_PREMIUM = 12345  # a placeholder figure, not a price of anything


def text_message(words: str) -> OutboundMessage:
    return OutboundMessage(kind="text", category="session", text=words, meta=MessageMeta(answered_by="system"))


def open_window(conn, renewal_id: int) -> None:
    conn.execute(
        "UPDATE renewals SET window_expires_at = ? WHERE id = ?",
        (clock.iso(clock.now() + timedelta(hours=20)), renewal_id),
    )


def store_out(conn, renewal_id: int, words: str) -> int:
    cursor = conn.execute(
        "INSERT INTO messages (renewal_id, direction, kind, category, body, answered_by, tool_calls, sources, status, at)"
        " VALUES (?, 'out', 'text', 'session', ?, 'system', '[]', '[]', 'sent', ?)",
        (renewal_id, db.to_json({"text": words}), clock.iso()),
    )
    return int(cursor.lastrowid)


def report(client, **body):
    return client.post(f"{ROUTE}/incident", json={"reported_by": "Test Operator", "note": "Drill", **body})


# ------------------------------------------------------------------ 1. invisible reviewer and note


@pytest.mark.parametrize("blank", INVISIBLE)
def test_a_resume_with_an_invisible_reviewer_or_note_is_refused(conn, blank) -> None:
    with db.transaction(conn):
        pause.trigger(conn, "data_incident", detail="Test incident", by="Test Operator", actor="operator")
    for reviewer, note in ((blank, "Checked the logs"), ("Test Reviewer", blank), (blank, blank)):
        with pytest.raises(pause.PauseError):
            pause.resume(conn, reviewer=reviewer, note=note)
    assert pause.current(conn) is not None
    assert audit.list(conn, action="sends_resumed") == []


@pytest.mark.parametrize("blank", INVISIBLE)
def test_an_incident_by_an_invisible_name_is_refused(conn, blank) -> None:
    with pytest.raises(pause.PauseError):
        pause.trigger(conn, "data_incident", detail="Test incident", by=blank, actor="operator")
    assert pause.current(conn) is None


@pytest.mark.parametrize("blank", INVISIBLE)
def test_the_api_refuses_an_invisible_reviewer_or_note(client, conn, blank) -> None:
    assert report(client).status_code == 200
    for body in ({"reviewer": blank, "note": "Checked"}, {"reviewer": "Test Reviewer", "note": blank},
                 {"reviewer": blank, "note": blank}):
        assert client.post(f"{ROUTE}/resume", json=body).status_code == 422
    assert client.get(ROUTE).json()["paused"] is True
    assert audit.list(conn, action="sends_resumed") == []


@pytest.mark.parametrize("blank", INVISIBLE)
def test_the_api_refuses_an_incident_with_an_invisible_name_or_note(client, blank) -> None:
    for body in ({"reported_by": blank, "note": "Drill"}, {"reported_by": "Test Operator", "note": blank}):
        assert client.post(f"{ROUTE}/incident", json=body).status_code == 422
    assert client.get(ROUTE).json()["paused"] is False


def test_invisible_characters_are_dropped_from_a_name_that_has_letters(conn) -> None:
    with db.transaction(conn):
        pause.trigger(conn, "data_incident", detail="Test​ incident", by="Test⁠ Operator", actor="operator")
    record = pause.resume(conn, reviewer="Test​ Reviewer", note="Checked﻿ the logs")
    assert (record["reviewer"], record["note"]) == ("Test Reviewer", "Checked the logs")
    assert record["paused_by"] == "Test Operator"


# ------------------------------------------------------------------ 2. an opt-out only in renewals.opted_out_at


def test_a_message_after_an_opt_out_with_no_audit_row_pauses_sending(conn, make_renewal) -> None:
    owner, other = make_renewal(), make_renewal()
    open_window(conn, other["id"])
    conn.execute(
        "UPDATE renewals SET opted_out_at = ?, opt_out_text = 'STOP' WHERE id = ?",
        (clock.iso(clock.now() - timedelta(minutes=5)), owner["id"]),
    )
    message_id = store_out(conn, owner["id"], "A reminder an opted-out owner must not get.")
    (found,) = stopguard.find(conn)
    assert found.condition == "opted_out_message"
    assert {"table": "messages", "id": message_id, "renewal_id": owner["id"]} in list(found.evidence)

    outcome = outbound.send(conn, other["id"], text_message("Hello."))
    assert outcome.ok is False and "opted out" in outcome.reason
    assert pause.conditions_of(pause.current(conn)) == ["opted_out_message"]


def test_a_message_before_that_opt_out_is_not_a_stop_condition(conn, make_renewal) -> None:
    owner = make_renewal()
    store_out(conn, owner["id"], "Sent before the owner opted out.")
    clock.advance(minutes=5)
    conn.execute(
        "UPDATE renewals SET opted_out_at = ?, opt_out_text = 'STOP' WHERE id = ?", (clock.iso(), owner["id"])
    )
    assert stopguard.find(conn) == []


# ------------------------------------------------------------------ 4. a policy issued before its payment was paid


def test_a_policy_issued_before_its_payment_was_paid_pauses_sending(conn, make_renewal) -> None:
    renewal = make_renewal()
    quote_set = conn.execute(
        "INSERT INTO quote_sets (renewal_id, inputs, quotes, valid_until, created_at) VALUES (?, '{}', '[]', ?, ?)",
        (renewal["id"], clock.iso(clock.now() + timedelta(hours=48)), clock.iso()),
    ).lastrowid
    issued = clock.now()
    paid = issued + timedelta(minutes=10)
    payment = conn.execute(
        "INSERT INTO payments (renewal_id, quote_set_id, quote_id, insurer_code, amount, status, created_at, paid_at)"
        " VALUES (?, ?, ?, 'HDFC_ERGO', ?, 'paid', ?, ?)",
        (renewal["id"], quote_set, f"q-{quote_set}-HDFC_ERGO", FAKE_PREMIUM, clock.iso(issued), clock.iso(paid)),
    ).lastrowid
    policy = conn.execute(
        "INSERT INTO policies (renewal_id, payment_id, policy_number, policy, issued_at) VALUES (?, ?, ?, '{}', ?)",
        (renewal["id"], payment, "DEMO-HDFC_ERGO-2026-900777", clock.iso(issued)),
    ).lastrowid
    (found,) = stopguard.find(conn)
    assert found.condition == "policy_without_payment"
    assert {"table": "policies", "id": policy, "renewal_id": renewal["id"]} in list(found.evidence)
    assert "before" in found.detail

    # Issued at the moment of payment, or after it, is lawful.
    conn.execute("UPDATE policies SET issued_at = ? WHERE id = ?", (clock.iso(paid), policy))
    assert stopguard.find(conn) == []


# ------------------------------------------------------------------ 5. a pause row nobody can read


@pytest.mark.parametrize("raw", ["{not json", "[]", "42", '"paused"', "{}"])
def test_an_unreadable_pause_row_keeps_sending_paused(conn, make_renewal, raw) -> None:
    renewal = make_renewal()
    open_window(conn, renewal["id"])
    runtime.set(conn, pause.PAUSE_KEY, raw)
    state = pause.current(conn)
    assert state is not None
    assert "could not be read" in pause.refusal_reason(state)
    outcome = outbound.send(conn, renewal["id"], text_message("Hello."))
    assert outcome.ok is False and "could not be read" in outcome.reason
    assert conn.execute("SELECT COUNT(*) FROM messages WHERE direction = 'out'").fetchone()[0] == 0

    # Only a reviewed resume lifts it, and the resume is recorded like any other.
    record = pause.resume(conn, reviewer="Test Reviewer", note="Rewrote the broken pause row after a check.")
    assert record["reviewer"] == "Test Reviewer"
    assert pause.current(conn) is None
    assert len(audit.list(conn, action="sends_resumed")) == 1
    assert outbound.send(conn, renewal["id"], text_message("Hello again.")).ok is True


def test_an_unreadable_pause_row_shows_as_paused_on_the_console(client, conn) -> None:
    runtime.set(conn, pause.PAUSE_KEY, "{not json")
    body = client.get(ROUTE).json()
    assert body["paused"] is True
    assert "could not be read" in body["banner"]


# ------------------------------------------------------------------ round 2, finding 1: blanks outside category Cf

UNREADABLE_NAMES = (
    "ㅤ", "ﾠ", "⠀",          # Hangul fillers and the blank Braille pattern (Lo, So)
    "ᅟ", "ᅠ",                     # the two other Hangul fillers (Lo)
    "͏", "️",                     # combining grapheme joiner, variation selector-16 (Mn)
    "\x00", "\x07",                         # NUL and BEL (Cc)
    "",                               # private use (Co)
    "ㅤ⠀ ️\x07",              # a mix
    "​᠎\U000e0020",               # category Cf, still refused
    " 　",                         # no-break space and ideographic space, still refused
    "---", "...", "!?",                     # punctuation only: no letter or digit
)


@pytest.mark.parametrize("blank", UNREADABLE_NAMES)
def test_a_resume_needs_a_letter_or_a_digit_in_the_reviewer_and_the_note(conn, blank) -> None:
    with db.transaction(conn):
        pause.trigger(conn, "data_incident", detail="Test incident", by="Test Operator", actor="operator")
    for reviewer, note in ((blank, "Checked the logs"), ("Test Reviewer", blank), (blank, blank)):
        with pytest.raises(pause.PauseError):
            pause.resume(conn, reviewer=reviewer, note=note)
    assert pause.current(conn) is not None
    assert audit.list(conn, action="sends_resumed") == []


@pytest.mark.parametrize("blank", UNREADABLE_NAMES)
def test_an_incident_needs_a_letter_or_a_digit_in_the_name(conn, blank) -> None:
    with pytest.raises(pause.PauseError):
        pause.trigger(conn, "data_incident", detail="Test incident", by=blank, actor="operator")
    assert pause.current(conn) is None


@pytest.mark.parametrize("blank", UNREADABLE_NAMES)
def test_the_api_refuses_a_resume_or_an_incident_no_one_can_read(client, conn, blank) -> None:
    for body in ({"reported_by": blank, "note": "Drill"}, {"reported_by": "Test Operator", "note": blank}):
        assert client.post(f"{ROUTE}/incident", json=body).status_code == 422
    assert client.get(ROUTE).json()["paused"] is False
    assert report(client).status_code == 200
    for body in ({"reviewer": blank, "note": "Checked"}, {"reviewer": "Test Reviewer", "note": blank},
                 {"reviewer": blank, "note": blank}):
        assert client.post(f"{ROUTE}/resume", json=body).status_code == 422
    assert client.get(ROUTE).json()["paused"] is True
    assert audit.list(conn, action="sends_resumed") == []


def test_control_and_combining_marks_are_dropped_from_a_readable_name(conn) -> None:
    with db.transaction(conn):
        pause.trigger(conn, "data_incident", detail="Test incident", by="Test Operator", actor="operator")
    record = pause.resume(conn, reviewer="Test\x07 Revi͏ewerㅤ", note="Checked\x00 the logs️")
    assert (record["reviewer"], record["note"]) == ("Test Reviewer", "Checked the logs")


@pytest.mark.parametrize("name", ["Ananya Deshpande", "R. Mehta", "Reviewer 2", "अनन्या", "José Núñez", "Ops-7"])
def test_real_names_are_kept_as_written(conn, name) -> None:
    with db.transaction(conn):
        pause.trigger(conn, "data_incident", detail="Test incident", by="Test Operator", actor="operator")
    assert pause.resume(conn, reviewer=name, note="Checked the logs")["reviewer"] == name


# ------------------------------------------------------------------ round 2, finding 2: opted_out_at after an audited START


def _opt_out_without_audit(conn, renewal_id: int) -> None:
    conn.execute(
        "UPDATE renewals SET opted_out_at = ?, opt_out_text = 'STOP' WHERE id = ?", (clock.iso(), renewal_id)
    )


def test_an_unaudited_opt_out_after_an_audited_opt_out_and_start_is_found(conn, make_renewal) -> None:
    owner = make_renewal()
    audit.record(conn, owner["id"], "owner", "opted_out", {})
    clock.advance(minutes=1)
    audit.record(conn, owner["id"], "owner", "opted_in", {})
    clock.advance(minutes=1)
    store_out(conn, owner["id"], "Lawful: the owner had typed START.")
    clock.advance(minutes=1)
    _opt_out_without_audit(conn, owner["id"])
    clock.advance(minutes=1)
    message_id = store_out(conn, owner["id"], "Sent after the second opt-out.")
    (found,) = stopguard.find(conn)
    assert found.condition == "opted_out_message"
    assert list(found.evidence) == [{"table": "messages", "id": message_id, "renewal_id": owner["id"]}]


def test_an_unaudited_opt_out_after_only_an_audited_start_is_found(conn, make_renewal) -> None:
    owner, other = make_renewal(), make_renewal()
    open_window(conn, other["id"])
    audit.record(conn, owner["id"], "owner", "opted_in", {})
    clock.advance(minutes=1)
    store_out(conn, owner["id"], "Lawful: before the opt-out.")
    clock.advance(minutes=1)
    _opt_out_without_audit(conn, owner["id"])
    clock.advance(minutes=1)
    message_id = store_out(conn, owner["id"], "Sent after the opt-out.")
    (found,) = stopguard.find(conn)
    assert list(found.evidence) == [{"table": "messages", "id": message_id, "renewal_id": owner["id"]}]
    assert outbound.send(conn, other["id"], text_message("Hello.")).ok is False


def test_an_audited_opt_out_is_not_moved_by_its_own_opted_out_at(conn, make_renewal) -> None:
    """The real path writes both; its one confirmation stays lawful and nothing is found twice."""
    from app.engine.conversation import opt_out

    owner = make_renewal()
    open_window(conn, owner["id"])
    with db.transaction(conn):
        assert opt_out(conn, owner["id"], "STOP") is True
    assert stopguard.find(conn) == []
