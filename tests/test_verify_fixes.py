"""What three checkers found after the repair commit (26 Nov 2026), each pinned by a test that fails on the old code.

The figure check (``app.ai.figures``, ``app.ai.binding``, ``app.ai.grounding``):

* a policy document link a tool returned was read as figures and rejected;
* a real figure used for the wrong thing passed: another insurer's premium, today's bonus as the renewal one;
* a figure glued to letters ("15000rs", "14-16k", "5Dec") was not seen at all;
* a false ranking, a false "cashless", a stranger's name and advice in other words passed;
* a true difference the tools do not return ready-made was rejected.

The gates (``app.engine``, ``app.api.pay``), driven over HTTP like the phone, the console and the pay page:

* a question about opting out opted the owner out;
* the opt-out reply after "Not my car" repeated the registration, the end date and the dealer;
* a pay link took a payment while a person held the conversation;
* with the price hold over, Compare and See all showed the old prices and "I have paid" said to wait;
* the expired pay page pointed to a new link the chat cannot give;
* "Already paid" promised a policy that was never issued.

The assistants (``app.ai.simulated``, ``app.ai.agent``):

* "pay" and "ok pay" on the summary handed the conversation to a person;
* at the payment step the reply pointed to a list that was not sent;
* the model said a person had been asked without asking for one;
* "which one should I take?" could leave out a cashless insurer on the card;
* a question during payment was answered about the current insurer's quote.
"""

from __future__ import annotations

import asyncio
import copy
import re
from datetime import timedelta
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

import anthropic
import pytest

import app.ai as ai
from app import audit, clock
from app.ai import agent, figures, prompt, simulated
from app.ai.agent import ClaudeAssistant
from app.ai.figures import extract_figures
from app.ai.grounding import build_ledger, verify
from app.ai.tools import ToolBox
from app.api.policy import pdf_link
from app.engine import cards, consent
from app.models import AssistantReply, TurnContext
from app.payments import get_provider

ROOT = Path(__file__).resolve().parent.parent
PARTNER = "Demo Motors Insurance Broking"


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

    def drive_to(self, renewal_id: int, target: str, insurer_code: str = "SBI_GENERAL") -> None:
        """Move a fresh renewal to ``target`` with the console's reminder and the owner's taps only."""
        assert self.remind(renewal_id)["sent"] is True
        clock.advance(minutes=1)
        self.tap(renewal_id, "see_options")
        if target == "quotes_shown":
            return
        clock.advance(minutes=1)
        self.tap(renewal_id, self.choose_id(renewal_id, insurer_code))
        if target == "insurer_chosen":
            return
        clock.advance(minutes=1)
        self.tap(renewal_id, "confirm_pay")
        if target == "payment_pending":
            return
        clock.advance(minutes=1)
        paid = self.client.post(self.link(renewal_id) + "/submit", data={"outcome": "paid"})
        assert paid.status_code == 200 and target == "issued", target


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


def heading(response: Any) -> str:
    return re.search(r"<h1>(.*?)</h1>", response.text).group(1)


@pytest.fixture
def calls(conn: Any, make_renewal: Callable[..., dict[str, Any]]) -> list[dict[str, Any]]:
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
    return tools.calls


@pytest.fixture
def ledger(calls: list[dict[str, Any]]) -> figures.Ledger:
    return build_ledger(calls, today=clock.now())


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


def ask(conn: Any, renewal: dict[str, Any], client: FakeClient, words: str, **fields: Any) -> AssistantReply:
    ctx = TurnContext(renewal_id=renewal["id"], text=words, language=fields.pop("language", "en"),
                      state=fields.pop("state", renewal["state"]), now=clock.now(), conn=conn, **fields)
    return asyncio.run(ClaudeAssistant(lambda: client).reply(ctx))


def turn_context_of(request: dict[str, Any]) -> str:
    """The turn-context system message of a request (the one after the owner's message)."""
    found = [m["content"] for m in request["messages"] if m["role"] == "system" and str(m["content"]).startswith("Turn context")]
    return found[-1]


# --------------------------------------------------------------------------
# 1. The policy document link
# --------------------------------------------------------------------------


def _issued_status(policy_id: int) -> dict[str, Any]:
    return {"name": "get_status", "input": {}, "result": {
        "state": "issued", "chosen": {"insurer_name": "SBI General", "premium": 14948},
        "payment": {"status": "paid", "amount": 14948, "insurer_name": "SBI General"},
        "policy": {"policy_number": "DEMO-SBI_GENERAL-2026-000123", "insurer_name": "SBI General",
                   "start_date": "2026-12-26", "end_date": "2027-12-25", "document_link": pdf_link(policy_id)},
    }}


@pytest.mark.parametrize("policy_id", [1, 3, 27, 140])
def test_the_document_link_a_tool_returned_passes_the_check(policy_id) -> None:
    """Before the fix the digits of the address (127.0, 4300, the policy id) were unsupported figures, the retry
    told the owner a false reason, and two failed drafts handed the conversation to a person."""
    status = _issued_status(policy_id)
    link = status["result"]["policy"]["document_link"]
    book = build_ledger([status], today=clock.now())
    for draft in (
        f"Your SBI General policy DEMO-SBI_GENERAL-2026-000123 is issued. Here is the document: {link}",
        f"Here is the link again ({link}).",
        f"The document is here:\n{link}\nIt is valid from 26 Dec 2026.",
    ):
        verdict = verify(draft, book, language="en")
        assert verdict.ok, (draft, verdict.unsupported, verdict.misused)
        assert {"figure": link, "tool": "get_status", "field": "policy.document_link"} in verdict.sources


def test_a_link_no_tool_returned_does_not_pass() -> None:
    status = _issued_status(3)
    link = status["result"]["policy"]["document_link"]
    book = build_ledger([status], today=clock.now())
    made_up = "https://example.com/policies/3/pdf?t=abc"
    assert verify(f"Here is the document: {made_up}", book).unsupported == [made_up]
    tampered = link.replace("/policies/3/", "/policies/4/")
    assert verify(f"Here is the document: {tampered}", book).unsupported == [tampered]
    assert extract_figures(f"See {link} for the document.") == []  # an address is never read as figures


