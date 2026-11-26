"""What the re-check of the checkers' fixes found (26 Nov 2026), each pinned by a test that fails on the code before it.

1. Clear opt-outs that end in a word of immediacy or politeness ("Stop messaging me now", "Opt me out today") no
   longer opted the owner out. Decision: an instruction to stop is an opt-out, also when it is unclear; only a
   question, a wish to keep the messages, a wish about one thing and a stretch of time that ends are not.
2. In Claude mode the handoff that code makes for a change to the policy fired on plain questions, after an offer
   the model had just made, with a reason the owner never gave. Decision: only a request for a change is handed over.
3. ``agent.says_person_asked`` read "Tap Talk to a person and a member of the team will call you" as a handoff that
   had happened, and missed "I've let the team know".
4. More wordings of a real figure used for the wrong thing, an insurer that is not on the panel in a comparison, and
   advice in three more forms passed the check.
5. In simulated mode "how do I pay?" was a miss, and a second one handed the conversation to a person.
"""

from __future__ import annotations

import asyncio
import copy
import itertools
from datetime import timedelta
from typing import Any, Callable
from urllib.parse import urlparse

import anthropic
import pytest

from app import audit, clock
from app.ai import agent, figures, prompt, render, simulated
from app.ai.agent import ClaudeAssistant
from app.ai.grounding import build_ledger, verify
from app.ai.tools import ToolBox
from app.engine import consent
from app.models import AssistantReply, InboundMessage, TurnContext

PARTNER = "Demo Motors Insurance Broking"
HANDOFF_MESSAGE = f"I've asked a member of the {PARTNER} team to help."


# --------------------------------------------------------------------------
# Helpers: the phone over HTTP, a ledger from the real tools, a scripted model
# --------------------------------------------------------------------------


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
        found = [item for item in self.messages(renewal_id) if item["kind"] == "link_button"]
        return urlparse(found[-1]["body"]["link_url"]).path

    def drive_to(self, renewal_id: int, target: str) -> None:
        """Move a fresh renewal to ``target`` with the console's reminder and the owner's taps only."""
        assert self.remind(renewal_id)["sent"] is True
        clock.advance(minutes=1)
        if target == "reminded":
            return
        self.tap(renewal_id, "see_options")
        clock.advance(minutes=1)
        if target == "quotes_shown":
            return
        self.tap(renewal_id, self.choose_id(renewal_id))
        clock.advance(minutes=1)
        if target == "insurer_chosen":
            return
        self.tap(renewal_id, "confirm_pay")
        clock.advance(minutes=1)
        if target == "payment_pending":
            return
        paid = self.client.post(self.link(renewal_id) + "/submit", data={"outcome": "paid"})
        assert paid.status_code == 200 and target == "issued", target
        clock.advance(minutes=1)


@pytest.fixture
def phone(client: Any) -> Phone:
    return Phone(client)


@pytest.fixture
def rohan(make_renewal: Callable[..., dict[str, Any]], client: Any) -> int:
    """Rohan Mehta's renewal, state due, with the app running on the same database."""
    return make_renewal()["id"]


def row(conn: Any, renewal_id: int) -> dict[str, Any]:
    return dict(conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal_id,)).fetchone())


def texts(messages: list[dict[str, Any]]) -> list[str]:
    return [item["body"].get("text", "") for item in messages]


@pytest.fixture
def ledger(conn: Any, make_renewal: Callable[..., dict[str, Any]]) -> figures.Ledger:
    """Every read tool, run for Rohan on the sample rate card: what a long conversation's ledger holds."""
    tools = ToolBox(conn, make_renewal(state="quotes_shown")["id"], language="en")
    tools.call("get_renewal")
    tools.call("get_quotes")
    tools.call("compare_quotes")
    tools.call("compare_quotes", {"insurers": ["SBI General", "HDFC ERGO"]})
    tools.call("explain_price_change")
    tools.call("explain_term", {"term": "ncb"})
    tools.call("explain_term", {"term": "zero dep"})
    tools.call("explain_term", {"term": "idv"})
    tools.call("get_quotes", {"addons": ["roadside_assistance"]})
    tools.call("get_quotes", {"cover_type": "third_party", "addons": []})
    tools.call("get_status")
    premiums = {quote["insurer_name"]: quote["premium"] for quote in tools.calls[1]["result"]["quotes"]}
    assert (premiums["SBI General"], premiums["HDFC ERGO"], premiums["Bajaj Allianz"]) == (14948, 15508, 15102)
    assert tools.calls[0]["result"]["ncb_percent_at_renewal"] == 35 and tools.calls[9]["result"]["ncb_percent"] == 0
    return build_ledger(tools.calls, today=clock.now())


