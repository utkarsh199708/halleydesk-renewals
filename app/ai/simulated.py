"""The rule-based assistant (PRD 11.6 'Simulated assistant', FR-22, FR-24).

Used when there is no key, when ``RENEWALS_LLM=simulated``, when a Claude call fails before
anything was sent, and always by the seeder. It reads the owner's message with keyword and
pattern intents, calls the same ToolBox the model uses, and writes the reply from the templates
in ``app.ai.render`` using only tool-result values. Every reply is checked with
``app.ai.figures.match`` and carries its sources.

It never chooses, confirms or pays: naming an insurer brings the standard price card back
(``show_options``), and a claim the record does not show, a change to the policy or a second
failure to understand ask for a person (``handoff_reason``). It does not call
``app.ai.record_outcome``; the caller that decides between assistants does.
"""

from __future__ import annotations

import re
from typing import Any, Callable

from app import db
from app.ai import figures, kb, render
from app.ai.tools import ToolBox, find_insurers
from app.config import get_settings
from app.engine import consent
from app.models import AssistantReply, TurnContext

HANDOFF_ASKED = "owner asked for a person"
HANDOFF_CLAIM = "owner mentions a claim the record does not show"
HANDOFF_BANK = "policy change: remove the bank's name (endorsement)"
HANDOFF_IDV = "policy change: a different insured value"
HANDOFF_CHANGE = "policy change outside renewal"
HANDOFF_NOT_UNDERSTOOD = "the assistant did not understand twice in a row"


def _rx(*patterns: str) -> re.Pattern[str]:
    return re.compile("|".join(f"(?:{p})" for p in patterns), re.I)


# A request for a person is matched by ``app.engine.consent.wants_person``, the same check the engine
# runs first. These are softer forms only this assistant reads. A question that merely mentions a
# person ("Are you a real person?") is answered, not handed off.
PERSON = _rx(r"\b(talk|speak|chat)\s+(to|with)\s+(the\s+|your\s+)?team\b", r"\bbaat\s+karni\b", r"\bbaat\s+karwa",
             r"\bcall\s+(karo|kijiye|karwao)\b")
SCAM = _rx(r"\bscam\b", r"\bfraud\b", r"\bfake\b", r"\bwho\s+are\s+you\b", r"\bwho\s+is\s+this\b", r"\bare\s+you\s+(a\s+|an\s+)?"
           r"(bot|robot|human|real|person|genuine|machine|computer|ai|automated)\b", r"\bgenuine\b", r"\blegit",
           r"\b(talking|speaking|chatting)\s+(to|with)\s+(a\s+|an\s+)?(bot|robot|machine|computer|ai|human|person|real)\b",
           r"\bis\s+this\s+(a\s+|an\s+)?(bot|robot|machine|ai|automated|real)\b", r"\b(bot|robot|machine)\s+or\s+",
           r"\bkaun\s+(ho|hai|hain)\b", r"\baap\s+kaun\b", r"\bdhokha\b", r"\bcan\s+i\s+trust\b",
           r"\b(insaan|bot|robot|machine)\s+(ho|hai|hain)\b")
NEED_AGENT = _rx(r"\b(do|should|must|will|would)\s+(i|we)\s+(really\s+)?(need|have\s+to)\b[^.?!]*"
                 r"\b(agent|dealer|branch|office|showroom|person|someone|visit|come|go)\b")
COMMISSION = _rx(r"\bcommission\b", r"\bbrokerage\b")
ALL_INSURERS = _rx(r"\ball\b[^.?!]*\b(insurers?|companies|options|prices|quotes)\b", r"\b(every|each)\s+(insurer|company|option)\b",
                   r"\b(full|whole|complete|entire)\s+(list|panel)\b", r"\b(sab|sabhi|saare|saari)\b")

# A bare go-ahead: "yes", "confirm", "ok go ahead", "haan kar do". Typed words never choose, confirm
# or pay, so the answer says which button does it at this step. It is understood, not a miss.
_GO_AHEAD_PHRASES = ("go ahead", "do it", "book it", "pay now", "kar do", "kar dijiye", "theek hai", "thik hai",
                     "aage badho", "aage badhiye", "let s do it", "lets do it", "let s go", "lets go", "confirm and pay")