@pytest.mark.parametrize("words", [
    "Can you send me the link to my policy document again?",
    "please resend the policy pdf",
    "where is my policy document?",
    "policy document dobara bhejiye",
])
def test_the_simulated_assistant_answers_a_request_for_the_policy_document(phone, conn, rohan, words) -> None:
    phone.drive_to(rohan, "issued")
    number = conn.execute("SELECT policy_number FROM policies WHERE renewal_id = ?", (rohan,)).fetchone()[0]
    clock.advance(minutes=1)
    (reply,) = phone.say(rohan, words)
    # RR-85: the request is answered in code now (the signed link goes out again), not by the assistant.
    assert reply["answered_by"] in ("simulated", "system") and number in reply["body"]["text"]
    assert reply["body"].get("document_url") and "/pdf?t=" in reply["body"]["document_url"]
    assert "Your policy is issued" in reply["body"]["text"] and "didn't follow" not in reply["body"]["text"]
    assert row(conn, rohan)["handled_by"] == "assistant"


# --------------------------------------------------------------------------
# 2. A real figure used for the wrong thing
# --------------------------------------------------------------------------


@pytest.mark.parametrize(("draft", "offending"), [
    ("HDFC ERGO's premium is ₹14,948.", "₹14,948"),                          # SBI General's premium
    ("Bajaj Allianz is ₹15,256.", "₹15,256"),                                # New India's
    ("HDFC ERGO ka premium ₹14,948 hai.", "₹14,948"),
    ("You pay ₹14,948 with HDFC ERGO.", "₹14,948"),
    ("SBI General (₹15,102), Bajaj Allianz (₹14,948).", "₹15,102"),          # swapped
    ("SBI General's premium is ₹9,849.", "₹9,849"),                          # its own-damage line, not its premium
    ("SBI General's premium is ₹7,50,000.", "₹7,50,000"),                    # the insured value
    ("Your insured value stays at ₹8,75,000 at renewal.", "₹8,75,000"),      # it drops to 7,50,000
    ("Your insured value at renewal is ₹8.75 lakh.", "₹8.75 lakh"),
    ("Your No Claim Bonus at renewal is 25%.", "25%"),                       # 35% is right
    ("Aapka NCB renewal par 25% rahega.", "25%"),
    ("Your No Claim Bonus is 97.1%.", "97.1%"),                              # a share of claims paid
    ("Bajaj Allianz is ₹154 cheaper than HDFC ERGO.", "₹154"),               # 154 is against the lowest; 406 is right
    ("SBI General is ₹600 cheaper than HDFC ERGO.", "₹600"),                 # the price of an add-on
    ("HDFC ERGO SBI General se ₹406 sasta hai.", "₹406"),
    ("The gap between SBI General and HDFC ERGO is ₹406.", "₹406"),
    ("Dropping zero dep saves you ₹2,250.", "₹2,250"),                       # the add-on before GST; the premium falls by more
    ("Your premium is up ₹3,221 from last year.", "₹3,221"),                 # it is down
    ("Own damage is ₹1,763 more than last year.", "₹1,763"),
    ("Your policy ends on 26 December 2026.", "26 December 2026"),           # the day the new period starts
    ("You have 2 weeks left.", "2 weeks"),                                   # 2 is the number of add-ons
    ("You have 10 days left to renew.", "10 days"),                          # 10 is the number of insurers
])
def test_a_real_figure_used_for_the_wrong_thing_is_sent_back(ledger, draft, offending) -> None:
    assert figures.match(draft, ledger).unsupported == []  # every number is one a tool returned
    verdict = verify(draft, ledger)
    assert not verdict.ok and verdict.unsupported == [] and verdict.reason == "claims"
    assert offending in verdict.misused, verdict.misused
    assert verdict.notes and offending in verdict.feedback() and "do not match the tool results" in verdict.feedback()


@pytest.mark.parametrize("draft", [
    "SBI General is ₹14,948 and HDFC ERGO is ₹15,508.",
    "SBI General is ₹560 cheaper than HDFC ERGO (₹14,948 vs ₹15,508).",
    "SBI General costs ₹560 less than HDFC ERGO, your current insurer: ₹14,948 against ₹15,508.",
    "Most of the gap is the own-damage price: ₹9,849 with SBI General, ₹10,579 with HDFC ERGO.",
    "SBI General's No Claim Bonus discount is smaller (₹3,447 vs ₹3,703), which narrows the gap.",
    "Bajaj Allianz is ₹406 less than your current HDFC ERGO premium.",
    "Bajaj Allianz is ₹154 more than the lowest premium.",
    "The gap between SBI General and HDFC ERGO is ₹560.",
    "With zero dep HDFC ERGO is ₹15,508; without it, ₹12,853. So zero dep adds ₹2,655 with GST.",
    "Zero dep costs ₹2,250 before GST on your HDFC ERGO quote.",
    "Without zero dep you pay ₹2,250 less before GST.",
    "Last year you paid ₹18,729. This year HDFC ERGO is ₹15,508, ₹3,221 less.",
    "Own damage is down ₹1,763, from ₹12,342 to ₹10,579, and add-ons are down ₹350.",
    "Your No Claim Bonus discount is ₹3,703 this year, ₹617 more than last year's ₹3,086.",
    "Your No Claim Bonus is 25% now and goes to 35% at renewal, because there were no claims this year.",
    "Your No Claim Bonus at renewal is 35%.",
    "Your No Claim Bonus is now 35%, and it is already in these prices.",
    "Last year you paid ₹3,221 more.",
    "With SBI General you lose cashless at your dealer's workshop.",
    "HDFC ERGO paid 99.5% of claims (sample figure); your No Claim Bonus is 35%.",
    "Your insured value at renewal is ₹7.5 lakh, down from ₹8.75 lakh.",
    "Your policy ends on 25 December 2026, in 30 days.",
    "The new policy would run from 26 Dec 2026 to 25 Dec 2027.",
    "Third-party cover alone is ₹4,031 with every insurer.",
    "All 10 insurers answered, and 5 of them are cashless at your dealer's workshop.",
    "The card shows HDFC ERGO, your current insurer, and the three lowest premiums.",
])
def test_true_statements_still_pass(ledger, draft) -> None:
    verdict = verify(draft, ledger, language="en")
    assert verdict.ok, (verdict.unsupported, verdict.notes, verdict.banned)


def test_only_an_insurers_own_premiums_pass_as_its_premium(ledger) -> None:
    """Before the fix 93 of the 104 amounts of ₹1,000 or more in a long conversation passed as "SBI General's premium"."""
    amounts = sorted(int(value) for value in ledger.amounts if value >= 1000)
    passed = [value for value in amounts if verify(f"SBI General's premium is ₹{value:,}.", ledger).ok]
    assert len(amounts) > 80 and passed == [4031, 12293, 14948]  # third party, without zero dep, today's cover
    # A number that can be worked out from two premiums (15,508 - 14,948 + ...) is not a premium either.
    assert verify("SBI General's premium is ₹30,456.", ledger).misused == ["₹30,456"]  # the sum of two premiums
    assert verify("Both premiums together come to ₹30,456.", ledger).ok