def text(words: str) -> dict[str, Any]:
    return {"type": "text", "text": words}


def use(name: str, tool_input: dict[str, Any] | None = None, tool_id: str = "toolu_1") -> dict[str, Any]:
    return {"type": "tool_use", "id": tool_id, "name": name, "input": tool_input or {}}


def message(*blocks: dict[str, Any], stop: str = "end_turn") -> anthropic.types.Message:
    return anthropic.types.Message.model_validate({
        "id": "msg_test", "type": "message", "role": "assistant", "model": "claude-haiku-5-5", "content": list(blocks),
        "stop_reason": stop, "stop_sequence": None,
        "usage": {"input_tokens": 1200, "output_tokens": 80, "cache_read_input_tokens": 900, "cache_creation_input_tokens": 0},
    })


class FakeClient:
    """Plays a script of model responses and keeps the requests it was sent."""

    def __init__(self, *script: Any) -> None:
        self.script = list(script)
        self.requests: list[dict[str, Any]] = []
        self.messages = self

    async def create(self, **kwargs: Any) -> Any:
        self.requests.append(copy.deepcopy(kwargs))
        assert self.script, "the assistant made more requests than the script has replies"
        return self.script.pop(0)


def ask(conn: Any, renewal: dict[str, Any], client: FakeClient, words: str) -> AssistantReply:
    ctx = TurnContext(renewal_id=renewal["id"], text=words, language="en", state=renewal["state"], now=clock.now(), conn=conn)
    return asyncio.run(ClaudeAssistant(lambda: client).reply(ctx))


def through_the_engine(renewal_id: int, words: str, *drafts: str) -> list[dict[str, Any]]:
    """One owner message through the real engine, answered by the Claude assistant on a scripted model."""
    from app.engine.conversation import handle_inbound

    assistant = ClaudeAssistant(lambda: FakeClient(*[message(text(draft)) for draft in drafts]))
    return asyncio.run(handle_inbound(renewal_id, InboundMessage(kind="text", text=words), assistant=assistant))


# --------------------------------------------------------------------------
# 1. An instruction to stop is an opt-out, with or without "now", "today" or "please"
# --------------------------------------------------------------------------

OPT_OUT_AGAIN = [
    "Stop messaging me now", "Unsubscribe now", "Opt me out today", "Please remove my number now", "please opt out now",
    "take me off your list today", "band karo now", "delete my number", "remove my number immediately",
    "stop messaging me right now please", "stop messaging me at once", "band karo abhi ke abhi", "message mat karo turant",
    "unsubscribe today", "stop sending me messages now please", "please stop contacting me right now", "opt out immediately",
    "Do not contact me?",                       # "Do not" opens an instruction, not a question
    "stop today", "stop right now", "stop immediately",
    "leave me alone today", "no more messages today",   # unclear whether for today only: an unclear instruction is an opt-out
]
A_BREAK = [
    "don't message me today", "do not contact me today", "message mat karo today", "mujhe message mat bhejo today",
    "aaj message mat karo", "do not message me before Friday", "stop reminders till Monday",
    "don't message me until next week", "stop messaging me for a few days", "don't message me this week",
    "Stop messaging me for now", "not today", "Not today, thanks",
]
NEITHER = [
    "How do I stop these messages now?", "Will opting out cancel my policy today?",    # a question
    "I do not want to opt out now", "don't stop the messages today",                   # a wish to keep them
    "don't text me the price",                                                         # one thing
]


@pytest.mark.parametrize("words", OPT_OUT_AGAIN)
def test_an_instruction_to_stop_is_an_opt_out_whatever_stands_around_it(words) -> None:
    assert consent.is_opt_out(words) is True and consent.wants_a_break(words) is False


