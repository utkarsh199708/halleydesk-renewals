"""RR-23 gate: wordings the independent gate found that the matcher read wrongly (PRD 4.8, rule R-6).

Every phrase in QUESTIONS, ONE_THING and UNCLEAR below opted the owner out at commit 2f5ccec, unasked:
a question in Roman-script Hindi with a spelling the matcher did not know ("opt out kar lu kya", "opt out
kar doon"), a question about how or whether ("tell me how to unsubscribe"), a wish about one thing
("opt out of zero dep", "unsubscribe from email"), a hedge, a threat, a report about someone else ("my
friend unsubscribed") and a pause at night ("please don't send messages after 9pm"). Two breaks got the
confirm card, and "optout" typed as one word was missed.

The rule stays the one in tests/test_rr23_opt_out.py: only a clear instruction opts out; a question and
a wish about one thing never do and never bring the card; what is not clear gets the card; a stretch of
time that ends is a break. CLEAR holds the wordings next to these that must still opt out at once.
"""

from __future__ import annotations

from typing import Any, Callable

import pytest

from app.engine import consent

QUESTIONS = [
    # Roman-script Hindi, the first person: "shall I ...?"
    "opt out kar lu kya", "opt out kar lun?", "unsubscribe kar lu", "opt out kar doon", "band kar doon kya?", "band kar doon",
    "unsubscribe kar doon?",
    # "the way to opt out", "the option of unsubscribing": a noun, not an instruction
    "opt out karne ka option", "opt out karne ka option?", "opt out karne ka tarika", "unsubscribe karne ka option",
    "unsubscribe karne ka process kya hai", "opt out karne ka process", "messages band karne ka tarika?",
    "messages band karne ka tarika",
    # "can it be done?"
    "unsubscribe ho sakta hai", "opt out possible hai", "unsubscribe karna possible hai", "optout kaise karu", "optout karu kya",
    # English, asked about how or whether
    "tell me how to unsubscribe", "i want to know how to unsubscribe", "i wonder if i should unsubscribe",
    "not sure if I should opt out", "i would like to know about opting out", "Please tell me how to stop these messages",
]

ONE_THING = [
    "opt out of paper policy", "i want to opt out of the add on", "opt out of zero dep", "unsubscribe from email",
    "unsubscribe me from email only", "remove my number from the policy", "please remove my number from the other car",
    "i unsubscribed from SBI", "i already unsubscribed from the other company", "i have opted out of paperless billing",
]

UNCLEAR = [
    # a hedge or a threat: the owner may mean it, and is asked
    "maybe i should unsubscribe", "i might opt out", "i may unsubscribe later", "i will unsubscribe if you keep messaging",
    "next time I will unsubscribe", "thinking about opting out", "I'll opt out now", "I'm going to unsubscribe",
    # about someone else, or done in the past
    "my friend unsubscribed", "my wife said to unsubscribe", "my husband wants to opt out", "my father opted out last year",
    "I have unsubscribed", "I've opted out",
    # "can (one) opt out", without the question mark it gets with one
    "opt out kar sakte hai", "unsubscribe kar sakte hai",
]

BREAKS = [
    "please don't send messages after 9pm", "don't message me after 8 pm", "stop for a little while", "stop for a little bit",
    "stop temporarily", "do not message me after 10 pm",
]

CLEAR = [
    "optout", "OPTOUT", "optout please", "opt out of these messages", "opt out of all messages", "opt out of everything",
    "unsubscribe me from this", "unsubscribe from whatsapp", "unsubscribe from your list", "unsubscribe from the reminders",
    "remove my number from your list", "remove my number from your database", "stop sending messages from now on",
    "stop messaging me after today", "I would like to unsubscribe", "I'd like to opt out", "I am opting out",
    "I want to unsubscribe", "Will you please stop messaging me?", "mujhe opt out karna hai", "band kar do",
    "Can you stop messaging me?", "please unsubscribe me", "opt me out now", "unsubscribe me from demo motors",
    "unsubscribe from your company", "unsubscribe from renewals", "opt out of renewal messages", "stop messaging me after I renew",
    "I told them to stop messaging me", "Hey stop messaging me", "mujhe unsubscribe karna hai", "band karo jitna jaldi ho sakta hai",
]

KEEP = ["don't optout", "I do not want to optout", "opt out mat karo", "band mat karo"]


@pytest.mark.parametrize("words", QUESTIONS + ONE_THING + KEEP)
def test_a_question_or_one_thing_is_never_an_opt_out_and_never_brings_the_card(words) -> None:
    assert consent.opt_out_intent(words) is None


@pytest.mark.parametrize("words", UNCLEAR)
def test_a_hedge_a_threat_or_someone_else_gets_the_card_and_is_never_an_opt_out(words) -> None:
    assert consent.opt_out_intent(words) == "confirm"


@pytest.mark.parametrize("words", BREAKS)
def test_a_pause_at_night_or_for_a_little_while_is_a_break(words) -> None:
    assert consent.opt_out_intent(words) == "break"


@pytest.mark.parametrize("words", CLEAR)
def test_the_clear_instructions_next_to_them_still_opt_out(words) -> None:
    assert consent.opt_out_intent(words) == "stop"


# --------------------------------------------------------------------------
# The same over HTTP: nothing is stopped by a question, and the card is not sent for one thing
# --------------------------------------------------------------------------


@pytest.fixture
def rohan(make_renewal: Callable[..., dict[str, Any]], client: Any) -> int:
    return make_renewal()["id"]


@pytest.mark.parametrize("words", ["opt out kar lu kya", "tell me how to unsubscribe", "opt out of zero dep",
                                   "my friend unsubscribed", "please don't send messages after 9pm"])
def test_over_http_these_wordings_never_opt_out(client, conn, rohan, words) -> None:
    assert client.post(f"/api/console/renewals/{rohan}/remind").json()["sent"] is True
    response = client.post(f"/api/sim/conversations/{rohan}/inbound", json={"kind": "text", "text": words})
    assert response.status_code == 200, response.text
    opted = conn.execute("SELECT opted_out_at FROM renewals WHERE id = ?", (rohan,)).fetchone()[0]
    assert opted is None
    if consent.opt_out_intent(words) is None:
        rows = [item.get("id") for message in response.json() for item in message["body"].get("rows", [])]
        assert "stop_confirm:yes" not in rows