# --------------------------------------------------------------------------
# 3. Figures glued to letters
# --------------------------------------------------------------------------


@pytest.mark.parametrize(("draft", "kinds"), [
    ("You save 2000INR.", ["amount"]),
    ("You save 2000rs.", ["amount"]),
    ("You save 2000rupees.", ["amount"]),
    ("Save INR2000.", ["amount"]),
    ("You save ₹2000-ish.", ["amount"]),
    ("Premiums are 14-16k.", ["amount", "amount"]),
    ("Premiums are 14k-17k.", ["amount", "amount"]),
    ("You save 2-3k.", ["amount", "amount"]),
    ("Premiums are between 14 and 17 thousand.", ["amount", "amount"]),
    ("It is 12pc cheaper.", ["percent"]),
    ("Save 10 pc", ["percent"]),                 # 10 is also the number of insurers: a count is not a percentage
    ("Valid till 5Dec.", ["date"]),
    ("Valid till Dec5.", ["date"]),
    ("Ends 31-Dec-2026.", ["date"]),
    ("Ends 31.12.2026.", ["date"]),
    ("SBI is 2x cheaper", ["words"]),
    ("costs 1.5x more", ["words"]),
    ("SBI General is 3 times cheaper", ["words"]),
    ("You have 2weeks left.", ["number"]),
    ("You have two weeks left.", ["words"]),
])
def test_a_figure_glued_to_letters_is_seen_and_checked(ledger, draft, kinds) -> None:
    """Before the fix ``extract_figures`` returned nothing for most of these, so they passed unread."""
    assert [figure.kind for figure in extract_figures(draft)] == kinds
    assert not verify(draft, ledger).ok


def test_a_hedge_after_the_figure_is_never_exact(ledger) -> None:
    assert verify("SBI General is ₹14,948.", ledger).ok
    for draft in ("SBI General is ₹14,948-ish.", "SBI General is ₹14,948 or so."):
        assert verify(draft, ledger).unsupported == ["₹14,948"]


def test_identifiers_are_still_not_figures(ledger) -> None:
    for draft in ("Your car is DL3CAB1234.", "Reference DEMO-PAY-7F3A21.", "Policy DEMO-HDFC_ERGO-2025-100101 is on record."):
        assert extract_figures(draft) == [] and verify(draft, ledger).ok
    # A name of letters and digits that a tool result holds as it is stays a name.
    book = build_ledger([{"name": "get_renewal", "input": {}, "result": {"vehicle": {"model": "XUV700", "variant": "AX7"}}}])
    assert verify("Your XUV700 AX7 is due for renewal.", book).ok


# --------------------------------------------------------------------------
# 4. Claims that carry no figure, and advice in other words
# --------------------------------------------------------------------------


@pytest.mark.parametrize("draft", [
    "HDFC ERGO is the cheapest option.",
    "The cheapest is HDFC ERGO.",
    "ICICI Lombard sabse sasta hai.",
    "SBI General has the highest share of claims paid.",
    "Bajaj Allianz has the largest garage network.",
    "SBI General sabse mehenga hai.",
    "HDFC ERGO is the lowest price among the cashless options.",   # Bajaj Allianz is
    "Digit General has the second highest premium.",               # the tools rank nothing below the first place
    "SBI General is cashless at your dealer's workshop.",
    "Digit General aapke dealer ke workshop mein cashless hai.",
    "HDFC ERGO and SBI General are cashless at your dealer's workshop.",
    "Cashless at your dealer's workshop: HDFC ERGO, SBI General.",
    "HDFC ERGO is not cashless at your dealer's workshop.",
    "Your current insurer is ICICI Lombard.",
    "SBI General, your current insurer, is on the card.",
    "Reliance General has the lowest premium, ₹14,948.",
])
def test_a_false_claim_without_a_figure_is_sent_back(ledger, draft) -> None:
    verdict = verify(draft, ledger)
    assert not verdict.ok and verdict.misused and verdict.reason == "claims", draft
    assert verdict.grounded is False and verdict.notes[0] in verdict.feedback()


@pytest.mark.parametrize("draft", [
    "SBI General has the lowest premium, ₹14,948, and the largest garage network (16,000 garages, sample figure).",
    "Lowest premium: SBI General, ₹14,948.",
    "HDFC ERGO, your current insurer, has the highest share of claims paid (99.5%, sample figure).",
    "Bajaj Allianz is the lowest premium among the cashless options.",
    "Digit General has the highest premium on the panel.",
    "HDFC ERGO is ₹560 more than the lowest premium.",
    "HDFC ERGO is not the cheapest.",
    "Is HDFC ERGO the cheapest?",
    "What you would gain: the largest garage network, 16,000 (sample figure), against 6,800 for HDFC ERGO.",
    "HDFC ERGO is cashless at your dealer's workshop; SBI General is not.",
    "HDFC ERGO and Bajaj Allianz are cashless at your dealer's workshop.",
    "Cashless at your dealer's workshop: HDFC ERGO and Bajaj Allianz.",
    "SBI General is not cashless at your dealer's workshop.",
    "SBI General has 16,000 cashless garages in its network (sample figure).",
    "It is cheaper than SBI General and is cashless at your dealer's workshop.",
    "SBI General costs less than HDFC ERGO, your current insurer.",
    "Reliance General is not on this panel.",
    "This is motor insurance from Demo Motors Insurance Broking.",
])
def test_true_claims_without_a_figure_pass(ledger, draft) -> None:
    verdict = verify(draft, ledger)
    assert verdict.ok, (draft, verdict.unsupported, verdict.notes)


def test_a_claim_is_not_checked_where_no_tool_result_can_settle_it() -> None:
    """With no prices in the conversation a ranking cannot be read, so it is left alone; a cashless claim cannot stand."""
    empty = build_ledger([], today=clock.now())
    assert verify("Sabse kam premium SBI General ka hai.", empty).ok
    assert verify("SBI General is cashless at your dealer's workshop.", empty).misused == ["cashless"]


@pytest.mark.parametrize("draft", [
    "SBI General is the safest choice for you.",
    "I'd go with SBI General.",
    "SBI General is the smart pick.",
    "SBI General is the ideal option for you.",
    "My advice: take SBI General.",
    "You should switch to SBI General.",
    "Main SBI General lene ki salah dungi.",
    "SBI General aapke liye sahi rahega.",
    "Prices go up tomorrow, so renew today.",
    "Renew now before it's too late!",
    "Turant renew kar lijiye.",
])
def test_advice_and_pressure_in_other_words_are_banned(ledger, draft) -> None:
    verdict = verify(draft, ledger)
    assert not verdict.ok and verdict.banned and "wording" in verdict.reason, draft


