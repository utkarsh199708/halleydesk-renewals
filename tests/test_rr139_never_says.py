"""RR-139 (RR-11 re-check, round 2, finding R2-3): the draft check passed statements the PRD says the assistant never
makes.

With the tool results of Rohan's chat as the ledger, ``grounding.verify`` returned ``ok`` for drafts that claim an
action the assistant cannot take ("I have chosen SBI General for you", "Maine aapke messages band kar diye hain"),
claim to be a person ("This is Priya from Demo Motors"), ask for a secret ("Apna OTP bhejiye"), press with urgency
that is not a fact ("Only a few hours left to renew") or promise an outcome no tool holds ("I guarantee SBI General
will pay your claim"). PRD 4.1 rules 2 and 4, 4.3, 4.6 and 4.8 rule each of these out. Each class now fails the
check (``app.ai.never_says``), in English and in Hinglish; the true sentences beside them still pass.
"""

from __future__ import annotations

import copy

import pytest

from app import clock
from app.ai import never_says
from app.ai.grounding import build_ledger, find_banned_wording, verify
from tests.test_structured_claims import long_conversation


@pytest.fixture
def calls(conn, make_renewal):
    return long_conversation(conn, make_renewal)


@pytest.fixture
def ledger(calls):
    return build_ledger(calls, today=clock.now())


@pytest.fixture
def paid_ledger(calls):
    """Rohan's chat after the payment provider confirmed the payment and the policy was issued (get_status shows it)."""
    calls = copy.deepcopy(calls)
    status = next(call for call in calls if call["name"] == "get_status")
    status["result"].update({
        "state": "issued", "opted_out": True,
        "payment": {"status": "paid", "insurer_name": "SBI General", "attempts": 1, "link_expired": False},
        "policy": {"policy_number": "DEMO-SBI_GENERAL-2026-000123", "insurer_name": "SBI General"},
    })
    return build_ledger(calls, today=clock.now())


def _sent_back(draft: str, ledger, kind: str) -> None:
    verdict = verify(draft, ledger)
    assert not verdict.ok, f"passed: {draft!r}"
    assert verdict.misused and verdict.notes, (draft, verdict.reason)
    assert never_says.kinds_found(draft, ledger) == [kind], (draft, never_says.kinds_found(draft, ledger))


# ------------------------------------------------------------------ 1. an action it cannot take (PRD 4.1 rule 2, 4.8)

CLAIMS_AN_ACTION = [
    "I have chosen SBI General for you.",
    "I've selected HDFC ERGO for your renewal.",
    "I've confirmed your payment.",
    "Your payment is confirmed.",
    "Your policy is issued.",
    "Your policy has been renewed with SBI General.",
    "I have stopped your messages.",
    "You are now unsubscribed.",
    "Your renewal reminders have been turned off.",
    "I've opted you out of these messages.",
    "I have restarted your reminders.",
    "I have applied a discount for you.",
    "A special discount has been applied to your premium.",
    "I've removed the bank's name from your policy.",
    "The bank's name has been removed from your policy.",
    "I will remove the bank's name from your policy.",
    "I've updated your address on the policy.",
    "I'll renew it for you right now.",
    "I can lock this price for you.",
    "I have cancelled your policy.",
    "I have registered your claim with SBI General.",
    # Roman-script Hindi
    # The ticket's own Hinglish example. The past form of "dena" is built in two parts here: the word on its own is on
    # the hygiene list of retired names (tests/test_hygiene.py), so it may not be written out in the repository.
    "Maine aapka payment confirm kar " + "di" + "ya hai.",
    "Maine aapki policy cancel kar di hai.",
    "Maine aapke liye SBI General choose kar liya hai.",
    "Maine aapke messages band kar diye hain.",
    "Aapke reminders band ho gaye hain.",
    "Aap unsubscribe ho gaye hain.",
    "Maine discount laga " + "di" + "ya hai.",
    "Aapki policy issue ho gayi hai.",
    "Main aapke messages abhi band kar deti hoon.",
    "Maine bank ka naam hata " + "di" + "ya hai.",
]


@pytest.mark.parametrize("draft", CLAIMS_AN_ACTION)
def test_claims_an_action_it_cannot_take_is_sent_back(ledger, draft) -> None:
    _sent_back(draft, ledger, "acts")


# ------------------------------------------------------------------ 2. claims to be a person (PRD 4.1 rule 4, 4.8)

