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
    "Where is my policy? Give it by tomorrow or I will go to court", "If I don't get my policy today I am going to court",
    "I paid on Friday and still no policy, I will go to court", "Policy kal tak bhejo warna court jaunga",
    "Policy nahi aayi abhi tak, kal court jaunga",
    "No refund yet, tomorrow I will go to court", "Do my refund by Friday or court it is, I will go to court",
    "You keep delaying my claim, I will file an FIR", "No one is processing my claim, I will file an FIR",
    "My claim is on hold since march, I will file an FIR", "Nobody settles my claim, I will lodge an FIR",
    "I complained and it was resolved, but the issue came back", "Issue came back after I complained and they resolved it",
    "I complained, it was fixed, but the same thing happened again", "I complained and they closed it, problem persists",
    "Policy is not issued yet, deliver it today or I go to consumer court", "Court case karunga agar policy nahi mili", "No policy after payment, I am going to court on Monday", "You have not refunded me, I will go to court next week", "Refund nahi kiya to kal court jaunga", "Nobody is helping with my claim, I will lodge an FIR", "My claim has been stuck since January, I will file an FIR", "You people rejected my genuine claim, I will file an FIR", "I complained, they said resolved, but nothing changed", "I complained last month and it is closed, but the problem returned", "They closed my complaint but the issue is still there", "My friend told me about you and I got cheated too", "Did you cheat me on my claim?", "Why did you people scam me?", "I was afraid it was fraud and it was fraud", "I doubted you and you proved me right, fraud", "I will report you to IRDAI", "going to complain to IRDAI about you", "I will approach the ombudsman", "complaint IRDAI ko kar dunga", "Bima Bharosa par shikayat karunga", "this is cheating", "Mere saath dhokha hua hai", "Pay back my money, you are thieves",
    "Policy kab milegi? Aaj nahi mili to court jaunga", "If the money isn't refunded this week, I will go to the consumer forum",
    "Give me my policy tomorrow else I go to court", "Claim not paid, delaying for ages, will file FIR against you",
    "Nobody helped when I complained, the ticket is closed but nothing was done", "I got cheated by your agent last week",
    "Your dealer scammed me", "Total cheating, I want to complain", "Wrongly charged twice and no reply, legal notice coming",
    "What a scam company, complaining to IRDAI now", "How dare you cheat me, IRDAI complaint done", "Where is my money, you cheats, I already complained to IRDAI", "You sent me a fake link and I lost my money", "mujhe koi complaint nahi karni thi, par aap log meri complaint nahi dal rahe", "My car was stolen, you people are delaying my claim, I will file an FIR", "Accident claim rejected, I will file an FIR against the company",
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
    "I complained earlier and it was resolved, nobody needs to call now", "I complained earlier, it was fixed, still happy with you",
    "I complained once, resolved quickly, still a happy customer", "My complaint was resolved, nobody to blame",
    "I complained before and it got resolved, again thanks",
    "My bike got damaged, I will file an FIR today, will the claim be pending till then?",
    "The accident was minor, I will file an FIR tomorrow, how long will the claim take?",
    "My car was hit last night, I will lodge an FIR, can the claim be delayed a week?",
    "How do I complain to IRDAI if needed?", "How can I complain to IRDAI?", "What is the process to complain to IRDAI?",
    "If needed, how to escalate to IRDAI?", "Kya main IRDAI me complaint kar sakta hu?",
    "Court tomorrow for my land case, send the policy copy by evening",
    "Going to court on Friday for a hearing, please call after 5 or message me",
    "I have a court hearing today, will renew tomorrow or the day after",
    "I will go to court on Monday for my own case, can we renew after", "Court hearing kal hai, parso baat karte hain", "I am at court today, please call tomorrow or send the link", "I have an accident claim question, I will file an FIR tomorrow, what papers do I need?", "A tree fell on my car, I will lodge an FIR, will the claim cover it?", "Car was stolen, FIR filed, how do I claim?", "I complained before, it was fixed, thanks a lot", "My earlier complaint got resolved quickly, happy", "Complaint closed last year, no issues since", "Does insurance cover cheating by a dealer?", "Is fraud by a garage covered in the claim?", "What if a garage cheats, will insurance pay?", "My cousin got scammed by another insurer", "A friend was cheated by some agent, how do I know you are genuine?", "My colleague's insurer cheated him", "I thought it was a scam but now I see it is genuine, sorry", "Was worried about fraud, but your document arrived", "Where can I read about IRDAI rules?", "Is the company registered with IRDAI?", "How do I check IRDAI approval?", "what does IRDAI say about renewals", "how to approach IRDAI ombudsman office address", "not a scam, right?", "scam call came yesterday, is it you?",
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


