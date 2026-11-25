"""The whole renewal journey through the HTTP API only (FR-55, FR-61; re-checks FR-8, FR-9, FR-11, FR-12,
FR-13, FR-33, FR-34, FR-41, FR-47, FR-57).

Every step goes through the FastAPI test client the way the demo script of PRD section 14 does it:
reset the demo, send Rohan Mehta's reminder from the console, tap and type on his phone, pay on the
simulated page, then read the receipt, the policy, the PDF, the write-back, the funnel and the
turnaround times. Ananya Deshpande, Dev Placeholder and Arjun Demo follow. The rule-based assistant
answers (no key), the clock is fixed and moved by hand, and nothing reaches the network.

The database is read directly only to count rows (one policy, one paid payment); every action is an
HTTP call.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from urllib.parse import urlparse

import pytest

from app import clock
from app.ai import grounding
from app.ai.language import detect

BANNER = "Demo. Sample data. No real messages, payments or policies."
FUNNEL_ACTIONS = ["reminder_sent", "owner_replied", "quotes_shown", "insurer_chosen", "payment_confirmed", "policy_issued"]
FUNNEL_STATUSES = ["reminded", "replied", "quote_viewed", "insurer_chosen", "payment_pending", "paid", "issued"]
"""The statuses pushed to v2.0 on the way (PRD 7.2), in the order they first appear."""


# --------------------------------------------------------------------------
# A small driver over the HTTP API
# --------------------------------------------------------------------------


class Demo:
    """The phone and the console, as HTTP calls."""

    def __init__(self, client: Any) -> None:
        self.client = client

    # the console
    def reset(self) -> dict[str, Any]:
        response = self.client.post("/api/demo/reset")
        assert response.status_code == 200, response.text
        return response.json()

    def ids(self) -> dict[str, int]:
        return {row["owner_name"]: row["id"] for row in self.client.get("/api/sim/conversations").json()}

    def conversation(self, renewal_id: int) -> dict[str, Any]:
        rows = self.client.get("/api/sim/conversations").json()
        return next(row for row in rows if row["id"] == renewal_id)

    def book(self) -> list[dict[str, Any]]:
        body = self.client.get("/api/console/renewals").json()
        return body["rows"]

    def remind(self, renewal_id: int) -> dict[str, Any]:
        response = self.client.post(f"/api/console/renewals/{renewal_id}/remind")
        assert response.status_code == 200, response.text
        return response.json()

    def summary(self) -> dict[str, Any]:
        return self.client.get("/api/console/summary").json()

    def detail(self, renewal_id: int) -> dict[str, Any]:
        response = self.client.get(f"/api/console/renewals/{renewal_id}")
        assert response.status_code == 200, response.text
        return response.json()

    def state(self, renewal_id: int) -> str:
        return self.detail(renewal_id)["renewal"]["state"]

    def audit(self, renewal_id: int) -> list[dict[str, Any]]:
        """The audit rows of one renewal, oldest first."""
        rows = self.client.get("/api/console/audit", params={"renewal_id": renewal_id, "limit": 1000}).json()["rows"]
        return list(reversed(rows))

    def outbox(self, v2_renewal_id: str) -> list[dict[str, Any]]:
        """What the mock v2.0 received for one renewal, oldest first."""
        rows = self.client.get("/api/console/integration").json()["out"]
        return [row for row in reversed(rows) if row["renewal_id"] == v2_renewal_id]

    def takeover(self, renewal_id: int) -> dict[str, Any]:
        return self.client.post(f"/api/console/conversations/{renewal_id}/takeover").json()

    def release(self, renewal_id: int) -> dict[str, Any]:
        return self.client.post(f"/api/console/conversations/{renewal_id}/release").json()

    def operator_reply(self, renewal_id: int, text: str) -> dict[str, Any]:
        response = self.client.post(f"/api/console/conversations/{renewal_id}/reply", json={"text": text})
        assert response.status_code == 200, response.text
        return response.json()

    # the phone
    def messages(self, renewal_id: int, after: int = 0) -> list[dict[str, Any]]:
        return self.client.get(f"/api/sim/conversations/{renewal_id}/messages", params={"after": after}).json()

    def last_id(self, renewal_id: int) -> int:
        found = self.messages(renewal_id)
        return found[-1]["id"] if found else 0

    def tap(self, renewal_id: int, tap_id: str, title: str = "") -> list[dict[str, Any]]:
        kind = "list" if ":" in tap_id or tap_id in LIST_ROWS else "button"
        response = self.client.post(
            f"/api/sim/conversations/{renewal_id}/inbound", json={"kind": kind, "id": tap_id, "text": title}
        )
        assert response.status_code == 200, response.text
        return response.json()

    def say(self, renewal_id: int, text: str) -> list[dict[str, Any]]:
        response = self.client.post(f"/api/sim/conversations/{renewal_id}/inbound", json={"kind": "text", "text": text})
        assert response.status_code == 200, response.text
        return response.json()

    def pay(self, link_url: str, outcome: str = "paid") -> Any:
        """Press a button on the simulated pay page."""
        return self.client.post(urlparse(link_url).path + "/submit", data={"outcome": outcome})


LIST_ROWS = ("compare", "help_me_choose", "see_all", "change_cover", "something_wrong")


def only(messages: list[dict[str, Any]], **match: Any) -> dict[str, Any]:
    """The one message whose fields equal ``match``."""
    found = [item for item in messages if all(item.get(key) == value for key, value in match.items())]
    assert len(found) == 1, f"expected one message with {match}, found {len(found)}: {messages}"
    return found[0]


def choose_row(card: dict[str, Any], insurer_code: str) -> str:
    return next(row["id"] for row in card["body"]["rows"] if row["id"].startswith("choose:") and row["id"].endswith(f"-{insurer_code}"))


def first_occurrences(names: list[str]) -> list[str]:
    seen: list[str] = []
    for name in names:
        if name not in seen:
            seen.append(name)
    return seen


def grounded(reply: dict[str, Any], language: str) -> grounding.Verdict:
    """Run the product's own figure and wording check over a reply and the tool results stored with it."""
    ledger = grounding.build_ledger(reply["tool_calls"], today=clock.today())
    return grounding.verify(reply["body"]["text"], ledger, language=language)


