"""RR-114, RR-115 and RR-116: what code hands to a person and what it leaves in the chat (item 24 of PRD 4.8).

A wish for INFORMATION ("I want to know if the bank's name can be removed", "I'm wondering whether...", "Please tell me: is a
refund possible?") is not a request for a change: nothing is handed over, in simulated mode by the rules and in Claude mode by
code, whatever the model wrote. A plain request for a change ("I want the bank removed", "Take the bank's name off my policy")
is handed over by code in both modes, whatever the model wrote.
"""

from __future__ import annotations

import asyncio
import copy
from typing import Any

import anthropic
import pytest

from app import clock
from app.ai import render, simulated
from app.ai.agent import ClaudeAssistant
from app.ai.simulated import SimulatedAssistant
from app.models import InboundMessage, TurnContext

PARTNER = "Demo Motors Insurance Broking"

# Questions only: nobody asked for anything to be done (RR-114, RR-115).
PURE_QUESTIONS = [
    # RR-114: a wish to know is not a wish for the change
    "I want to know if the bank's name can be removed after renewal.",
    "Please don't remove the bank's name. I'm only asking: can it be removed later, after renewal?",
    "Want to know if the bank's name can be removed.",
    "I would like to know whether the bank's name can be removed.",
    "I need to know whether the bank's name can be removed.",
    "We want to understand whether the bank's name can be removed after renewal.",
    # RR-115
    "If I want to cancel later, is there a refund?",
    "Please tell me: is a refund possible if I cancel my policy?",
    "I need to know whether cancelling my policy gives a refund?",
    "I'm wondering whether the bank's name comes off by itself.",
    "Can the bank's name be removed later, please?",
    "I don't want to change my address, I just want to know: can I change it later?",
    "I don't want to change my address. I just want to know whether I can change it later.",
    "Can you tell me whether the bank's name can be removed after renewal?",
    "Let me know if a refund is possible when I cancel the policy.",
    "Wanted to know if the bank's name can be removed.",           # the bare past tense too
    "I wondered whether the bank's name can be removed after renewal.",
    # gate round 4: "get" and "have" ask for the change only when the change follows them
    "I wonder if someone could have a look at whether the bank's name can be removed later?",
    "I wonder if you can get back to me on whether the bank's name can be removed after renewal?",
    "I wonder if you could get me details on whether the bank's name can be removed?",
    "I wonder if you can have someone explain whether the bank's name comes off by itself?",
    "I was wondering if you could have a word with the team about whether my address can be changed later?",
    "I wonder if you can get me an answer: can my address be changed after renewal?",
    # gate round 5: "have a look" and "get back to me" do not become "get it changed" because a participle comes later
    "I wonder if someone could have a look if my address is updated already?",
    "I wonder if you could have a look whether the name was changed?",
    "I wonder if you can have a look whether the bank's name gets removed after renewal?",
    "I wonder if you could get back to me once the bank's name is removed?",
    "I wonder if you could have someone confirm the bank's name is removed?",
    "Does the insurer take the bank off automatically?",
    "Does not the insurer remove the bank's name automatically",
    "Did not the insurer remove the bank's name automatically",
    "Do not the insurers remove the bank's name automatically",
]