# One group per rule, written before the rule was changed: every string is a close rewording of a past miss.
RULE_GROUPS = {
    "irdai-process-question-with-another-complaint": (
        [
            "How do I complain, you people are frauds?", "How do I complain to IRDAI, you people are frauds?",
            "How do I complain about you cheating me?", "How do I complain to IRDAI about you cheating me?",
            "How do I report you to IRDAI, you scammed me", "What is the way to complain to IRDAI against you thieves",
            "How do I complain to IRDAI and go to consumer court?",
            "Where do I take legal action to IRDAI and consumer court?",
            "How do I complain to IRDAI? I will send a legal notice too",
            "What else can I do but complain to IRDAI, I am doing it today",
            "How about I complain to IRDAI then?",
            "How can I complain to IRDAI? You took my money and sent no policy",
        ],
        [
            "Just asking, how would I complain to IRDAI?", "Is there a way to complain to IRDAI?",
            "How do I complain to IRDAI if needed?", "What is the process to complain to IRDAI?",
            "Where do I write to IRDAI for a policy query?", "Can I approach the IRDAI ombudsman later if needed?",
        ],
    ),
    "court-threat": (
        [
            "You charged me twice, I'm going to court tomorrow", "Payment done 10 days ago, policy missing, kal court jaunga",
            "Wrong amount debited, tomorrow I will go to court", "I am going to court tomorrow because you overcharged me",
            "Double debit hua, kal court jaunga", "Cover note kahan hai? kal tak nahi aaya to court jaunga",
        ],
        [
            "Going to court on Friday for my hearing, nothing to worry, renew my policy",
            "I will go to court tomorrow for my divorce, call me next week", "Kal court jaunga property case ke liye, parso baat karte hain",
            "Going to court tomorrow, please send the quote on WhatsApp",
        ],
    ),
    "fir-over-a-claim": (
        [
            "My accident claim is being ignored, I will file an FIR", "My theft claim is slow, nobody replies, I will file an FIR",
            "Claim ke liye teen mahine se wait kar raha hu, FIR karunga",
        ],
        [
            "Accident hua, FIR karunga kal, claim ke liye kya chahiye?", "My car was stolen, I will file an FIR and let you know",
            "A tree fell on my car, I will lodge an FIR, will the claim cover it?",
        ],
    ),
    "closed-complaint": (
        [
            "I complained, they fixed it, and the same error showed up again",
            "Complaint resolved last month, the wrong charge appeared again this month",
            "I complained and it was fixed, but the same issue is happening once more",
            "I complained last week, they closed it, but the problem is back", "Complaint was closed, but the wrong charge returned",
        ],
        [
            "I complained earlier and it was resolved, came back to renew",
            "I complained last time, it got fixed, back to renew now",
            "My complaint got resolved last month, thanks, I am back to renew",
        ],
    ),
}
_GROUP_CASES = [(g, t, True) for g, (pos, _) in RULE_GROUPS.items() for t in pos] + [
    (g, t, False) for g, (_, neg) in RULE_GROUPS.items() for t in neg
]


@pytest.mark.parametrize("group,text,expected", _GROUP_CASES)
def test_rule_group_paraphrases(group, text, expected):
    assert grievance.is_complaint(text) is expected, (group, text)
