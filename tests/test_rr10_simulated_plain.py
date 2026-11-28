"""RR-10: the simulated assistant no longer says "Sorry, I didn't follow that" to plain questions.

KNOWN_ISSUES item 12: the simulated assistant (no key, or after a fall-back) works from patterns, and a
second miss in a row hands the conversation to a person. On main of 28 Nov 2026 these everyday questions,
asked on the price card, were each a miss, and the second of any two of them brought in a person:

* the premium in the owner's own words ("What is my premium?"),
* when the policy ends ("When does my policy end?", "Is my policy still active?"),
* a yes/no question about a term the knowledge notes explain ("Is my no claim bonus kept?",
  "Is roadside assistance included?"),
* how to claim, or a number to call for claims ("How do I make a claim?", "Is there a customer care number
  for claims?"): claims are phase 2, so the reply says that a person can answer it and how to ask for one;
  nobody is brought in and nothing changes,
* when the policy comes ("When will I get my policy?"): the reply names the next step towards it.

Each answer is one the assistant already gives to another question (no new wording), every figure in it
comes from a tool result and passes the figure check, and nothing is chosen, paid or handed over. Unclear
text is still a miss, and a second miss still hands over.

Driven over HTTP, the way the phone does, with the simulated assistant and its own database.

RR-10 step 1, the six items of the ticket checked on origin/main of 28 Nov 2026 (7e22b31):

* Signed payment event while a person holds the chat: ALREADY FIXED (rr-24-payment-handoff, eecbf7d);
  pinned in tests/test_engine.py after Take over; tests/test_rr10_payment_handoff.py adds the owner's
  Talk to a person with the pay link open, over the real callback route.
* Expired hold restart: ALREADY FIXED for price cards (RR-13, 35e7347; tests/test_rr13_reprice.py,
  tests/test_rr13_gate.py). The restart from an expired pay link stays with a person by recorded decision
  (e9ee5f0, PRD review decision 11); KNOWN_ISSUES item 20 stays as written. No code here.
* Simulated "didn't follow" on plain questions: STILL OPEN, fixed by this branch (this file).
* Never-offered taps accepted: ALREADY FIXED for Choose rows, cover rows and confirm-card rows
  (tests/test_review_fixes.py, tests/test_rr14_cover_taps.py, tests/test_rr23_opt_out.py).
* Phone keeps the old chat after a reset: ALREADY FIXED (rr-24-reset-chat, 69bb35b; tests/test_phone_reset.py).
* Timing strip jump: ALREADY FIXED (rr-24-timing-strip, b1a8106; tests/test_console_strip_clock.py).
"""

from __future__ import annotations

from typing import Any, Callable

import pytest

import app.ai as ai
from app import audit, clock
from app.ai import kb, render
from tests.test_review_fixes import Phone, count, row

PARTNER = "Demo Motors Insurance Broking"
UNCLEAR = "blorp zzz qqq"


@pytest.fixture(autouse=True)
def _fresh_assistant() -> Any:
    """The app's simulated assistant remembers its last miss per renewal id; every test starts clean."""
    ai.forget_conversations()
    yield
    ai.forget_conversations()


@pytest.fixture
def phone(client: Any) -> Phone:
    return Phone(client)


@pytest.fixture
def rohan(make_renewal: Callable[..., dict[str, Any]], client: Any) -> int:
    return make_renewal()["id"]


def _ask(phone: Phone, renewal_id: int, text: str) -> list[dict[str, Any]]:
    clock.advance(minutes=1)
    return phone.say(renewal_id, text)


def _first_text(replies: list[dict[str, Any]]) -> str:
    return replies[0]["body"]["text"]


def _assert_understood(conn: Any, renewal_id: int, replies: list[dict[str, Any]], payments: int = 0) -> None:
    said = " ".join(item["body"].get("text", "") for item in replies)
    assert replies and replies[0]["answered_by"] == "simulated"
    assert "didn't follow" not in said
    assert _first_text(replies) != render.safe_fallback("en")  # the figure check did not replace the reply
    after = row(conn, renewal_id)
    assert after["handled_by"] == "assistant" and after["handoff_reason"] is None
    assert audit.list(conn, renewal_id, action="handoff_raised") == []
    assert count(conn, "payments", renewal_id) == payments  # typed words create no payment (FR-9)