_GO_AHEAD_WORDS = {"yes", "yeah", "yep", "yup", "ya", "sure", "alright", "confirm", "confirmed", "proceed", "haan",
                   "haanji", "han", "ji", "bilkul", "zaroor"}
_OK_WORDS = {"ok", "okay", "k", "fine", "great", "cool", "good"}
_GO_AHEAD_FILLER = {"please", "pls", "plz", "it", "this", "that", "i", "now", "then", "ria", "karo", "kijiye", "hai"}


def go_ahead(text: str | None) -> str | None:
    """``"yes"`` for a clear go-ahead, ``"ok"`` for a bare "ok", None for anything else."""
    plain = consent.normalise(text)
    for phrase in _GO_AHEAD_PHRASES:
        plain = re.sub(rf"\b{phrase}\b", " yes ", plain)
    words = plain.split()
    if not words or len(words) > 6 or not all(w in _GO_AHEAD_WORDS | _OK_WORDS | _GO_AHEAD_FILLER for w in words):
        return None
    if any(word in _GO_AHEAD_WORDS for word in words):
        return "yes"
    return "ok" if any(word in _OK_WORDS for word in words) else None
BANK = _rx(r"\bbank('s)?\s+name\b", r"\bloan\b.*\b(closed|close|paid|over|band|khatam)\b", r"\bhypothecation\b",
           r"\bfinancier\b", r"\bnoc\b", r"\bbank\s+ka\s+naam\b", r"\b(remove|delete|hata\w*)\b.*\bbank\b")
IDV_CHANGE = _rx(r"\b(higher|increase|more|raise|bigger|change|lower|reduce|decrease|less|different|badha\w*|kam)\b[^.?!]*"
                 r"\b(insured\s+value|idv|sum\s+insured)\b",
                 r"\b(insured\s+value|idv|sum\s+insured)\b[^.?!]*\b(higher|increase|raise|bigger|change|lower|reduce|"
                 r"decrease|different|badha\w*|kam\s+kar\w*)\b")
OTHER_CHANGE = _rx(r"\bendorsement\b", r"\bchange\s+(my\s+|the\s+)?(address|name|owner|ownership|nominee|registration|"
                   r"engine|chassis|colou?r)\b", r"\btransfer\b.*\b(policy|ownership)\b", r"\badd\s+(a\s+)?(cng|lpg|"
                   r"accessor\w*)\b", r"\brefund\b", r"\bcancel\s+(my\s+|the\s+)?policy\b")
CLAIM_PAST = _rx(r"\b(i|we)\s+(had|have\s+had|made|filed|raised|lodged|took|claimed|got)\s+(a\s+|one\s+|an\s+)?"
                 r"(insurance\s+)?claim", r"\bclaim\s+(last|this|in)\s+(month|year|week)\b",
                 r"\bthere\s+was\s+a\s+claim\b", r"\b(had|was\s+in|met\s+with)\s+an?\s+accident\b",
                 r"\bclaim\s+(hua|ho\s+gaya|liya|kiya|uthaya)\b", r"\bmaine\s+claim\b", r"\baccident\s+hua\b")
PRICE_CHANGE = _rx(r"\bwhy\b[^?]*\b(costlier|expensive|more|higher|increase\w*|so\s+much|gone\s+up|went\s+up|high)\b",
                   r"\b(costlier|more\s+expensive|higher)\s+than\s+last\s+year\b", r"\blast\s+year\b",
                   r"\bprice\s+(went|has\s+gone|is)\s+up\b", r"\bpremium\s+(increase|hike|went\s+up|has\s+gone\s+up)\b",
                   r"\b(kyun|kyon|kyu)\b[^?]*\b(zyada|jyada|mehenga|mehnga|badh)\w*", r"\bitna\s+(zyada|jyada|mehenga)\b",
                   r"\bpichhle\s+saal\b", r"\bmehenga\b")
WHICH = _rx(r"\bwhich\s+(one|insurer|policy|option|company)?\s*(should|shall|do|would|to)\b",
            r"\bwhat\s+(would|do)\s+you\s+(suggest|recommend|advise)\b", r"\bshould\s+i\s+(take|go|choose|pick|buy|select)\b",
            r"\bwhich\s+is\s+better\b", r"\bkaun\s*sa\s+(lu|loon|lena|le|lein)\b",
            r"\bkya\s+lena\s+chahiye\b", r"\bkaunsa\s+(lu|loon|lena|le|lein|accha|acha|sahi)\b", r"\bkonsa\s+(lu|lena|le)\b",
            r"\bhelp\s+me\s+(choose|decide|pick)\b")
