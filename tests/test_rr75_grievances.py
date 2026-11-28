"""RR-75: complaint detection in code, a grievance ticket with a 14-day clock, routing, the console list."""

from __future__ import annotations

from datetime import timedelta

import pytest

from app import clock
from app.channel import grievance_line
from app.engine import grievance
from app.engine.conversation import handle_inbound
from app.models import InboundMessage

COMPLAINTS = [
    "This is a fraud, I will go to consumer court",
    "I want to file a complaint",
    "You people cheated me",
    "I will send a legal notice",
    "Reporting this to IRDAI",
    "I will approach the insurance ombudsman",
    "Bima Bharosa pe shikayat karunga",
    "mujhe shikayat karni hai",
    "dhokha hua hai mere saath",
    "yeh dhokhadhadi hai",
    "Consumer forum mein jaunga",
    "I have a grievance about my claim",
    "How do I make a complaint?",
]
NOT_COMPLAINTS = [
    "What is the renewal price?",
    "Is my payment safe from fraud?",
    "Can I add zero dep?",
    "Please send the link",
    "",
]


@pytest.mark.parametrize("text", COMPLAINTS)
def test_complaint_wording_is_detected(text):
    assert grievance.is_complaint(text)


@pytest.mark.parametrize("text", NOT_COMPLAINTS)
def test_everyday_wording_is_not_a_complaint(text):
    assert not grievance.is_complaint(text)


class Boom:
    async def reply(self, ctx):
        raise AssertionError("the assistant must not see a complaint")


def _row(conn, rid):
    return conn.execute("SELECT * FROM renewals WHERE id = ?", (rid,)).fetchone()


async def test_complaint_opens_ticket_hands_off_and_skips_the_assistant(conn, make_renewal):
    r = make_renewal(state="reminded", reminders_sent=1)
    sent = await handle_inbound(r["id"], InboundMessage(kind="text", text="This is fraud, I will go to consumer court"), assistant=Boom())
    row = _row(conn, r["id"])
    assert row["handled_by"] == "operator"
    tickets = grievance.list_grievances(conn)
    assert len(tickets) == 1 and tickets[0]["renewal_id"] == r["id"]
    assert tickets[0]["status"] == "open" and tickets[0]["days_left"] == 14
    texts = str(sent)
    assert grievance_line.officer()["name"] in texts
    actions = [a["action"] for a in conn.execute("SELECT action FROM audit_log WHERE renewal_id = ?", (r["id"],))]
    assert "grievance_opened" in actions and "handoff_raised" in actions


async def test_reminders_stop_for_the_owner(conn, make_renewal):
    from app.engine import reminders

    r = make_renewal(state="reminded", reminders_sent=1)
    await handle_inbound(r["id"], InboundMessage(kind="text", text="I want to complain, this is cheating"), assistant=Boom())
    ok, reason = reminders.can_send(_row(conn, r["id"]))
    assert not ok and reason
    assert _row(conn, r["id"])["handled_by"] == "operator"


async def test_second_complaint_does_not_open_a_second_open_ticket(conn, make_renewal):
    r = make_renewal(state="reminded", reminders_sent=1)
    for _ in range(2):
        await handle_inbound(r["id"], InboundMessage(kind="text", text="fraud! legal notice coming"), assistant=Boom())
    assert len(grievance.list_grievances(conn)) == 1


async def test_complaint_with_stop_also_opts_out(conn, make_renewal):
    r = make_renewal(state="reminded", reminders_sent=1)
    await handle_inbound(r["id"], InboundMessage(kind="text", text="STOP messaging me, I will complain to IRDAI"), assistant=Boom())
    assert _row(conn, r["id"])["opted_out_at"]
    assert len(grievance.list_grievances(conn)) == 1


def test_clock_day_0_13_14_overdue(conn, make_renewal):
    r = make_renewal(state="reminded")
    with conn:
        gid = grievance.open_grievance(conn, r["id"], "complaint text")
    def snap():
        return grievance.list_grievances(conn)[0]
    assert (snap()["days_left"], snap()["overdue"]) == (14, False)
    clock.advance(days=13)
    assert (snap()["days_left"], snap()["overdue"]) == (1, False)
    clock.advance(days=1)
    assert (snap()["days_left"], snap()["overdue"]) == (0, False)
    clock.advance(days=1)
    assert (snap()["days_left"], snap()["overdue"]) == (-1, True)
    assert snap()["id"] == gid


def test_resolved_tickets_leave_the_open_list(conn, make_renewal):
    r = make_renewal(state="reminded")
    with conn:
        gid = grievance.open_grievance(conn, r["id"], "x")
        grievance.update_grievance(conn, gid, status="resolved", note="Called the owner")
    assert grievance.list_grievances(conn) == []
    assert len(grievance.list_grievances(conn, include_resolved=True)) == 1


def test_grievance_line_helper_is_config_driven(monkeypatch):
    line = grievance_line.grievance_line()
    assert "bimabharosa.irdai.gov.in" in grievance_line.BIMA_BHAROSA_URL
    assert grievance_line.BIMA_BHAROSA_URL in line
    monkeypatch.setenv("RENEWALS_GRIEVANCE_OFFICER_NAME", "Test Officer")
    assert "Test Officer" in grievance_line.grievance_line()
    assert "example.com" in grievance_line.officer()["email"]


def test_console_api_list_and_update(conn, client, make_renewal):
    r = make_renewal(state="reminded", mobile="+910000000101")
    with conn:
        gid = grievance.open_grievance(conn, r["id"], "fraud")
    body = client.get("/api/console/grievances").json()
    assert body["grievances"][0]["days_left"] == 14
    assert "0000000101" not in str(body) or "•" in str(body)
    assert body["officer"]["name"]
    res = client.post(f"/api/console/grievances/{gid}", json={"status": "resolved", "note": "done"})
    assert res.status_code == 200
    assert client.get("/api/console/grievances").json()["grievances"] == []
    assert client.post("/api/console/grievances/999", json={"status": "resolved"}).status_code == 404
    assert client.post(f"/api/console/grievances/{gid}", json={"status": "bogus"}).status_code == 422


def test_console_page_loads_the_grievance_script():
    from pathlib import Path

    html = (Path(__file__).resolve().parents[1] / "web" / "console.html").read_text()
    assert '/js/grievance.js' in html
