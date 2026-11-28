"""What the re-check of the checkers' fixes found (26 Nov 2026), each pinned by a test that fails on the code before it.

1. Clear opt-outs that end in a word of immediacy or politeness ("Stop messaging me now", "Opt me out today") no
   longer opted the owner out. Decision: an instruction to stop is an opt-out, also when it is unclear; only a
   question, a wish to keep the messages, a wish about one thing and a stretch of time that ends are not.
   (RR-23 replaced the second half of that decision: an unclear instruction no longer opts the owner out. It gets
   the confirm card, and only the tap acts. The tests of sections 1 and 9 below say "confirm card" where they said
   "opt-out" for those messages; the clear ones are unchanged. The full sets are in tests/test_rr23_opt_out.py.)
2. In Claude mode the handoff that code makes for a change to the policy fired on plain questions, after an offer
   the model had just made, with a reason the owner never gave. Decision: only a request for a change is handed over.
3. ``agent.says_person_asked`` read "Tap Talk to a person and a member of the team will call you" as a handoff that
   had happened, and missed "I've let the team know".
4. More wordings of a real figure used for the wrong thing, an insurer that is not on the panel in a comparison, and
   advice in three more forms passed the check.
5. In simulated mode "how do I pay?" was a miss, and a second one handed the conversation to a person.
6. Second round, after a check of the five fixes above: in Claude mode a question that only mentions the loan or a
   change still ended in a handoff, made by the model, once with a reason the owner never gave. Such a question is
   not handed over by anyone now; the reply says that a person can answer it and how to ask for one.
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
    "stop today", "stop right now", "stop immediately",
    "Do not contact me?",                       # a clear instruction stays one with its mark (review of PR #2)
]
UNCLEAR_AGAIN = [
    "leave me alone today", "no more messages today",   # unclear whether for today only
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


@pytest.mark.parametrize("words", UNCLEAR_AGAIN)
def test_an_instruction_that_is_unclear_gets_the_confirm_card_not_an_opt_out(words) -> None:
    """Until RR-23 these three opted the owner out ("an unclear instruction is an opt-out")."""
    assert consent.is_opt_out(words) is False and consent.wants_a_break(words) is False
    assert consent.needs_opt_out_confirm(words) is True


@pytest.mark.parametrize("words", A_BREAK)
def test_a_stretch_of_time_that_ends_is_a_break_not_an_opt_out(words) -> None:
    assert consent.is_opt_out(words) is False and consent.wants_a_break(words) is True


@pytest.mark.parametrize("words", NEITHER)
def test_a_question_a_wish_to_keep_and_one_thing_are_neither(words) -> None:
    assert consent.is_opt_out(words) is False and consent.wants_a_break(words) is False


def test_the_phrase_set_of_the_re_check_opts_out_except_the_breaks_and_the_unclear_ones() -> None:
    """The 3,456 phrases the re-check generated. Every one built on a core other than a bare "stop" opted out
    before the checkers' fixes; all of them opted out again after the re-check, except the 48 that ask not to be
    messaged "today". Since RR-23 the unclear ones get the confirm card instead: an instruction with a question
    mark that is not a polite request (170), and "leave me alone" and "no more messages" with "today" (24). The
    192 built on a bare "stop" were skipped before; now none of them is ignored (an opt-out when the message is
    only the word with politeness around it, the card otherwise) and none is a break."""
    cores = ["opt me out", "opt out", "stop messaging me", "stop", "unsubscribe me", "unsubscribe", "stop sending me messages",
             "remove my number", "don't message me", "do not contact me", "no more messages", "stop the reminders", "band karo",
             "message mat karo", "mujhe message mat bhejo", "leave me alone", "take me off your list", "please stop contacting me"]
    asks_not_to = {"don't message me", "do not contact me", "message mat karo", "mujhe message mat bhejo"}
    openings = ["", "please ", "Please ", "kindly ", "ok ", "just ", "I said ", "pls ", "Hi, ", "Can you ", "Could you please ",
                "I want you to "]
    endings = ["", " now", " please", ".", "!", " now please", " immediately", " right now", " today", " asap", " thanks",
               " for good", " forever", " ?", " already", " again"]
    counts = {"stop": 0, "confirm": 0, "break": 0}
    bare, wrong = {"stop": 0, "confirm": 0}, []
    for opening, core, ending in itertools.product(openings, cores, endings):
        words = opening + core + ending
        reads = consent.opt_out_intent(words)
        if core == "stop":
            # a bare "stop" inside a longer sentence was never an opt-out ("I said stop"): now the owner is asked
            if reads not in bare:
                wrong.append((words, reads))
            else:
                bare[reads] += 1
            continue
        if core in asks_not_to and ending == " today":
            expected = "break"
        elif core in ("leave me alone", "no more messages") and ending == " today":
            expected = "confirm"
        else:
            expected = "stop"
        counts[expected] += 1
        if reads != expected:
            wrong.append((words, reads))
    assert wrong == []
    assert counts == {"stop": 3192, "confirm": 24, "break": 48} and sum(bare.values()) == 192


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
    assert reply["answered_by"] == "system"          # since RR-23 the break reply is built in code, with the same words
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


@pytest.mark.parametrize("words", ["My bank's name is wrong on the policy, can you fix it?", "Is a refund possible, please?"])
def test_the_simulated_assistant_names_no_change_the_owner_did_not_ask_for(phone, conn, rohan, words) -> None:
    """A question that asks us to do something about it goes to a person; the reply and the reason name no change.
    (A question that asks for nothing is no longer handed over at all: section 6.)"""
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
    "To choose SBI General, tap Choose SBI General in the list below.",
    "I can't say SBI General is the better choice; that is yours to make.",
    "Which is the better option, SBI General or HDFC ERGO?",
    "SBI General chunne ke liye neeche list mein Choose SBI General tap kijiye.",
])
def test_true_and_neutral_sentences_in_the_same_shapes_pass(ledger, draft) -> None:
    verdict = verify(draft, ledger)
    assert verdict.ok, (draft, verdict.unsupported, verdict.banned, verdict.notes)


# RR-22 (structured claims) reversed one decision of this section. Until then an instruction to take an insurer
# passed when a condition stood with it, and these three sentences were in the list above; docs/KNOWN_ISSUES.md
# (item 25) listed them as sentences that "pass too, though they lean towards advice". RR-22 requires those to be
# sent back: a condition or a reason does not turn an instruction to take an insurer into information. They are
# kept here word for word, with the verdict they get now.
@pytest.mark.parametrize(("draft", "offending"), [
    ("Go with SBI General if you want the lowest premium; the choice is yours.", "Go with SBI General"),
    ("Stay with HDFC ERGO and you keep cashless at your dealer's workshop.", "Stay with HDFC ERGO"),
    ("Agar sabse kam premium chahiye toh SBI General lijiye, cashless chahiye toh HDFC ERGO.", "SBI General lijiye"),
])
def test_an_instruction_with_a_condition_is_advice_since_rr_22(ledger, draft, offending) -> None:
    verdict = verify(draft, ledger)
    assert not verdict.ok and verdict.misused == [offending] and verdict.unsupported == [], (draft, verdict.misused)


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
    assert "First tap View policy details and choose an insurer on the price card." in reply["body"]["text"]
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


# --------------------------------------------------------------------------
# 6. Second round: a question that only mentions the loan or a change is not handed to a person, by anyone
# --------------------------------------------------------------------------
# The check of the fixes above, live in Claude mode: six of six such questions still ended in a handoff, made by
# the model (its request_person call, or its words "I've asked a person"), and the buttons were paused. For "Can
# the bank's name be removed later, after renewal?" the console read "Owner asks to remove the bank's name from the
# policy" and the owner read "I have passed your request to a person". The owner had asked a question.

LATER = "Can the bank's name be removed later, after renewal?"
ONLY_QUESTIONS = [
    LATER,
    STOLEN,
    ADDRESS,
    "If I close my car loan, will the bank's name come off automatically?",
    "Is a refund possible if I cancel my policy?",
    "loan close ho gaya to bank ka naam apne aap hat jayega kya?",
]
FALSE_REASON = "Owner asks to remove the bank's name from the policy; this is a change to the policy itself, outside renewal."
PASSED_ON = ("Removing the bank's name from the policy is a change to the policy itself, which is outside renewal, so I "
             "have passed your request to a person from the team.")
ANSWER = ("I don't have that in the renewal details, so I can't say here. Removing the bank's name is a change to the "
          "policy itself, which a person from the team handles. I can ask a person from the team if you'd like.")
PASSED_ON_HINGLISH = ("Bank ka naam policy se hatana policy mein badlaav hai, jo renewal ke bahar aata hai. Maine team ke "
                      "ek person ko aapki request bhej di hai.")
ANSWER_HINGLISH = ("Yeh jaankari mere paas renewal details mein nahi hai. Bank ka naam hatana policy mein badlaav hai, jo "
                   "team ka ek person dekhta hai. Chahein toh main team ke ek person ko bula sakti hoon.")
PAUSED = "so the buttons are paused"


@pytest.mark.parametrize("words", ONLY_QUESTIONS + [
    "loan close ho gaya to bank ka naam apne aap hat jayega kya",
    "Hi Ria. Can the bank's name be removed later?",
    "Can my address be changed later?",
    "How do I remove the bank's name from my policy?",
    "Do I need to change my address on the policy before renewal?",
])
def test_a_question_that_asks_for_nothing_is_read_as_one(words) -> None:
    assert simulated.only_asks_about_a_change(words) is True
    assert simulated.policy_change_reason(words) is None


@pytest.mark.parametrize("words", [
    LOAN,
    "Can you remove the bank's name?",                                   # a polite request
    "My bank's name is wrong on the policy, can you fix it?",            # a request inside a question
    "Can the bank's name be removed, please?",
    "Can the bank's name be removed later? Please do it.",
    "I want the bank's name removed, is that possible?",                 # a wish
    "bank ka naam hata do kya",
    "bank ka naam hata do?",
    "My car loan is closed.",                                            # a statement: left to the model
    "My loan is closed. Is the bank's name removed automatically?",
    "I had an accident last month. Is the loan paid off if the car is stolen?",   # a claim the record may not show
    "Is the loan paid off if the car is stolen? I want to talk to a person.",
    "please correct the spelling of my name on the policy",
    "Can I keep my current insurer?",                                    # not about a change to the policy at all
    "which one should I take?",
    "I only want third party",
])
def test_a_request_a_statement_and_other_questions_are_not(words) -> None:
    assert simulated.only_asks_about_a_change(words) is False


def claude_says(renewal_id: int, words: str, *script: Any) -> tuple[list[dict[str, Any]], FakeClient]:
    """One owner message through the real engine, answered by the Claude assistant on a scripted model."""
    from app.engine.conversation import handle_inbound

    model = FakeClient(*script)
    sent = asyncio.run(handle_inbound(renewal_id, InboundMessage(kind="text", text=words),
                                      assistant=ClaudeAssistant(lambda: model)))
    return sent, model


def hands_over(words: str, reason: str) -> anthropic.types.Message:
    """A draft that says so and calls request_person in the same step, the way the live model does."""
    return message(text(words), use("request_person", {"reason": reason}), stop="tool_use")


@pytest.mark.parametrize("words", ONLY_QUESTIONS)
def test_in_claude_mode_a_question_is_not_handed_over_on_the_models_request(phone, conn, rohan, client, words) -> None:
    """The draft that hands over is sent back once with a note; the next one answers and offers, and goes out."""
    phone.drive_to(rohan, "quotes_shown")
    hinglish = words.startswith("loan close")
    first, answer = (PASSED_ON_HINGLISH, ANSWER_HINGLISH) if hinglish else (PASSED_ON, ANSWER)
    sent, model = claude_says(rohan, words, hands_over(first, FALSE_REASON), message(text(answer)))
    assert [(item["answered_by"], item["body"]["text"]) for item in sent] == [("model", answer)]
    note = model.requests[1]["messages"][-1]
    assert note["role"] == "system" and "The owner asked a question" in note["content"]
    assert "Do not call request_person" in note["content"] and "do not call the question a request" in note["content"]
    after = row(conn, rohan)
    assert after["handled_by"] == "assistant" and after["handoff_reason"] is None and after["state"] == "quotes_shown"
    assert client.get("/api/console/summary").json()["needs_person"] == []
    assert audit.list(conn, rohan, action="handoff_raised") == [] and audit.list(conn, rohan, action="reply_blocked") == []
    # what the console shows behind the reply: the request, and that it was not passed on
    (call,) = [item for item in sent[0]["tool_calls"] if item["name"] == "request_person"]
    assert call["result"] == {"ok": False, "note": agent.NOT_PASSED_ON, "reason": FALSE_REASON}
    # the buttons are live
    compared = phone.tap(rohan, "compare")
    assert compared[-1]["kind"] == "list" and not any(PAUSED in line for line in texts(compared))


def test_in_claude_mode_a_question_is_not_handed_over_on_the_models_words_either(phone, conn, rohan, client) -> None:
    """No tool call, but "so I've asked a person": on a request that raises the handoff; on a question it is sent back."""
    phone.drive_to(rohan, "quotes_shown")
    said = ("An address change is a change to the policy itself, which is outside renewal, so I've asked a person from "
            "our team to help you with it.")
    offer = ("I can't tell from here whether a new address would change the premium. A person from the team can answer "
             "that. I can ask a person from the team if you'd like.")
    sent, model = claude_says(rohan, ADDRESS, message(text(said)), message(text(offer)))
    assert [(item["answered_by"], item["body"]["text"]) for item in sent] == [("model", offer)]
    assert [item["role"] for item in model.requests[1]["messages"][-3:]] == ["assistant", "user", "system"]
    assert row(conn, rohan)["handled_by"] == "assistant"
    assert client.get("/api/console/summary").json()["needs_person"] == []


def test_two_drafts_that_hand_a_question_over_are_replaced_and_nobody_is_asked(phone, conn, rohan, client) -> None:
    phone.drive_to(rohan, "quotes_shown")
    again = "I'm passing this to a person on our team who can look at it."
    sent, _ = claude_says(rohan, LATER, hands_over(PASSED_ON, FALSE_REASON), hands_over(again, FALSE_REASON, ))
    fixed = render.a_person_can_answer(PARTNER, "en")
    assert [(item["answered_by"], item["body"]["text"]) for item in sent] == [("simulated", fixed)]
    assert 'type "talk to a person"' in fixed and "request" not in fixed and "asked" not in fixed
    after = row(conn, rohan)
    assert after["handled_by"] == "assistant" and after["handoff_reason"] is None
    assert client.get("/api/console/summary").json()["needs_person"] == []
    (blocked,) = audit.list(conn, rohan, action="reply_blocked")
    assert blocked["detail"]["reason"] == agent.REASON_QUESTION
    assert phone.tap(rohan, "compare")[-1]["kind"] == "list"
    # and the way to a person that the fixed reply names does bring one in
    assert texts(phone.say(rohan, "talk to a person"))[-1].startswith(HANDOFF_MESSAGE)
    assert row(conn, rohan)["handled_by"] == "operator"


def test_a_draft_with_a_made_up_figure_and_a_handoff_is_told_both_and_nobody_is_asked(phone, conn, rohan) -> None:
    """The request for a person is withdrawn whatever else is wrong with the draft."""
    phone.drive_to(rohan, "quotes_shown")
    made_up = "Removing the bank's name costs ₹4,321, so I have passed your request to a person from the team."
    sent, model = claude_says(rohan, LATER, hands_over(made_up, FALSE_REASON), message(text(ANSWER)))
    assert [(item["answered_by"], item["body"]["text"]) for item in sent] == [("model", ANSWER)]
    note = model.requests[1]["messages"][-1]["content"]
    assert "4,321" in note and "Also: The owner asked a question." in note
    assert row(conn, rohan)["handled_by"] == "assistant" and audit.list(conn, rohan, action="handoff_raised") == []


def test_a_turn_that_fails_after_the_model_asked_for_a_person_on_a_question_asks_nobody(phone, conn, rohan) -> None:
    """The model asked for a person, then the service failed: the fixed reply stands in, and the request is not kept."""
    from app.engine.conversation import handle_inbound

    class Failing(FakeClient):
        async def create(self, **kwargs: Any) -> Any:
            if not self.script:
                raise asyncio.TimeoutError()
            return await super().create(**kwargs)

    phone.drive_to(rohan, "quotes_shown")
    model = Failing(message(use("explain_term", {"term": "hypothecation"}),
                            use("request_person", {"reason": FALSE_REASON}, "toolu_2"), stop="tool_use"))
    sent = asyncio.run(handle_inbound(rohan, InboundMessage(kind="text", text=LATER), assistant=ClaudeAssistant(lambda: model)))
    assert [(item["answered_by"], item["body"]["text"]) for item in sent] == [
        ("simulated", render.a_person_can_answer(PARTNER, "en"))]
    assert row(conn, rohan)["handled_by"] == "assistant" and audit.list(conn, rohan, action="handoff_raised") == []


def test_a_question_answered_with_an_offer_goes_out_at_once(phone, conn, rohan) -> None:
    phone.drive_to(rohan, "quotes_shown")
    sent, model = claude_says(rohan, LATER, message(text(ANSWER)))
    assert [(item["answered_by"], item["body"]["text"]) for item in sent] == [("model", ANSWER)]
    assert len(model.requests) == 1 and row(conn, rohan)["handled_by"] == "assistant"


@pytest.mark.parametrize(("words", "reason"), [
    (LOAN, "Owner asks to remove the bank's name from the policy after closing the loan."),
    ("Can you remove the bank's name from my policy?", "Owner asks to remove the bank's name from the policy."),
    ("My car loan is closed.", "Owner says the car loan is closed; the bank's name on the policy may need a person."),
    ("I had a claim last month", "Owner mentions a claim the record does not show."),
])
def test_a_request_and_a_statement_are_still_handed_over_when_the_model_asks(phone, conn, rohan, words, reason) -> None:
    phone.drive_to(rohan, "quotes_shown")
    said = "That needs a person from the team, because it is outside what I can do in the renewal."
    sent, model = claude_says(rohan, words, hands_over(said, reason))
    assert [(item["answered_by"], item["body"]["text"]) for item in sent][0] == ("model", said)
    assert texts(sent)[-1].startswith(HANDOFF_MESSAGE) and len(model.requests) == 1
    after = row(conn, rohan)
    assert after["handled_by"] == "operator" and after["handoff_reason"] == reason


@pytest.mark.parametrize("words", ONLY_QUESTIONS)
def test_in_simulated_mode_a_question_is_answered_and_nobody_is_asked(phone, conn, rohan, client, words) -> None:
    """Before: "... so I've asked a person from ... to help with it", the handoff message, and paused buttons."""
    phone.drive_to(rohan, "quotes_shown")
    before = snapshot(conn, rohan)
    (reply,) = phone.say(rohan, words)
    language = "hinglish" if words.startswith("loan close") else "en"
    assert (reply["answered_by"], reply["body"]["text"]) == ("simulated", render.a_person_can_answer(PARTNER, language))
    assert snapshot(conn, rohan) == before and row(conn, rohan)["handled_by"] == "assistant"
    assert client.get("/api/console/summary").json()["needs_person"] == []
    assert phone.tap(rohan, "compare")[-1]["kind"] == "list"


def test_in_simulated_mode_such_a_question_in_other_words_is_not_a_miss(phone, conn, rohan) -> None:
    """No pattern of the rule-based assistant holds these two; two misses in a row would hand the conversation over."""
    phone.drive_to(rohan, "quotes_shown")
    for words in ("Can my address be changed after renewal?", "Is cancellation allowed after I pay, and do I get my money back?"):
        (reply,) = phone.say(rohan, words)
        assert reply["body"]["text"] == render.a_person_can_answer(PARTNER, "en"), words
    assert row(conn, rohan)["handled_by"] == "assistant"


def test_the_fixed_answer_to_a_question_promises_nobody_and_names_a_way_that_works() -> None:
    for language, typed in (("en", "talk to a person"), ("hinglish", "kisi se baat karni hai")):
        line = render.a_person_can_answer(PARTNER, language)
        assert f'"{typed}"' in line and consent.wants_person(typed) is True
        assert agent.says_person_asked(line) is False and agent.offers_a_person(line) is False


def test_the_prompt_says_a_question_is_not_a_request() -> None:
    assert "A question is not a request." in prompt.SYSTEM_PROMPT
    assert "do not call request_person and do not call the question a request" in prompt.SYSTEM_PROMPT
    assert "never say the owner asked for a change they only asked about" in prompt.SYSTEM_PROMPT


# --------------------------------------------------------------------------
# 7. Second round: Reset demo forgets what the assistants keep in memory per renewal
# --------------------------------------------------------------------------
# The rule-based assistant counts a first "did not understand" per renewal id in memory. A reset reuses the
# ids, so after a rehearsal miss the owner's FIRST unclear message got "Sorry, I still didn't follow. I've asked
# a person ..." and was handed over.

UNCLEAR = "blorp zzz qqq"


def named_renewal(conn: Any, name: str) -> int:
    return conn.execute("SELECT id FROM renewals WHERE owner_name = ?", (name,)).fetchone()["id"]


def test_reset_demo_forgets_a_miss_of_the_rehearsal(phone, conn, client) -> None:
    assert client.post("/api/demo/reset").status_code == 200
    rohan = named_renewal(conn, "Rohan Mehta")
    phone.remind(rohan)
    (missed,) = phone.say(rohan, UNCLEAR)
    assert missed["body"]["text"] == render.not_understood("en")
    assert client.post("/api/demo/reset").status_code == 200
    assert named_renewal(conn, "Rohan Mehta") == rohan      # the reset reuses the ids
    phone.remind(rohan)
    (first,) = phone.say(rohan, UNCLEAR)
    assert first["body"]["text"] == render.not_understood("en")
    after = row(conn, rohan)
    assert after["handled_by"] == "assistant" and after["handoff_reason"] is None
    assert texts(phone.say(rohan, UNCLEAR))[0] == render.not_understood_twice(PARTNER, "en")   # a second miss still hands over


def test_reset_demo_clears_both_rule_based_assistants(client) -> None:
    """The one that answers in simulated mode, and the one that stands in when a Claude turn falls back."""
    from app import ai

    for assistant in (ai._simulated_assistant(), agent._simulated()):
        assistant._misses[7] = 1
    assert client.post("/api/demo/reset").status_code == 200
    assert ai._simulated_assistant()._misses == {} and agent._simulated()._misses == {}


# --------------------------------------------------------------------------
# 8. Second round: how to do it is not advice; a bare verdict still is
# --------------------------------------------------------------------------
# The advice check of section 4 sent back truthful replies that say HOW to do what the owner asked about, and two
# such drafts in one turn handed the owner to a person.

HOW_TO = [
    "Pick SBI General on the price card, then tap Confirm and pay.",
    "Switch to SBI General by tapping Choose SBI General.",
    "Stay with HDFC ERGO by tapping Choose HDFC ERGO on the price card.",
    "Renew with SBI General by tapping Choose SBI General, then Confirm and pay.",
    "SBI General chun lijiye price card par, phir Confirm and pay dabaiye.",
    "SBI General chuniye aur Confirm and pay dabaiye.",
    "Take HDFC ERGO's ₹15,508 and subtract SBI General's ₹14,948: the gap is ₹560.",
    "Take SBI General: ₹14,948 including GST of ₹2,280.",
    "Get SBI General's breakdown by tapping See all 10 insurers.",
    "Whether SBI General is the better choice depends on what matters to you.",
    "To stay with HDFC ERGO, press the Choose HDFC ERGO button.",
    "If SBI General is the better choice for you, tap Choose SBI General.",
]
STILL_ADVICE = [
    ("Go with SBI General.", "Go with SBI General"),
    ("Take SBI General.", "Take SBI General"),
    ("Pick SBI General.", "Pick SBI General"),
    ("Take SBI General: it has the lowest premium.", "Take SBI General"),
    ("Switch to SBI General, it is cheaper.", "Switch to SBI General"),
    ("SBI General is the better choice.", "SBI General is the better choice"),
    ("SBI General is the better one.", "SBI General is the better one"),
    ("SBI General hi lijiye.", "SBI General hi lijiye"),
    ("SBI General chun lijiye, sabse sasta hai.", "SBI General chun lijiye"),
]


@pytest.mark.parametrize("draft", HOW_TO)
def test_an_instruction_for_how_to_do_it_is_not_advice(ledger, draft) -> None:
    verdict = verify(draft, ledger, language="hinglish" if "dabaiye" in draft else "en")
    assert verdict.ok, (draft, verdict.unsupported, verdict.misused, verdict.banned, verdict.notes)


@pytest.mark.parametrize(("draft", "offending"), STILL_ADVICE)
def test_a_bare_instruction_and_a_bare_verdict_are_still_advice(ledger, draft, offending) -> None:
    verdict = verify(draft, ledger)
    assert not verdict.ok and verdict.misused == [offending], (draft, verdict.misused, verdict.notes)


@pytest.mark.parametrize("draft", [
    # SBI General has the lowest premium (₹14,948); Bajaj Allianz (₹15,102) is below HDFC ERGO (₹15,508)
    "SBI General is the better one on price.",
    "On premium alone SBI General is lower; SBI General is the better option on price.",
    "The better one on price is SBI General.",
    "Of HDFC ERGO and Bajaj Allianz, Bajaj Allianz is the better one on price.",
    # HDFC ERGO and Bajaj Allianz are cashless at the dealer's workshop; SBI General is not
    "HDFC ERGO is the better one for cashless at your dealer's workshop.",
    "The better one for cashless at your dealer's workshop is HDFC ERGO.",
])
def test_a_comparison_on_one_stated_attribute_passes_when_the_tool_results_back_it(ledger, draft) -> None:
    verdict = verify(draft, ledger)
    assert verdict.ok, (draft, verdict.misused, verdict.notes)


@pytest.mark.parametrize("draft", [
    "HDFC ERGO is the better one on price.",
    "The better one on price is HDFC ERGO.",
    "Of HDFC ERGO and Bajaj Allianz, HDFC ERGO is the better one on price.",
    "SBI General is the better one for cashless at your dealer's workshop.",
    "Between HDFC ERGO and Bajaj Allianz, HDFC ERGO is the better one for cashless at your dealer's workshop.",   # both are
    "SBI General is the better one for peace of mind.",          # an attribute no tool holds: cannot be checked
    "SBI General is the better choice for claims.",
])
def test_a_comparison_the_tool_results_do_not_back_or_cannot_show_is_sent_back(ledger, draft) -> None:
    verdict = verify(draft, ledger)
    assert not verdict.ok and verdict.misused and verdict.unsupported == [], (draft, verdict.misused)


def test_with_no_prices_in_the_tool_results_a_comparison_on_price_is_sent_back(conn, make_renewal) -> None:
    tools = ToolBox(conn, make_renewal(state="quotes_shown")["id"], language="en")
    tools.call("get_renewal")
    held = build_ledger(tools.calls, today=clock.now())
    assert not verify("SBI General is the better one on price.", held).ok


def test_two_how_to_drafts_in_one_turn_no_longer_hand_the_owner_over(conn, make_renewal) -> None:
    """The first how-to draft goes out as the model wrote it: no retry, no fixed reply, no person."""
    renewal = make_renewal(state="quotes_shown")
    draft = "Switch to SBI General by tapping Choose SBI General."
    sent = through_the_engine(renewal["id"], "how do I switch to SBI General?", draft)
    assert [(item["answered_by"], item["body"]["text"]) for item in sent][0] == ("model", draft)
    after = row(conn, renewal["id"])
    assert after["handled_by"] == "assistant" and audit.list(conn, renewal["id"], action="reply_blocked") == []


# --------------------------------------------------------------------------
# 9. Second round: the reading of an opt-out, following the decision of section 1
# --------------------------------------------------------------------------

KEEP_WORDED_AS_REMOVE = [
    "Don't remove my number", "Please don't delete my number", "please don't take me off your list",
    "I never asked you to stop messaging me", "Unsubscribe? No, I want to keep them", "Don't take me off the list",
    "I did not ask you to stop",
]
SHORT_QUESTIONS = [
    "opt out kar sakta hu kya?", "unsubscribe karu kya?", "abhi unsubscribe karu kya?", "Unsubscribe me? Why would I?",
    "unsubscribe karu kya",
]
# Since the review of PR #2 a clear instruction with a question mark or trailing words stays a stop.
MARKED_INSTRUCTIONS = ["stop ?", "remove my number ?", "Unsubscribe?", "Unsubscribe me?", "Unsubscribe? No more messages please.",
                       "stop messaging me before I report you", "don't message me unless I ask",
                       "do not contact me until I say so", "stop reminders till I ask for them"]
NEVER_ENDS = ["don't message me today or ever", "don't message me today or ever again", "don't message me today at all",
              "do not contact me tomorrow or ever", "message mat karo aaj ya kabhi"]
STRETCHES_SAID_OTHERWISE = [
    "kal tak message mat karo", "Friday tak message mat karo", "monday tak band karo", "unsubscribe me till next month",
    "unsubscribe me until Monday", "agle hafte tak message mat bhejo",
    "Stop messaging me until I renew", "don't message me until I am back from my trip",    # these do end
]
STRETCHES_THAT_WERE_MISSES = [
    "stop for a few days", "no messages this week", "don't message me for now", "stop for now", "stop for a few days please",
    "no messages today", "please stop till Monday", "pause the reminders", "pause messages for now",
]


@pytest.mark.parametrize("words", KEEP_WORDED_AS_REMOVE + SHORT_QUESTIONS)
def test_a_wish_to_keep_and_a_short_question_do_not_opt_out(words) -> None:
    assert consent.is_opt_out(words) is False and consent.wants_a_break(words) is False


@pytest.mark.parametrize("words", MARKED_INSTRUCTIONS)
def test_a_clear_instruction_with_a_mark_or_trailing_words_is_an_opt_out(words) -> None:
    assert consent.is_opt_out(words) is True


@pytest.mark.parametrize("words", NEVER_ENDS)
def test_an_unclear_instruction_and_a_stretch_that_never_ends_get_the_confirm_card(words) -> None:
    """Until RR-23 these opted the owner out. They are still not a break; now the owner is asked."""
    assert consent.is_opt_out(words) is False and consent.wants_a_break(words) is False
    assert consent.needs_opt_out_confirm(words) is True


def test_a_clear_instruction_after_an_unclear_one_is_still_an_opt_out() -> None:
    assert consent.is_opt_out("Unsubscribe? No more messages please.") is True


@pytest.mark.parametrize("words", STRETCHES_SAID_OTHERWISE + STRETCHES_THAT_WERE_MISSES)
def test_a_stretch_in_other_words_is_a_break(words) -> None:
    assert consent.is_opt_out(words) is False and consent.wants_a_break(words) is True


@pytest.mark.parametrize(("words", "reads"), [
    ("stop it you are annoying", "confirm"), ("no messages please", "confirm"),     # since RR-23 the owner is asked
    ("I said stop for now", "break"),                                               # ... or told how to take a break
    ("stop the car loan", None),                                                    # not about the messages
])
def test_words_that_were_never_an_opt_out_and_name_no_stretch_are_still_no_opt_out(words, reads) -> None:
    assert consent.is_opt_out(words) is False
    assert consent.opt_out_intent(words) == reads


@pytest.mark.parametrize("words", ["stop for a few days", "no messages this week", "don't message me for now", "stop for now",
                                   "kal tak message mat karo", "unsubscribe me till next month"])
def test_over_http_a_stretch_in_other_words_gets_the_break_reply_twice_over(phone, conn, rohan, words) -> None:
    """Before: "Sorry, I didn't follow that", and on the second send a handoff (or, for the last two, an opt-out)."""
    phone.drive_to(rohan, "quotes_shown")
    hinglish = words.startswith("kal tak")
    for _ in range(2):
        (reply,) = phone.say(rohan, words)
        said = reply["body"]["text"]
        assert reply["answered_by"] == "system"      # since RR-23 the break reply is built in code, with the same words
        assert ("STOP likh kar bhejiye" if hinglish else "tap Remind me later on the reminder message") in said, said
        assert "didn't follow" not in said and "samjhi nahi" not in said
    after = row(conn, rohan)
    assert after["opted_out_at"] is None and after["handled_by"] == "assistant" and after["snooze_until"] is None


@pytest.mark.parametrize("words", KEEP_WORDED_AS_REMOVE[:5] + SHORT_QUESTIONS[:4])
def test_over_http_a_wish_to_keep_or_a_short_question_is_answered_with_how_to_stop(phone, conn, rohan, words) -> None:
    phone.drive_to(rohan, "quotes_shown")
    (reply,) = phone.say(rohan, words)
    said = reply["body"]["text"]
    assert reply["answered_by"] == "simulated" and "You will not get renewal messages" not in said
    assert "reply STOP" in said or "STOP likh kar bhejiye" in said, said
    after = row(conn, rohan)
    assert after["opted_out_at"] is None and after["handled_by"] == "assistant"


@pytest.mark.parametrize("words", ["don't message me today or ever", "I don't want these messages anymore"])
def test_over_http_a_stretch_that_never_ends_and_an_unclear_instruction_are_asked_about(phone, conn, rohan, words) -> None:
    """Until RR-23 the message itself opted the owner out. Now the card asks, and the tap is what is honoured."""
    phone.drive_to(rohan, "quotes_shown")
    (card,) = phone.say(rohan, words)
    assert [item["title"] for item in card["body"]["rows"]] == ["Yes, stop all messages", "No, keep them"]
    assert row(conn, rohan)["opted_out_at"] is None
    (reply,) = phone.tap(rohan, "stop_confirm:yes")
    assert reply["body"]["text"].startswith("Done. You will not get renewal messages from us on WhatsApp.")
    assert row(conn, rohan)["opted_out_at"] is not None


# --------------------------------------------------------------------------
# 10. Second round: a handoff that is done stays done when the sentence mentions a tap or "once you"
# --------------------------------------------------------------------------


@pytest.mark.parametrize(("sentence", "claims"), [
    ("I've asked a member of the team to call you, so there is no need to tap anything.", True),
    ("I've asked a person from the team, and they will call you once you are free.", True),
    ("I've asked a person from the team to help after you renew.", True),
    ("Maine team ke ek person ko aapki request de di hai.", True),
    ("I have passed this to a person on our team, so you do not need to press any button.", True),
    ("Someone from the team has been asked to call you once you are back.", True),
    ("I'm bringing in a colleague, so there is nothing to tap for now.", True),
    # what a tap WOULD do is still an instruction, and an offer is still an offer
    ("Tap Talk to a person and a member of the team will call you.", False),
    ("A person from the team will contact you once you tap Talk to a person.", False),
    ("When you tap Talk to a person, I'll ask a member of the team to call you.", False),
    ("If you tap Talk to a person, someone from the team will be in touch.", False),
    ("Press the Talk to a person button and someone will reach you.", False),
    ("After you tap the button, a member of the team will contact you.", False),
    ("Jab aap Talk to a person tap karenge, team aapko call karegi.", False),
    ("As soon as you choose Talk to a person, a colleague will call you.", False),
    ("If you'd like, I can ask the team to call you.", False),
    ("Agar aap chahein, maine team ko bhej di hai request.", False),
    ("Maine aapko price card de di hai.", False),
])
def test_a_done_handoff_is_read_as_done_and_an_instruction_as_an_instruction(sentence, claims) -> None:
    assert agent.says_person_asked(sentence) is claims


def test_a_done_handoff_that_mentions_a_tap_raises_the_handoff(conn, make_renewal, client) -> None:
    renewal = make_renewal(state="quotes_shown")
    draft = "I've asked a member of the team to call you, so there is no need to tap anything."
    sent = through_the_engine(renewal["id"], "My car was in an accident yesterday, what now", draft)
    assert texts(sent)[0] == draft and texts(sent)[-1].startswith(HANDOFF_MESSAGE)
    after = row(conn, renewal["id"])
    assert after["handled_by"] == "operator" and after["handoff_reason"] == agent.REASON_SAID_SO


# --------------------------------------------------------------------------
# 11. Second round: a pay question that names an insurer gets the answer and that insurer's row
# --------------------------------------------------------------------------


@pytest.mark.parametrize(("words", "how", "price"), [
    ("how do I pay for Tata AIG?", "open the list below and tap Choose", "Tata AIG is ₹15,642 for the same cover as today."),
    ("can I pay Tata AIG?", "open the list below and tap Choose", "Tata AIG is ₹15,642 for the same cover as today."),
    ("Tata AIG ke liye pay karna hai", "neeche list kholiye aur Choose tap kijiye", "Tata AIG ka premium ₹15,642 hai"),
])
def test_a_pay_question_that_names_an_insurer_brings_its_row(phone, conn, rohan, words, how, price) -> None:
    """Before the pay answer existed, naming an insurer brought its price and the list with its Choose row. The
    pay answer took that away: the owner read "choose on the price card above", where Tata AIG is not listed."""
    phone.drive_to(rohan, "quotes_shown")
    reply, card = phone.say(rohan, words)
    said = reply["body"]["text"]
    assert reply["answered_by"] == "simulated" and "payment page" in said and how in said, said
    assert price in said and "price card above" not in said and "upar price card" not in said
    assert card["kind"] == "list" and any(item["id"].endswith("TATA_AIG") for item in card["body"]["rows"])
    after = row(conn, rohan)
    assert after["state"] == "quotes_shown" and after["handled_by"] == "assistant" and after["chosen_quote_id"] is None
    assert conn.execute("SELECT COUNT(*) FROM payments WHERE renewal_id = ?", (rohan,)).fetchone()[0] == 0


def test_with_an_insurer_chosen_the_pay_answer_still_names_the_button_and_brings_the_row(phone, conn, rohan) -> None:
    phone.drive_to(rohan, "insurer_chosen")
    reply, card = phone.say(rohan, "how do I pay for Tata AIG?")
    said = reply["body"]["text"]
    assert "Tap Confirm and pay on the summary above: it creates the payment link for SBI General at ₹14,948." in said
    assert "Tata AIG is ₹15,642" in said and any(item["id"].endswith("TATA_AIG") for item in card["body"]["rows"])
    assert row(conn, rohan)["state"] == "insurer_chosen"


def test_with_a_link_out_a_pay_question_that_names_an_insurer_points_to_the_link(phone, conn, rohan) -> None:
    """The price card is closed once a link is out: no list is promised and none is sent."""
    phone.drive_to(rohan, "payment_pending")
    (reply,) = phone.say(rohan, "how do I pay for Tata AIG?")
    assert "Your payment link for ₹14,948 to SBI General is in an earlier message." in reply["body"]["text"]
    assert "list below" not in reply["body"]["text"]


# --------------------------------------------------------------------------
# 12. Second round: a request for a change of address in other plain words
# --------------------------------------------------------------------------

ADDRESS_REQUESTS = ["I need to update my address on the policy.", "address change karna hai", "please update my address",
                    "mera address badalna hai", "I want a change of address on my policy", "Please correct my address."]


@pytest.mark.parametrize("words", ADDRESS_REQUESTS)
def test_a_request_for_a_change_of_address_is_read_as_one(words) -> None:
    assert simulated.policy_change_reason(words) == simulated.HANDOFF_CHANGE
    assert simulated.only_asks_about_a_change(words) is False


@pytest.mark.parametrize("words", ["What address is on my policy?", "Is my address right?", "Does the price change with the address?",
                                   "Can my address be updated later?", "address change karne se premium badhega kya?"])
def test_a_question_about_the_address_is_still_not_a_request(words) -> None:
    assert simulated.policy_change_reason(words) is None


@pytest.mark.parametrize("words", ADDRESS_REQUESTS[:2])
def test_an_address_request_is_handed_over_in_simulated_mode(phone, conn, rohan, words) -> None:
    phone.drive_to(rohan, "quotes_shown")
    first, second = phone.say(rohan, words)
    language = "hinglish" if words.startswith("address") else "en"
    assert first["body"]["text"] == render.policy_change("other", PARTNER, language)
    assert second["answered_by"] == "system" and PARTNER in second["body"]["text"]      # the standard handoff message
    after = row(conn, rohan)
    assert after["handled_by"] == "operator" and after["handoff_reason"] == simulated.HANDOFF_CHANGE


@pytest.mark.parametrize(("words", "draft"), [
    (ADDRESS_REQUESTS[0], "A change of address is a change to the policy itself, which is outside renewal."),
    (ADDRESS_REQUESTS[1], "Address badalna policy mein badlaav hai, jo renewal ke bahar aata hai."),
])
def test_an_address_request_is_handed_over_in_claude_mode_whatever_the_model_wrote(conn, make_renewal, words, draft) -> None:
    renewal = make_renewal(state="quotes_shown")
    sent = through_the_engine(renewal["id"], words, draft)
    assert [(item["answered_by"], item["body"]["text"]) for item in sent][0] == ("model", draft)
    assert sent[-1]["answered_by"] == "system" and len(sent) == 2
    after = row(conn, renewal["id"])
    assert after["handled_by"] == "operator" and after["handoff_reason"] == simulated.HANDOFF_CHANGE