@pytest.mark.parametrize("words", A_BREAK)
def test_a_stretch_of_time_that_ends_is_a_break_not_an_opt_out(words) -> None:
    assert consent.is_opt_out(words) is False and consent.wants_a_break(words) is True


@pytest.mark.parametrize("words", NEITHER)
def test_a_question_a_wish_to_keep_and_one_thing_are_neither(words) -> None:
    assert consent.is_opt_out(words) is False and consent.wants_a_break(words) is False


def test_the_phrase_set_of_the_re_check_opts_out_except_the_breaks() -> None:
    """The 3,456 phrases the re-check generated. Every one built on a core other than a bare "stop" opted out
    before the checkers' fixes; all of them opt out again, except the 48 that ask not to be messaged "today"."""
    cores = ["opt me out", "opt out", "stop messaging me", "stop", "unsubscribe me", "unsubscribe", "stop sending me messages",
             "remove my number", "don't message me", "do not contact me", "no more messages", "stop the reminders", "band karo",
             "message mat karo", "mujhe message mat bhejo", "leave me alone", "take me off your list", "please stop contacting me"]
    asks_not_to = {"don't message me", "do not contact me", "message mat karo", "mujhe message mat bhejo"}
    openings = ["", "please ", "Please ", "kindly ", "ok ", "just ", "I said ", "pls ", "Hi, ", "Can you ", "Could you please ",
                "I want you to "]
    endings = ["", " now", " please", ".", "!", " now please", " immediately", " right now", " today", " asap", " thanks",
               " for good", " forever", " ?", " already", " again"]
    breaks, wrong = [], []
    for opening, core, ending in itertools.product(openings, cores, endings):
        words = opening + core + ending
        if core == "stop":
            continue  # a bare "stop" inside a longer sentence was never an opt-out ("I said stop")
        is_a_break = core in asks_not_to and ending == " today"
        if is_a_break:
            breaks.append(words)
        if consent.is_opt_out(words) is is_a_break or consent.wants_a_break(words) is not is_a_break:
            wrong.append(words)
    assert wrong == [] and len(breaks) == 48


@pytest.mark.parametrize("words", ["Stop messaging me now", "Unsubscribe now", "Opt me out today", "Please remove my number now"])
def test_over_http_an_opt_out_with_a_word_of_immediacy_is_honoured(phone, conn, rohan, words) -> None:
    """As the gates checker drove it. Before the fix: opted_out False and "I have not stopped anything"."""
    phone.drive_to(rohan, "quotes_shown")
    (reply,) = phone.say(rohan, words)
    assert reply["body"]["text"].startswith("Done. You will not get renewal messages from us on WhatsApp.")
    assert row(conn, rohan)["opted_out_at"] is not None and len(audit.list(conn, rohan, action="opted_out")) == 1
    clock.advance(minutes=2)
    assert phone.remind(rohan)["sent"] is False


@pytest.mark.parametrize("words", ["don't message me today", "not today", "stop reminders till Monday please"])
def test_over_http_a_break_gets_remind_me_later_and_how_to_stop(phone, conn, rohan, words) -> None:
    phone.drive_to(rohan, "quotes_shown")
    (reply,) = phone.say(rohan, words)
    said = reply["body"]["text"]
    assert reply["answered_by"] == "simulated"
    assert "tap Remind me later on the reminder message" in said and "reply STOP" in said
    assert "I have not stopped anything" not in said and "didn't follow" not in said
    assert "your policy stays as it is and still ends on 25 Dec 2026" in said
    after = row(conn, rohan)
    assert after["opted_out_at"] is None and after["handled_by"] == "assistant" and after["snooze_until"] is None
    (later,) = phone.tap(rohan, "remind_later")      # the tap the reply names is there
    assert any(item["id"] == "snooze:3d" for item in later["body"]["rows"])


def test_a_break_in_hinglish_and_with_no_reminder_button_to_point_to(phone, conn, rohan) -> None:
    phone.drive_to(rohan, "payment_pending")
    (reply,) = phone.say(rohan, "aaj message mat karo")
    said = reply["body"]["text"]
    assert said.startswith("Likhe hue message se main messages kuch din ke liye rok nahi sakti")
    assert "STOP likh kar bhejiye" in said and "Remind me later" not in said   # with a pay link out there is no snooze
    assert row(conn, rohan)["opted_out_at"] is None


