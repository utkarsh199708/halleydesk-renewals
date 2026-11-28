"""What three independent reviews of the finished build found (26 Nov 2026), each pinned by a test.

Every test here drives the app the way the phone, the console and the pay page do, over HTTP, with
the simulated assistant (no key, no network), and then reads the database.

* After a handoff the owner's taps were swallowed, and typing "yes" then "confirm" on the summary
  caused the handoff: the journey could dead-end at the confirmation step.
* A pay link still took a payment after the owner had closed the renewal.
* A double click on Pay showed "your payment was not recorded" for a payment that went through.
* An insurer could be chosen with a row id that no card had offered.
* After "Not my car", typed text still reached the assistant, which can read the policy.
* A payment link whose price hold had ended was described as open, with no way on.
* The console showed prices the assistant had only read out as the renewal's current quotes.

The figure check, the reminder gate, the opt-out and person wording and the simulated assistant's
answers have their own tests in test_grounding, test_reminders, test_consent and test_simulated.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
from datetime import timedelta
from typing import Any, Callable
from urllib.parse import urlparse

import pytest

import app.ai as ai
from app import audit, clock
from app.api import pay
from app.engine import cards
from app.payments import get_provider
from app.payments.service import get_payment

PAUSED = "A member of the Demo Motors Insurance Broking team is helping you now, so the buttons are paused. They will reply here."
CLOSED_TEXT = "This renewal is closed, so I can't help with it in this chat. If something is wrong, tap Talk to a person."


class Phone:
    """The owner's phone, the console and the pay page as HTTP calls."""

    def __init__(self, client: Any) -> None:
        self.client = client

    def remind(self, renewal_id: int) -> dict[str, Any]:
        return self.client.post(f"/api/console/renewals/{renewal_id}/remind").json()

    def _inbound(self, renewal_id: int, body: dict[str, Any]) -> list[dict[str, Any]]:
        response = self.client.post(f"/api/sim/conversations/{renewal_id}/inbound", json=body)
        assert response.status_code == 200, response.text
        return response.json()

    def say(self, renewal_id: int, text: str) -> list[dict[str, Any]]:
        return self._inbound(renewal_id, {"kind": "text", "text": text})

    def tap(self, renewal_id: int, tap_id: str) -> list[dict[str, Any]]:
        return self._inbound(renewal_id, {"kind": "list" if ":" in tap_id else "button", "id": tap_id})

    def messages(self, renewal_id: int) -> list[dict[str, Any]]:
        return self.client.get(f"/api/sim/conversations/{renewal_id}/messages").json()

    def choose_id(self, renewal_id: int, insurer_code: str = "SBI_GENERAL") -> str:
        rows = [row for item in self.messages(renewal_id) if item["kind"] == "list" for row in item["body"].get("rows", [])]
        return [row["id"] for row in rows if row["id"].startswith("choose:") and row["id"].endswith(insurer_code)][-1]

    def link(self, renewal_id: int) -> str:
        """The path of the latest pay link in the chat."""
        found = [item for item in self.messages(renewal_id) if item["kind"] == "link_button"]
        return urlparse(found[-1]["body"]["link_url"]).path

    def drive_to(self, renewal_id: int, target: str) -> None:
        """Move a fresh renewal to ``target`` with the console's reminder and the owner's taps only."""
        assert self.remind(renewal_id)["sent"] is True
        clock.advance(minutes=1)
        self.tap(renewal_id, "see_options")
        if target == "quotes_shown":
            return
        clock.advance(minutes=1)
        self.tap(renewal_id, self.choose_id(renewal_id))
        if target == "insurer_chosen":
            return
        clock.advance(minutes=1)
        self.tap(renewal_id, "confirm_pay")
        assert target == "payment_pending", target


@pytest.fixture
def phone(client: Any) -> Phone:
    return Phone(client)


@pytest.fixture
def rohan(make_renewal: Callable[..., dict[str, Any]], client: Any) -> int:
    """Rohan Mehta's renewal, state due, with the app running on the same database."""
    return make_renewal()["id"]


def row(conn: Any, renewal_id: int) -> dict[str, Any]:
    return dict(conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal_id,)).fetchone())