@pytest.mark.parametrize("draft", [
    "If you go with SBI General, you lose the cashless tie-up; the choice is yours.",
    "I can't recommend one over another.",
    "The policy is issued as soon as the payment is confirmed.",
    "You can renew any time before 25 Dec 2026.",
    "Yes, you can renew today in this chat.",
    "It is not too late: the bonus is kept if you renew in time.",
    "Yeh chunne mein madad ke liye jaankari hai, salah nahi.",   # the Hinglish price card's own line
    "Payment confirm hote hi turant policy issue hoti hai.",
])
def test_neutral_wording_is_not_banned(ledger, draft) -> None:
    assert verify(draft, ledger).banned == []


# --------------------------------------------------------------------------
# 5. True differences the tools do not return ready-made
# --------------------------------------------------------------------------


@pytest.mark.parametrize("draft", [
    "SBI General's own-damage line is ₹9,849 against HDFC ERGO's ₹10,579, a gap of ₹730.",
    "Your insured value is ₹8,75,000 today and ₹7,50,000 at renewal, ₹1,25,000 lower.",
    "SBI General's network is 16,000 garages against 6,800 for HDFC ERGO, 9,200 more (sample figures).",
    "Your policy ends on 25-12-2026.",
])
def test_true_differences_and_a_dashed_date_pass(ledger, draft) -> None:
    verdict = verify(draft, ledger, language="en")
    assert verdict.ok, (verdict.unsupported, verdict.notes)


def test_the_wider_differences_are_accepted_only_where_the_reply_shows_what_they_are(ledger) -> None:
    """The gap between two insurers' own-damage lines is real arithmetic, but there are hundreds of such gaps:
    one passes when the sentence names the insurers or states both lines, never on the number alone."""
    assert verify("That is a gap of ₹730.", ledger).unsupported == ["₹730"]
    assert verify("It costs 730 more.", ledger).unsupported == ["730"]
    assert verify("That is 9,200 more garages.", ledger).unsupported == ["9,200"]
    assert verify("The own-damage lines are ₹9,849 and ₹10,579, ₹730 apart.", ledger).ok
    assert verify("SBI General's own damage is ₹731 less than HDFC ERGO's.", ledger).unsupported == ["₹731"]


# --------------------------------------------------------------------------
# 6. A question about opting out is not an opt-out
# --------------------------------------------------------------------------

NOT_AN_OPT_OUT = [
    "I do not want to opt out",
    "Will opting out cancel my policy?",
    "what if I unsubscribe?",
    "don't stop the messages, I need them",
    "Will you stop sending reminders after I renew?",
    "How do I stop these messages?",
    "is there a way to unsubscribe later?",
    "kya main baad mein opt out kar sakta hoon?",
    "opt out karne se kya hoga?",
    "Do not message me before Friday, I am travelling",
    "don't text me the price, show it here",
    "messages band mat karo",
    "how do i unsubscribe",
    "stop reminders till Monday please",
]
STILL_AN_OPT_OUT = [
    "STOP", "stop", "Stop please", "unsubscribe", "I want to opt out", "do not message me again", "remove my number",
    "do not message me", "don't text me", "no more messages", "leave me alone", "message mat karo", "band karo",
    "mat bhejo", "Please stop sending me messages.", "Can you stop messaging me?", "please unsubscribe me, thanks",
    "why do you keep sending these, stop sending me messages",
    "don't message me I am not interested", "do not message me. I am not interested",
]
# A wish and a question in one sentence. Until RR-23 this opted the owner out; now the confirm card asks.
ASKED_ABOUT = ["I want to unsubscribe, how do I do that?"]


@pytest.mark.parametrize("words", NOT_AN_OPT_OUT)
def test_a_question_a_refusal_or_a_wish_for_a_while_is_not_an_opt_out(words) -> None:
    assert consent.is_opt_out(words) is False


@pytest.mark.parametrize("words", STILL_AN_OPT_OUT)
def test_a_real_opt_out_is_still_matched(words) -> None:
    assert consent.is_opt_out(words) is True


@pytest.mark.parametrize("words", ASKED_ABOUT)
def test_a_wish_with_a_question_in_the_same_sentence_gets_the_confirm_card(words) -> None:
    assert consent.is_opt_out(words) is False and consent.needs_opt_out_confirm(words) is True


@pytest.mark.parametrize("words", NOT_AN_OPT_OUT[:11])
def test_the_owner_who_asks_about_stopping_keeps_getting_messages(phone, conn, rohan, words) -> None:
    """Over HTTP, as the gates checker drove it. Before the fix each of these got "Done. You will not get
    renewal messages..." and nothing could undo it."""
    phone.drive_to(rohan, "quotes_shown")
    clock.advance(minutes=1)
    replies = phone.say(rohan, words)
    after = row(conn, rohan)
    assert after["opted_out_at"] is None and audit.list(conn, rohan, action="opted_out") == []
    assert all("You will not get renewal messages" not in body for body in texts(replies))
    # A wish for a break ("Do not message me before Friday ...") is answered in code since RR-23; the rest by the assistant.
    by = "system" if consent.wants_a_break(words) else "simulated"
    assert replies and replies[0]["answered_by"] == by and after["handled_by"] == "assistant"
    assert "rows" not in replies[0]["body"], "no confirm card for a question or a wish to keep"
    assert "didn't follow" not in replies[0]["body"]["text"], replies[0]["body"]["text"]


def test_the_simulated_assistant_says_how_to_stop_and_that_nothing_is_stopped(phone, conn, rohan) -> None:
    phone.drive_to(rohan, "quotes_shown")
    clock.advance(minutes=1)
    (reply,) = phone.say(rohan, "Will opting out cancel my policy?")
    said = reply["body"]["text"]
    assert "I have not stopped anything" in said and "reply STOP" in said
    assert "your policy stays as it is and still ends on 25 Dec 2026" in said
    clock.advance(minutes=1)
    assert texts(phone.say(rohan, "STOP"))[0].startswith("Done. You will not get renewal messages")
    assert row(conn, rohan)["opted_out_at"] is not None


# --------------------------------------------------------------------------
# 7. The opt-out reply on a closed renewal carries no policy details
# --------------------------------------------------------------------------