# Plain requests for a change: handed over by code, with the reason that says what was asked for (RR-116).
BANK_REQUESTS = [
    "I want the bank removed.",
    "Take the bank's name off my policy.",
    "Help me remove the bank's name.",
    "Get the bank's name removed from my policy.",
    "Could the team remove the bank's name, please?",
    "Bank name removal from policy.",
]
ADDRESS_REQUESTS = [
    "Don't remove the bank's name, but fix my address.",           # gate round 8: the reason names what is asked for
    # review of PR 38, finding 1: the owner refuses one change and asks for another in the same sentence
    "Don't remove the bank's name, but update my address.",
    "Don't remove the bank's name, just update my address.",
    "Please don't remove the bank's name, but update my address.",
    "I don't want my old address so have it changed please.",
    "I don't want the old address there so get it updated.",
    "I don't want this address on it so get it changed.",
    "I wonder if you could have my address changed after renewal?",
    "I wonder if you can update my address after renewal?",
    "I'd like my address updated on the policy.",
    "Get my address updated on the policy.",                       # gate finding 2
    "Have my address changed on the policy.",
]
# A clear request stays one whatever "later", "after renewal", a trailing "?" or "wonder" says next to it (gate finding 1).
BANK_REQUESTS += [
    # gate round 5: "I don't want X ... so get it removed" is a request, not a wish to keep X
    "I don't want the bank's name on it so get it removed.",
    "I don't want the bank on the policy so get it taken off.",
    "We don't want the financier on it now so have it removed.",
    "I don't want the bank any more so please get it removed.",
    "Don't touch my address, but remove the bank's name.",
    "I wonder if you could get the bank's name removed later?",
    "I wonder if you can have the bank's name taken off after renewal?",
    "I don't want the bank's name on my policy anymore since the loan is paid off.",     # "off" in "paid off" keeps nothing
    "I don't want the bank there anymore.",
    "Kindly take the bank off later?",
    "Please take the bank off later.",
    "Take the bank off my policy.",
    "Please remove the bank's name after renewal?",
    "Please remove the bank's name later?",
    "Remove the bank's name after renewal, please?",
    "I wonder if you could remove the bank's name.",
    "I need to know nothing more, just remove the bank's name.",
    # gate round 3: "wonder if you could <change>" and "take ... off" stay requests with a "?" and "later" too
    "I wonder if you could remove the bank's name later?",
    "I was wondering whether you could remove the bank's name after renewal?",
    "I wonder whether you can remove the bank's name later?",
    "Please take the bank's name off after renewal?",
    "Please take the bank's name off later?",
    # gate finding 2 (round 2): the forms next to the ticket's own examples
    "Help me get the bank's name removed.",
    "I don't want the bank's name on my policy anymore.",
    "Don't forget to remove the bank's name.",
]
# Gate round 7: the owner refuses the removal and asks for another change to the bank's name in the same sentence. What is handed
# over is a change to the bank's name, never its removal; the request names no topic of its own, so it is about what was refused.
KEEP_AND_CHANGE_THE_BANK = [
    "Don't remove the bank's name, just change it to my new bank.",
    "Please don't remove the bank's name, just correct it.",
    "Don't remove the bank's name, please update it.",
    "Don't remove the bank's name, but correct its spelling please.",
    "Don't remove the bank's name but fix it, the spelling is wrong.",
    "Don't remove the bank's name, but fix the spelling.",
    "Don't remove the bank's name, the spelling is wrong, please fix it.",
    "Do not remove the financier, but change it to HDFC Bank.",
    "Don't take the bank's name off, just update it.",
    "Don't remove my bank's name, correct it please.",
    "Don't delete the bank's name; amend it to the new lender.",
    "Don't remove the bank, just fix the spelling of it.",
]
REQUESTS = [(words, simulated.HANDOFF_BANK) for words in BANK_REQUESTS] + [
    (words, simulated.HANDOFF_LOAN) for words in KEEP_AND_CHANGE_THE_BANK] + [
    (words, simulated.HANDOFF_CHANGE) for words in ADDRESS_REQUESTS]


def ask(conn: Any, renewal: dict[str, Any], words: str, language: str = "en") -> Any:
    ctx = TurnContext(renewal_id=renewal["id"], text=words, language=language, state=renewal["state"], now=clock.now(),
                      conn=conn)
    return asyncio.run(SimulatedAssistant().reply(ctx))


# ------------------------------------------------------------------------------------------------ simulated mode


@pytest.mark.parametrize("words", PURE_QUESTIONS)
def test_a_pure_question_is_read_as_one_by_the_rules(words) -> None:
    assert simulated.policy_change_reason(words) is None
    assert simulated.only_asks_about_a_change(words) is True


@pytest.mark.parametrize("words", PURE_QUESTIONS)
def test_in_simulated_mode_a_pure_question_stays_with_the_assistant(conn, make_renewal, words) -> None:
    renewal = make_renewal(state="quotes_shown")
    reply = ask(conn, renewal, words)
    assert reply.handoff_reason is None and "request_person" not in [call["name"] for call in reply.tool_calls]
    assert reply.text == render.a_person_can_answer(PARTNER, "en")
    assert "asked" not in reply.text and "removal" not in reply.text