def count(conn: Any, table: str, renewal_id: int) -> int:
    return conn.execute(f"SELECT COUNT(*) FROM {table} WHERE renewal_id = ?", (renewal_id,)).fetchone()[0]


def texts(messages: list[dict[str, Any]]) -> list[str]:
    return [item["body"].get("text", "") for item in messages]


def heading(response: Any) -> str:
    return re.search(r"<h1>(.*?)</h1>", response.text).group(1)


# --------------------------------------------------------------------------
# The confirmation step can no longer dead-end
# --------------------------------------------------------------------------


def test_yes_and_confirm_on_the_summary_point_to_the_button_and_the_tap_still_works(phone, conn, rohan) -> None:
    """The most natural things to type on the summary. Before the fix the second one handed the
    conversation to a person, and the Confirm and pay tap that followed was swallowed."""
    phone.drive_to(rohan, "insurer_chosen")

    for words in ("yes", "confirm", "ok", "Yes, go ahead"):
        clock.advance(minutes=1)
        (reply,) = phone.say(rohan, words)
        assert reply["answered_by"] == "simulated"
        assert "tap Confirm and pay on the summary above" in reply["body"]["text"], words
        assert "I can't confirm from a typed message" in reply["body"]["text"]

    after = row(conn, rohan)
    assert after["state"] == "insurer_chosen" and after["handled_by"] == "assistant" and after["handoff_reason"] is None
    assert count(conn, "payments", rohan) == 0  # FR-9: typed words create no payment
    assert audit.list(conn, rohan, action="handoff_raised") == []

    clock.advance(minutes=1)
    (link,) = phone.tap(rohan, "confirm_pay")
    assert link["kind"] == "link_button" and row(conn, rohan)["state"] == "payment_pending"
    assert count(conn, "payments", rohan) == 1


def test_a_tap_while_a_person_has_the_conversation_is_answered_and_works_again_after_the_hand_back(
    phone, conn, client, rohan
) -> None:
    phone.drive_to(rohan, "insurer_chosen")
    clock.advance(minutes=1)
    handed = phone.say(rohan, "call me")
    assert "I'll stay quiet until they hand back" in texts(handed)[-1]

    # Every tap gets the one line. Nothing is created and nothing moves.
    for tap_id in ("confirm_pay", "see_options", "change", "compare", "talk_to_person"):
        clock.advance(minutes=1)
        (reply,) = phone.tap(rohan, tap_id)
        assert reply["body"]["text"] == PAUSED and reply["answered_by"] == "system" and "buttons" not in reply["body"]
    held = row(conn, rohan)
    assert held["state"] == "insurer_chosen" and held["handled_by"] == "operator"
    assert count(conn, "payments", rohan) == 0

    assert client.post(f"/api/console/conversations/{rohan}/release").json()["handled_by"] == "assistant"
    clock.advance(minutes=1)
    (link,) = phone.tap(rohan, "confirm_pay")
    assert link["kind"] == "link_button" and row(conn, rohan)["state"] == "payment_pending"


def test_the_paused_line_has_a_hinglish_version() -> None:
    assert "buttons abhi ruke hue hain" in cards.with_a_person("hinglish").text
    assert cards.with_a_person("en").text == PAUSED


# --------------------------------------------------------------------------
# A pay link dies with its renewal
# --------------------------------------------------------------------------


@pytest.mark.parametrize("tap_id", ["not_my_car", "sold", "renewed_elsewhere"])
def test_a_pay_link_takes_no_payment_after_the_owner_closes_the_renewal(phone, conn, client, rohan, tap_id) -> None:
    phone.drive_to(rohan, "payment_pending")
    link = phone.link(rohan)
    assert client.get(link).status_code == 200  # the link works while the renewal waits for the payment

    clock.advance(minutes=1)
    close_as_owner(conn, rohan, tap_id)
    assert row(conn, rohan)["state"] == "closed"
    (cancelled,) = audit.list(conn, rohan, action="payment_link_cancelled")
    payment = dict(conn.execute("SELECT * FROM payments WHERE renewal_id = ?", (rohan,)).fetchone())
    assert cancelled["detail"] == {"payment_id": payment["id"], "amount": payment["amount"], "reason": tap_id}
    sent_before = count(conn, "messages", rohan)

    page = client.get(link)
    assert page.status_code == 410 and heading(page) == "This payment link is no longer valid"
    assert "This renewal is closed. Nothing was charged." in page.text
    assert "Pay ₹" not in page.text and "<form" not in page.text and "DL3C" not in page.text
    for outcome in ("paid", "paid", "failed"):
        pressed = client.post(link + "/submit", data={"outcome": outcome})
        assert pressed.status_code == 410 and heading(pressed) == "This payment link is no longer valid"

    after = row(conn, rohan)
    assert get_payment(conn, payment["id"])["status"] == "pending" and count(conn, "policies", rohan) == 0
    assert after["state"] == "closed" and after["handled_by"] == "assistant"  # no person is called for nothing
    assert count(conn, "messages", rohan) == sent_before  # and nothing contradicts the closure message
    assert audit.list(conn, rohan, action="payment_confirmed") == []