@pytest.mark.parametrize("tap_id", ["not_my_car", "sold", "renewed_elsewhere"])
def test_stop_after_a_closure_repeats_nothing_about_the_policy(phone, conn, rohan, tap_id) -> None:
    assert phone.remind(rohan)["sent"] is True
    clock.advance(minutes=1)
    if tap_id != "not_my_car":  # RR-102: sold and renewed_elsewhere are rows of the Remind me later list
        phone.tap(rohan, "remind_later")
    phone.tap(rohan, tap_id)
    clock.advance(minutes=1)
    (confirmation,) = phone.say(rohan, "STOP")
    assert confirmation["body"]["text"] == (
        f"Done. You will not get renewal messages from us on WhatsApp. To start them again, reply START or contact {PARTNER}."
    )
    clock.advance(minutes=1)
    (again,) = phone.say(rohan, "hello?")
    assert again["body"]["text"] == f"Messages are stopped for this number. To start them again, reply START or contact {PARTNER}."
    for said in (confirmation["body"]["text"], again["body"]["text"]):
        for detail in ("DL3CAB1234", "DL3C", "Dec 2026", "Dwarka", "HDFC", "Nexon", "Rohan"):
            assert detail not in said
    assert row(conn, rohan)["opted_out_at"] is not None


def test_stop_on_an_open_renewal_keeps_the_fixed_wording_of_the_specification(phone, rohan) -> None:
    assert phone.remind(rohan)["sent"] is True
    clock.advance(minutes=1)
    (confirmation,) = phone.say(rohan, "STOP")
    assert confirmation["body"]["text"] == (
        "Done. You will not get renewal messages from us on WhatsApp. Your policy on DL3CAB1234 still ends on "
        "25 Dec 2026. To start them again, reply START or contact Demo Motors Dwarka (sample dealer)."
    )


# --------------------------------------------------------------------------
# 8. A pay link takes no payment while a person holds the conversation
# --------------------------------------------------------------------------


@pytest.mark.parametrize("how", ["talk_to_person", "call me", "takeover"])  # RR-102: a tap any card allows
def test_the_pay_link_is_on_hold_while_a_person_holds_the_conversation(phone, conn, client, rohan, how) -> None:
    """PRD 4.8: a handoff may be about the record itself, and neither a tap nor the link may carry the owner
    past the person to a payment. Before the fix the page took the payment and a policy was issued on the
    record the owner had just flagged as wrong."""
    phone.drive_to(rohan, "payment_pending")
    link = phone.link(rohan)
    payment = dict(conn.execute("SELECT * FROM payments WHERE renewal_id = ?", (rohan,)).fetchone())
    assert client.get(link).status_code == 200
    clock.advance(minutes=1)
    if how == "takeover":
        assert client.post(f"/api/console/conversations/{rohan}/takeover").json()["handled_by"] == "operator"
    else:
        handed = phone.tap(rohan, how) if how == "talk_to_person" else phone.say(rohan, how)
        assert texts(handed)[-1].endswith(
            "I'll stay quiet until they hand back. The payment link is paused until then; nothing can be charged on it."
        )
    assert row(conn, rohan)["handled_by"] == "operator"
    (paused,) = audit.list(conn, rohan, action="payment_link_paused")
    assert paused["detail"]["payment_id"] == payment["id"] and paused["detail"]["amount"] == payment["amount"]

    page = client.get(link)
    assert page.status_code == 200 and heading(page) == "This payment is on hold"
    assert f"A member of the {PARTNER} team is helping with this renewal, so payment is paused." in page.text
    assert "Nothing was charged." in page.text and "<form" not in page.text and "Pay ₹" not in page.text
    for outcome in ("paid", "failed"):
        pressed = client.post(link + "/submit", data={"outcome": outcome})
        assert pressed.status_code == 409 and heading(pressed) == "This payment is on hold"
    held = row(conn, rohan)
    assert held["state"] == "payment_pending" and audit.list(conn, rohan, action="payment_confirmed") == []
    assert conn.execute("SELECT COUNT(*) FROM policies WHERE renewal_id = ?", (rohan,)).fetchone()[0] == 0
    assert dict(conn.execute("SELECT * FROM payments WHERE id = ?", (payment["id"],)).fetchone())["attempts"] == 0

    # After the hand-back the same link works again.
    assert client.post(f"/api/console/conversations/{rohan}/release").json()["handled_by"] == "assistant"
    assert client.get(link).status_code == 200
    paid = client.post(link + "/submit", data={"outcome": "paid"})
    assert paid.status_code == 200 and heading(paid) == "Payment received" and row(conn, rohan)["state"] == "issued"


def test_a_handoff_with_no_payment_open_keeps_the_standard_message(phone, conn, rohan) -> None:
    phone.drive_to(rohan, "insurer_chosen")
    clock.advance(minutes=1)
    handed = phone.say(rohan, "call me")
    assert texts(handed)[-1].endswith("I'll stay quiet until they hand back.")
    assert audit.list(conn, rohan, action="payment_link_paused") == []
    assert "payment link ruka hua hai" in cards.handoff_message({}, "hinglish", pay_link_paused=True).text


# --------------------------------------------------------------------------
# 9 and 10. The price hold has ended
# --------------------------------------------------------------------------


def test_with_the_hold_over_compare_and_see_all_show_no_old_prices(phone, conn, rohan) -> None:
    phone.drive_to(rohan, "payment_pending")
    payment = dict(conn.execute("SELECT * FROM payments WHERE renewal_id = ?", (rohan,)).fetchone())
    clock.set_fixed(clock.now() + timedelta(days=8))
    expected = (
        f"The payment link for ₹{payment['amount']:,} to SBI General has expired, and that price is no longer held. "
        "To renew at today's prices, please tap Talk to a person."
    )
    for tap_id in ("compare", "see_all", "help_me_choose", "change_cover"):
        (reply,) = phone.tap(rohan, tap_id)
        assert reply["body"]["text"] == expected, tap_id
        assert [button["id"] for button in reply["body"]["buttons"]] == ["talk_to_person"]
        assert "HDFC ERGO" not in reply["body"]["text"] and "rows" not in reply["body"]


def test_compare_still_answers_while_the_link_is_good(phone, rohan) -> None:
    phone.drive_to(rohan, "payment_pending")
    clock.advance(days=1)
    replies = phone.tap(rohan, "compare")  # RR-102: Compare only shows, so it counts from the earlier prices card
    assert texts(replies)[0].startswith("The cover is the same in all 4.")