@pytest.mark.parametrize(("words", "reason"), REQUESTS)
def test_a_plain_request_for_a_change_is_a_reason_for_code_to_hand_over(words, reason) -> None:
    assert simulated.policy_change_reason(words) == reason
    assert simulated.only_asks_about_a_change(words) is False


@pytest.mark.parametrize(("words", "reason"), REQUESTS)
def test_in_simulated_mode_a_plain_request_is_handed_over_with_no_offer(conn, make_renewal, words, reason) -> None:
    renewal = make_renewal(state="quotes_shown")
    reply = ask(conn, renewal, words)
    assert reply.handoff_reason == reason
    assert "Sorry, I didn't follow" not in reply.text and "Would you like" not in reply.text and "if you'd like" not in reply.text
    assert "I've asked" in reply.text


@pytest.mark.parametrize("words", [
    "Please don't remove the bank's name.",       # said to leave it: nothing is asked for
    "I don't want to change my address.",
    "Do not change my name on the policy.",
    "bank ka naam mat hatao",
])
def test_a_wish_to_leave_things_as_they_are_asks_for_no_change(conn, make_renewal, words) -> None:
    assert simulated.policy_change_reason(words) is None
    reply = ask(conn, make_renewal(state="quotes_shown"), words)
    assert reply.handoff_reason is None


@pytest.mark.parametrize("words", [
    "Don't change my address, change my name instead.",    # a refusal and a request in one sentence: the request stands
    "I want to know if the bank's name can be removed. Please remove it.",
    "Can you remove the bank's name?",
    "I want to change my address on the policy",
    "My loan is closed. Please update the policy.",
])
def test_a_request_next_to_a_question_or_a_refusal_is_still_a_request(words) -> None:
    assert simulated.only_asks_about_a_change(words) is False
    assert simulated.policy_change_reason(words) in (simulated.HANDOFF_BANK, simulated.HANDOFF_LOAN, simulated.HANDOFF_CHANGE)


# ------------------------------------------------------------------------------------------------ Claude mode (scripted model)


def _message(*blocks: dict[str, Any]) -> anthropic.types.Message:
    stop = "tool_use" if any(block["type"] == "tool_use" for block in blocks) else "end_turn"
    return anthropic.types.Message.model_validate({
        "id": "msg_test", "type": "message", "role": "assistant", "model": "claude-haiku-5-5", "content": list(blocks),
        "stop_reason": stop, "stop_sequence": None,
        "usage": {"input_tokens": 1200, "output_tokens": 80, "cache_read_input_tokens": 900, "cache_creation_input_tokens": 0},
    })


def _text(words: str) -> dict[str, Any]:
    return {"type": "text", "text": words}


def _request_person(reason: str) -> dict[str, Any]:
    return {"type": "tool_use", "id": "toolu_1", "name": "request_person", "input": {"reason": reason}}


class _Model:
    def __init__(self, *script: Any) -> None:
        self.script, self.requests, self.messages = list(script), [], self

    async def create(self, **kwargs: Any) -> Any:
        self.requests.append(copy.deepcopy(kwargs))
        assert self.script, "the assistant made more requests than the script has replies"
        return self.script.pop(0)


def _claude_turn(renewal_id: int, words: str, *script: Any) -> list[dict[str, Any]]:
    from app.engine.conversation import handle_inbound

    model = _Model(*script)
    return asyncio.run(handle_inbound(renewal_id, InboundMessage(kind="text", text=words),
                                      assistant=ClaudeAssistant(lambda: model)))


def _row(conn: Any, renewal_id: int) -> dict[str, Any]:
    return dict(conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal_id,)).fetchone())


@pytest.mark.parametrize("words", PURE_QUESTIONS)
def test_in_claude_mode_code_keeps_a_pure_question_with_the_assistant(conn, make_renewal, words) -> None:
    """The model hands the question over twice (a tool call, then its own words): code answers it in the chat instead."""
    renewal = make_renewal(state="quotes_shown")
    wrong = "policy change: remove the bank's name (endorsement)"
    sent = _claude_turn(
        renewal["id"], words,
        _message(_text("I've asked a person from the team to help with this."), _request_person(wrong)),
        _message(_text("I'm passing this to a person on our team who can look at it."), _request_person(wrong)),
    )
    after = _row(conn, renewal["id"])
    assert after["handled_by"] == "assistant" and after["handoff_reason"] is None and after["state"] == "quotes_shown"
    assert [item["body"]["text"] for item in sent] == [render.a_person_can_answer(PARTNER, "en")]