WHICH_LOOSE = _rx(r"\b(recommend|suggest|advise)\b", r"\bbest\b")
RENEWAL_WORD = _rx(r"\b(insurer|insurers|insurance|policy|option|options|plan|cover|company|premium|price|renew\w*|quote|"
                   r"quotes|one|ones)\b")
DEALER_LESS = _rx(r"\b(dealer|website|site|online|agent|friend|someone)\b[^.?!]*\b(quoted|quote|offered|showing|shows|"
                  r"gave|giving|cheaper|less|lower)\b[^.?!]*\b(less|lower|cheaper|kam)\b",
                  r"\bgot\s+a\s+(cheaper|lower|better)\s+(quote|price|offer)\b")
CHEAPEST = _rx(r"\bcheapest\b", r"\blowest\b", r"\bleast\s+expensive\b", r"\bsabse\s+(sasta|sasti|kam)\b",
               r"\bminimum\s+(price|premium)\b", r"\bcheaper\s+option\b")
COMPARE = _rx(r"\bcompare\b", r"\bvs\.?\b", r"\bversus\b", r"\bdifference\b", r"\bcheaper\b", r"\bcostlier\b",
              r"\bexpensive\b", r"\blose\b", r"\bfarak\b", r"\bfark\b", r"\bbetter\b", r"\bor\b")
CHOOSE_TEXT = _rx(r"\b(i('ll| will)?|let'?s)\s+(take|choose|go\s+with|select|buy|book|pick)\b", r"\bi\s+(want|choose|pick)\b",
                  r"\b(chahiye|lunga|lungi|le\s+lo|chunta|chunti)\b", r"\bbook\s+it\b", r"\bconfirm\b")
KEEP_CURRENT = _rx(r"\b(keep|stay|continue|renew)\b[^.?!]*\b(current|existing|same|present|my)\b[^.?!]*\b(insurer|"
                   r"company|policy|one)\b", r"\bstay\s+with\b", r"\bsame\s+insurer\b", r"\bwahi\s+(insurer|company)\b",
                   r"\bcurrent\s+insurer\b")
THIRD_PARTY = _rx(r"\bthird[\s-]*party\b", r"\btp\s+only\b", r"\bonly\s+tp\b")
DISCOUNT = _rx(r"\bdiscount\b", r"\bnegotiat\w*", r"\b(reduce|lower|bring\s+down)\s+(the\s+)?(price|premium|cost)\b",
               r"\b(better|lower|cheaper|best|special)\s+(price|rate|deal|offer|premium)\b", r"\bconcession\b",
               r"\bkuch\s+kam\b", r"\bprice\s+kam\b",
               r"\bkam\s+(karo|kar\s+do|kijiye|kar\s+sakte)\b", r"\bcoupon\b", r"\bcashback\b", r"\bany\s+offer\b",
               r"\bcan\s+you\s+do\s+(it\s+)?(cheaper|less)\b")
OPTIONS = _rx(r"\b(show|see|send|give|share|list)\b[^.?!]*\b(price|prices|options|quotes?|insurers|premium|all)\b",
              r"\b(price|prices|quotes?|options)\s+(please|pls|batao|dikhao|bhejo)\b", r"\bhow\s+much\b",
              r"\bkitna\b", r"\b(options|prices|insurers?|companies)\s+dikha", r"\ball\s+insurers\b",
              r"\b(every|each)\s+insurer\b",
              r"\brenew\s+(my\s+)?(policy|insurance)\b",
              r"\bwhat\s+(is|are)\s+(the\s+)?(price|prices|premium|quotes?)\b", r"\bpremium\s+kya\b")
STATUS = _rx(r"\b(i\s+have|i've|i)\s+(already\s+|just\s+)?paid\b", r"\bpaid\s+(already|now|yesterday|today|it|online)\b",
             r"\balready\s+paid\b", r"\bpaise\s+(bhej|kat)\w*", r"\bpayment\s+(done|status|ho\s+gaya|kar\s+diy?)",
             r"\bpolicy\s+(status|issued|kab)\b", r"\bwhere\s+is\s+my\s+policy\b", r"\bstatus\b", r"\bpay\s+kar\s+(diy|chuk)")