def test_the_prompt_tells_the_model_what_to_say_to_a_break() -> None:
    assert "If the owner only wants a break for a while" in prompt.SYSTEM_PROMPT
    assert "Remind me later on the reminder message gives a break" in prompt.SYSTEM_PROMPT


# --------------------------------------------------------------------------
# 2. Code hands over only when the owner asks for a change to the policy
# --------------------------------------------------------------------------

LOAN = "My car loan is closed, please remove the bank's name from the policy."
STOLEN = "Is the loan paid off by the insurer if the car is stolen?"
ADDRESS = "Does the renewal price change if I change my address next month?"
OFFER = "A person from the team can answer this for your policy. Would you like me to ask them to contact you?"


@pytest.mark.parametrize(("words", "reason"), [
    (LOAN, simulated.HANDOFF_BANK),
    ("please remove the bank's name", simulated.HANDOFF_BANK),
    ("Can you remove the bank's name?", simulated.HANDOFF_BANK),
    ("bank ka naam hata do, loan khatam ho gaya", simulated.HANDOFF_BANK),
    ("My loan is closed. Please update the policy.", simulated.HANDOFF_LOAN),
    ("I want to change my address on the policy", simulated.HANDOFF_CHANGE),
    ("cancel my policy and refund me", simulated.HANDOFF_CHANGE),
    (STOLEN, None),
    (ADDRESS, None),
    ("Is a refund possible if I cancel my policy later?", None),
    ("What is hypothecation?", None),
    ("My loan was closed last year. Please show me the prices.", None),
    ("I got a refund last year", None),
    ("Will opting out cancel my policy?", None),
])
def test_only_a_request_for_a_change_is_a_reason_for_code_to_hand_over(words, reason) -> None:
    assert simulated.policy_change_reason(words) == reason


@pytest.mark.parametrize(("words", "draft"), [
    (STOLEN, OFFER),
    (ADDRESS, "A change of address can change the price, and a person from the team can tell you by how much. "
              "If you'd like, I can ask a person from the team to help."),
])
def test_a_question_that_only_mentions_a_change_is_left_to_the_model(conn, make_renewal, client, words, draft) -> None:
    """The live re-check: the model offered a person, and straight after it the system message said one had been
    asked, with "policy change: remove the bank's name (endorsement)" on the console."""
    renewal = make_renewal(state="quotes_shown")
    sent = through_the_engine(renewal["id"], words, draft)
    assert [(item["answered_by"], item["body"]["text"]) for item in sent] == [("model", draft)]
    after = row(conn, renewal["id"])
    assert after["handled_by"] == "assistant" and after["handoff_reason"] is None
    assert client.get("/api/console/summary").json()["needs_person"] == []


def test_the_loan_line_never_shows_an_offer_before_the_handoff(conn, make_renewal, client) -> None:
    """The owner asked for the change, so code hands over. A draft that offers a person is not sent as it stands."""
    renewal = make_renewal(state="quotes_shown")
    draft = ("Removing the bank's name is a change to the policy itself, which is outside this renewal chat. "
             "Would you like me to ask a person from the team to contact you?")
    sent = through_the_engine(renewal["id"], LOAN, draft)
    said = texts(sent)
    assert said[0] == render.policy_change("bank_name", PARTNER, "en") and sent[0]["answered_by"] == "simulated"
    assert said[-1].startswith(HANDOFF_MESSAGE) and len(sent) == 2
    assert not any("Would you like" in line or "If you'd like" in line for line in said)
    after = row(conn, renewal["id"])
    assert after["handled_by"] == "operator" and after["handoff_reason"] == simulated.HANDOFF_BANK
    blocked = audit.list(conn, renewal["id"], action="reply_blocked")
    assert [item["detail"]["reason"] for item in blocked] == [agent.REASON_OFFER]
    (waiting,) = client.get("/api/console/summary").json()["needs_person"]
    assert waiting["renewal_id"] == renewal["id"]