@pytest.mark.parametrize(("words", "reason"), REQUESTS)
def test_in_claude_mode_code_hands_a_plain_request_over_whatever_the_model_wrote(conn, make_renewal, words, reason) -> None:
    renewal = make_renewal(state="quotes_shown")
    _claude_turn(renewal["id"], words, _message(_text("That is a change to the policy itself, which is outside renewal.")))
    after = _row(conn, renewal["id"])
    assert after["handled_by"] == "operator" and after["handoff_reason"] == reason


@pytest.mark.parametrize(("words", "reason"), REQUESTS)
def test_in_claude_mode_the_models_own_handoff_for_a_plain_request_stands(conn, make_renewal, words, reason) -> None:
    """Gate finding 1: code must not withdraw the model's correct handoff because the sentence says "later" or ends in "?"."""
    renewal = make_renewal(state="quotes_shown")
    _claude_turn(
        renewal["id"], words,
        _message(_text("I've asked a person from the team to help with this."), _request_person(reason)),
        _message(_text("I've asked a person from the team to help with this.")),
    )
    after = _row(conn, renewal["id"])
    assert after["handled_by"] == "operator" and after["handoff_reason"] == reason
    assert simulated.only_asks_about_a_change(words) is False


# Gate round 3: an owner who says to KEEP the bank's name asks for no change, whatever the participle after it.
KEEP_THE_BANK = [
    "I don't want the bank's name removed from my policy.",
    "I don't want the bank's name taken off from my policy.",
    "We don't want the bank name taken off now.",
    "I don't want the bank's name changed on the policy.",
    "I don't want the bank name in the policy changed.",
    "I do not want the bank removed from the policy.",
    "We don't want the bank removed now, maybe later.",
    "I don't want the hypothecation removed from the policy yet.",
    "My loan is still running so I don't want the bank's name removed from the policy.",
    "I don't want the bank's name deleted.",
    "I don't want the bank's name removed now. Can it be removed later?",
    # gate round 4: "take ... off", "get ... removed" and "want <someone> to ..." said as a wish to leave it
    "Please don't take the bank's name off.",
    "I don't want you to take the bank's name off.",
    "Please do not take the bank's name off the policy, my loan is running.",
    "Please don't get the bank's name removed.",
    "Don't take the bank's name off my policy.",
    "Don't take off the bank's name.",
    "I don't want them to remove the bank's name.",
    "I really don't want the bank's name removed.",
    "I don't want anyone to remove the bank's name.",
    "I don't want the bank's name on the policy changed or removed.",
    # gate round 5
    "Please don't have the bank's name removed.",
    "Don't have the bank's name taken off.",
    "I'd rather you didn't remove the bank's name.",
    "Please do not have my address changed.",
    "I don't want the bank's name to be removed from my policy.",
    # gate round 8: the renewal goes on; a refused change names nothing to hand over
    "Don't remove the bank's name, I want to change the insurer to ICICI Lombard.",
    "Don't remove the bank's name. Please change my insurer to Tata AIG.",
    "Don't remove the bank's name, but change the insurer to Bajaj Allianz.",
    "Don't remove the bank's name. I want to change my plan to zero dep.",
    "Please don't remove the bank's name, just update the quote.",
    "Don't remove the bank's name, just change the add-ons.",
    "Don't remove the bank's name, can you fix the price card, it shows wrong numbers.",
    "Don't cancel my policy, just fix the payment link, it's not working.",
    "Don't cancel my policy, just replace the old payment link with a new one.",
    "Don't remove the bank's name, I'll fix it with the bank myself.",
    # gate round 9: nothing is asked, or something else is asked about: nothing here is the bank's
    "Don't remove the bank's name, I want to change my mind about it.",
    "Don't remove the bank's name, please change my email, it is wrong.",
    "Don't remove the bank's name, change the vehicle colour, it is wrong.",
    "Don't remove the bank's name, just fix the registration number, it is wrong.",
    "Don't remove the bank's name, just fix the details.",
    "Don't cancel my policy, please fix this, I am confused.",
]


