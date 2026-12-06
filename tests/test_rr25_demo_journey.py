"""RR-25 on the demo path: no stop condition on the whole journey, and what a pause leaves alone.

* The demo book after a reset, and the whole journey the demo script walks (reminder, options,
  two questions, choose, confirm and pay, "I have paid", pay, receipt and policy, the opted-out
  owner's refused reminder), hold no stop condition. Nothing is paused at any step.
* While sending is paused, a message the owner sends is still stored and read, a payment made on
  the pay page is still confirmed and its policy issued (only the messages about it are held),
  and a reviewed resume lets messages go again.

Everything goes through the HTTP API with the rule-based assistant, no key and no network.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

import pytest

from app import audit
from app.engine import pause, stopguard

QUESTIONS = ["why is SBI General cheaper, what do I lose?", "which one should I take?"]


class Phone:
    def __init__(self, client: Any) -> None:
        self.client = client

    def ids(self) -> dict[str, int]:
        return {row["owner_name"]: row["id"] for row in self.client.get("/api/sim/conversations").json()}

    def remind(self, renewal_id: int) -> dict[str, Any]:
        response = self.client.post(f"/api/console/renewals/{renewal_id}/remind")
        assert response.status_code == 200, response.text
        return response.json()

    def send(self, renewal_id: int, **body: Any) -> list[dict[str, Any]]:
        response = self.client.post(f"/api/sim/conversations/{renewal_id}/inbound", json=body)
        assert response.status_code == 200, response.text
        return response.json()

    def tap(self, renewal_id: int, tap_id: str, kind: str = "button") -> list[dict[str, Any]]:
        return self.send(renewal_id, kind=kind, id=tap_id)

    def say(self, renewal_id: int, text: str) -> list[dict[str, Any]]:
        return self.send(renewal_id, kind="text", text=text)

    def pause_state(self) -> dict[str, Any]:
        response = self.client.get("/api/console/pause")
        assert response.status_code == 200, response.text
        return response.json()


def body_with(messages: list[dict[str, Any]], key: str) -> dict[str, Any]:
    return next(item["body"] for item in messages if key in item["body"])


def choose(options: list[dict[str, Any]], insurer: str) -> str:
    rows = body_with(options, "rows")["rows"]
    return next(row["id"] for row in rows if row["id"].startswith("choose:") and insurer in row["title"])


@pytest.fixture
def phone(client: Any) -> Phone:
    driver = Phone(client)
    reset = client.post("/api/demo/reset")
    assert reset.status_code == 200 and reset.json()["renewals"] == 60
    return driver


def to_payment_link(phone: Phone, rohan: int) -> str:
    assert phone.remind(rohan)["sent"] is True
    options = phone.tap(rohan, "see_options")
    phone.tap(rohan, choose(options, "SBI General"), kind="list")
    return body_with(phone.tap(rohan, "confirm_pay"), "link_url")["link_url"]


def test_the_reset_demo_book_holds_no_stop_condition(phone: Phone, conn: Any) -> None:
    assert stopguard.find(conn) == []
    assert stopguard.tick() is None
    assert phone.pause_state()["paused"] is False


def test_the_whole_demo_journey_triggers_no_stop_condition(phone: Phone, conn: Any, client: Any) -> None:
    ids = phone.ids()
    rohan, isha = ids["Rohan Mehta"], ids["Isha Sengupta"]
    link = to_payment_link(phone, rohan)
    for question in QUESTIONS:
        replies = [m for m in phone.say(rohan, question) if m["direction"] == "out" and m["kind"] == "text"]
        assert replies, question
    phone.say(rohan, "I have paid")
    page = client.get(urlparse(link).path)
    assert page.status_code == 200
    paid = client.post(urlparse(link).path + "/submit", data={"outcome": "paid"})
    assert paid.status_code == 200 and "Payment received" in paid.text
    assert phone.remind(isha)["sent"] is False  # she replied STOP

    assert conn.execute("SELECT COUNT(*) FROM policies WHERE renewal_id = ?", (rohan,)).fetchone()[0] == 1
    assert stopguard.find(conn) == []
    assert stopguard.tick() is None
    assert phone.pause_state()["paused"] is False
    assert audit.list(conn, action="stop_condition_found") == []
    assert not [row for row in audit.list(conn, action="send_refused") if "stop_conditions" in row["detail"]]


def test_a_pause_keeps_inbound_messages_and_confirmed_payments(phone: Phone, conn: Any, client: Any) -> None:
    rohan = phone.ids()["Rohan Mehta"]
    link = to_payment_link(phone, rohan)
    reported = client.post("/api/console/pause/incident", json={"reported_by": "Test Operator", "note": "Drill"})
    assert reported.status_code == 200 and reported.json()["paused"] is True

    # The owner writes: the message is stored; the reply is held back and audited.
    assert phone.say(rohan, "is my car covered for floods?") == []
    stored = conn.execute(
        "SELECT body FROM messages WHERE renewal_id = ? AND direction = 'in' ORDER BY id DESC LIMIT 1", (rohan,)
    ).fetchone()
    assert "floods" in stored["body"]

    # The owner pays: the payment is confirmed and the policy issued; the receipt and the policy message wait.
    before = conn.execute("SELECT COUNT(*) FROM messages WHERE renewal_id = ? AND direction = 'out'", (rohan,)).fetchone()[0]
    paid = client.post(urlparse(link).path + "/submit", data={"outcome": "paid"})
    assert paid.status_code == 200 and "Payment received" in paid.text
    assert conn.execute("SELECT status FROM payments WHERE renewal_id = ?", (rohan,)).fetchone()["status"] == "paid"
    assert conn.execute("SELECT COUNT(*) FROM policies WHERE renewal_id = ?", (rohan,)).fetchone()[0] == 1
    after = conn.execute("SELECT COUNT(*) FROM messages WHERE renewal_id = ? AND direction = 'out'", (rohan,)).fetchone()[0]
    assert after == before
    held = [row for row in audit.list(conn, rohan, action="send_refused") if "stop_conditions" in row["detail"]]
    assert len(held) >= 2 and all(row["detail"]["stop_conditions"] == ["data_incident"] for row in held)
    assert all("data incident" in row["detail"]["reason"] for row in held)

    # A reviewed resume: messages go again, and the payment and policy are as they were.
    resumed = client.post("/api/console/pause/resume", json={"reviewer": "Test Reviewer", "note": "Drill over"})
    assert resumed.status_code == 200 and resumed.json()["paused"] is False
    assert phone.say(rohan, "thanks") != []
    assert conn.execute("SELECT status FROM payments WHERE renewal_id = ?", (rohan,)).fetchone()["status"] == "paid"
    assert pause.current(conn) is None