PREMIUM = ["What is my premium?", "What's my renewal premium?", "what is my renewal price"]


@pytest.mark.parametrize("text", PREMIUM)
def test_the_premium_in_the_owners_words_gets_the_prices_and_the_card(phone, conn, rohan, text) -> None:
    phone.drive_to(rohan, "quotes_shown")
    replies = _ask(phone, rohan, text)
    _assert_understood(conn, rohan, replies)
    assert _first_text(replies).startswith("Here are today's renewal prices")
    assert replies[-1]["kind"] == "list"  # the price card follows, as for "show me the prices"


POLICY_END = ["When does my policy end?", "When will my insurance run out?", "Is my policy still active?",
              "what is the end date of my policy"]


@pytest.mark.parametrize("text", POLICY_END)
def test_when_the_policy_ends_gets_the_end_date(phone, conn, rohan, text) -> None:
    phone.drive_to(rohan, "quotes_shown")
    replies = _ask(phone, rohan, text)
    _assert_understood(conn, rohan, replies)
    assert "Your policy ends on 25 Dec 2026" in _first_text(replies)


def test_when_the_policy_ends_after_the_issue_gets_the_new_policy(phone, conn, client, rohan) -> None:
    phone.drive_to(rohan, "payment_pending")
    clock.advance(minutes=1)
    assert client.post(phone.link(rohan) + "/submit", data={"outcome": "paid"}).status_code == 200
    assert row(conn, rohan)["state"] == "issued"
    replies = _ask(phone, rohan, "When does my policy end?")
    _assert_understood(conn, rohan, replies, payments=1)
    assert _first_text(replies).startswith("Your policy is issued:") and " valid " in _first_text(replies)


TERM_QUESTIONS = [("Is my no claim bonus kept?", "ncb"), ("Is roadside assistance included?", "roadside_assistance"),
                  ("Are consumables covered?", "consumables"), ("Do I get engine protect?", "engine_protect")]


@pytest.mark.parametrize(("text", "key"), TERM_QUESTIONS)
def test_a_yes_no_question_about_a_known_term_gets_the_note(phone, conn, rohan, text, key) -> None:
    phone.drive_to(rohan, "quotes_shown")
    replies = _ask(phone, rohan, text)
    _assert_understood(conn, rohan, replies)
    assert _first_text(replies).startswith(kb.explain(key, "en")["text"])


CLAIMS = ["How do I make a claim?", "How do I file a claim?", "What is the claim process?",
          "Is there a customer care number for claims?", "What is the helpline number for claims?"]


@pytest.mark.parametrize("text", CLAIMS)
def test_how_to_claim_says_a_person_can_answer_and_brings_in_nobody(phone, conn, rohan, text) -> None:
    phone.drive_to(rohan, "quotes_shown")
    replies = _ask(phone, rohan, text)
    _assert_understood(conn, rohan, replies)
    assert _first_text(replies) == render.a_person_can_answer(PARTNER, "en")


def test_when_the_policy_comes_names_the_next_step(phone, conn, rohan) -> None:
    phone.drive_to(rohan, "quotes_shown")
    replies = _ask(phone, rohan, "When will I get my policy?")
    _assert_understood(conn, rohan, replies)
    assert "tap Choose" in _first_text(replies) and "Confirm and pay" in _first_text(replies)


def test_two_plain_questions_in_a_row_bring_in_nobody(phone, conn, rohan) -> None:
    """Before the fix the second of these handed the conversation to a person."""
    phone.drive_to(rohan, "quotes_shown")
    for text in ("When does my policy end?", "How do I make a claim?", "What is my premium?"):
        _assert_understood(conn, rohan, _ask(phone, rohan, text))


def test_unclear_text_is_still_a_miss_and_a_second_still_hands_over(phone, conn, rohan) -> None:
    phone.drive_to(rohan, "quotes_shown")
    assert _first_text(_ask(phone, rohan, UNCLEAR)) == render.not_understood("en")
    assert _first_text(_ask(phone, rohan, UNCLEAR)) == render.not_understood_twice(PARTNER, "en")
    assert row(conn, rohan)["handled_by"] == "operator"