def counts(conn: Any, renewal_id: int) -> dict[str, int]:
    """Rows that must exist exactly once after an issue."""
    one = lambda sql: conn.execute(sql, (renewal_id,)).fetchone()[0]  # noqa: E731
    return {
        "policies": one("SELECT COUNT(*) FROM policies WHERE renewal_id = ?"),
        "paid_payments": one("SELECT COUNT(*) FROM payments WHERE renewal_id = ? AND status = 'paid'"),
        "payments": one("SELECT COUNT(*) FROM payments WHERE renewal_id = ?"),
        "renewed_policy_rows": one("SELECT COUNT(*) FROM v2_outbox WHERE renewal_id = ? AND kind = 'renewed_policy'"),
    }


@pytest.fixture
def demo(client: Any) -> Demo:
    """The demo after POST /api/demo/reset."""
    driver = Demo(client)
    summary = driver.reset()
    assert summary["renewals"] == 60 and summary["cast"] == 12
    return driver


# --------------------------------------------------------------------------
# Rohan Mehta: the main journey
# --------------------------------------------------------------------------


def test_rohan_mehta_renews_from_reminder_to_policy(demo: Demo, conn: Any, client: Any) -> None:
    rohan = demo.ids()["Rohan Mehta"]
    v2_id = demo.detail(rohan)["renewal"]["v2_renewal_id"]
    before = demo.summary()
    assert before["live"]["active"] is False
    issued_before = before["funnel"]["counts"]["issued"]
    assert demo.state(rohan) == "due" and demo.messages(rohan) == []

    # 1. The console sends the first reminder (T0).
    t0 = clock.now()
    sent = demo.remind(rohan)
    assert sent["sent"] is True and sent["step"] == 1 and sent["template_name"] == "renewal_first"

    # 2. The reminder arrives on the phone: template, partner, automated, masked registration, end date, dealer, STOP.
    (reminder,) = demo.messages(rohan)
    assert reminder["direction"] == "out" and reminder["category"] == "template"
    assert reminder["template_name"] == "renewal_first"
    text = reminder["body"]["text"]
    for part in ("Hi Rohan", "automated renewal assistant", "Demo Motors Insurance Broking", "Tata Nexon",
                 "DL3C••1234", "25 Dec 2026", "in 30 days", "Demo Motors Dwarka (sample dealer)", "Reply STOP"):
        assert part in text, part
    assert "DL3CAB1234" not in text  # masked until the owner engages
    assert [button["id"] for button in reminder["body"]["buttons"]] == ["see_options", "remind_later", "not_my_car"]
    assert demo.summary()["live"]["owner_name"] == "Rohan Mehta"

    # 3. Rohan taps "See renewal options" (T1, T2).
    clock.advance(seconds=40)
    t1 = clock.now()
    prices = only(demo.tap(rohan, "see_options", "See renewal options"), kind="list")
    card = prices["body"]["text"]
    assert "DL3CAB1234" in card and "25% to 35%" in card and "(Demo: sample prices.)" in card
    assert "your current insurer" in card and "lowest premium" in card
    assert "4 of 10 insurers by a fixed rule" in card
    assert sum(row["id"].startswith("choose:") for row in prices["body"]["rows"]) == 4
    assert demo.state(rohan) == "quotes_shown"

    # 4. A free-text question: the rule-based assistant answers, labelled, with figures from its own tools.
    clock.advance(seconds=50)
    answer = demo.say(rohan, "why is SBI General cheaper, what do I lose?")
    reply = next(item for item in answer if item["kind"] == "text")
    assert reply["answered_by"] == "simulated"  # the phone and the console label this "Simulated assistant"
    assert reply["tool_calls"], "the reply must carry the tool results it was built from"
    verdict = grounded(reply, "en")
    assert verdict.grounded, verdict.reason
    assert "SBI General" in reply["body"]["text"]
    assert demo.state(rohan) == "quotes_shown"

    # 5. Rohan taps "Choose SBI General" (T3): the summary before payment.
    clock.advance(seconds=30)
    latest_card = [item for item in demo.messages(rohan) if item["kind"] == "list" and "rows" in item["body"]][-1]
    summary_card = only(demo.tap(rohan, choose_row(latest_card, "SBI_GENERAL"), "Choose SBI General"), kind="buttons")
    for part in ("You chose SBI General", "DL3CAB1234", "Insured value", "No Claim Bonus: 35%", "including GST",
                 "KYC on record (simulated)", "This price is held until"):
        assert part in summary_card["body"]["text"], part
    assert [button["id"] for button in summary_card["body"]["buttons"]][0] == "confirm_pay"
    assert demo.state(rohan) == "insurer_chosen"
    assert counts(conn, rohan)["payments"] == 0

    # 6. "Confirm and pay": the payment link.
    clock.advance(seconds=20)
    link = only(demo.tap(rohan, "confirm_pay", "Confirm and pay"), kind="link_button")
    assert "no real money moves" in link["body"]["text"]
    link_url = link["body"]["link_url"]
    assert urlparse(link_url).path.startswith("/pay/")
    assert demo.state(rohan) == "payment_pending"
    assert counts(conn, rohan) == {"policies": 0, "paid_payments": 0, "payments": 1, "renewed_policy_rows": 0}

    # 7. "I have paid" is a status check and nothing else.
    clock.advance(seconds=15)
    told = demo.say(rohan, "I have paid")
    assert len(told) == 1 and "do not see a payment" in told[0]["body"]["text"]
    assert demo.state(rohan) == "payment_pending"
    assert counts(conn, rohan) == {"policies": 0, "paid_payments": 0, "payments": 1, "renewed_policy_rows": 0}
    assert not any(item["template_name"] in ("payment_received", "policy_issued") for item in demo.messages(rohan))
    assert demo.detail(rohan)["policy"] is None
    assert demo.summary()["funnel"]["counts"]["issued"] == issued_before

    # 8. The pay page from the link in the message: amount and insurer from the database, under the label.
    page = client.get(urlparse(link_url).path)
    assert page.status_code == 200 and page.headers["cache-control"] == "no-store"
    assert "Simulated payment. No money moves." in page.text and "SBI General" in page.text
    assert "DL3C••1234" in page.text

    # 9. Rohan pays (T4, T5).
    clock.advance(seconds=35)
    t5 = clock.now()
    last_seen = demo.last_id(rohan)
    paid_page = demo.pay(link_url)
    assert paid_page.status_code == 200 and "received" in paid_page.text.lower()
    assert demo.state(rohan) == "issued"

    # 10. The receipt and the policy message, both templates.
    arrived = demo.messages(rohan, after=last_seen)
    receipt = only(arrived, template_name="payment_received")
    policy_message = only(arrived, template_name="policy_issued")
    assert receipt["category"] == policy_message["category"] == "template"
    assert receipt["id"] < policy_message["id"]
    assert "(Demo: simulated payment.)" in receipt["body"]["text"] and "DEMO-PAY-" in receipt["body"]["text"]
    policy_text = policy_message["body"]["text"]
    assert "standing in for the v2.0 platform" in policy_text
    assert "policy number DEMO-SBI_GENERAL-" in policy_text
    assert [button["id"] for button in policy_message["body"]["buttons"]] == ["report_claim"]

    # 11. The policy document link returns a PDF.
    document = urlparse(policy_message["body"]["document_url"])
    pdf = client.get(f"{document.path}?{document.query}")
    assert pdf.status_code == 200 and pdf.headers["content-type"].startswith("application/pdf")
    assert pdf.content.startswith(b"%PDF")

    # 12. Exactly one policy, one paid payment and one renewed_policy write-back.
    assert counts(conn, rohan) == {"policies": 1, "paid_payments": 1, "payments": 1, "renewed_policy_rows": 1}

    # 13. The write-back: the statuses in order, and the renewed policy with the dealer code.
    out = demo.outbox(v2_id)
    statuses = [row["payload"]["event"] for row in out if row["kind"] == "status"]
    assert first_occurrences(statuses) == FUNNEL_STATUSES
    assert statuses.count("paid") == 1 and statuses.count("issued") == 1
    (renewed,) = [row for row in out if row["kind"] == "renewed_policy"]
    assert renewed["payload"]["dealer_code"] == "DLR-014"
    assert renewed["payload"]["new_policy"]["insurer_code"] == "SBI_GENERAL"
    assert renewed["payload"]["new_policy"]["policy_number"].startswith("DEMO-SBI_GENERAL-")
    assert renewed["ack"]["accepted"] is True

    # 14. The six funnel audit actions, in order, each payment and issue exactly once.
    actions = [row["action"] for row in demo.audit(rohan) if row["action"] in FUNNEL_ACTIONS]
    assert first_occurrences(actions) == FUNNEL_ACTIONS
    assert actions.count("payment_confirmed") == 1 and actions.count("policy_issued") == 1
    assert actions.count("reminder_sent") == 1 and actions.count("insurer_chosen") == 1

    # 15. The funnel moved by one issued; the timeline has six marks; the live strip shows the times.
    after = demo.summary()
    assert after["funnel"]["counts"]["issued"] == issued_before + 1
    timeline = demo.detail(rohan)["timeline"]
    assert [mark["name"] for mark in timeline] == ["T0", "T1", "T2", "T3", "T4", "T5"]
    assert all(mark["reached"] for mark in timeline)
    marks = {mark["name"]: clock.parse(mark["at"]) for mark in timeline}
    assert marks["T0"] == t0 and marks["T1"] == t1 and marks["T5"] == t5
    assert [marks[name] for name in sorted(marks)] == sorted(marks.values())

    live = after["live"]
    assert live["active"] is True and live["owner_name"] == "Rohan Mehta" and live["issued"] is True
    assert live["reminder_to_policy_seconds"] == int((t5 - t0).total_seconds()) == 190
    assert live["reply_to_policy_seconds"] == int((t5 - t1).total_seconds()) == 150
    assert live["reminder_to_policy_seconds"] == int((marks["T5"] - marks["T0"]).total_seconds())
    assert live["marks_reached"] == 6


