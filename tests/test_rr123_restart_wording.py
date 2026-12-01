"""RR-123: every opt-out reply gives the same way back (PRD 4.8).

Before: the confirmation of an opt-out said "To start them again, contact <dealer>." and the line an
opted-out owner gets on writing again said "To start them again, reply START or contact <dealer>.".
START has restored the messages since RR-23, so the first reply left out the one thing the owner can do
without leaving the chat.

Now: the confirmation and the "messages are stopped" line end with the same sentence, on an open
renewal, on a lapsed one and on a closed one (where the partner is named, not the dealer).
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any, Callable

import pytest

from app import clock
from app.engine import cards

PARTNER = "Demo Motors Insurance Broking"
DEALER = "Demo Motors Dwarka (sample dealer)"


def restart_sentence(who: str) -> str:
    return f"To start them again, reply START or contact {who}."


def _open(make_renewal: Callable[..., dict[str, Any]]) -> dict[str, Any]:
    return make_renewal()


def _lapsed(make_renewal: Callable[..., dict[str, Any]]) -> dict[str, Any]:
    ended = (clock.now().date() - timedelta(days=5)).isoformat()
    return make_renewal(policy={"expiry_date": ended})


def _closed(make_renewal: Callable[..., dict[str, Any]]) -> dict[str, Any]:
    return make_renewal(state="closed", closed_reason="sold")


@pytest.mark.parametrize(
    ("build", "who", "marker"),
    [
        (_open, DEALER, "still ends on"),
        (_lapsed, DEALER, "ended on"),
        (_closed, PARTNER, "Done. You will not get renewal messages from us on WhatsApp. To start"),
    ],
    ids=["open", "lapsed", "closed"],
)
def test_the_confirmation_and_the_stopped_line_end_with_the_same_restart_sentence(make_renewal, build, who, marker) -> None:
    renewal = build(make_renewal)
    confirmation = cards.opt_out_confirmation(renewal).text
    stopped = cards.messages_stopped(renewal).text
    assert marker in confirmation, confirmation  # the wording meant for this kind of renewal was built
    assert confirmation.endswith(restart_sentence(who)), confirmation
    assert stopped.endswith(restart_sentence(who)), stopped


def test_no_english_opt_out_line_tells_the_owner_to_contact_someone_without_naming_start() -> None:
    table = cards.STRINGS[cards.DEFAULT_LANGUAGE]
    lines = {key: text for key, text in table.items() if key.startswith("optout.") and "start them again" in text.lower()}
    assert set(lines) == {
        "optout.confirm", "optout.confirm_lapsed", "optout.confirm_closed", "optout.stopped", "optout.stopped_closed",
    }
    for key, text in lines.items():
        assert "To start them again, reply START or contact {" in text, key


def test_over_http_the_first_reply_and_the_later_one_agree_and_start_does_what_they_say(client, conn, make_renewal) -> None:
    renewal_id = make_renewal()["id"]

    def say(text: str) -> list[dict[str, Any]]:
        response = client.post(f"/api/sim/conversations/{renewal_id}/inbound", json={"kind": "text", "text": text})
        assert response.status_code == 200, response.text
        return response.json()

    assert client.post(f"/api/console/renewals/{renewal_id}/remind").json()["sent"] is True
    clock.advance(minutes=1)
    (confirmation,) = say("STOP")
    assert confirmation["body"]["text"] == (
        "Done. You will not get renewal messages from us on WhatsApp. Your policy on DL3CAB1234 still ends on "
        f"25 Dec 2026. {restart_sentence(DEALER)}"
    )
    clock.advance(minutes=1)
    (stopped,) = say("hello?")
    assert stopped["body"]["text"] == f"Messages are stopped for this number. {restart_sentence(DEALER)}"

    clock.advance(minutes=1)
    say("START")
    assert conn.execute("SELECT opted_out_at FROM renewals WHERE id = ?", (renewal_id,)).fetchone()[0] is None