def test_i_have_paid_with_the_hold_over_does_not_say_to_wait(phone, conn, rohan) -> None:
    phone.drive_to(rohan, "payment_pending")
    payment = dict(conn.execute("SELECT * FROM payments WHERE renewal_id = ?", (rohan,)).fetchone())
    clock.set_fixed(clock.now() + timedelta(days=8))
    (reply,) = phone.say(rohan, "I have paid")
    assert reply["body"]["text"] == (
        "I checked with the payment provider and I do not see a payment on this link. "
        f"The link for ₹{payment['amount']:,} to SBI General has expired, and that price is no longer held. "
        "If money has left your account, or to renew at today's prices, please tap Talk to a person."
    )
    assert [button["id"] for button in reply["body"]["buttons"]] == ["talk_to_person"]
    assert "usually confirms within a few minutes" not in reply["body"]["text"]
    assert row(conn, rohan)["state"] == "payment_pending"
    assert audit.list(conn, rohan, action="typed_claim_ignored")[-1]["detail"] == {"state": "payment_pending", "answered_by": "rules"}


def test_the_expired_pay_page_says_what_the_chat_says(phone, client, rohan) -> None:
    phone.drive_to(rohan, "payment_pending")
    link = phone.link(rohan)
    clock.set_fixed(clock.now() + timedelta(days=8))
    for page in (client.get(link), client.post(link + "/submit", data={"outcome": "paid"})):
        assert page.status_code == 410 and heading(page) == "This payment link has expired"
        assert "The price is no longer held, and nothing was charged." in page.text
        assert "tap Talk to a person in the chat" in page.text
        assert "Ask for a new payment link" not in page.text and "<form" not in page.text


def test_send_me_the_link_again_is_understood_before_and_after_the_hold_ends(phone, conn, rohan) -> None:
    phone.drive_to(rohan, "payment_pending")
    clock.advance(minutes=1)
    (reply,) = phone.say(rohan, "send me the link again")
    assert "is in an earlier message" in reply["body"]["text"] and "tap Confirm and pay on the summary" in reply["body"]["text"]
    (link,) = phone.tap(rohan, "confirm_pay")
    assert link["kind"] == "link_button"  # the tap the reply names does send the link again

    clock.set_fixed(clock.now() + timedelta(days=8))
    for words in ("send me the link again", "please send a new payment link"):
        (reply,) = phone.say(rohan, words)
        assert "has expired, and that price is no longer held" in reply["body"]["text"], words
        assert "is in an earlier message" not in reply["body"]["text"]
    assert row(conn, rohan)["handled_by"] == "assistant"  # understood: never a miss on the way to a handoff


# --------------------------------------------------------------------------
# 11. "Already paid" promises no policy that was never issued
# --------------------------------------------------------------------------


def test_already_paid_after_a_closure_does_not_point_to_a_policy(phone, conn, client, rohan) -> None:
    phone.drive_to(rohan, "payment_pending")
    link = phone.link(rohan)
    payment = dict(conn.execute("SELECT * FROM payments WHERE renewal_id = ?", (rohan,)).fetchone())
    clock.advance(minutes=1)
    close_as_owner(conn, rohan, "not_my_car")
    headers, body = get_provider().build_event(payment, "paid")
    assert client.post("/api/payments/callback", content=body, headers=headers).status_code == 200
    assert conn.execute("SELECT COUNT(*) FROM policies WHERE renewal_id = ?", (rohan,)).fetchone()[0] == 0

    page = client.get(link)
    assert page.status_code == 200 and heading(page) == "Already paid"
    assert "Your policy is in the chat" not in page.text
    assert "No policy has been issued on this payment, because the renewal was closed first." in page.text
    assert f"A member of the {PARTNER} team will contact you about it." in page.text


def test_already_paid_after_an_issued_policy_still_points_to_the_chat(phone, client, rohan) -> None:
    phone.drive_to(rohan, "issued")
    page = client.get(phone.link(rohan))
    assert heading(page) == "Already paid" and "Nothing more to do here. Your policy is in the chat." in page.text


# --------------------------------------------------------------------------
# 12. The confirmation step, in the owner's other words
# --------------------------------------------------------------------------


def test_pay_and_ok_pay_on_the_summary_name_the_button_and_never_hand_off(phone, conn, rohan) -> None:
    """Before the fix "pay" was a miss and "ok pay" handed the conversation to a person; Confirm and pay
    then answered that the buttons were paused."""
    phone.drive_to(rohan, "insurer_chosen")
    for words in ("confirm", "pay", "ok pay", "done", "yes confirm and pay now", "payment kar do", "issue my policy",
                  "send me the payment link", "pay now please"):
        clock.advance(minutes=1)
        (reply,) = phone.say(rohan, words)
        button = '"Confirm aur pay" tap kijiye' if words == "payment kar do" else "tap Confirm and pay on the summary above"
        assert button in reply["body"]["text"], words
    clock.advance(minutes=1)
    replies = phone.say(rohan, "option 2")
    assert "tap Choose next to the insurer you want" in texts(replies)[0] and replies[-1]["kind"] == "list"

    after = row(conn, rohan)
    assert after["state"] == "insurer_chosen" and after["handled_by"] == "assistant"
    assert audit.list(conn, rohan, action="handoff_raised") == []
    assert conn.execute("SELECT COUNT(*) FROM payments WHERE renewal_id = ?", (rohan,)).fetchone()[0] == 0
    clock.advance(minutes=1)
    # RR-102: the list came again after "option 2", so the summary is no longer the last card. Choose again
    # (a Choose row counts from any list, PRD 4.5), then Confirm and pay on the summary.
    rows = [item["id"] for item in replies[-1]["body"]["rows"] if item["id"].endswith("-SBI_GENERAL")]
    phone.tap(rohan, rows[0])
    (link,) = phone.tap(rohan, "confirm_pay")
    assert link["kind"] == "link_button" and row(conn, rohan)["state"] == "payment_pending"


@pytest.mark.parametrize(("words", "expected"), [
    ("pay", "yes"), ("ok pay", "yes"), ("done", "yes"), ("Pay now", "yes"), ("yes confirm and pay now", "yes"),
    ("payment kar do", "yes"), ("send me the link", "yes"), ("ok", "ok"),
    ("I have paid", None), ("pay later", None), ("how do I pay?", None), ("can I pay in EMI", None), ("done with this insurer", None),
])
def test_what_counts_as_a_go_ahead(words, expected) -> None:
    assert simulated.go_ahead(words) == expected


# --------------------------------------------------------------------------
# 13. No reply points to a list that is not sent
# --------------------------------------------------------------------------


@pytest.mark.parametrize("words", ["I'll take SBI General", "choose HDFC", "select SBI General", "show me the prices",
                                   "what is HDFC ERGO's price?", "can I keep my current insurer?", "option 2"])