@pytest.mark.parametrize("words", KEEP_THE_BANK)
def test_a_wish_to_keep_the_banks_name_is_no_request_for_its_removal(words) -> None:
    assert simulated.policy_change_reason(words) is None


@pytest.mark.parametrize("words", KEEP_THE_BANK)
def test_in_simulated_mode_a_wish_to_keep_the_banks_name_hands_nothing_over(conn, make_renewal, words) -> None:
    reply = ask(conn, make_renewal(state="quotes_shown"), words)
    assert reply.handoff_reason is None and "request_person" not in [call["name"] for call in reply.tool_calls]


@pytest.mark.parametrize("words", KEEP_THE_BANK)
def test_in_claude_mode_code_does_not_override_a_model_that_answers_in_the_chat(conn, make_renewal, words) -> None:
    renewal = make_renewal(state="quotes_shown")
    answer = ("Nothing on the policy has been changed, and the bank's name stays as it is. A person from the team can "
              "answer questions about it if you ask for one.")
    _claude_turn(renewal["id"], words, _message(_text(answer)))
    after = _row(conn, renewal["id"])
    assert after["handled_by"] == "assistant" and after["handoff_reason"] is None


def test_the_wish_to_have_the_banks_name_off_is_still_a_request() -> None:
    assert simulated.policy_change_reason("I don't want the bank's name on my policy anymore.") == simulated.HANDOFF_BANK
    assert simulated.policy_change_reason("We don't want the bank name there now.") == simulated.HANDOFF_BANK


@pytest.mark.parametrize("words", KEEP_AND_CHANGE_THE_BANK)
def test_in_simulated_mode_a_refused_removal_is_not_named_and_no_price_is_quoted(conn, make_renewal, words) -> None:
    reply = ask(conn, make_renewal(state="quotes_shown"), words)
    assert reply.handoff_reason == simulated.HANDOFF_LOAN
    assert "Removing the bank" not in reply.text and "₹" not in reply.text and "Sorry, I didn't follow" not in reply.text
    assert not reply.show_options


@pytest.mark.parametrize("state", ["quotes_shown", "insurer_chosen", "payment_pending"])
@pytest.mark.parametrize("words", [
    "Don't remove the bank's name, just send the payment link again.",
    "Don't remove the bank's name, just resend the link please.",
])
def test_a_payment_link_request_after_a_refused_change_is_answered_as_one(conn, make_renewal, state, words) -> None:
    reply = ask(conn, make_renewal(state=state), words)
    assert reply.handoff_reason is None
    assert "outside what I can answer" not in reply.text and "nothing has been changed" not in reply.text


# Gate round 9: a question about the bank's name, and next to it a request to fix something else ("fix it", "fix that").
QUESTION_BESIDE_A_FIX = [
    "The link is broken, please fix it. Is the bank's name removed automatically after renewal?",
    "Can the bank's name be removed later? The link does not open, please fix that.",
    "Is the bank's name removed after renewal? Also my payment link is broken, fix it please.",
    "Will the bank's name come off after renewal? And the price card looks wrong, please fix it.",
    "Does the bank's name come off by itself after renewal? Please edit it on the summary, my car number is wrong.",
]


@pytest.mark.parametrize("words", QUESTION_BESIDE_A_FIX)
def test_a_fix_for_something_else_is_not_a_request_for_the_banks_name(words) -> None:
    assert simulated.policy_change_reason(words) is None


@pytest.mark.parametrize("words", QUESTION_BESIDE_A_FIX)
def test_in_claude_mode_a_question_beside_a_fix_keeps_the_models_chat_answer(conn, make_renewal, words) -> None:
    renewal = make_renewal(state="quotes_shown")
    _claude_turn(renewal["id"], words, _message(_text("I can't see the bank's name in the renewal details; a person from the team can answer.")))
    after = _row(conn, renewal["id"])
    assert after["handled_by"] == "assistant" and after["handoff_reason"] is None