# --------------------------------------------------------------------------
# Ananya Deshpande: Hinglish, the price change, a handoff and a person
# --------------------------------------------------------------------------


def test_ananya_deshpande_gets_hinglish_then_a_person(demo: Demo) -> None:
    ananya = demo.ids()["Ananya Deshpande"]
    assert demo.state(ananya) == "reminded"

    # A Hinglish question gets a Hinglish reply with grounded figures from the price-change tool.
    clock.advance(minutes=1)
    answer = demo.say(ananya, "premium itna zyada kyun hai is baar? aur zero dep kya hota hai?")
    reply = next(item for item in answer if item["kind"] == "text")
    assert reply["answered_by"] == "simulated"
    assert detect(reply["body"]["text"]) == "hinglish"
    assert "explain_price_change" in [call["name"] for call in reply["tool_calls"]]
    assert reply["sources"], "the reply names the tool field behind each figure"
    verdict = grounded(reply, "hinglish")
    assert verdict.grounded, verdict.reason
    assert "₹" in reply["body"]["text"] and "20%" in reply["body"]["text"]

    # The bank-name request is outside renewal: a person is asked for, and the console shows it.
    clock.advance(minutes=1)
    handed = demo.say(ananya, "My loan is closed, please remove the bank's name from the policy")
    assert any("I'll stay quiet until they hand back" in item["body"]["text"] for item in handed)
    waiting = {row["renewal_id"]: row for row in demo.summary()["needs_person"]}
    assert ananya in waiting and "bank" in waiting[ananya]["reason"]
    assert waiting[ananya]["summary"]
    assert demo.state(ananya) == "engaged"  # a handoff is a flag, not a journey state

    # While she waits the assistant says nothing.
    clock.advance(minutes=1)
    assert demo.say(ananya, "hello?") == []

    # A person takes over, replies (marked as a person) and hands back.
    taken = demo.takeover(ananya)
    assert taken["ok"] is True and taken["handled_by"] == "operator"
    clock.advance(minutes=1)
    replied = demo.operator_reply(ananya, "Hi Ananya, a person from the team here. I will update the bank's name.")
    assert replied["sent"] is True and replied["text_sent"] is True
    assert demo.messages(ananya)[-1]["answered_by"] == "operator"
    released = demo.release(ananya)
    assert released["ok"] is True and released["handled_by"] == "assistant"
    assert ananya not in {row["renewal_id"] for row in demo.summary()["needs_person"]}

    # The assistant answers again, in English for an English message.
    clock.advance(minutes=1)
    back = demo.say(ananya, "ok show me all insurers")
    text_reply = next(item for item in back if item["kind"] == "text")
    assert text_reply["answered_by"] == "simulated" and detect(text_reply["body"]["text"]) == "en"