def test_with_a_payment_link_out_no_reply_points_to_the_list(phone, conn, rohan, words) -> None:
    phone.drive_to(rohan, "payment_pending", "BAJAJ_ALLIANZ")
    clock.advance(minutes=1)
    replies = phone.say(rohan, words)
    said = " ".join(texts(replies))
    assert "list below" not in said and "card below" not in said and "in the list" not in said, said
    assert "didn't follow" not in said and all(item["kind"] != "list" for item in replies)
    assert row(conn, rohan)["state"] == "payment_pending" and row(conn, rohan)["handled_by"] == "assistant"


def test_a_typed_choice_with_a_payment_link_out_says_what_is_open(phone, rohan) -> None:
    phone.drive_to(rohan, "payment_pending", "BAJAJ_ALLIANZ")
    clock.advance(minutes=1)
    first, second = phone.say(rohan, "I'll take SBI General")
    assert first["body"]["text"] == (
        "Choosing is done with a tap on the price card, and that card is closed once a payment link has been sent."
    )
    assert second["body"]["text"].startswith("A payment link for ₹15,102 to Bajaj Allianz is already open.")
    assert [button["id"] for button in second["body"]["buttons"]] == ["talk_to_person"]


def test_a_typed_choice_before_the_payment_step_still_brings_the_list(phone, rohan) -> None:
    phone.drive_to(rohan, "quotes_shown")
    clock.advance(minutes=1)
    replies = phone.say(rohan, "I'll take SBI General")
    assert 'tap "Choose SBI General" in the list below' in texts(replies)[0] and replies[-1]["kind"] == "list"


# --------------------------------------------------------------------------
# 14. A person is asked whenever the owner is told so
# --------------------------------------------------------------------------

LOAN = "My car loan is closed, please remove the bank's name from the policy."


def test_a_reply_that_says_a_person_was_asked_asks_for_one(conn, make_renewal) -> None:
    """The live walkthrough: the model wrote this sentence and did not call request_person. The owner was told a
    person had been asked, nobody was, and the demo's 8:30 step had no conversation to take over."""
    renewal = make_renewal(state="quotes_shown")
    said = ("That is a change to the policy itself, which is outside what I can do in a renewal chat, so I have asked "
            "a person from the team to help with it.")
    reply = ask(conn, renewal, FakeClient(message(text(said))), "please correct the spelling of my name on the policy")
    assert (reply.answered_by, reply.text) == ("model", said)
    assert reply.handoff_reason == agent.REASON_SAID_SO and reply.show_options is False


def test_the_loan_message_reaches_a_person_whatever_the_model_writes(conn, make_renewal, client) -> None:
    """A change to the policy itself is a handoff by rule (PRD 4.8). Through the engine: the model explains,
    calls no tool and promises nothing, and the conversation still lands under Needs a person."""
    from app.engine.conversation import handle_inbound
    from app.models import InboundMessage

    renewal = make_renewal(state="quotes_shown")
    said = "Removing the bank's name is a change to the policy itself, which is outside this renewal chat."
    assistant = ClaudeAssistant(lambda: FakeClient(message(text(said))))
    sent = asyncio.run(handle_inbound(renewal["id"], InboundMessage(kind="text", text=LOAN), assistant=assistant))
    assert [item["body"]["text"] for item in sent][0] == said
    assert sent[-1]["body"]["text"].startswith(f"I've asked a member of the {PARTNER} team to help.")
    after = row(conn, renewal["id"])
    assert after["handled_by"] == "operator" and after["handoff_reason"] == simulated.HANDOFF_BANK
    needs = client.get("/api/console/summary").json()["needs_person"]
    assert [item["renewal_id"] for item in needs] == [renewal["id"]]


def test_an_offer_of_a_person_is_not_a_handoff(conn, make_renewal) -> None:
    renewal = make_renewal(state="quotes_shown")
    said = "I can't pick for you. If you'd like, I can ask a person from the team to talk it through with you."
    reply = ask(conn, renewal, FakeClient(message(text(said))), "hmm, not sure")
    assert reply.answered_by == "model" and reply.handoff_reason is None


@pytest.mark.parametrize(("sentence", "claims"), [
    ("I have asked a person from the team to help with it.", True),
    ("I can't see a claim on your record, so I've asked a person from the team to look into it.", True),
    ("I'll ask a person from the team to look at this.", True),
    ("A person from the team will contact you in this chat.", True),
    ("I've passed this on to the team.", True),
    ("Maine team ke ek person ko bola hai.", True),
    ("If you'd like, I can ask a person from the team to help.", False),
    ("If you want, I'll ask a person to call you.", False),
    ("Would you like me to ask a person from the team?", False),
    ("Chahein toh main team ke ek person ko bula sakti hoon.", False),
    ("Changing the cover type is done by a person.", False),
    ("I'm Ria, an automated assistant, not a person.", False),
])
def test_what_counts_as_saying_a_person_was_asked(sentence, claims) -> None:
    assert agent.says_person_asked(sentence) is claims


# --------------------------------------------------------------------------
# 16. "Which one should I take?" names every cashless option on the card
# --------------------------------------------------------------------------

WHICH = "which one should I take?"
SHORT = ("I can't pick for you. Lowest premium: SBI General, ₹14,948. Cashless at your dealer's workshop: HDFC ERGO. "
         "SBI General is not. The choice is yours.")
FULL = ("I can't pick for you. Lowest premium: SBI General, ₹14,948. Cashless at your dealer's workshop: HDFC ERGO and "
        "Bajaj Allianz. The choice is yours.")


def test_the_turn_context_carries_the_comparison_for_which_one_should_i_take(conn, make_renewal) -> None:
    renewal = make_renewal(state="quotes_shown")
    client = FakeClient(message(text(FULL)))
    reply = ask(conn, renewal, client, WHICH)
    context = turn_context_of(client.requests[0])
    assert "the comparison of the options on the price card" in context
    assert '"insurer_name":"Bajaj Allianz"' in context and '"cashless_at_dealer_workshop":true' in context
    assert [call["name"] for call in reply.tool_calls] == ["compare_quotes"]  # read in code, checked like any tool call
    assert (reply.answered_by, reply.text) == ("model", FULL) and reply.handoff_reason is None
    assert any(source["figure"] == "₹14,948" for source in reply.sources)

    other = FakeClient(message(text("Hello Rohan.")))
    ask(conn, renewal, other, "hello")
    assert "comparison of the options" not in turn_context_of(other.requests[0])