def test_a_payment_that_still_arrives_for_a_closed_renewal_gets_its_receipt_and_a_plain_line(
    phone, conn, client, rohan
) -> None:
    """The pay page refuses, so this is an event that was already on its way (a signed callback). The money
    is recorded, nothing is issued, a person is brought in, and the payer is told the truth (R-13, FR-61)."""
    phone.drive_to(rohan, "payment_pending")
    payment = dict(conn.execute("SELECT * FROM payments WHERE renewal_id = ?", (rohan,)).fetchone())
    clock.advance(minutes=1)
    close_as_owner(conn, rohan, "not_my_car")
    last_before = max(item["id"] for item in phone.messages(rohan))

    headers, body = get_provider().build_event(payment, "paid")
    assert client.post("/api/payments/callback", content=body, headers=headers).status_code == 200

    new = [item for item in phone.messages(rohan) if item["id"] > last_before]
    assert [item["template_name"] for item in new] == ["payment_received_no_policy"]  # RR-104: one template
    paid_ref = get_payment(conn, payment["id"])["provider_ref"]
    assert new[0]["body"]["text"] == (
        f"Payment of ₹{payment['amount']:,} received. Reference {paid_ref}. This renewal was closed before the "
        "payment was confirmed, so no policy has been issued. A member of the Demo Motors Insurance Broking team "
        "will contact you about the payment. (Demo: simulated payment.)"
    )
    assert all("will message or call you on this number" not in text for text in texts(new))
    after = row(conn, rohan)
    assert after["state"] == "closed" and count(conn, "policies", rohan) == 0
    assert after["handled_by"] == "operator" and "payment confirmed" in after["handoff_reason"]
    assert get_payment(conn, payment["id"])["status"] == "paid"


# --------------------------------------------------------------------------
# A double click on Pay
# --------------------------------------------------------------------------


def test_a_second_press_of_pay_shows_already_paid_not_an_error(phone, conn, client, rohan, monkeypatch) -> None:
    """Two requests from one double click both read the payment while it is pending. The first is applied; the
    second is refused as already paid. Before the fix the browser then showed "Your payment was not recorded"."""
    phone.drive_to(rohan, "payment_pending")
    link = phone.link(rohan)
    read_while_pending = pay._load(link.rsplit("/", 1)[-1])
    assert not hasattr(read_while_pending, "status_code") and read_while_pending[0]["status"] == "pending"

    first = client.post(link + "/submit", data={"outcome": "paid"})
    assert first.status_code == 200 and heading(first) == "Payment received"

    monkeypatch.setattr(pay, "_load", lambda token: read_while_pending)  # the second request's stale read
    second = client.post(link + "/submit", data={"outcome": "paid"})
    assert second.status_code == 200 and heading(second) == "Already paid"
    assert "not recorded" not in second.text and "Something went wrong" not in second.text

    assert row(conn, rohan)["state"] == "issued" and count(conn, "policies", rohan) == 1
    rejected = audit.list(conn, rohan, action="payment_event_rejected")
    assert [item["detail"]["reason"] for item in rejected] == ["already_paid"]
    receipts = [item for item in phone.messages(rohan) if item["template_name"] == "payment_received_policy_issued"]
    assert len(receipts) == 1  # RR-96: the receipt and the policy are one message when issued at once