# --------------------------------------------------------------------------
# Dev Placeholder: the first payment fails, the second succeeds, the window is closed (FR-13, FR-61)
# --------------------------------------------------------------------------


def test_dev_placeholder_fails_then_pays_with_the_window_closed(demo: Demo, conn: Any) -> None:
    dev = demo.ids()["Dev Placeholder"]
    assert demo.state(dev) == "payment_pending"
    assert demo.conversation(dev)["window_open"] is False

    link = [item for item in demo.messages(dev) if item["kind"] == "link_button"][-1]
    link_url = link["body"]["link_url"]

    # First attempt: always fails for this owner.
    clock.advance(minutes=1)
    last_seen = demo.last_id(dev)
    failed_page = demo.pay(link_url, "paid")
    assert failed_page.status_code == 200
    failed = only(demo.messages(dev, after=last_seen), template_name="payment_failed")
    assert failed["category"] == "template" and "No money was taken" in failed["body"]["text"]
    assert demo.state(dev) == "payment_pending"
    assert counts(conn, dev)["policies"] == 0
    assert demo.detail(dev)["payment"]["status"] == "failed"

    # Second attempt with the same link: paid. The receipt and the policy both arrive, window still closed.
    clock.advance(minutes=1)
    last_seen = demo.last_id(dev)
    assert demo.conversation(dev)["window_open"] is False
    paid_page = demo.pay(link_url, "paid")
    assert paid_page.status_code == 200 and "received" in paid_page.text.lower()
    arrived = demo.messages(dev, after=last_seen)
    receipt = only(arrived, template_name="payment_received")
    policy_message = only(arrived, template_name="policy_issued")
    assert receipt["category"] == policy_message["category"] == "template"
    assert receipt["status"] == policy_message["status"] == "sent"
    assert "standing in for the v2.0 platform" in policy_message["body"]["text"]
    assert demo.state(dev) == "issued"
    assert demo.conversation(dev)["window_open"] is False
    assert counts(conn, dev) == {"policies": 1, "paid_payments": 1, "payments": 1, "renewed_policy_rows": 1}