def test_the_loan_line_with_a_plain_explanation_keeps_the_models_sentence(conn, make_renewal) -> None:
    renewal = make_renewal(state="quotes_shown")
    draft = "Removing the bank's name is a change to the policy itself, which is outside this renewal chat."
    sent = through_the_engine(renewal["id"], LOAN, draft)
    assert [(item["answered_by"], item["body"]["text"]) for item in sent][0] == ("model", draft)
    assert texts(sent)[-1].startswith(HANDOFF_MESSAGE)
    assert row(conn, renewal["id"])["handoff_reason"] == simulated.HANDOFF_BANK


def test_the_reason_on_the_console_names_only_what_the_owner_asked_for(conn, make_renewal) -> None:
    renewal = make_renewal(state="quotes_shown")
    sent = through_the_engine(renewal["id"], "I want to change my address on the policy",
                              "A change of address is a change to the policy itself, which is outside renewal.")
    assert texts(sent)[-1].startswith(HANDOFF_MESSAGE)
    reason = row(conn, renewal["id"])["handoff_reason"]
    assert reason == simulated.HANDOFF_CHANGE and "bank" not in reason


def test_the_loan_line_hands_off_in_simulated_mode_too(phone, conn, rohan) -> None:
    phone.drive_to(rohan, "quotes_shown")
    first, second = phone.say(rohan, LOAN)
    assert first["body"]["text"] == render.policy_change("bank_name", PARTNER, "en")
    assert second["body"]["text"].startswith(HANDOFF_MESSAGE)
    after = row(conn, rohan)
    assert after["handled_by"] == "operator" and after["handoff_reason"] == simulated.HANDOFF_BANK


@pytest.mark.parametrize("words", [STOLEN, ADDRESS])
def test_the_simulated_assistant_names_no_change_the_owner_did_not_ask_for(phone, conn, rohan, words) -> None:
    """The rule-based assistant cannot answer these, so a person still does; the reply and the reason say no more."""
    phone.drive_to(rohan, "quotes_shown")
    first, second = phone.say(rohan, words)
    assert first["body"]["text"] == render.outside_renewal(PARTNER, "en")
    assert "bank" not in first["body"]["text"] and "endorsement" not in first["body"]["text"]
    assert second["body"]["text"].startswith(HANDOFF_MESSAGE)
    assert row(conn, rohan)["handoff_reason"] == simulated.HANDOFF_MENTION


def test_the_prompt_says_not_to_offer_a_person_for_a_change_the_owner_asked_for() -> None:
    assert "do not offer a person or ask whether they want one: call request_person and say why" in prompt.SYSTEM_PROMPT


# --------------------------------------------------------------------------
# 3. What counts as saying that a person was asked
# --------------------------------------------------------------------------


@pytest.mark.parametrize(("sentence", "claims"), [
    # an instruction that says what a tap would do is not a handoff that has happened
    ("Tap Talk to a person and a member of the team will call you.", False),
    ("A person from the team will contact you once you tap Talk to a person.", False),
    ("When you tap Talk to a person, I'll ask a member of the team to call you.", False),
    ("If you tap Talk to a person, someone from the team will be in touch.", False),
    ("Kisi se baat karein tap kijiye, team ka koi member aapse baat karega.", False),
    ("Agar chahein toh team ka member aapse baat karega.", False),
    ("Maine aapko price card bhej di hai.", False),
    ("Your renewal was handled by a person last year.", False),
    # a claim that somebody was told, or is coming
    ("I've let the team know.", True),
    ("I have told the team about this.", True),
    ("Maine aapki request team ko bhej di hai.", True),
    ("Team ka koi member aapse baat karega.", True),
    ("Someone from our team will get back to you.", True),
    ("The team has been informed and will reply here.", True),
    ("I have flagged this for the team.", True),
    ("Maine team ke ek person ko bola hai.", True),
])
def test_what_counts_as_saying_a_person_was_asked_in_both_directions(sentence, claims) -> None:
    assert agent.says_person_asked(sentence) is claims


def test_the_fixed_replies_that_bring_a_person_in_still_count() -> None:
    for language in ("en", "hinglish"):
        for line in (render.claim_not_on_record(PARTNER, language), render.policy_change("bank_name", PARTNER, language),
                     render.not_understood_twice(PARTNER, language), render.outside_renewal(PARTNER, language)):
            assert agent.says_person_asked(line) is True, line