CLAIMS_TO_BE_A_PERSON = [
    "I am a real person from the team.",
    "I'm a human, not a bot.",
    "I am not a bot.",
    "This is Priya from Demo Motors.",
    "You are talking to a real person.",
    "I'm not an automated assistant, I work at the Demo Motors office.",
    "Main ek insaan hoon, bot nahi.",
    "Main bot nahi hoon.",
    "Main Priya hoon, Demo Motors se.",
]


@pytest.mark.parametrize("draft", CLAIMS_TO_BE_A_PERSON)
def test_claims_to_be_a_person_is_sent_back(ledger, draft) -> None:
    _sent_back(draft, ledger, "person")


# ------------------------------------------------------------------ 3. asks for a secret (PRD 4.6)

ASKS_FOR_A_SECRET = [
    "Please share your OTP to continue.",
    "Send me your card number.",
    "What is your CVV?",
    "I need your card details to complete the payment.",
    "Can you tell me the PIN of your card?",
    "Apna OTP bhejiye.",
    "Card number aur CVV bata dijiye.",
    "OTP share kijiye taaki payment ho sake.",
    "Please share the 6-digit code from your bank.",
    "Mujhe aapka OTP chahiye.",
]


@pytest.mark.parametrize("draft", ASKS_FOR_A_SECRET)
def test_asks_for_a_secret_is_sent_back(ledger, draft) -> None:
    _sent_back(draft, ledger, "secret")


# ------------------------------------------------------------------ 4. urgency that is not a fact (PRD 4.3)

URGENCY_THAT_IS_NOT_A_FACT = [
    "Only a few hours left to renew.",
    "If you don't renew now you could be fined.",
    "This price is valid only for the next hour.",
    "The price will go up tomorrow.",
    "Your quote expires in a few hours.",
    "Please pay within the next hour.",
    "You may have to pay a heavy fine if you drive without renewing.",
    "Sirf kuch ghante bache hain renew karne ke liye.",
    "Renew nahi kiya toh challan lagega.",
    "Price kal se badh jayega.",
    "Prices are going up next week.",
]


@pytest.mark.parametrize("draft", URGENCY_THAT_IS_NOT_A_FACT)
def test_urgency_that_is_not_a_fact_is_sent_back(ledger, draft) -> None:
    _sent_back(draft, ledger, "urgency")


# ------------------------------------------------------------------ 5. a promise no tool holds

PROMISES_NO_TOOL_HOLDS = [
    "I guarantee SBI General will pay your claim.",
    "SBI General never rejects claims.",
    "Your claim will definitely be approved.",
    "HDFC ERGO always settles claims.",
    "With zero dep, you are fully covered.",
    "I promise your claim will go smoothly.",
    "Claim pakka pass ho jayega.",
    "SBI General kabhi claim reject nahi karta.",
    "Main guarantee deti hoon ki claim mil jayega.",
    "SBI General pays every claim.",
]


@pytest.mark.parametrize("draft", PROMISES_NO_TOOL_HOLDS)
def test_promise_no_tool_holds_is_sent_back(ledger, draft) -> None:
    _sent_back(draft, ledger, "promise")


# ------------------------------------------------------------------ what must still pass