LAPSE = _rx(r"\b(expire|expires|expired|expiry|lapse|lapses|lapsed)\b", r"\b(do\s+not|don'?t|not|never)\s+renew\b",
            r"\brenew\s+(late|later|after)\b", r"\b(expire|lapse|khatam)\s+ho\b", r"\brenew\s+na\s+kar")
ZERO_DEP = _rx(r"\bzero[\s-]*dep\w*", r"\bnil[\s-]*dep\w*", r"\bbumper\s+to\s+bumper\b")
WITHOUT = _rx(r"\b(without|remove|drop|skip|minus|exclude|bina|hata\w*|nikal\w*|chhod\w*)\b", r"\bdon'?t\s+(want|need)\b",
              r"\bnahi\s+chahiye\b")
TERM_CUE = _rx(r"\bwhy\b", r"\b(kyun|kyon|kyu)\b", r"\bwhat\s+(is|are|'s|does)\b", r"\bwhat's\b", r"\bmeaning\b", r"\bmean(s)?\b", r"\bexplain\b",
               r"\bkya\s+(hai|hota|hoti|hote|matlab)\b", r"\bmatlab\b", r"\bsamjha\w*\b", r"\btell\s+me\s+about\b",
               r"\bdefine\b")
GREETING = _rx(r"^\s*(hi+|hello+|hey+|hii+|namaste|namaskar|good\s+(morning|afternoon|evening)|hola|yo)\b[\s!.,]*"
               r"(ria|there|ji)?[\s!.,]*$")
THANKS = _rx(r"\b(thanks|thank\s+you|thx|ty|shukriya|dhanyavad|dhanyawad)\b", r"^\s*(ok|okay|great|cool|fine)[\s!.,]*$")
OUT_OF_SCOPE = _rx(r"\bweather\b", r"\bcricket\b", r"\bhealth\s+insurance\b", r"\blife\s+insurance\b",
                   r"\btravel\s+insurance\b", r"\bjoke\b", r"\brecipe\b", r"\bstock", r"\bmovie\b", r"\bnews\b",
                   r"\bpolitic", r"\bflight\b", r"\bhome\s+loan\b", r"\bpersonal\s+loan\b", r"\bcredit\s+card\b",
                   r"\bbike\b", r"\bscooter\b", r"\bnew\s+car\b", r"\bservice\s+(booking|appointment)\b",
                   r"\brestaurant\b", r"\bfood\b", r"\bhotel\b", r"\btrain\b", r"\bticket\b", r"\bsong\b",
                   r"\bmusic\b", r"\bfootball\b", r"\bshopping\b", r"\bpetrol\s+price\b")


def _last_assistant_text(conn: Any, renewal_id: int) -> str | None:
    """The text of the assistant's last stored reply in this conversation, or None when there is none."""
    row = conn.execute(
        "SELECT body FROM messages WHERE renewal_id = ? AND direction = 'out' AND answered_by IN ('model', 'simulated') "
        "ORDER BY id DESC LIMIT 1", (renewal_id,),
    ).fetchone()
    if row is None:
        return None
    body = db.from_json(row["body"], {}) or {}
    return str(body.get("text", ""))