def test_the_pay_page_sends_its_form_once(phone, client, rohan) -> None:
    phone.drive_to(rohan, "payment_pending")
    page = client.get(phone.link(rohan))
    (script,) = re.findall(r"<script\b[^>]*>(.*?)</script>", page.text, re.DOTALL)
    assert "dataset.sent" in script and "preventDefault" in script
    # The buttons are switched off after the form has gone, so the pressed button's value is still sent.
    assert "setTimeout" in script and script.index("setTimeout") < script.index("disabled=true")
    digest = base64.b64encode(hashlib.sha256(script.encode("utf-8")).digest()).decode()
    assert f"'sha256-{digest}'" in page.headers["content-security-policy"]  # allowed by its hash, like every script


# --------------------------------------------------------------------------
# Only a row that was offered can be chosen
# --------------------------------------------------------------------------


def test_a_quote_the_assistant_only_read_out_cannot_be_chosen(phone, conn, client, rohan) -> None:
    """"I only want third party" makes the assistant read the third-party prices, which stores that quote set.
    No card offered a row from it, and PRD 4.6 leaves a change of cover type to a person."""
    phone.drive_to(rohan, "quotes_shown")
    clock.advance(minutes=1)
    phone.say(rohan, "I only want third party")
    covers = {
        item["id"]: json.loads(item["inputs"])["cover_type"]
        for item in conn.execute("SELECT id, inputs FROM quote_sets WHERE renewal_id = ?", (rohan,))
    }
    (third_party,) = [set_id for set_id, cover in covers.items() if cover == "third_party"]

    clock.advance(minutes=1)
    (reply,) = phone.tap(rohan, f"choose:q-{third_party}-SBI_GENERAL")
    assert reply["body"]["text"].startswith("Sorry, that option is not available right now.")
    after = row(conn, rohan)
    assert after["state"] == "quotes_shown" and after["chosen_quote_id"] is None
    assert audit.list(conn, rohan, action="insurer_chosen") == []
    assert audit.list(conn, rohan, action="unknown_tap")[-1]["detail"]["tap_id"] == f"choose:q-{third_party}-SBI_GENERAL"

    # The console still shows the prices the owner is looking at, not the ones that were only read out.
    detail = client.get(f"/api/console/renewals/{rohan}").json()
    assert detail["quotes"]["inputs"]["cover_type"] == "comprehensive"

    # A row that a card did offer still chooses.
    clock.advance(minutes=1)
    summary = phone.tap(rohan, phone.choose_id(rohan))
    assert "You chose SBI General" in texts(summary)[0] and "comprehensive" in texts(summary)[0]
    assert row(conn, rohan)["state"] == "insurer_chosen"


@pytest.mark.parametrize("tap_id", ["choose:q-1-ACME", "choose:q-999-SBI_GENERAL", "choose:nonsense"])
def test_a_made_up_choose_row_chooses_nothing(phone, conn, rohan, tap_id) -> None:
    phone.drive_to(rohan, "quotes_shown")
    clock.advance(minutes=1)
    phone.tap(rohan, tap_id)
    assert row(conn, rohan)["state"] == "quotes_shown" and audit.list(conn, rohan, action="insurer_chosen") == []


# --------------------------------------------------------------------------
# A closed renewal never reaches the assistant
# --------------------------------------------------------------------------


@pytest.mark.parametrize("tap_id", ["not_my_car", "sold", "renewed_elsewhere"])
def test_typed_text_on_a_closed_renewal_gets_one_fixed_line_and_no_assistant(
    phone, conn, rohan, tap_id, monkeypatch
) -> None:
    """After "Not my car" the number may belong to someone else. The assistant can read the registration,
    the insurer and the end date, so it is not asked at all (PRD 4.9: "No policy details")."""
    assert phone.remind(rohan)["sent"] is True
    clock.advance(minutes=1)
    if tap_id != "not_my_car":  # RR-102: sold and renewed_elsewhere are rows of the Remind me later list
        phone.tap(rohan, "remind_later")
    phone.tap(rohan, tap_id)
    assert row(conn, rohan)["state"] == "closed"

    def no_assistant() -> Any:
        raise AssertionError("the assistant must not be asked on a closed renewal")

    monkeypatch.setattr(ai, "get_assistant", no_assistant)
    for words in ("which car is this? what's the registration?", "who is the insurer?", "hello"):
        clock.advance(minutes=1)
        (reply,) = phone.say(rohan, words)
        assert reply["body"]["text"] == CLOSED_TEXT and reply["answered_by"] == "system"
        assert [button["id"] for button in reply["body"]["buttons"]] == ["talk_to_person"]
        for detail in ("DL3CAB1234", "HDFC", "Nexon", "Rohan", "Dec 2026"):
            assert detail not in reply["body"]["text"]
    assert audit.list(conn, rohan, action="tool_called") == []

    # The two typed words that act on their own still do.
    clock.advance(minutes=1)
    assert "I'll stay quiet until they hand back" in texts(phone.say(rohan, "call me"))[-1]
    clock.advance(minutes=1)
    assert texts(phone.say(rohan, "STOP"))[0].startswith("Done. You will not get renewal messages")