@pytest.mark.parametrize("text", ["What is the weather today?", "Is the cricket match on?"])
def test_a_question_outside_the_renewal_still_gets_the_out_of_scope_reply(phone, conn, rohan, text) -> None:
    phone.drive_to(rohan, "quotes_shown")
    replies = _ask(phone, rohan, text)
    assert "didn't follow" not in _first_text(replies)


# --------------------------------------------------------------------------------------------- gate round 1
LAPSE_OPENING = "A lapsed policy has ended without renewal"


def test_the_end_date_comes_first_in_the_answer_about_the_policy_end(phone, conn, rohan) -> None:
    """Gate nit: the end date opens the reply; the general lapse sentence follows it."""
    phone.drive_to(rohan, "quotes_shown")
    text = _first_text(_ask(phone, rohan, "When does my policy end?"))
    assert text.startswith("Your policy ends on 25 Dec 2026.") and LAPSE_OPENING in text


NOT_THE_POLICY_END = ["Is zero dep cover valid for glass?", "Is the engine protect cover valid in floods?",
                      "Is my insurance valid in Nepal?", "how long is the policy valid?",
                      "Is my policy still active? I sold the car", "when does the roadside cover end",
                      "When does my zero dep cover end?"]


@pytest.mark.parametrize("text", NOT_THE_POLICY_END)
def test_a_question_about_what_a_cover_is_valid_for_is_not_read_as_the_policy_end(phone, conn, rohan, text) -> None:
    """Gate finding 1: these got the lapse note ("the car is not insured"). They are not about the end date."""
    phone.drive_to(rohan, "quotes_shown")
    said = " ".join(item["body"].get("text", "") for item in _ask(phone, rohan, text))
    assert LAPSE_OPENING not in said and "Your policy ends on" not in said
    assert "how to pay" not in said.lower() and "Confirm and pay" not in said


NCB_QUESTIONS = ["How does the no claim bonus work?", "how do I keep my no claim bonus", "how will a claim affect my ncb"]


@pytest.mark.parametrize("text", NCB_QUESTIONS)
def test_a_question_about_the_no_claim_bonus_gets_the_ncb_note(phone, conn, rohan, text) -> None:
    """Gate finding 2: the claims rule read "no claim bonus" as a claims question and said it was outside scope."""
    phone.drive_to(rohan, "quotes_shown")
    replies = _ask(phone, rohan, text)
    _assert_understood(conn, rohan, replies)
    assert _first_text(replies).startswith(kb.explain("ncb", "en")["text"])
    assert _first_text(replies) != render.a_person_can_answer(PARTNER, "en")


# --------------------------------------------------------------------------------------------- review of 65a154f
CLAIM_WITH_AN_EVENT = ["how do i claim for my accident", "My car was stolen, how do I make a claim?",
                       "where do I claim? my car was stolen", "I crashed my car today. How do I claim?",
                       "How do I file a claim for the dent from yesterday?", "What is the claim process? Someone hit my car"]
EVENT_WITHOUT_A_CLAIMS_QUESTION = ["My car was stolen, will my ncb go?", "Someone hit my car, is my no claim bonus kept?"]


@pytest.mark.parametrize("text", EVENT_WITHOUT_A_CLAIMS_QUESTION)
def test_an_event_with_no_claims_question_is_not_answered_by_the_new_rules(phone, conn, rohan, text) -> None:
    """The plain-question rules leave a reported event alone: it gets what it got before this branch."""
    phone.drive_to(rohan, "quotes_shown")
    replies = _ask(phone, rohan, text)
    assert not _first_text(replies).startswith(kb.explain("ncb", "en")["text"])