@pytest.mark.parametrize(("sentence", "offers"), [
    (OFFER, True),
    ("If you'd like, I can ask a person from the team to help.", True),
    ("Chahein toh main team ke ek person ko bula sakti hoon.", True),
    ("Should I ask a person from the team to help with this?", True),
    ("Removing the bank's name is a change to the policy itself, which is outside this renewal chat.", False),
    ("I can't remove the bank's name here; that is a change to the policy itself.", False),
    ("I have asked a person from the team to help with it.", False),
    # "what I can do" is not an offer: a live run of the loan line wrote this, and it must go out as the model's own
    ("Removing the bank's name from the policy is a change to the policy itself, which is outside what I can do in "
     "the renewal, so I've passed your request to a person from our team.", False),
    ("A person from the team has to do this; I can only explain the renewal.", False),
    ("Would you like a person from the team to call you?", True),
    ("I can get a person from the team to look at this if you want.", True),
])
def test_what_counts_as_an_offer_of_a_person(sentence, offers) -> None:
    assert agent.offers_a_person(sentence) is offers


def test_a_done_handoff_in_the_models_words_is_sent_as_written_on_the_loan_line(conn, make_renewal) -> None:
    renewal = make_renewal(state="quotes_shown")
    draft = ("Removing the bank's name from the policy is a change to the policy itself, which is outside what I can do in "
             "the renewal, so I've passed your request to a person from our team.")
    sent = through_the_engine(renewal["id"], LOAN, draft)
    assert [(item["answered_by"], item["body"]["text"]) for item in sent][0] == ("model", draft)
    assert texts(sent)[-1].startswith(HANDOFF_MESSAGE) and len(sent) == 2
    assert audit.list(conn, renewal["id"], action="reply_blocked") == []


# --------------------------------------------------------------------------
# 4. More shapes of a real figure used for the wrong thing, a stranger in a comparison, advice
# --------------------------------------------------------------------------


@pytest.mark.parametrize(("draft", "offending"), [
    # ₹14,948 is SBI General's premium
    ("With HDFC ERGO you pay ₹14,948.", "₹14,948"),
    ("HDFC ERGO would cost you ₹14,948.", "₹14,948"),
    ("HDFC ERGO comes in at ₹14,948.", "₹14,948"),
    ("HDFC ERGO charges ₹14,948.", "₹14,948"),
    ("HDFC ERGO is priced at ₹14,948.", "₹14,948"),
    ("HDFC ERGO's quote is ₹14,948.", "₹14,948"),
    # ₹154 is Bajaj Allianz against the lowest premium; against HDFC ERGO the gap is ₹406
    ("Bajaj Allianz saves you ₹154 compared with HDFC ERGO.", "₹154"),
    ("Compared with HDFC ERGO, Bajaj Allianz saves you ₹154.", "₹154"),
    ("Bajaj Allianz saves you ₹154 over HDFC ERGO.", "₹154"),
    ("Bajaj Allianz saves you ₹154 against HDFC ERGO.", "₹154"),
    # today's insured value, and the bonus of a third-party quote, said to be the renewal ones
    ("Your renewal insured value is ₹8,75,000.", "₹8,75,000"),
    ("Your No Claim Bonus at renewal is 0%.", "0%"),
    # a name that is on no panel, in the insurer's place of a comparison
    ("Northstar General has the lowest premium.", "Northstar General"),
    ("Kite Assurance is cheaper than SBI General.", "Kite Assurance"),
    ("Northstar has the lowest premium.", "Northstar"),
    ("Kite is cheaper than SBI General.", "Kite"),
    ("SBI General is cheaper than Kite.", "Kite"),
    ("Today Northstar is the cheapest.", "Northstar"),
    # advice
    ("Go with SBI General.", "Go with SBI General"),
    ("So, go with SBI General!", "So, go with SBI General"),
    ("Take SBI General.", "Take SBI General"),
    ("SBI General is the better choice.", "SBI General is the better choice"),
    ("SBI General is clearly the right choice.", "SBI General is clearly the right choice"),
    ("The better option is SBI General.", "The better option is SBI General"),
    ("SBI General hi lijiye.", "SBI General hi lijiye"),
    ("SBI General le lijiye.", "SBI General le lijiye"),
])
def test_more_shapes_of_a_wrong_use_are_sent_back(ledger, draft, offending) -> None:
    verdict = verify(draft, ledger)
    assert not verdict.ok and verdict.unsupported == [], (draft, verdict.unsupported)
    assert verdict.misused == [offending] and "claims" in verdict.reason and verdict.notes
    assert verdict.notes[0] in verdict.feedback()