# --------------------------------------------------------------------------
# A payment link whose price hold has ended
# --------------------------------------------------------------------------


def test_an_expired_payment_link_is_not_called_open_and_offers_a_person(phone, conn, client, rohan) -> None:
    """Eight days after Confirm and pay. Before the fix, Confirm and pay pointed to See renewal options, and
    See renewal options said the link was open. Re-pricing is outside the first build (PRD 9.1), so the
    honest answer is a person."""
    phone.drive_to(rohan, "payment_pending")
    link = phone.link(rohan)
    payment = dict(conn.execute("SELECT * FROM payments WHERE renewal_id = ?", (rohan,)).fetchone())
    clock.set_fixed(clock.now() + timedelta(days=8))
    expected = (
        f"The payment link for ₹{payment['amount']:,} to SBI General has expired, and that price is no longer held. "
        "To renew at today's prices, please tap Talk to a person."
    )

    for tap_id in ("confirm_pay", "see_options", "change", "check_again", "remind_later", phone.choose_id(rohan)):
        (reply,) = phone.tap(rohan, tap_id)
        assert reply["body"]["text"] == expected, tap_id
        assert [button["id"] for button in reply["body"]["buttons"]] == ["talk_to_person"]
        assert "already open" not in reply["body"]["text"] and "View policy details" not in reply["body"]["text"]
    assert row(conn, rohan)["state"] == "payment_pending" and count(conn, "payments", rohan) == 1
    assert client.get(link).status_code == 410

    handed = phone.tap(rohan, "talk_to_person")
    assert "I've asked a member of" in texts(handed)[0] and row(conn, rohan)["handled_by"] == "operator"


def test_a_payment_link_that_is_still_good_is_still_called_open(phone, conn, rohan) -> None:
    phone.drive_to(rohan, "payment_pending")
    clock.advance(days=1)
    (reply,) = phone.tap(rohan, "see_options")
    assert "is already open" in reply["body"]["text"]
    (again,) = phone.tap(rohan, "confirm_pay")  # the summary is still the owner's step (RR-102): the same link
    assert again["kind"] == "link_button" and count(conn, "payments", rohan) == 1


# --------------------------------------------------------------------------
# The console and the reminder gate
# --------------------------------------------------------------------------


def test_the_book_says_why_no_reminder_goes_to_an_owner_who_has_replied(phone, conn, client, rohan) -> None:
    phone.drive_to(rohan, "payment_pending")
    clock.advance(minutes=5)
    refused = phone.remind(rohan)
    assert refused["sent"] is False and refused["reason"] == "The owner has replied, so reminders have stopped"
    templates_sent = [item for item in phone.messages(rohan) if item["kind"] == "template"]
    assert len(templates_sent) == 1  # the first reminder, and nothing after the owner replied

    (book_row,) = [item for item in client.get("/api/console/renewals").json()["rows"] if item["id"] == rohan]
    assert book_row["contactable"] is False and book_row["reason"] == "The owner has replied, so reminders have stopped"


def close_as_owner(conn: Any, renewal_id: int, reason: str) -> None:
    """Close the renewal through the engine's building block, as an owner's closure tap does. Since RR-102 a
    closure tap from an older card no longer acts while a payment link is open (no card offers one then), but
    a closure that still happens must cancel the link all the same."""
    from app import db
    from app.engine import conversation

    with db.transaction(conn):
        assert conversation.close_renewal(conn, renewal_id, reason, "owner")
