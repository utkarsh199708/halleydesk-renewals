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
    "Fraud! Why did you charge me twice?",
    "This is a scam. Why no refund?",
    "aap log dhokebaaz ho",
    "chor company",
    "I will file an FIR",
    "will report you to IRDA",
    "consumer case karunga",
    "I will report you to the police",
    "vakil se notice bhejunga, legal notice",
    "I will report this to IRDAI",
    "No, this is fraud",
    "nahi, ye fraud hai",
    "Never got my refund, fraud",
    "I did not authorise this charge, fraud",
    "What a fraud company",
    "How dare you, this is fraud",
    "kya fraud hai ye",
    "Why is this a scam",
    "you are thieves",
    "I will take you to court",
    "main court jaaunga",
    "Refund nahi, fraud",
    "service nahi. scam company",
    "IRDAI ko report karunga",
    "IRDAI ko likhunga",
    "police me report karunga",
    "Are you people frauds?",
    "Is this fraud? you took my money twice",
    "you are cheaters",
    "I am going to IRDAI",
    "I'll complain", "I'll file a complaint", "I'm filing a complaint", "You're a fraud", "Total fraud!",
    "I will write to IRDAI", "complaint karunga", "you're frauds", "youre a scam", "you're scammers",
    "Scammers!", "Cheats!", "I was scammed by you", "I got scammed", "I'll write to IRDAI about this",
    "I am writing to IRDAI", "main IRDAI ko likh dunga", "Is this a scam? I paid and got nothing",
    "Is this fraud? I paid 12000 and no policy", "I'm going to report this to the police",
    "I complained earlier and nothing happened", "Pure fraud", "such a scam", "you cheated me, I will file a complaint",
    "I will go to court against you", "main court jaaunga", "you guys are crooks",
    "I complained twice and it is still not resolved", "I complained 3 times and nothing is fixed",
    "I complained last week, why is it not sorted yet?", "I complained and you closed it without fixing anything",
    "This is a scam, my friend also got cheated", "My father paid 12000 and got cheated, no policy yet",
    "the other agent cheated me", "I paid twice, this is a scam, my colleague had the same problem",
    "Total fraud, same thing happened to my brother",
    "Refund by Monday or I will go to court", "I will go to court tomorrow if you don't refund my money",
    "kal court jaunga agar refund nahi mila", "If my money is not back today I am going to court",
    "meri shikayat nahi sunte aap log", "aap meri complaint nahi sun rahe", "complaint nahi li aapne, ab IRDAI jaunga",
    "Don't cheat me", "My complaint number is 1234, still no reply after 20 days",
    "That's a scam!", "That is fraud", "This whole thing is a scam", "aapne fraud kiya hai",
    "Bima Bharosa pe complaint dalunga", "Is this a scam? Answer me now!!", "I will file an FIR against you",
    "Cheated! paid 12000, where is my insurance?", "I got scammed, 12000 gone, is this how insurance works?",
    "My claim was rejected, total fraud. Why?", "Scam! I paid for insurance and got nothing. Where is my policy?",
    "dhokha hua, claim kab milega?", "I thought it was a scam and now I know it is",
    "I suspected fraud and I was right, no policy after paying 12000", "I complained to them many times, no reply",
    "Claim rejected for no reason, I will lodge an FIR", "I complained, you say it is resolved but it is not",
    "I moved to your company and got cheated, no policy yet", "I switched to you last year and got scammed, refund my 12000",
    "Came to you after my friend's advice and got cheated",
    "Issue my policy today or I am going to court", "Give my policy by Friday, otherwise I will go to court",
    "Agar kal tak policy nahi aayi to court jaunga",
    "aap meri complaint nahi dal rahe", "complaint nahi likh rahe aap log",
    "I suspected fraud from day one, still not received my policy", "Thanks for nothing, I always thought you were frauds",
    "I thought it was a scam, sorry is not enough, give my money back",
    "My claim is pending 3 months, I will file an FIR", "Claim not approved for 2 months, I will file an FIR",
    "You are not settling my claim, I will file an FIR", "My claim is stuck for 3 months, I will lodge an FIR",
    "I complained, they marked it resolved without doing anything",
    "I complained, it got fixed, now the same problem is back and nobody answers",
    "I complained, it was resolved, then it happened again", "I complained, ticket marked resolved, problem is back",
    "Why did the insurance cheat me?", "Did the insurer cheat me on the claim?",
    "I will file an FIR", "complaint nahi suni aapne", "my father was cheated by your agent",
    "still no refund, I will go to court if not done by Friday", "you scammed my brother and me",
]
NOT_COMPLAINTS = [
    "What is the renewal price?",
    "Is my payment safe from fraud?",
    "Can I add zero dep?",
    "Please send the link",
    "",
    "Is this insurer IRDAI approved?",
    "No complaints, please renew it",
    "I am a lawyer, send me the link",
    "Police seized my car, can I still renew?",
    "my vakil asked for the policy copy",
    "What is the grievance process?",
    "I have no grievance, just send the quote",
    "fir se bhej do",
    "Is this a scam?",
    "kal fir karunga payment",
    "abhi nahi, fir karunga",
    "chor do, baad me dekhte hai",
    "kya ye company irdai me registered hai",
    "I need the policy copy to file a police report for the theft",
    "I will go to the police station for the accident report, then pay",
    "please contact my lawyer for the documents",
    "please inform my advocate, he handles my papers",
    "This is not fake right? send the link",
    "I got a scam call yesterday so checking this link is real",
    "No cheating in the price I hope, send the quote",
    "ye chor do, baad me dekhte hai",
    "tum chor do yaar, main khud kar lunga",
    "main dhokla kha raha hu, baad me payment karta hu",
    "I have to go to court tomorrow for a hearing, will pay after",
    "court me date hai kal, parso payment karunga",
    "I will go and check on the IRDAI website if you are registered",
    "I'll reach out after checking IRDAI site",
    "Please tell me the grievance process",
    "Please send the grievance officer contact for my records",
    "I want a policy that covers fraud and theft",
    "Fraud protection add-on available?",
    "my friend got a fake policy from another agent, I want a genuine one",
    "send me the cheat sheet of addons",
    "I need to file a case for my claim, how?",
    "the price is not a loot, good deal",
    "koi shikayat nahi", "koi shikayat nahi hai, thanks", "mujhe koi shikayat nahi",
    "I want the grievance officer number for reference", "I need the grievance officer email",
    "Please share my grievance officer details",
    "I will go to court on Monday for my land case, remind me later",
    "my neighbour was cheated by some other agent, so I am careful",
    "my friend was cheated by a fake agent last year",
    "I complained earlier but it is resolved now, thanks",
    "I complained last year, but you fixed it",
    "I'll report back after checking the IRDAI rules",
    "I'll check the IRDAI website", "I'm not complaining, just asking",
    "I need to file an FIR for the accident, which documents do you need for the claim?",
    "Thieves broke the lock last night, does insurance cover it?", "my bike was stolen by thieves, claim kaise karu?",
    "Is cheating by a garage covered under the policy?",
    "I was worried it is a scam but the policy arrived, thanks", "I thought it was a scam at first, sorry, please renew",
    "I complained to my brother about the price, he said renew anyway",
    "I will complain to my wife if you send messages at night haha", "cheat code",
    "I am going to court tomorrow for a hearing, will pay after",
    "mujhe koi complaint nahi karni, bas renew karo", "shikayat nahi karunga, bas link bhejo",
    "I am going to court tomorrow for a hearing, if you call I may not pick up",
    "Going to court tomorrow, send the link or call later",
    "My old agent cheated me, that's why I switched to you",
    "my car was stolen, I will file an FIR tomorrow, then claim",
    "Payment confirmed, is the fraud protection add-on included?", "It turned out my card had a fraud alert, I will pay again",
    "My bank confirmed it was a fraud call, not from you",
    "Someone called pretending to be from you, my bank confirmed it was a scam, just letting you know",
    "Accident happened, I will file an FIR today, should I delay the claim?",
    "My bike was stolen yesterday, I will file an FIR, will the claim be delayed?",
    "I am going to court tomorrow, call me back later or Thursday", "Going to court tomorrow, please reply on WhatsApp or SMS",
    "I am going to court on Friday for my property case, I will pay once I am back, or send the link",
    "I complained earlier and it is resolved now, but please do not send messages at night",
    "I complained before, it got fixed, but no need to call me now",
    "Other insurers cheated me, hope you are better", "My previous agent cheated me, so please send everything in writing",
    "My friend said this is a scam but I trust you, please renew", "My brother complained that the premium is high",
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
    assert reminders.blocked(_row(conn, r["id"])) == reminders.WITH_A_PERSON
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
    shown = body["grievances"][0]["mobile"]
    assert "0000000101" not in str(body) and shown.startswith("+91") and shown.endswith("101") and "•" in shown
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


async def test_opted_out_owner_who_complains_gets_the_fixed_stopped_line_and_a_ticket(conn, make_renewal):
    r = make_renewal(state="reminded", reminders_sent=1, opted_out_at=clock.iso())
    sent = await handle_inbound(r["id"], InboundMessage(kind="text", text="This is a fraud, legal notice"), assistant=Boom())
    assert len(grievance.list_grievances(conn)) == 1
    assert sent and "grievance officer" not in str(sent)  # the old fixed line; send.py allows nothing else after an opt-out


def test_open_payment_link_pause_is_still_told(conn, make_renewal):
    from app.engine import cards

    r = make_renewal(state="payment_pending")
    text = grievance.complaint_reply(_row(conn, r["id"]), pay_link_paused=True).text
    assert cards.text_for("handoff.pay_paused", "en") in text


async def test_repeat_complaint_while_a_person_holds_it_is_not_answered_again(conn, make_renewal):
    r = make_renewal(state="reminded", reminders_sent=1)
    first = await handle_inbound(r["id"], InboundMessage(kind="text", text="fraud, legal notice"), assistant=Boom())
    second = await handle_inbound(r["id"], InboundMessage(kind="text", text="fraud again, consumer court"), assistant=Boom())
    assert first and not second
    assert len(grievance.list_grievances(conn)) == 1


async def test_unclear_stop_with_a_complaint_gets_the_confirm_card(conn, make_renewal):
    r = make_renewal(state="reminded", reminders_sent=1)
    sent = await handle_inbound(r["id"], InboundMessage(kind="text", text="stop it, I will complain"), assistant=Boom())
    assert any(m.get("buttons") for m in sent) or "stop_confirm" in str(sent)


def test_reopening_onto_a_newer_open_ticket_is_a_409(conn, client, make_renewal):
    r = make_renewal(state="reminded")
    with conn:
        first = grievance.open_grievance(conn, r["id"], "a")
        grievance.update_grievance(conn, first, status="resolved")
        grievance.open_grievance(conn, r["id"], "b")
    assert client.post(f"/api/console/grievances/{first}", json={"status": "open"}).status_code == 409


def test_demo_reset_survives_a_grievance(conn, client, make_renewal):
    from app import db

    assert "grievances" in db.TABLES
    r = make_renewal(state="reminded")
    with conn:
        grievance.open_grievance(conn, r["id"], "a")
    from app import seed

    seed._empty(conn)
    assert conn.execute("SELECT COUNT(*) AS n FROM grievances").fetchone()["n"] == 0


async def test_stop_is_honoured_while_a_ticket_is_open_and_a_person_holds_it(conn, make_renewal):
    r = make_renewal(state="reminded", reminders_sent=1)
    await handle_inbound(r["id"], InboundMessage(kind="text", text="fraud, legal notice"), assistant=Boom())
    await handle_inbound(r["id"], InboundMessage(kind="text", text="stop messaging me, you cheated me"), assistant=Boom())
    assert _row(conn, r["id"])["opted_out_at"]


async def test_unclear_stop_gets_the_confirm_card_while_a_person_holds_it(conn, make_renewal):
    r = make_renewal(state="reminded", reminders_sent=1)
    await handle_inbound(r["id"], InboundMessage(kind="text", text="fraud, legal notice"), assistant=Boom())
    sent = await handle_inbound(r["id"], InboundMessage(kind="text", text="STOP fraud"), assistant=Boom())
    assert "stop_confirm" in str(sent)


async def test_reply_to_an_unclear_stop_does_not_say_reminders_are_stopped(conn, make_renewal):
    r = make_renewal(state="reminded", reminders_sent=1)
    sent = await handle_inbound(r["id"], InboundMessage(kind="text", text="stop it, I will complain"), assistant=Boom())
    first = str(sent[0])
    assert "Reminders to you are stopped" not in first


async def test_opted_out_complaint_leaves_no_refused_send_row(conn, make_renewal):
    r = make_renewal(state="reminded", reminders_sent=1, opted_out_at=clock.iso())
    await handle_inbound(r["id"], InboundMessage(kind="text", text="This is a fraud, legal notice"), assistant=Boom())
    actions = [a["action"] for a in conn.execute("SELECT action FROM audit_log WHERE renewal_id = ?", (r["id"],))]
    assert "send_refused" not in actions and len(grievance.list_grievances(conn)) == 1


async def test_complaint_while_a_person_holds_it_for_another_reason_still_gets_the_line(conn, make_renewal):
    r = make_renewal(state="reminded", reminders_sent=1)
    await handle_inbound(r["id"], InboundMessage(kind="text", text="I want to talk to a person"), assistant=Boom())
    assert _row(conn, r["id"])["handled_by"] == "operator" and not grievance.list_grievances(conn)
    sent = await handle_inbound(r["id"], InboundMessage(kind="text", text="This is fraud, legal notice"), assistant=Boom())
    assert len(grievance.list_grievances(conn)) == 1
    assert grievance_line.officer()["name"] in str(sent)


def test_grievance_id_beyond_sqlite_is_refused_not_a_500(client):
    for big in (2**63, 2**70):
        assert client.post(f"/api/console/grievances/{big}", json={"status": "resolved"}).status_code == 422
    assert client.post("/api/console/grievances/0", json={"status": "resolved"}).status_code == 422