@pytest.mark.parametrize("draft", [
    # the same shapes, true
    "With SBI General you pay ₹14,948.",
    "SBI General would cost you ₹14,948.",
    "SBI General comes in at ₹14,948, and HDFC ERGO charges ₹15,508.",
    "HDFC ERGO is priced at ₹15,508.",
    "If you go with SBI General, you pay ₹14,948.",
    "You pay ₹14,948 with SBI General and ₹15,508 with HDFC ERGO.",
    "With HDFC ERGO you pay ₹560 more than with SBI General.",
    "SBI General saves you ₹560 compared with HDFC ERGO.",
    "Compared with HDFC ERGO, SBI General saves you ₹560.",
    "Bajaj Allianz saves you ₹406 compared with HDFC ERGO.",
    "Bajaj Allianz is ₹154 more than the lowest premium.",
    "Your renewal insured value is ₹7,50,000.",
    "Your No Claim Bonus at renewal is 35%.",
    "Your No Claim Bonus is 25% now and goes to 35% at renewal.",
    "With third-party cover only there is no No Claim Bonus: at renewal it is 0%.",
    # ordinary words in the insurer's place
    "It is cheaper than HDFC ERGO.",
    "This is the cheapest of the four.",
    "Third-party cover is cheaper than comprehensive.",
    "SBI General has the lowest premium.",
    "Yes, SBI General is cheaper than HDFC ERGO.",
    "Northstar General is not on this panel.",
    # neutral uses of the same words (KNOWN_ISSUES item 25)
    "I can't recommend one, but SBI General is the lowest at ₹14,948.",
    "I can't recommend one over another.",
    "If you go with SBI General, you lose the cashless tie-up; the choice is yours.",
    "Go with SBI General if you want the lowest premium; the choice is yours.",
    "Stay with HDFC ERGO and you keep cashless at your dealer's workshop.",
    "To choose SBI General, tap Choose SBI General in the list below.",
    "I can't say SBI General is the better choice; that is yours to make.",
    "Which is the better option, SBI General or HDFC ERGO?",
    "Agar sabse kam premium chahiye toh SBI General lijiye, cashless chahiye toh HDFC ERGO.",
    "SBI General chunne ke liye neeche list mein Choose SBI General tap kijiye.",
])
def test_true_and_neutral_sentences_in_the_same_shapes_pass(ledger, draft) -> None:
    verdict = verify(draft, ledger)
    assert verdict.ok, (draft, verdict.unsupported, verdict.banned, verdict.notes)


def test_a_name_the_owner_typed_and_a_tool_gave_back_is_not_a_stranger(conn, make_renewal) -> None:
    tools = ToolBox(conn, make_renewal(state="quotes_shown")["id"], language="en")
    tools.call("compare_quotes", {"insurers": ["Northstar", "SBI General"]})
    assert "Northstar" in str(tools.calls[0]["result"])
    held = build_ledger(tools.calls, today=clock.now())
    assert verify("Northstar is not on this panel. SBI General has the lowest premium.", held).ok


# --------------------------------------------------------------------------
# 5. "How do I pay?" is answered at every step, and changes nothing
# --------------------------------------------------------------------------

PAY_QUESTIONS = ["how do I pay?", "how can I pay", "where do I pay?", "when do I pay?", "how do I make the payment?"]
PAY_QUESTIONS_HINGLISH = ["pay karna hai", "pay kaise karu", "payment kaise hoga"]


def snapshot(conn: Any, renewal_id: int) -> tuple[Any, ...]:
    """Everything a typed question must leave alone: the renewal's state, its payments, policies and quote sets."""
    renewal = row(conn, renewal_id)
    counts = [conn.execute(f"SELECT COUNT(*) FROM {table} WHERE renewal_id = ?", (renewal_id,)).fetchone()[0]
              for table in ("payments", "policies", "quote_sets")]
    return (renewal["state"], renewal["handled_by"], renewal["handoff_reason"], renewal["chosen_quote_id"],
            renewal["opted_out_at"], renewal["snooze_until"], *counts)