# --------------------------------------------------------------------------
# Arjun Demo: a person's reply from the console goes through (window open)
# --------------------------------------------------------------------------


def test_arjun_demo_gets_a_reply_from_the_console(demo: Demo) -> None:
    arjun = demo.ids()["Arjun Demo"]
    assert demo.conversation(arjun)["window_open"] is True
    assert arjun in {row["renewal_id"] for row in demo.summary()["needs_person"]}

    clock.advance(minutes=2)
    replied = demo.operator_reply(arjun, "Hi Arjun, a person from the team here. I can help with the insured value.")
    assert replied["sent"] is True and replied["text_sent"] is True and replied["template_name"] is None
    last = demo.messages(arjun)[-1]
    assert last["answered_by"] == "operator" and last["category"] == "session"
    assert last["body"]["text"].startswith("Hi Arjun, a person from the team here.")


# --------------------------------------------------------------------------
# Reset twice: the same book (FR-47)
# --------------------------------------------------------------------------


def test_a_second_reset_gives_the_same_book_rows(demo: Demo, fixed_now: datetime) -> None:
    first = demo.book()
    assert len(first) == 60

    # Change things, then reset again at the same moment.
    rohan = demo.ids()["Rohan Mehta"]
    demo.remind(rohan)
    clock.advance(minutes=3)
    demo.tap(rohan, "see_options", "See renewal options")
    assert demo.book() != first

    clock.set_fixed(fixed_now)
    demo.reset()
    assert demo.book() == first
    assert demo.summary()["live"]["active"] is False


def test_the_banner_is_on_the_demo_pages(client: Any) -> None:
    for path in ("/", "/phone", "/console"):
        assert BANNER in client.get(path).text, path