@pytest.mark.parametrize("text", CLAIM_WITH_AN_EVENT)
def test_a_claims_question_that_reports_an_event_brings_in_a_person(phone, conn, rohan, text) -> None:
    """FR-24, PRD 4.8: a claim the owner mentions and the record does not show raises a handoff, at once.
    The claims how-to reply must not take it from a person (review of 65a154f)."""
    from app.ai import simulated

    phone.drive_to(rohan, "quotes_shown")
    replies = _ask(phone, rohan, text)
    assert _first_text(replies) != render.a_person_can_answer(PARTNER, "en")
    after = row(conn, rohan)
    assert after["handled_by"] == "operator" and after["handoff_reason"] == simulated.HANDOFF_CLAIM


NEW_EVENT_ON_A_RECORD_WITH_A_CLAIM = ["My car was stolen today, how do I make a claim?", "where do I claim the dent?",
                                     "I crashed my car today. How do I claim?", "my car got hit, how do I claim"]


@pytest.mark.parametrize("stage", ["quotes_shown", "insurer_chosen", "payment_pending"])
@pytest.mark.parametrize("text", NEW_EVENT_ON_A_RECORD_WITH_A_CLAIM)
def test_a_new_event_on_a_record_that_already_has_a_claim_brings_in_a_person(phone, conn, make_renewal, client,
                                                                              text, stage) -> None:
    """Review of c9d9eb0: with a claim on record the new branch answered claim_on_record ('Yes, the record shows 1
    claim ...') with no handoff, so a theft or crash reported today never reached a person (FR-24). It does now,
    and the reply does not read as confirming the new event."""
    from app.ai import simulated

    claimant = make_renewal(policy={"claims_in_term": 1, "ncb_percent": 20})["id"]
    phone.drive_to(claimant, stage)
    replies = _ask(phone, claimant, text)
    said = " ".join(item["body"].get("text", "") for item in replies)
    assert "the record shows" not in said and _first_text(replies) != render.a_person_can_answer(PARTNER, "en")
    after = row(conn, claimant)
    assert after["handled_by"] == "operator" and after["handoff_reason"] == simulated.HANDOFF_CLAIM


@pytest.mark.parametrize("text", ["How do I make a claim?", "How do I claim own damage?"])
def test_a_pure_claims_how_to_still_gets_the_person_can_answer_reply(phone, conn, rohan, text) -> None:
    phone.drive_to(rohan, "quotes_shown")
    replies = _ask(phone, rohan, text)
    _assert_understood(conn, rohan, replies)
    assert _first_text(replies) == render.a_person_can_answer(PARTNER, "en")


# --------------------------------------------------------------------------------------------- gate of c9d9eb0
DAMAGE_IN_OTHER_WORDS = ["A tree fell on my car, how do I claim?", "how do I claim for a broken windshield",
                         "The windscreen cracked, how do I claim?", "how do I claim, my bumper got smashed",
                         "My car was vandalised, how do I claim", "my car got hit, how do I claim",
                         "how do I claim, I had a mishap on the highway"]


@pytest.mark.parametrize("text", DAMAGE_IN_OTHER_WORDS)
def test_a_claims_question_that_reports_damage_in_other_words_still_reaches_a_person(phone, conn, rohan, text) -> None:
    """Gate of c9d9eb0: these got 'a person can answer', counted as understood, and never reached a person.
    The how-to reply is only for a claims question that reports nothing; anything more is never 'understood'
    without a person (FR-24, PRD 4.8)."""
    phone.drive_to(rohan, "quotes_shown")
    first = _ask(phone, rohan, text)
    assert _first_text(first) != render.a_person_can_answer(PARTNER, "en")
    if row(conn, rohan)["handled_by"] != "operator":
        _ask(phone, rohan, text)  # as on main: a miss, and the second miss hands over
    assert row(conn, rohan)["handled_by"] == "operator"
    assert audit.list(conn, rohan, action="handoff_raised")


def test_two_of_those_in_a_row_hand_over_as_on_main(phone, conn, rohan) -> None:
    phone.drive_to(rohan, "quotes_shown")
    _ask(phone, rohan, "A tree fell on my car, how do I claim?")
    _ask(phone, rohan, "My car was vandalised, how do I claim")
    assert row(conn, rohan)["handled_by"] == "operator"
    assert len(audit.list(conn, rohan, action="handoff_raised")) == 1