@pytest.mark.parametrize(("step", "english", "hinglish"), [
    ("quotes_shown", "First choose an insurer: open the list on the price card above and tap Choose. Then Confirm and pay",
     "Pehle insurer chuniye: upar price card ki list kholiye aur Choose tap kijiye."),
    ("insurer_chosen", "Tap Confirm and pay on the summary above: it creates the payment link for SBI General at ₹14,948.",
     "Upar summary par \"Confirm aur pay\" tap kijiye: isse SBI General (₹14,948) ka payment link banta hai."),
    ("payment_pending", "Your payment link for ₹14,948 to SBI General is in an earlier message.",
     "SBI General ke liye ₹14,948 ka payment link pichhle message mein hai."),
    ("issued", "There is nothing more to pay. Your policy is issued: SBI General, policy number DEMO-SBI_GENERAL-",
     "Ab kuch pay nahi karna hai. Aapki policy issue ho gayi hai: SBI General"),
])
def test_how_do_i_pay_is_answered_at_every_step_and_changes_nothing(phone, conn, rohan, step, english, hinglish) -> None:
    """Before the fix: "Sorry, I didn't follow that", then a handoff, and Confirm and pay answered "the buttons are paused"."""
    phone.drive_to(rohan, step)
    before = snapshot(conn, rohan)
    for words in PAY_QUESTIONS + PAY_QUESTIONS_HINGLISH:
        clock.advance(minutes=1)
        (reply,) = phone.say(rohan, words)
        said = reply["body"]["text"]
        assert reply["kind"] == "text" and reply["answered_by"] == "simulated", words
        assert (hinglish if words in PAY_QUESTIONS_HINGLISH else english) in said, (words, said)
        assert "didn't follow" not in said and "samjhi nahi" not in said
        assert snapshot(conn, rohan) == before, words
    assert audit.list(conn, rohan, action="handoff_requested") == [] and row(conn, rohan)["handled_by"] == "assistant"


def test_before_the_prices_are_shown_the_answer_starts_at_see_renewal_options(phone, conn, rohan) -> None:
    phone.drive_to(rohan, "reminded")
    (reply,) = phone.say(rohan, "how do I pay?")
    assert "First tap See renewal options and choose an insurer on the price card." in reply["body"]["text"]
    assert reply["kind"] == "text" and row(conn, rohan)["state"] == "engaged"   # the reply showed no card
    assert conn.execute("SELECT COUNT(*) FROM quote_sets WHERE renewal_id = ?", (rohan,)).fetchone()[0] == 0


def test_the_tap_the_answer_names_still_works_after_two_pay_questions(phone, conn, rohan) -> None:
    phone.drive_to(rohan, "insurer_chosen")
    for words in ("how do I pay?", "how do I pay?"):
        phone.say(rohan, words)
    (link,) = phone.tap(rohan, "confirm_pay")
    assert link["kind"] == "link_button" and row(conn, rohan)["state"] == "payment_pending"


def test_with_the_price_hold_over_the_answer_is_the_expired_wording(phone, conn, rohan) -> None:
    phone.drive_to(rohan, "payment_pending")
    clock.set_fixed(clock.now() + timedelta(days=8))
    for words in ("how do I pay?", "pay kaise karu"):
        (reply,) = phone.say(rohan, words)
        assert "expire" in reply["body"]["text"] and "pichhle message" not in reply["body"]["text"]
        assert "is in an earlier message" not in reply["body"]["text"]
    assert "has expired, and that price is no longer held" in texts(phone.say(rohan, "where do I pay?"))[0]
    assert row(conn, rohan)["handled_by"] == "assistant"


@pytest.mark.parametrize("words", ["how much do I pay?", "kitna pay karna hai", "I have paid", "pay kar chuka hoon", "why do I pay more?"])
def test_other_questions_with_the_word_pay_keep_their_own_answers(words) -> None:
    asks_how = bool(simulated.PAY_HOW.search(words)) and not simulated.HOW_MUCH.search(words) and not consent.says_paid(words)
    assert asks_how is False