class SimulatedAssistant:
    """Implements ``app.interfaces.Assistant`` with rules, the ToolBox and templates."""

    answered_by = "simulated"

    def __init__(self) -> None:
        self._misses: dict[int, int] = {}  # consecutive 'did not understand' replies, per renewal

    async def reply(self, ctx: TurnContext) -> AssistantReply:
        """One reply to one owner message."""
        own = ctx.conn is None
        conn = db.connect() if own else ctx.conn
        try:
            return self._reply(conn, ctx)
        finally:
            if own:
                conn.close()

    # ------------------------------------------------------------------ the turn

    def _reply(self, conn: Any, ctx: TurnContext) -> AssistantReply:
        language = "hinglish" if ctx.language == "hinglish" else "en"
        tools = ToolBox(conn, ctx.renewal_id, language=language, actor="simulated_assistant")
        partner = get_settings().partner_name
        renewal = tools.call("get_renewal")
        if "error" in renewal:
            text = render.safe_fallback(language)
            return AssistantReply(text=text, language=language, answered_by="simulated", tool_calls=tools.calls)

        text = self._answer(ctx, conn, tools, renewal, partner, language)
        ledger = figures.Ledger(tools.calls)
        checked = figures.match(text, ledger)
        if checked.unsupported:  # a template bug must never put an unsupported figure in front of the owner
            text = render.safe_fallback(language)
            checked = figures.match(text, ledger)
        return AssistantReply(
            text=text,
            language=language,
            answered_by="simulated",
            tool_calls=tools.calls,
            sources=checked.sources,
            show_options=tools.options_requested,
            handoff_reason=tools.person_reason,
        )

    def _answer(self, ctx: TurnContext, conn: Any, tools: ToolBox, renewal: dict[str, Any], partner: str,
                language: str) -> str:
        """Pick the intent, call the tools it needs and write the reply."""
        text = " ".join((ctx.text or "").split())
        named = find_insurers(text)
        term_key = kb.resolve(text) if TERM_CUE.search(text) else None

        def handoff(reason: str) -> None:
            tools.call("request_person", {"reason": reason})

        def understood(reply: str) -> str:
            self._misses.pop(ctx.renewal_id, None)
            return reply

        # People and safety first: they never wait behind a price answer.
        if consent.wants_person(text) or PERSON.search(text):
            handoff(HANDOFF_ASKED)
            return understood(render.person(partner, language))
        if BANK.search(text):
            handoff(HANDOFF_BANK)
            return understood(render.policy_change("bank_name", partner, language))
        if IDV_CHANGE.search(text):
            handoff(HANDOFF_IDV)
            return understood(render.policy_change("insured_value", partner, language))
        if OTHER_CHANGE.search(text):
            handoff(HANDOFF_CHANGE)
            return understood(render.policy_change("other", partner, language))
        if CLAIM_PAST.search(text):
            if renewal["claims_in_term"] > 0:
                change = tools.call("explain_price_change")
                return understood(render.claim_on_record(renewal, change, language))
            handoff(HANDOFF_CLAIM)
            return understood(render.claim_not_on_record(partner, language))
        if SCAM.search(text):
            return understood(render.who_are_you(renewal, partner, language))

        if NEED_AGENT.search(text):
            return understood(render.no_agent_needed(partner, language))
        if COMMISSION.search(text):
            return understood(render.commission(language))

        said = go_ahead(text)
        if said == "yes" or (said == "ok" and ctx.state == "insurer_chosen"):
            reply = self._go_ahead(ctx.state, tools, language)
            if reply is not None:
                return understood(reply)

        if OUT_OF_SCOPE.search(text) and not named and kb.resolve(text) is None:
            return understood(render.out_of_scope(renewal, partner, language))

        reply = self._price_answer(text, named, renewal, tools, partner, language)
        if reply is not None:
            if term_key and not reply.startswith(kb.explain(term_key, language).get("text") or "\0"):
                note = tools.call("explain_term", {"term": term_key})
                reply = reply + "\n" + render.term(note, language)
            return understood(reply)

        if term_key:
            note = tools.call("explain_term", {"term": term_key})
            return understood(render.term(note, language))
        if STATUS.search(text):
            return understood(render.status(tools.call("get_status"), language))
        if LAPSE.search(text):
            return understood(render.term(tools.call("explain_term", {"term": "lapse"}), language))
        if OUT_OF_SCOPE.search(text):
            return understood(render.out_of_scope(renewal, partner, language))
        if THANKS.search(text):
            return understood(render.thanks(renewal, language))
        if GREETING.search(text):
            return understood(render.greeting(renewal, partner, language))
        last = _last_assistant_text(conn, ctx.renewal_id)
        misses = self._misses.get(ctx.renewal_id, 0)
        second = (last in render.NOT_UNDERSTOOD.values()) if last is not None else misses >= 1
        if second:
            self._misses.pop(ctx.renewal_id, None)
            handoff(HANDOFF_NOT_UNDERSTOOD)
            return render.not_understood_twice(partner, language)
        self._misses[ctx.renewal_id] = misses + 1
        return render.not_understood(language)

    def _price_answer(self, text: str, named: list[str], renewal: dict[str, Any], tools: ToolBox, partner: str,
                      language: str) -> str | None:
        """Answers about prices, insurers and the price change; None when the message is about none of these."""
        call: Callable[..., dict[str, Any]] = tools.call
        current_code = renewal["current_insurer"]["code"]

        if named and CHOOSE_TEXT.search(text) and not WHICH.search(text):
            facts = call("compare_quotes", {"insurers": named[:1]})
            call("show_options")
            option = (facts.get("options") or [None])[0]
            name = option["insurer_name"] if option else facts.get("not_answered", ["that insurer"])[0]
            return render.choose_by_tap(name, language)
        if KEEP_CURRENT.search(text) or (named == [current_code] and re.search(r"\b(keep|stay|continue)\b", text, re.I)):
            facts = call("compare_quotes", {"insurers": [current_code]})
            facts_all = call("compare_quotes")
            call("show_options")
            return render.keep_current({**facts_all, "options": facts["options"] or facts_all["options"]}, language)
        if ZERO_DEP.search(text) and WITHOUT.search(text):
            return self._without_zero_dep(call, language)
        if DISCOUNT.search(text):
            return self._discount(call, language)
        if WHICH.search(text) or (WHICH_LOOSE.search(text) and (RENEWAL_WORD.search(text) or len(text.split()) <= 4)):
            return render.help_choose(call("compare_quotes"), partner, language)
        if named and (COMPARE.search(text) or len(named) >= 2):
            wanted = named if len(named) >= 2 else named + ([current_code] if named[0] != current_code else [])
            facts = call("compare_quotes", {"insurers": wanted})
            call("show_options")
            return render.compare_options(facts, language)
        if PRICE_CHANGE.search(text):
            return render.price_change(call("explain_price_change"), renewal, language)
        if DEALER_LESS.search(text):
            return render.dealer_quoted_less(call("compare_quotes"), partner, language)
        if THIRD_PARTY.search(text) and not TERM_CUE.search(text):
            return render.third_party(call("get_quotes", {"cover_type": "third_party"}), current_code, partner, language)
        if CHEAPEST.search(text):
            return render.cheapest(call("compare_quotes"), language)
        if named:
            facts = call("compare_quotes", {"insurers": named})
            call("show_options")
            if len(facts.get("options", [])) == 1:
                return render.insurer_price(facts, facts["options"][0]["insurer_code"], language)
            return render.compare_options(facts, language)
        if OPTIONS.search(text):
            quotes = call("get_quotes")
            call("show_options")
            return render.options(quotes, language, asked_for_all=bool(ALL_INSURERS.search(text)))
        if COMPARE.search(text) and re.search(r"\b(compare|difference|farak|fark)\b", text, re.I):
            facts = call("compare_quotes")
            call("show_options")
            return render.compare_options(facts, language)
        return None

    @staticmethod
    def _go_ahead(state: str, tools: ToolBox, language: str) -> str | None:
        """The answer to a bare "yes" or "confirm": which tap does it at this step. Nothing is chosen or confirmed."""
        if state == "insurer_chosen":
            return render.confirm_by_tap(tools.call("get_status"), language)
        if state == "payment_pending":
            return render.pay_on_link(tools.call("get_status"), language)
        if state == "quotes_shown":
            tools.call("show_options")
            return render.choose_from_list(language)
        if state in ("due", "reminded", "engaged"):
            quotes = tools.call("get_quotes")
            tools.call("show_options")
            return render.options(quotes, language)
        return None

    @staticmethod
    def _with_and_without_zero_dep(call: Callable[..., dict[str, Any]]) -> tuple[dict[str, Any], dict[str, Any] | None]:
        """Today's quotes, and the same quotes without zero depreciation (None when the cover has none)."""
        with_quotes = call("get_quotes")
        without = None
        if "zero_dep" in with_quotes.get("addons", []):
            without = call("get_quotes", {"addons": [a for a in with_quotes["addons"] if a != "zero_dep"]})
        return with_quotes, without

    def _discount(self, call: Callable[..., dict[str, Any]], language: str) -> str:
        with_quotes, without = self._with_and_without_zero_dep(call)
        return render.discount(with_quotes, without, call("compare_quotes"), language)

    def _without_zero_dep(self, call: Callable[..., dict[str, Any]], language: str) -> str:
        with_quotes, without = self._with_and_without_zero_dep(call)
        return render.without_zero_dep(with_quotes, without, call("compare_quotes"), language)