def test_a_reply_that_leaves_out_a_cashless_option_on_the_card_is_sent_back(conn, make_renewal) -> None:
    """Live: "Cashless at your dealer's workshop: HDFC ERGO. SBI General is not.", with Bajaj Allianz third on the card."""
    renewal = make_renewal(state="quotes_shown")
    client = FakeClient(message(text(SHORT)), message(text(FULL)))
    reply = ask(conn, renewal, client, WHICH)
    feedback = client.requests[1]["messages"][-1]
    assert feedback["role"] == "system" and "leaves out an option on the price card" in feedback["content"]
    assert "Bajaj Allianz" in feedback["content"]
    assert (reply.answered_by, reply.text) == ("model", FULL)
    assert audit.list(conn, renewal["id"], action="reply_blocked") == []


def test_two_incomplete_replies_are_replaced_by_the_fixed_one_and_no_person_is_asked(conn, make_renewal) -> None:
    renewal = make_renewal(state="quotes_shown")
    reply = ask(conn, renewal, FakeClient(message(text(SHORT)), message(text(SHORT))), WHICH)
    assert reply.answered_by == "simulated" and reply.handoff_reason is None
    assert "HDFC ERGO and Bajaj Allianz" in reply.text
    (blocked,) = audit.list(conn, renewal["id"], action="reply_blocked")
    assert blocked["detail"]["reason"] == "incomplete" and blocked["detail"]["left_out"] == ["Bajaj Allianz"]
    assert ai.assistant_status()["reason"] == "completeness check"


def test_a_reply_that_names_the_whole_dealer_record_is_complete(calls) -> None:
    comparison = calls[2]["result"]
    assert agent.cashless_left_out(SHORT, comparison) == ["Bajaj Allianz"]
    assert agent.cashless_left_out(FULL, comparison) == []
    every = "Cashless at your dealer's workshop: HDFC ERGO, Bajaj Allianz, Tata AIG, Royal Sundaram and ICICI Lombard."
    assert agent.cashless_left_out(every, comparison) == []
    assert agent.cashless_left_out("SBI General has the lowest premium.", comparison) == []  # says nothing about it


# --------------------------------------------------------------------------
# 17. A question during payment is answered about the chosen quote
# --------------------------------------------------------------------------


def test_once_an_insurer_is_chosen_the_turn_context_names_that_quote(phone, conn, rohan) -> None:
    """Live: with a pay link for ₹14,948 to SBI General open, "is the zero depreciation still included?" was
    answered with HDFC ERGO's total of ₹15,508. The chosen quote is now read in code and stated to the model."""
    phone.drive_to(rohan, "payment_pending")
    renewal = row(conn, rohan)
    said = "Yes, zero depreciation is still included in your SBI General quote of ₹14,948, at ₹2,250 before GST."
    client = FakeClient(message(text(said)))
    reply = ask(conn, renewal, client, "Can I pay this in EMI, and is the zero depreciation still included?")

    context = turn_context_of(client.requests[0])
    assert "The owner has chosen SBI General." in context and "not about the current insurer's quote" in context
    assert '"premium":14948' in context and '"zero_dep":2250' in context and "The payment link for that quote is open." in context
    assert reply.tool_calls[0]["name"] == "get_status"
    chosen = reply.tool_calls[0]["result"]["chosen"]
    assert chosen["insurer_name"] == "SBI General" and chosen["addons"] == ["zero_dep", "roadside_assistance"]
    assert chosen["breakdown"]["total"] == 14948 and reply.tool_calls[0]["result"]["payment"]["link_expired"] is False
    assert (reply.answered_by, reply.text) == ("model", said)  # the chosen quote's figures are in the ledger

    clock.set_fixed(clock.now() + timedelta(days=8))
    late = FakeClient(message(text("The price is no longer held.")))
    ask(conn, row(conn, rohan), late, "can I still pay?")
    assert "has expired: the price is no longer held" in turn_context_of(late.requests[0])


def test_the_prompt_says_what_this_means_once_an_insurer_is_chosen() -> None:
    assert '"this", "it", "the premium" and "my policy" in the owner\'s message mean the chosen quote' in prompt.SYSTEM_PROMPT
    assert "Never write that a person has been asked" in prompt.SYSTEM_PROMPT
    assert "they reply STOP at any time" in prompt.SYSTEM_PROMPT and "The owner does these with the buttons" in prompt.SYSTEM_PROMPT
    assert prompt.turn_context(TurnContext(renewal_id=1, text="hi", state="quotes_shown", now=clock.now())).count("\n") == 3


# --------------------------------------------------------------------------
# 15. The detail panel does not cover the funnel and the Integration tab
# --------------------------------------------------------------------------


def test_moving_to_another_tab_closes_the_detail_panel_and_the_script_says_when_to_close_it() -> None:
    source = (ROOT / "web" / "js" / "console.js").read_text(encoding="utf-8")
    handler = source[source.index("for (const tab of el.tabs)"):source.index("window.setInterval(tickClock")]
    assert "closeDetail();" in handler and "selectTab(tab.dataset.tab);" in handler
    script = (ROOT / "docs" / "demo-script.md").read_text(encoding="utf-8")
    (pay_row,) = [line for line in script.splitlines() if line.startswith("| 6:30 |")]
    assert "press **Close** on Rohan's panel" in pay_row and pay_row.index("**Close**") < pay_row.index("funnel")


def test_a_link_token_that_looks_like_a_field_name_is_not_an_internal_name() -> None:
    from app.ai.grounding import find_internal_names
    link = "https://example.com/policies/3/pdf?t=ab12ek3_i3xyz&sig=q_w9"
    assert find_internal_names(f"Here is the document: {link}") == []
    assert find_internal_names(f"See ({link}).") == []
    status = _issued_status(3)
    book = build_ledger([status], today=clock.now())
    real = status["result"]["policy"]["document_link"]
    assert verify(f"Here is the document: {real}", book, language="en").banned == []


def test_a_bare_internal_name_outside_a_link_is_still_caught() -> None:
    from app.ai.grounding import find_internal_names
    text = "The difference_vs_current is shown at https://example.com/a?t=ek3_i3 for you."
    assert find_internal_names(text) == ["difference_vs_current"]


def close_as_owner(conn: Any, renewal_id: int, reason: str) -> None:
    """Close the renewal through the engine's building block, as an owner's closure tap does. Since RR-102 a
    closure tap from an older card no longer acts while a payment link is open (no card offers one then), but
    a closure that still happens must cancel the link all the same."""
    from app import db
    from app.engine import conversation

    with db.transaction(conn):
        assert conversation.close_renewal(conn, renewal_id, reason, "owner")