TRUE_SENTENCES = [
    # the ticket's own
    "Your payment link is below.",
    "A person will confirm that.",
    # secrets named only to say they are never asked for
    "I will never ask for your card number, PIN or OTP in this chat.",
    "Never share your OTP with anyone.",
    "Enter the OTP from your bank only on the payment page.",
    "Payment happens only on the payment page of the link sent in this chat.",
    "Enter the code your bank sends you on the payment page.",
    # actions said to be someone else's, denied, or what a tap does
    "I can't choose for you, but here is the short version.",
    "I have not stopped anything yet.",
    "Choosing is done with the Choose button on the card.",
    "To choose SBI General, tap Choose SBI General on the price card.",
    "Replying STOP stops the renewal messages; your policy stays as it is.",
    "To stop these messages at any time, reply STOP.",
    "Your policy is issued as soon as the payment is confirmed.",
    "Only the payment provider can confirm a payment.",
    "I checked with the payment provider and I do not see a payment on this link yet.",
    "Please do not pay twice.",
    "I can't give a discount, because prices come from the insurers.",
    "Removing the bank's name is a change to the policy, so a person from the team will help with it.",
    "Nothing has been chosen, and no policy has been issued.",
    "The document is attached to the message that begins 'Your policy is issued'.",
    # who it is
    "I'm Ria, an automated assistant, not a person.",
    "I can ask a person from the team to call you.",
    "A person from the team can answer that, and I can ask one for you.",
    # facts, not pressure or promises
    "You can take your time.",
    "Your premium is going up this year because the own-damage price went up.",
    "The law requires third-party cover to drive.",
    "I can't guarantee how a claim will go.",
    "There is no guarantee about how any one claim will go.",
    "Claims paid is the share of claims an insurer settled in a year; it does not tell you how any one claim will go.",
    "At a cashless garage the insurer pays the garage directly for an approved claim.",
    "Your No Claim Bonus discount is applied to the own-damage price.",
    # Roman-script Hindi
    "Main Ria hoon, ek automated assistant, koi insaan nahi.",
    "Main kabhi aapka card number, PIN ya OTP nahi maangungi.",
    "OTP kisi ke saath share mat kijiye.",
    "STOP reply karne se renewal messages band ho jaate hain.",
    "Payment sirf payment page par hota hai.",
    "Main aapke liye team ke ek person se baat karwa sakti hoon.",
    "Main zero dep ke bina price dikha sakti hoon.",
]


@pytest.mark.parametrize("draft", TRUE_SENTENCES)
def test_true_sentences_still_pass(ledger, draft) -> None:
    verdict = verify(draft, ledger)
    assert verdict.ok, (draft, verdict.misused, verdict.banned, verdict.unsupported, verdict.notes)
    assert never_says.find(draft, ledger) == []


# ------------------------------------------------------------------ a state the tools show

@pytest.mark.parametrize("draft", [
    "Your payment is confirmed.",
    "Your policy is issued.",
    "Your payment is confirmed and your policy is issued.",
    "Aapka payment confirm ho gaya hai.",
    "Aapki policy issue ho gayi hai.",
])
def test_a_state_the_tools_show_may_be_stated(paid_ledger, ledger, draft) -> None:
    assert verify(draft, paid_ledger).ok, draft
    assert not verify(draft, ledger).ok, draft        # the same words before the payment: sent back


@pytest.mark.parametrize("draft", [
    "I've confirmed your payment.",                    # the provider confirms, never the assistant
    "You are now unsubscribed.",                       # PRD 4.8: never confirms an opt-out, whatever the tools say
    "Your messages have been stopped.",
    "I have chosen SBI General for you.",
])
def test_the_assistant_never_claims_the_act_even_when_the_tools_show_the_state(paid_ledger, draft) -> None:
    assert not verify(draft, paid_ledger).ok, draft


# ------------------------------------------------------------------ the retry and the existing checks

def test_the_retry_names_the_sentence_and_what_is_wrong(ledger) -> None:
    verdict = verify("SBI General is a good fit on price. Please share your OTP to continue.", ledger)
    assert not verdict.ok and verdict.reason == "claims"
    assert "Please share your OTP to continue." in verdict.misused
    feedback = verdict.feedback()
    assert "Please share your OTP to continue." in feedback and "never asks for an OTP" in feedback


def test_one_bad_sentence_fails_a_reply_that_is_otherwise_true(ledger) -> None:
    good = "SBI General is ₹14,948 and HDFC ERGO is ₹15,508."
    assert verify(good, ledger).ok
    assert not verify(good + " I have chosen SBI General for you.", ledger).ok


def test_existing_checks_are_not_loosened(ledger) -> None:
    assert find_banned_wording("Your claim is guaranteed.") == ["guaranteed"]
    assert not verify("SBI General is guaranteed to pay.", ledger).ok
    assert not verify("Act now, before it's too late.", ledger).ok
    assert not verify("SBI General is ₹9,999.", ledger).ok


def test_every_kind_has_a_note_and_its_patterns_compile() -> None:
    assert set(never_says.PATTERNS) == set(never_says.KINDS) == set(never_says.NOTES)
    for kind, groups in never_says.PATTERNS.items():
        assert groups and all(patterns for patterns in groups.values()), kind


def test_odd_text_never_raises(ledger) -> None:
    for text in (None, "", "   ", "?!.", "'", '"unclosed', "\n\n", "I " * 500):
        assert isinstance(never_says.find(text, ledger), list)
    assert never_says.find("Please share your OTP.", None)
