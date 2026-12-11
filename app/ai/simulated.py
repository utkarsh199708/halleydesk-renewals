"""The rule-based assistant (PRD 11.6 'Simulated assistant', FR-22, FR-24).

Used when there is no key, when ``RENEWALS_LLM=simulated``, when a Claude call fails before
anything was sent, and always by the seeder. It reads the owner's message with keyword and
pattern intents, calls the same ToolBox the model uses, and writes the reply from the templates
in ``app.ai.render`` using only tool-result values. The templates state every figure by reference
to its tool field, the same format the model is taught (``app.ai.claims``): code fills the values
in, and the whole reply goes through ``app.ai.grounding.verify``, which checks what each figure is
said to be against the field it came from. Every reply carries its sources.

It never chooses, confirms or pays: naming an insurer brings the standard price card back
(``show_options``), and a claim the record does not show, a change to the policy or a second
failure to understand ask for a person (``handoff_reason``). A question that only mentions the
loan, the bank's name or a change to the policy asks for nothing, so nothing is handed over on
it: the reply says that a person can answer it and how to ask for one. It does not call
``app.ai.record_outcome``; the caller that decides between assistants does.

Some questions are never a miss, at any step of the journey: a go-ahead ("yes", "pay"), how the
payment is made ("how do I pay?", "pay kaise karu") and a question about stopping the messages.
Each is answered with what the owner can tap next, and nothing is chosen, created, paused or
stopped by the answer. A pay question that names an insurer ("how do I pay for Tata AIG?") gets
the same answer and, like any message that names an insurer, that insurer's price and the price
card with its Choose row.

The engine answers some messages itself, before any assistant is asked, so this one has no reply
for them: an instruction to stop, clear or unclear, START, and a wish for a break from the
messages ("not today", "stop for a few days"; ``app.engine.cards.break_reply``).

The count of misses is kept in memory per renewal id. A demo reset reuses the ids, so the seeder
drops both rule-based assistants (``app.ai.forget_conversations``).

A reply never points to something that is not there. While a payment link is out, or after the
policy is issued, the price card and its list are closed, so the replies that would say "in the
list below" say what is open instead (``render.list_closed``, ``render.status``).
"""

from __future__ import annotations

import re
from typing import Any, Callable

import logging

from app import db
from app.ai import claims, grounding, kb, render, render_direct
from app.ai.tools import ToolBox, find_insurers
from app.config import get_settings
from app.engine import consent
from app.models import AssistantReply, TurnContext

log = logging.getLogger("renewals.assistant")

HANDOFF_ASKED = "owner asked for a person"
HANDOFF_CLAIM = "owner mentions a claim the record does not show"
HANDOFF_BANK = "policy change: remove the bank's name (endorsement)"
HANDOFF_LOAN = "policy change: the loan or the bank's name on the policy"
HANDOFF_IDV = "policy change: a different insured value"
HANDOFF_CHANGE = "policy change outside renewal"
HANDOFF_MENTION = "question outside renewal: it mentions the loan, the bank's name or a change to the policy"
HANDOFF_NOT_UNDERSTOOD = "the assistant did not understand twice in a row"


def _rx(*patterns: str) -> re.Pattern[str]:
    return re.compile("|".join(f"(?:{p})" for p in patterns), re.I)


# The words that may stand between "get / have" (or "don't want ...") and the participle of the change ("get THE BANK'S NAME
# removed", "have MY ADDRESS changed"): plain words. A clause joiner ends the stretch ("I don't want it so get it removed") and so
# does a word that makes a clause of its own ("have a look WHETHER the name WAS changed", "get back to me ONCE it's removed").
_JOINERS = r"so|and|then|please|pls|plz|kindly|but|get|have|if|whether|when|once|because|since|while|therefore|hence"
_FINITE = r"is|was|are|were|be|been|being|gets?|got|can|could|will|would|has|had|does|did|it['’]s|that|as"
_W_JOIN = rf"(?!(?:{_JOINERS})\b)[\w'’]+"
_W_PLAIN = rf"(?!(?:{_JOINERS}|{_FINITE})\b)[\w'’]+"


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
                     "aage badho", "aage badhiye", "let s do it", "lets do it", "let s go", "lets go", "confirm and pay",
                     # the same at the confirmation step, in the owner's other everyday words (review of 26 Nov 2026)
                     "send me the payment link", "send me the link", "send the payment link", "send the link",
                     "send payment link", "send link", "payment link bhejo", "link bhejo", "link bhej do", "link bhej dijiye",
                     "issue my policy", "issue the policy", "issue policy", "policy issue kar do", "make the payment",
                     "make payment", "proceed to pay", "proceed to payment", "i want to pay", "ready to pay")
_GO_AHEAD_WORDS = {"yes", "yeah", "yep", "yup", "ya", "sure", "alright", "confirm", "confirmed", "proceed", "haan",
                   "haanji", "han", "ji", "bilkul", "zaroor", "pay", "done"}
_OK_WORDS = {"ok", "okay", "k", "fine", "great", "cool", "good"}
_GO_AHEAD_FILLER = {"please", "pls", "plz", "it", "this", "that", "i", "now", "then", "ria", "karo", "kijiye", "hai",
                    "and", "payment", "the", "my", "me", "again"}


def go_ahead(text: str | None) -> str | None:
    """``"yes"`` for a clear go-ahead, ``"ok"`` for a bare "ok", None for anything else."""
    plain = consent.normalise(text)
    for phrase in sorted(_GO_AHEAD_PHRASES, key=len, reverse=True):
        plain = re.sub(rf"\b{phrase}\b", " yes ", plain)
    words = plain.split()
    if not words or len(words) > 8 or not all(w in _GO_AHEAD_WORDS | _OK_WORDS | _GO_AHEAD_FILLER for w in words):
        return None
    if any(word in _GO_AHEAD_WORDS for word in words):
        return "yes"
    return "ok" if any(word in _OK_WORDS for word in words) else None
# A change done to something, as a participle: "get the bank's name REMOVED", "have my address CHANGED"
_PARTICIPLE = r"(?:removed|deleted|taken\s+off|changed|updated|corrected|cancell?ed|transferred|dropped|fixed|modified|endorsed|amended)"
# "I don't want the bank's name on my policy anymore", "I don't want the bank there anymore": a wish to be rid of it. With a participle
# after the bank ("... removed / taken off / changed") the owner says to KEEP it, however the sentence goes on.
_DONT_WANT_BANK = (r"\b(?:i|we)\s+(?:(?:really|just|actually)\s+)?(?:do\s*n[o']?t|don['’]?t|dont)\s+(?:really\s+)?want\s+"
                   r"(?:the\s+|my\s+|our\s+)?(?:bank|hypothecation|financier|lender)(?:['’]s)?(?:\s+name)?\s+"
                   r"(?:on|in|from|anymore|any\s+more|now|there)\b"
                   r"(?![^.?!]*\b(?:remov\w+|delet\w+|chang\w+|updat\w+|taken|dropp?ed|cancel\w*|corrected|modif\w+|endors\w+|"
                   r"amend\w*|transferred|touched)\b)")
BANK = _rx(r"\bbank('s)?\s+name\b", r"\bloan\b.*\b(closed|close|paid|over|band|khatam)\b", r"\bhypothecation\b",
           r"\bfinancier\b", r"\bnoc\b", r"\bbank\s+ka\s+naam\b", r"\b(remove|delete|hata\w*)\b.*\bbank\b",
           # "Take the bank off my policy", "Take off the bank", "I don't want the bank there anymore" (gate round 4)
           r"\btake\b[^.?!]*\b(bank|financier|hypothecation|lender)\b[^.?!]*\boff\b", r"\btake\s+off\b[^.?!]*\b(bank|financier)\b",
           _DONT_WANT_BANK,
           # "I want the bank removed", "get the bank taken off" (RR-116)
           r"\b(bank|financier|hypothecation|lender)\b[^.?!]*\b(remov\w+|delet\w+|dropped|taken\s+off)\b")
IDV_CHANGE = _rx(r"\b(higher|increase|more|raise|bigger|change|lower|reduce|decrease|less|different|badha\w*|kam)\b[^.?!]*"
                 r"\b(insured\s+value|idv|sum\s+insured)\b",
                 r"\b(insured\s+value|idv|sum\s+insured)\b[^.?!]*\b(higher|increase|raise|bigger|change|lower|reduce|"
                 r"decrease|different|badha\w*|kam\s+kar\w*)\b")
OTHER_CHANGE = _rx(r"\bendorsement\b", r"\bchange\s+(my\s+|the\s+)?(address|name|owner|ownership|nominee|registration|"
                   r"engine|chassis|colou?r)\b", r"\btransfer\b.*\b(policy|ownership)\b", r"\badd\s+(a\s+)?(cng|lpg|"
                   r"accessor\w*)\b", r"\brefund\b", r"\bcancel\s+(my\s+|the\s+)?policy\b",
                   # a change of address or name in other plain words: "update my address", "please correct my address",
                   # "a change of address", "address change karna hai", "mera address badalna hai"
                   r"\b(update|correct)\s+(my|the|our)\s+(address|name|nominee)\b",
                   r"\bchange\s+(of|in)\s+(my\s+|the\s+)?(address|name|owner|ownership|nominee)\b",
                   r"\b(address|naam|nominee)\s+(change|update|badal\w*)\b",
                   # a wish for it, said as "I want / I'd like my address updated on the policy" (RR-116). Without the "I" ("Need to
                   # get my address changed", "Name correction on policy") it stays a miss, as KNOWN_ISSUES item 24 lists.
                   r"\b(i|we)(['’]d\s+like|\s+(want|need|wish|would\s+like))\s+(my|the|our)\s+(\w+\s+)?(address|name|nominee)\s+"
                   r"(updated|changed|corrected|modified|amended|fixed|transferred)\b",
                   # an instruction that opens the sentence: "Get my address updated on the policy", "Help me get my name corrected".
                   # Not after "Need to": "Need to get my address changed" stays a miss, as KNOWN_ISSUES item 24 lists.
                   r"(?:^\W*(?:(?:and|but|so|ok|okay|hi|hello|hey|also|ria)\W+)*(?:(?:please|pls|plz|kindly)\W+)?(?:help\s+me\s+(?:to\s+)?)?"
                   r"|\bwonder\w*\s+(?:if|whether)\s+(?:you|u|the\s+team|someone|somebody|anyone)\s+(?:could|can|would|will)\s+)"
                   r"(?:get|have)\s+(?:my|the|our)\s+(?:\w+\s+)?(?:address|name|nominee)\s+"
                   r"(?:updated|changed|corrected|modified|amended|fixed|transferred)\b",
                   # "fix my address", "amend my nominee": the other verbs of changing it
                   r"\b(fix|amend|alter|rectify|replace|edit)\s+(my|our|the)\s+(\w+\s+)?(address|nominee)\b",
                   # the address named first, then "get it changed": "I don't want my old address so have it changed please"
                   r"\b(?:address|nominee)\b[^.?!]*\b(?:so|and|then|please)\s+(?:get|have)\s+it\s+"
                   r"(?:updated|changed|corrected|modified|amended|fixed|transferred)\b")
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

# RR-141: a direct question about cashless at the dealer's workshop, or about who the current insurer is. Both are answered from the
# record (``render_direct``); every other cashless or current-insurer wording keeps the answer it had (a comparison, a
# term note, "stay with my current insurer").
CASHLESS_WORD = _rx(r"\bcash[\s-]?less\b")
TIE_UP = _rx(r"\btie[\s-]?ups?\b")
AT_DEALER = _rx(r"\b(dealer|dealers|dealership|workshop|workshops|showroom|service\s+cent(?:er|re))\b")
CASHLESS_GARAGES = _rx(r"\bcash[\s-]?less\s+(garages?|network|claims?)\b", r"\bgarage\s+network\b", r"\bnetwork\s+garages?\b",
                       r"\bgarages?\b")
CASHLESS_ELSEWHERE = _rx(r"\b(if|lose|losing|keep|switch\w*|agar|badal\w*|chhod\w*|chod\w*|stay|continue|compare|vs|versus|"
                         r"difference|farak|fark|cheap\w*|costl\w*|lowest|sasta|sasti|premium|prices?|kitna|how\s+much|"
                         r"how\s+many|kitne|number\s+of|largest|biggest|claims?)\b")
CASHLESS_TERM = _rx(r"\b(mean|means|meaning|explain|matlab|why|kyun|kyon|kyu)\b", r"\bwhat\s+(is|does)\b",
                    r"\bwhat\s+are\s+cash[\s-]?less\s+(garages?|network)\b")
ASKS_SOMETHING = re.compile(
    r"\?|^\W*(?:(?:hi|hello|hey|ok|okay|ria|and|also|so|but)\W+)*(?:is|are|does|do|has|have|can|will|could|would|any|which|"
    r"what|who|kya|kaun\w*|kon\w*|kis)\b|\b(?:which|what|who|whether|kya|kaun\w*|kon\w*|kis|batao|bataiye|bata\s+do|dikhao|"
    r"tell\s+me|show\s+me|let\s+me\s+know|check|confirm)\b", re.I)
CURRENT_REF = _rx(r"\b(my|our|the)\s+(current|present|existing)\s+(insurer|insurance\s+company|company|one)\b",
                  r"\bmy\s+insurer\b", r"\b(mera|meri|hamara)\s+(current|abhi\s+wala|abhi\s+wali)\b", r"\bcurrent\s+(insurer|company)\b")
_MY_INSURER = (r"(?:my|our)\s+(?:current\s+|present\s+|existing\s+)?(?:insurer|insurance\s+(?:company|provider)|company)"
               r"(?!['’]?s\b)")
# "Who is my current insurer?", "Which insurer am I with?", "mera current insurer kaun hai?": no insurer named.
IDENT_ANY = _rx(rf"\b(?:who|which|what)(?:\s+(?:is|are|was)|['’]?s)\s+{_MY_INSURER}",
                r"\b(?:which|what)\s+(?:insurer|insurance\s+(?:company|provider)|company)\b[^.?!]*\b(?:am\s+i|are\s+we|do\s+i\s+have|"
                r"i\s+have|i\s+am|is\s+my\s+(?:policy|car|insurance))\b",
                r"\bwho\s+(?:am\s+i|are\s+we|is)\s+(?:insured|covered|insuring)\b",
                r"\b(?:mera|meri|mere|hamara)\b[^.?!]*\b(?:insurer|company|insurance)\b[^.?!]*\bkaun\s*(?:sa|si|se)?\b",
                r"\bkis\s+(?:insurer|company)\b[^.?!]*\b(?:hoon|hu|hun|hain|hai)\b",
                r"\bkaun\s*(?:sa|si|se)?\s+(?:insurer|company)\b[^.?!]*\b(?:mera|meri|abhi|current|hoon|hu)\b")
# "Is HDFC ERGO my current insurer?", "Am I with SBI General right now?": an insurer is named.
IDENT_NAMED = _rx(rf"\b(?:is|was|isn['’]?t)\b[^.?!]*\b{_MY_INSURER}",
                  r"\b(?:am\s+i|are\s+we)\b[^.?!]*\b(?:with|insured|covered)\b",
                  r"\b(?:is|was)\s+(?:my|the|our)\s+(?:policy|car|vehicle|insurance|cover)\b[^.?!]*\b(?:with|from|by|under)\b",
                  r"\bkya\b[^.?!]*\b(?:mera|meri|hamara)\b[^.?!]*\b(?:current|abhi|present|existing)\b[^.?!]*\b(?:insurer|company)\b",
                  r"\b(?:main|mai|hum)\b[^.?!]*\bke\s+saath\b[^.?!]*\b(?:hoon|hu|hun|hain)\b")
IDENT_ELSEWHERE = _rx(r"\b(keep|stay|continue|renew\w*|switch\w*|change|should|better|cheap\w*|costl\w*|lowest|premium|price\w*|cost|"
                      r"kitna|how\s+much|claims?|why|compare|farak|fark|choose|pick|if|agar|rakh\w*|badal\w*|chhod\w*|chod\w*|lena|"
                      r"lun|loon|sabse|sast\w*|kam|zyada)\b")
DISCOUNT = _rx(r"\bdiscount\b", r"\bnegotiat\w*", r"\b(reduce|lower|bring\s+down)\s+(the\s+)?(price|premium|cost)\b",
               r"\b(better|lower|cheaper|best|special)\s+(price|rate|deal|offer|premium)\b", r"\bconcession\b",
               r"\bkuch\s+kam\b", r"\bprice\s+kam\b",
               r"\bkam\s+(karo|kar\s+do|kijiye|kar\s+sakte)\b", r"\bcoupon\b", r"\bcashback\b", r"\bany\s+offer\b",
               r"\bcan\s+you\s+do\s+(it\s+)?(cheaper|less)\b")
# The owner asks about stopping the messages, or says to keep them. A real opt-out never gets here: the engine
# matches it first (``app.engine.consent.is_opt_out``).
ABOUT_STOPPING = _rx(r"\bopt(ing|ed)?\s+(me\s+)?out\b", r"\bunsubscrib\w*",
                     r"\bstop\w*\b[^.?!]*\b(messages?|msgs?|reminders?|texts?|notifications?|updates?|messaging|texting|"
                     r"reminding|sending)\b", r"\b(messages?|msgs?|reminders?)\b[^.?!]*\b(stop|band)\b",
                     r"\b(do\s+not|don'?t|dont)\s+(message|text|msg|contact|remind)\s+(me|us)\b(?!\s+(the|a|an|my|your|about)\b)",
                     r"\bband\s+(mat\s+|na\s+)?kar\w*",
                     # "Don't remove my number", "please don't take me off your list": a wish to keep the messages
                     r"\b(remove|delete)\s+(my|this)\s+(number|contact|mobile|phone)\b",
                     r"\b(remove|take)\s+me\s+(off|from|out\s+of)\s+(your\s+|the\s+|this\s+)?(list|messages|whatsapp|database|group)\b")
# The same in words that pattern does not hold (RR-61, RR-62). Kept apart from it on purpose: ``policy_change_reason``
# reads ABOUT_STOPPING to tell a question about the messages from a request for a change, and these must take
# nothing away from what code hands over.
#   a question about the word STOP: "What does STOP do?", "stop karu kya?", "stop kaise karu", "STOP likhne se kya hoga?"
#   a wish to keep the messages: "I did not ask you to stop", "don't stop", "band mat kro", "stop mat karo"
# The word must be the thing asked about: it opens the message or follows a word such as "main", "kya" or "please".
# After a noun it is that noun which stops ("policy stop karu kya?", "EMI stop kaise karu", "my wipers don't stop").
_STOP_ENDS = r"(?=\s*(?:it|them|this|these|those|please|pls|plz|now|yaar)?[\s.!?,]*$)"
_BEFORE_STOP = (r"(?:^\W*|\b(?:kya|main|mai|mein|hum|ab|abhi|agar|to|toh|yeh|ye|ise|isko|inhe|inko|please|pls|plz|reply|type|"
                r"word|messages?|msgs?|reminders?|ok|okay|no|nahi|hey|ria|and|but)\W+)")
_BEFORE_WISH = r"(?:^\W*|\b(?:i|we|please|pls|plz|no|nahi|hey|ok|okay|but|and|ria)\W+)"
ABOUT_THE_WORD_STOP = _rx(
    r"\bwhat\s+(does|will|would|did)\s+(the\s+word\s+|typing\s+|replying\s+|sending\s+|writing\s+)?stop\s+(do|mean)\b",
    r"\bwhat\s+happens\s+(if|when|after)\s+(i|we)\s+(reply|type|send|say|write|text)\s+stop\b",
    _BEFORE_STOP + r"stop\s+(karu|karun|karoon|kru|krun|likhu|likhun|likhoon|bheju|bhejun|bhejoon)\b",
    _BEFORE_STOP + r"stop\s+kaise\s+(karu|karun|karoon|kru|krun|kare|karein|karna|karte|likhu|likhun|bheju|bhejun)\b",
    _BEFORE_STOP + r"stop\s+(likhne|bhejne|likh\s+kar\s+bhejne)\s+(se|par|pe)\b",
    _BEFORE_WISH + r"(do\s+not|don'?t|dont|never|did\s+not|didn'?t|didnt)\s+((ask|tell|want)\s+(you\s+)?to\s+|say\s+|"
    r"mean\s+(to\s+)?)?stop\b" + _STOP_ENDS,
    _BEFORE_STOP + r"stop\s+(mat|na|nahi|nahin)\s+k(a)?r\w*",
    _BEFORE_STOP + r"band\s+(mat|na)\s+k(a)?r\w*",
)
# A wish about one thing, typed on its own (RR-60): "don't text me the price", "stop messaging me about offers", "do
# not send me the policy by post". Not an opt-out and not a break: the engine reads those first. The owner does not
# want one kind of message, so the reply says what can and cannot be left out, and brings no card. It is the whole
# message, in one clause, and it is about what is sent: "don't tell me the price went up", "don't show the bank's
# name on my policy, please remove it" and "do not share my number" are other things.
_ONE_THING_OBJECT = (r"(?:me|us)\s+(?:about\s+\w|(?:the|a|an|my|your|any|these|those|that|this)\s+"
                     r"(?!(?:messages?|msgs?|reminders?|texts?|notifications?|updates?)\b)\w)")
ONE_THING = re.compile(
    r"^\W*(?:(?:please|pls|plz|kindly|hi|hello|hey|ok|okay|ria|and|but|so)\W+)*(?:"
    r"(?:do\s+not|don'?t|dont|never|no\s+need\s+to)\s+(?:message|text|msg|send|whatsapp|ping|email|mail|post|forward)\s+"
    r"|stop\s+(?:messaging|texting|sending|whatsapping|pinging|emailing|mailing|forwarding)\s+"
    r")" + _ONE_THING_OBJECT +
    r"(?![^,;:?.!]*\band\s+(?:tell|show|send|give|explain|just|please|what|how|why|is|are|can|could)\b)[^,;:?.!]*[.!\s]*$",
    re.I,
)
# "can I pay Tata AIG?": with an insurer named, this too asks how the payment is made.
CAN_PAY = _rx(r"\bcan\s+(i|we)\s+pay\b")
# "How do I pay?", "where do I pay?", "pay kaise karu?", "pay karna hai": the owner asks how the payment is made.
PAY_HOW = _rx(
    r"\b(how|where|when)\s+(do|can|should|shall|will|would|could|must|to)\s+(i\s+|we\s+|one\s+|you\s+)?"
    r"(have\s+to\s+|need\s+to\s+|go\s+about\s+)?(pay|paying|make\s+(the\s+|a\s+|my\s+)?payment|do\s+(the\s+)?payment|"
    r"complete\s+(the\s+)?payment)\b(?!\s+(less|more|extra)\b)",
    r"\bhow\s+(does|is|will|do)\s+(the\s+|my\s+)?(payment|paying)\s+(work|works|happen|done|made|be\s+(made|done|taken))\b",
    r"\b(mode|modes|method|methods|way|ways|options?)\s+(of|to|for)\s+(pay|paying|payment)\b",
    r"\bpayment\s+(options?|methods?|modes?)\b", r"\bcan\s+i\s+pay\s+(by|with|through|via|using|online|here|now)\b",
    r"\bwhere\s+(is|'s)\s+the\s+(pay|payment)\s+(button|page|option)\b",
    r"\b(pay|payment|bhugtan)\s+(kaise|kese|kahan|kaha|kidhar|kab)\b",
    r"\b(kaise|kese|kahan|kaha|kidhar|kab)\s+(se\s+)?(pay|payment|bhugtan)\b",
    r"\b(pay|payment)\s+kar(na|ni|un|u|oon|ein|en|ne|te)\b", r"\bpaise\s+(kaise|kahan|kab)\b",
)
HOW_MUCH = _rx(r"\bhow\s+much\b", r"\bkitn[aei]\b")
# The owner asks for the policy document or its link.
DOCUMENT = _rx(r"\b(policy|insurance)\s+(document|copy|pdf|papers?|certificate|doc)\b",
               r"\b(document|pdf|certificate)\b[^.?!]*\b(policy|link|again|send|resend|where|kahan|bhej\w*)\b",
               r"\b(send|resend|share|download|bhej\w*)\b[^.?!]*\b(policy|document|pdf)\b", r"\bpolicy\s+(bhej\w*|dobara|phir\s+se)\b",
               r"\b(copy|pdf)\s+of\s+(my|the)\s+policy\b")
# The owner asks for a link: the payment link while a payment is open, the document once the policy is issued.
LINK_AGAIN = _rx(r"\b(send|resend|share|give|bhej\w*)\b[^.?!]*\blink\b",
                 r"\blink\b[^.?!]*\b(again|dobara|phir\s+se|bhej\w*|send|resend|kahan|where|expired?|working|kaam|khul\w*|open\w*)\b",
                 r"\b(new|fresh|another|naya)\s+(payment\s+)?link\b", r"\bpayment\s+link\b", r"\blink\s+(please|pls|do|dijiye)\b")
# The owner picks by position: "option 2", "the second one". Typed words never choose; the list comes back.
POSITION = _rx(r"^\s*(option|number|no\.?|#)\s*\d\b", r"^\s*\d\s*$",
               r"\b(first|second|third|fourth|last|1st|2nd|3rd|4th|pehl[aei]|doosr[aei]|dusr[aei]|teesr[aei])\s+(one|option|wala|wali)\b")
CLOSED_LIST_STATES = ("payment_pending", "paid", "issued", "closed")
"""States in which the engine does not send the price card: a reply must not point to its list."""
OPTIONS = _rx(r"\b(show|see|send|give|share|list)\b[^.?!]*\b(price|prices|options|quotes?|insurers|premium|all)\b",
              r"\bshow\s+(it|them)\s+(here|to\s+me|now)\b",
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
# RR-10: plain questions that were a miss (KNOWN_ISSUES item 12). Read only after every pattern above.
CLAIM_HOW = _rx(r"\b(how|where)\b[^.?!]*\bclaims?\b", r"\bclaims?\s+(process|procedure|steps|number|helpline|support)\b",
                r"\b(customer\s+care|helpline|toll[\s-]*free|contact)\b[^.?!]*\bclaims?\b",
                r"\bclaims?\b[^.?!]*\b(customer\s+care|helpline|toll[\s-]*free)\b")
# Only the owner's own policy ending, asked on its own: "is the cover valid for glass?" is not about the end date.
POLICY_END = _rx(r"\bwhen\b[^.?!]*\b(my|the)\s+(policy|insurance)\b[^.?!]*\b(end|ends|ending|finish\w*|runs?\s+out|due)\b",
                 r"^\s*is\s+my\s+(policy|insurance)\s+(still\s+)?(active|valid|running|in\s+force)\s*\??\s*$",
                 r"\bend\s+date\s+of\s+(my|the)\s+(policy|insurance)\b", r"\b(my|the)\s+policy\s+end\s+date\b")
POLICY_WHEN = _rx(r"\bwhen\b[^.?!]*\b(get|receive)\b[^.?!]*\bpolicy\b",
                  r"\bhow\s+long\b[^.?!]*\b(does|will|would)\b[^.?!]*\b(renew\w*|policy|issu\w*)\b[^.?!]*\btakes?\b")
# A claims question that also reports something that happened to the car (FR-24, PRD 4.8): a person checks the record.
CLAIM_EVENT = _rx(r"\b(accident|crash\w*|collision|stolen|theft|thief|dent\w*|flood\w*|fire|burnt|burned|scratch\w*|"
                  r"broken|broke|cracked|shattered|smashed|vandal\w*|mishap|towed|windshield|windscreen)\b",
                  r"(?<!own\s)\bdamag\w*", r"\b(hit|bumped|rammed)\s+(my|the|me|us|into)\b", r"\bgot\s+(hit|bumped)\b",
                  r"\b(fell|fallen)\s+on\b", r"\bsomeone\s+(hit|bumped|rammed|scratched)\b")
# The 'a person can answer' reply is for a claims question and nothing more: the whole message is the question.
# Anything else about a claim is left as before this branch (a miss), or handed over when it reports an event.
CLAIM_HOW_ONLY = _rx(
    r"^(how|where)\s+(do|can|should|would|will)\s+(i|we)\s+((make|file|raise|lodge|register|submit|get)\s+)?"
    r"((a|an|my|the)\s+)?(insurance\s+)?claims?(\s+(for\s+)?(own\s+damage|third\s+party))?\s*\??$",
    r"^(what\s+is|what's)\s+the\s+claims?\s+(process|procedure)\s*\??$",
    r"^(is\s+there|do\s+you\s+have|what\s+is|what's)\s+(a|an|the)\s+(customer\s+care|helpline|toll[\s-]*free|contact)\s+"
    r"(number|no\.?)\s+for\s+claims?\s*\??$")
NCB_WORDS = _rx(r"\bno[\s-]*claims?\s+bonus\b", r"\bncb\b")
MY_PREMIUM = _rx(r"\bwhat(\s+is|\s+are|'s|s)\s+(my|the)\s+(renewal\s+)?(premium|price|cost)s?\b")
YES_NO = _rx(r"^\s*(is|are|does|do|will|can|would|has|have)\b")
OUT_OF_SCOPE = _rx(r"\bweather\b", r"\bcricket\b", r"\bhealth\s+insurance\b", r"\blife\s+insurance\b",
                   r"\btravel\s+insurance\b", r"\bjoke\b", r"\brecipe\b", r"\bstock", r"\bmovie\b", r"\bnews\b",
                   r"\bpolitic", r"\bflight\b", r"\bhome\s+loan\b", r"\bpersonal\s+loan\b", r"\bcredit\s+card\b",
                   r"\bbike\b", r"\bscooter\b", r"\bnew\s+car\b", r"\bservice\s+(booking|appointment)\b",
                   r"\brestaurant\b", r"\bfood\b", r"\bhotel\b", r"\btrain\b", r"\bticket\b", r"\bsong\b",
                   r"\bmusic\b", r"\bfootball\b", r"\bshopping\b", r"\bpetrol\s+price\b")


# The bank's name itself is to come off: only then does a handoff reason say so.
BANK_REMOVAL = _rx(
    r"\b(remov\w+|delet\w+|drop|take\s+off|taken\s+off|hata\w*|hatwa\w*|nikal\w*|nikaal\w*)\b[^.?!]*"
    r"\b(bank|financier|hypothecation|lender)\b",
    r"\b(bank|financier|hypothecation|lender)\b[^.?!]*\b(remov\w+|delet\w+|dropped|taken\s+off|hata\w*|hatwa\w*|nikal\w*|nikaal\w*)\b",
    r"\btake\b[^.?!]*\b(bank|financier|hypothecation|lender)\b[^.?!]*\boff\b",      # "Take the bank's name off my policy"
    _DONT_WANT_BANK,
)
_CHANGE_SENTENCE = re.compile(r"[^.!?\n]+[.!?\n]*")
_OPENING_WORDS = r"^\W*(?:(?:and|but|so|ok|okay|hi|hello|hey|also|ria)\W+)*"
# "Can you remove the bank's name?" asks for it, whatever its mark.
# ... and so does the same to the team: "Could the team remove the bank's name, please?" (RR-116)
_TEAM = r"(?:the\s+|your\s+|our\s+)?team|someone|somebody|anyone|a\s+person|the\s+dealer|the\s+executive"
_POLITE_ASK = re.compile(
    _OPENING_WORDS + r"(?:(?:can|could)\s+(?:you|u)\b|(?:will|would)\s+(?:you|u)\s+(?:please|pls|plz|kindly)\b|kya\s+aap\b|"
    rf"(?:can|could|will|would)\s+(?:{_TEAM})\b)", re.I
)
# "Can you tell me whether ...", "Could someone explain ...": a question put politely, not a request (RR-114)
_INFO_ASK = re.compile(
    _OPENING_WORDS + rf"(?:can|could|will|would)\s+(?:you|u|{_TEAM})\s+(?:(?:please|pls|plz|kindly)\s+)?"
    r"(?:tell|let\s+me\s+know|explain|clarify|say|advise|inform|help\s+me\s+understand)\b", re.I
)
_QUESTION_START = re.compile(
    # "Do not remove the bank's name" opens with "do" and is an instruction, not a question
    _OPENING_WORDS + r"(?:what|how|why|which|who|whose|is|are|am|was|were|does|did|do(?!\s+not\s+(?:remove|delete|change|update|correct|cancel|modify|edit|drop|fix|transfer|take|touch|get|have|amend|alter|replace)\b)|will|"
    r"would(?!\s+(?:like|love|prefer)\b)|can|could|should|shall|may|kya|kaise|kyun|kyon|kyu)\b", re.I,
)
_QUESTION_END = re.compile(r"\bkya\W*$", re.I)  # "... apne aap hat jayega kya"
# A wish with no "I" before it: "Need an address change", "Would like ...", "Have to change ...", "Asking for ...".
# A wish for information is not one ("Need details on how ...", "Looking for information on ...").
_BARE_WISH = (r"(?:need|want|wanna|require|requesting|request\s+for|looking\s+for|asking\s+for|seeking|would\s+like|"
              r"have\s+to|got\s+to)\b"
              r"(?!\s+(?:(?:some|more|a\s+bit\s+of|a\s+little|any)\s+)?(?:info|information|clarity|clarification|details?|"
              r"guidance|advice|an\s+answer|answers|to\s+know|to\s+understand|to\s+check|to\s+ask|to\s+find\s+out|"
              r"to\s+see\s+(?:if|whether|how))\b)")
# What makes a sentence ask for something: a polite word, a wish, or an instruction that opens the sentence or a clause.
_ASKS_FOR = _rx(
    r"\b(please|pls|plz|kindly|kripya)\b",
    r"\b(i|we)\s+(want|need|wish|would\s+like|have\s+to|wanna|must)\b", r"\b(i|we)['’]d\s+like\b",
    r"\b(want|need|wish|like)\s+(you\s+)?to\b",
    # the same wish with no "I" before it, where a sentence or a clause opens: "Need an address change on my policy",
    # "Hi, want the bank's name removed", "Requesting an address change", "Looking for a refund" (RR-70)
    _OPENING_WORDS + _BARE_WISH, r"[,;:]\s*" + _BARE_WISH,
    r"(?:^\W*|[,;:]\s*|\b(?:and|so|then|now|but|also|just)\s+)(?:remove|delete|change|update|correct|cancel|add|transfer|refund|fix|amend|alter|rectify|replace|modify|"
    r"edit|drop|endorse|take\s+off)\b",
    # an instruction that does not open with the verb: "Take the bank's name off my policy", "Get the bank's name removed",
    # "Help me remove the bank's name" (RR-116)
    r"(?:^\W*|[,;:]\s*|\b(?:and|so|then|now|but|also|just)\s+)(?:take\s+(?:[\w'’]+\s+){0,5}?off\b|"
    r"(?:get|have)\s+(?:" + _W_PLAIN + r"\s+){0,6}?(?:removed|deleted|taken\s+off|changed|updated|corrected|cancel\w*|transferred|dropped|fixed|"
    r"modified|endorsed|amended)\b|help\s+me\s+(?:to\s+)?(?:remove|delete|change|update|correct|cancel|transfer|fix|modify|edit|drop)\b|"
    r"let['’]?s\s+(?:remove|delete|change|update|correct|cancel|transfer|fix|modify|edit|drop)\b)",
    # the removal of the bank's name named and nothing else: "Bank name removal from policy." (RR-116). Other bare nouns ("Address
    # change on my policy", "Nominee change") stay as KNOWN_ISSUES item 24 lists them.
    _OPENING_WORDS + r"(?:the\s+|my\s+)?(?:bank(?:['’]s)?(?:\s+name)?|hypothecation|financier)\s+(?:removal|deletion|endorsement)\b",
    _OPENING_WORDS + r"(?:removal|deletion)\s+of\s+(?:the\s+|my\s+|our\s+)?(?:bank(?:['’]s)?(?:\s+name)?|hypothecation|financier)\b",
    # "just remove the bank's name", "simply remove ..." after a clause (gate finding 1)
    r"[,;:]\s*(?:just|simply|only)\s+(?:remove|delete|change|update|correct|cancel|modify|edit|drop|fix|transfer|take\s+off)\b",
    # "I wonder if you could remove ...": the wish for information goes on to ask us (gate finding 1)
    r"\b(?:if|whether)\s+(?:you|u|(?:the\s+|your\s+|our\s+)?team|someone|somebody|anyone)\s+(?:could|can|would|will)\s+"
    r"(?:(?:please|kindly)\s+)?(?:(?:remove|delete|change|update|correct|cancel|modify|edit|drop|fix|transfer|take\s+off)\b|"
    rf"(?:get|have)\s+(?:{_W_PLAIN}\s+){{0,6}}?{_PARTICIPLE}\b)",     # not "get back to me", "have a look", "have someone explain"
    # "Help me get the bank's name removed", "Don't forget to remove ...", "Remember to ...", "Make sure you remove ..." (gate finding 2)
    r"(?:^\W*|[,;:]\s*|\b(?:and|so|then|now)\s+)help\s+me\s+(?:to\s+)?(?:get|have)\s+(?:" + _W_PLAIN + r"\s+){0,6}?"
    r"(?:removed|deleted|taken\s+off|changed|updated|corrected|cancell?ed|transferred|dropped|fixed|modified|endorsed|amended)\b",
    r"\b(?:don['’]?t\s+forget\s+to|do\s+not\s+forget\s+to|dont\s+forget\s+to|remember\s+to|make\s+sure(?:\s+you|\s+to)?)"
    r"\s*(?:remov|delet|chang|updat|correct|cancel|modif|endors|amend|transfer|drop|fix)\w*",
    _DONT_WANT_BANK,
    r"\b(required|needed|zaroori)\b",
    r"\b(kar|karwa|hata|hatwa|badal|badalwa|nikal|nikaal)\s*(do|dijiye|dena|dein|den|lijiye)\b",
    r"\b(karna|karwana|hatana|hatwana|badalna|badalwana|nikalna|nikalwana)\s+(hai|h|chahta|chahti|chahte|chahiye)\b",
    r"\bchahiye\b", r"\b(hatao|hataiye|badlo|badliye|nikalo|nikaliye)\b",
)
_CHANGE_VERB = _rx(r"\b(remov\w+|delet\w+|chang\w+|updat\w+|correct\w*|cancel\w*|modif\w+|endors\w+|amend\w*|transfer\w*|"
                   r"refund\w*|hata\w*|hatwa\w*|badal\w*|nikal\w*|nikaal\w*|"
                   # "Don't remove the bank's name, just fix the spelling": fixing it is a change too
                   r"fix(?:ed|es|ing)?|edit(?:ed|s|ing)?|rectif(?:y|ied|ies|ying)|alter(?:ed|s|ing)?|replac(?:e|ed|es|ing)|"
                   r"revis(?:e|ed|es|ing))\b")


# What a question can be about without asking for it: the loan, the bank's name or another change to the policy.
# Wider than BANK and OTHER_CHANGE on purpose: it only ever keeps a question from being handed to a person.
CHANGE_TOPIC = _rx(
    r"\b(loan|hypothecation|financier|lender|noc|endorsement)\b", r"\bbank\b[^.?!]*\b(name|naam|policy)\b",
    r"\brefund\w*", r"\bcancel\w*",
    r"\btake\b[^.?!]*\b(bank|financier|hypothecation|lender)\b[^.?!]*\boff\b",
    r"\b(address|name|naam|nominee|owner|ownership)\b[^.?!]*\b(chang\w+|updat\w+|correct\w*|transfer\w*|badal\w*)\b",
    r"\b(chang\w+|updat\w+|correct\w*|transfer\w*|badal\w*)\b[^.?!]*\b(address|name|naam|nominee|owner|ownership)\b",
)
# Inside a question, the words that make it a request to us all the same: "..., can you fix it?", "... please?",
# "I want the bank's name removed, is that possible?", "bank ka naam hata do?".
_REQUEST_OF_US = _rx(
    r"\b(can|could|will|would)\s+(you|u)\b", r"\bkya\s+aap\b", r"\bsakte\s+(ho|hain|hai|h)\b",
    r"\b(please|pls|plz|kindly|kripya)\b",
    r"\b(i|we)\s+(want|wish|would\s+like|wanna)\b", r"\b(i|we)['’]d\s+like\b",
    r"(?<!\bdo\s)(?<!\bshould\s)(?<!\bwill\s)(?<!\bwould\s)(?<!\bdid\s)(?<!\bif\s)\b(i|we)\s+need\b",
    r"\b(kar|karwa|hata|hatwa|badal|badalwa|nikal|nikaal)\s*(do|dijiye|dena|dein|den)\b",
    r"\b(karna|karwana|hatana|hatwana|badalna|badalwana|nikalna|nikalwana)\s+(hai|h|chahta|chahti|chahte|chahiye)\b",
    r"\b(hatao|hataiye|badlo|badliye|nikalo|nikaliye)\b",
)


# An instruction that opens the sentence is a request, whatever comes after it: "Please remove the bank's name after renewal?",
# "Remove the bank's name later, please?". Neither a "?" nor "later" turns it into a question.
_WONDER_ASK = re.compile(
    r"\bwonder\w*\s+(?:if|whether)\s+(?:you|u|(?:the\s+|your\s+|our\s+)?team|someone|somebody|anyone)\s+(?:could|can|would|will)\s+"
    r"(?:(?:please|kindly)\s+)?(?:(?:remove|delete|change|update|correct|cancel|modify|edit|drop|fix|transfer|take\s+off)\b|"
    rf"(?:get|have)\s+(?:{_W_PLAIN}\s+){{0,6}}?{_PARTICIPLE}\b)", re.I)
_IMPERATIVE = re.compile(
    _OPENING_WORDS + r"(?:(?:please|pls|plz|kindly)\W+)?(?:(?:remove|delete|change|update|correct|cancel|modify|edit|drop|fix|transfer)\s+"
    r"(?:the|my|our|this|that|it|bank|hypothecation|financier|address|name|nominee)\b|take\s+(?:[\w'’]+\s+){0,5}?off\b)", re.I)
# "please" straight before the verb asks for it whatever else the sentence says
_PLEASE_VERB = re.compile(r"\b(?:please|pls|plz|kindly)\s+(?:remove|delete|change|update|correct|cancel|modify|edit|drop|fix|transfer|"
                          r"take\s+(?:[\w'’]+\s+){0,5}?off|get|have)\b", re.I)
# A wish for INFORMATION is not a wish for the change (RR-114, RR-115): "I want to know if the bank's name can be removed", "I
# would like to understand whether ...", "I'm wondering whether ...", "Please tell me: is a refund possible?", "Let me know if
# ...", "I'm only asking: ...". The opening "please" goes with them.
_ASK_POLITELY = r"(?:(?:please|pls|plz|kindly)\s+)?"
_INFO_WISH = _rx(
    r"\b(?:want|wanted|wanna|need|needed|wish|wished|like|liked|would\s+like|hope|hoped|hoping|trying|tried|curious|keen)\s+"
    r"(?:\w+\s+)?to\s+(?:just\s+)?"
    r"(?:know|understand|find\s+out|check|ask|clarify|learn|confirm\s+(?:if|whether)|see\s+(?:if|whether|how)|"
    r"be\s+sure|make\s+sure)\b",
    # ... but "I wonder if you could remove the bank's name" goes on to ask us to do it: that is a request
    r"\b(?:wonder|wondering|wondered|curious)\b(?!\s+(?:if|whether)\s+(?:you|u|the\s+team|someone|somebody|anyone)\s+"
    r"(?:could|can|would|will)\b)",
    r"\b(?:just|only|simply)\s+(?:asking|enquiring|inquiring|checking|curious)\b",
    r"\basking\s+(?:if|whether|how|what|when|why|about)\b",
    _ASK_POLITELY + r"\b(?:tell\s+me|let\s+me\s+know|help\s+me\s+understand|explain\s+(?:to\s+me\s+)?(?:if|whether|how|what|why|when))\b",
    r"\b(?:my|one|a\s+quick|a\s+small)\s+question\b", r"\bfor\s+(?:my\s+)?information\b",
)
# "If I want to cancel later, is there a refund?": a condition, not a wish. "I don't want to change my address": no wish for it.
_CONDITION = re.compile(r"\b(?:if|when|whenever|in\s+case|once|suppose|supposing|assuming|agar|jab)\s+(?:i|we)(?:['’]d\s+like|\s+"
                        r"(?:want|need|wish|wanna|would\s+like))\b", re.I)
_NOT_WANTING = re.compile(r"\b(?:i|we)\s+(?:do\s*n[o']?t|don['’]?t|dont|never)\s+(?:want|need|wish)(?:\s+(?:you\s+)?to)?\b", re.I)
_PLEASE = re.compile(r"\b(?:please|pls|plz|kindly)\b", re.I)
# "Can the bank's name be removed later, please?": the "please" is politeness when the question is about later
_LATER = re.compile(r"\b(?:later|after\s+(?:the\s+|my\s+|this\s+)?(?:renewal|renewing|renew)|in\s+(?:the\s+)?future|afterwards?|"
                    r"next\s+year|by\s+itself|on\s+its\s+own|automatically|apne\s+aap|baad\s+mein)\b", re.I)
# "Please don't remove the bank's name", "I don't want to change my address", "bank ka naam mat hatao": a wish to leave it.
_CHANGE_STEM = (r"(?:remov\w*|delet\w*|chang\w*|updat\w*|correct\w*|cancel\w*|modif\w*|endors\w*|amend\w*|transfer\w*|refund\w*|"
                r"drop\w*|hata\w*|hatwa\w*|badal\w*|nikal\w*|nikaal\w*)")
_PART = r"(?:removed|deleted|taken\s+off|changed|updated|corrected|cancell?ed|modified|dropped|transferred|touched|endorsed|amended)"
_REFUSAL = re.compile(
    r"\b(?:do\s*n[o']?t|don['’]?t|dont|never|no\s+need\s+to|not\s+to)\s+(?:(?:really|just|ever)\s+)?"
    r"(?:(?:want|need|wish|like|have|got)\s+to\s+|(?:please|pls|plz|kindly)\s+|ask\s+(?:you\s+|them\s+)?to\s+|let\s+(?:them|anyone)\s+)?"
    # "don't take the bank's name off", "don't take off the bank's name", "don't get the bank's name removed"
    rf"(?:take\s+(?:[\w'’]+\s+){{0,5}}?off\b|(?:get|have)\s+(?:{_W_PLAIN}\s+){{0,6}}?{_PART}\b|touch\b|{_CHANGE_STEM})"
    rf"|\b(?:mat|nahi|nahin)\s+{_CHANGE_STEM}|\b{_CHANGE_STEM}\s+(?:mat|nahi|nahin)\b"
    # "I don't want the bank's name removed from my policy", "I really don't want the bank removed": the owner says to keep it,
    # "I don't want you / them / anyone to remove the bank's name": nobody is to do it
    r"|\b(?:i|we)\s+(?:(?:really|just|actually)\s+)?(?:do\s*n[o']?t|don['’]?t|dont)\s+(?:really\s+)?want\s+"
    rf"(?:(?:you|them|anyone|anybody|someone|the\s+team)\s+to\s+(?:take\s+(?:[\w'’]+\s+){{0,5}}?off\b|{_CHANGE_STEM})|"
    rf"(?:{_W_JOIN}\s+){{1,8}}?{_PART}(?:\s*(?:,|or|and)\s*{_PART})*\b)"
    # "I'd rather you didn't remove the bank's name"
    rf"|\bi['’]?d\s+rather\s+(?:you|they|them|the\s+team|someone)\s+(?:did\s*n[o']?t|didn['’]t|would\s*n[o']?t|wouldn['’]t)\s+"
    rf"(?:take\s+(?:[\w'’]+\s+){{0,5}}?off\b|{_CHANGE_STEM})",
    re.I,
)


def _is_a_refusal(sentence: str) -> bool:
    """A wish to leave things as they are ("Please don't remove the bank's name."): it asks for nothing, and nothing else in
    the sentence asks for a change ("Don't change my address, change my name instead." does)."""
    return bool(_REFUSAL.search(sentence)) and not _CHANGE_VERB.search(_REFUSAL.sub(" ", sentence))


# "Don't remove the bank's name, but update my address.": the owner refuses one change and asks for another. What a handoff names is
# what is asked for, so the refused clause is taken out first (review of PR 38).
_CLAUSE_SPLIT = re.compile(r"\s*(?:[,;]|\b(?:but|and|just|instead|however)\b)\s*", re.I)


def _live_part(sentence: str) -> str:
    """The sentence without the clauses that refuse a change ("Don't remove the bank's name"); the sentence itself when none does."""
    if not _REFUSAL.search(sentence):
        return sentence
    return " ".join(clause for clause in _CLAUSE_SPLIT.split(sentence) if clause and clause.strip() and not _is_a_refusal(clause))


def _refused_part(sentence: str) -> str:
    """The clauses of the sentence that refuse a change ("Don't remove the bank's name"); empty when none does."""
    if not _REFUSAL.search(sentence):
        return ""
    return " ".join(clause for clause in _CLAUSE_SPLIT.split(sentence) if clause and clause.strip() and _is_a_refusal(clause))


def _without_the_wish_to_know(sentence: str) -> str:
    """The sentence without the words that make it a wish to know, a condition or a refusal: what is left is what it asks of us."""
    plain = _INFO_ASK.sub(" ", sentence)
    plain = _INFO_WISH.sub(" ", plain)
    plain = _CONDITION.sub(" ", plain)
    plain = _NOT_WANTING.sub(" ", plain)
    if (_LATER.search(plain) and plain.rstrip().endswith("?")
            and not _IMPERATIVE.search(plain) and not _PLEASE_VERB.search(plain)):
        plain = _PLEASE.sub(" ", plain)
    return plain


def _asks_of_us(sentence: str) -> bool:
    """Does the sentence ask us for something (a polite word, a wish, an instruction), apart from what it asks to know?"""
    plain = _without_the_wish_to_know(sentence)
    return bool(_ASKS_FOR.search(plain) or _POLITE_ASK.search(plain))


def _requests_of_us(sentence: str) -> bool:
    """Does a question also request something of us ("..., can you fix it?", "... please?")?"""
    return not _is_a_refusal(sentence) and bool(_REQUEST_OF_US.search(_without_the_wish_to_know(sentence)))


def _is_a_question(sentence: str) -> bool:
    """A sentence that asks nothing of us: a question that is not a polite request ("Is the loan paid off if the car is
    stolen?"), a wish for information ("I want to know if ...") or a wish to leave things as they are ("Please don't ...")."""
    if _is_a_refusal(sentence):
        return True                        # "Please don't take the bank's name off.": nothing is asked for
    if _IMPERATIVE.search(sentence) or _WONDER_ASK.search(sentence):
        return False                       # "Please remove the bank's name later?": asked for, whatever the mark says
    if _INFO_ASK.search(sentence) and not _asks_of_us(sentence):
        return True
    if _POLITE_ASK.search(sentence):
        return False
    if _is_a_refusal(sentence):
        return True
    if _INFO_WISH.search(sentence) and not _asks_of_us(sentence):
        return True
    if sentence.rstrip().endswith("?") or _QUESTION_START.search(sentence):
        return True
    return bool(_QUESTION_END.search(sentence)) and not _ASKS_FOR.search(sentence)  # "hata do kya" still asks for it


# A request that names the renewal's own parts (the insurer, the quote, the add-ons, the plan, the payment link) is about the renewal, not
# about what the owner refused: "Don't remove the bank's name, just update the quote."
_RENEWAL_PART = re.compile(r"\b(insurers?|quotes?|prices?|premiums?|add[\s-]?ons?|plans?|covers?|zero[\s-]*dep\w*|idv|ncb|payment|pay|"
                           r"links?|cards?|renew\w*|options?|summary|discount\w*|third[\s-]?party|list)\b", re.I)
# ... and one that names only "it" or the spelling is about the thing refused: "just correct it", "but fix the spelling"
_BARE_OBJECT = re.compile(
    r"\b(?:remov\w*|delet\w*|chang\w*|updat\w*|correct\w*|modif\w*|amend\w*|fix(?:ed|es|ing)?|edit(?:ed|s|ing)?|rectif(?:y|ied|ies|ying)|"
    r"alter(?:ed|s|ing)?|replac(?:e|ed|es|ing)|revis(?:e|ed|es|ing))\s+(?:it|its(?:\s+spelling)?|(?:the\s+)?(?:spelling|wording))\b", re.I)
_INSTRUCTION_ON_IT = re.compile(rf"\b{_CHANGE_STEM}\s+(?:it|that|this|them|the\s+same)\b", re.I)


# The owner's own words about a loan, so the bank-name reply may say a loan is closed (RR-117).
LOAN_MENTION = re.compile(r"\b(loan|hypothecation|financier|lender|emi)\b", re.I)


def policy_change_reason(text: str | None) -> str | None:
    """The handoff reason when the owner's message ASKS FOR a change to the policy itself (the bank's
    name, an endorsement, an address or name, a refund, a cancellation), else None. PRD 4.8 makes such
    a request a handoff whoever answers: the Claude turn uses this to raise the handoff whatever the
    model wrote.

    A request is an instruction or a wish ("please remove the bank's name", "I want to change my
    address on the policy", "cancel my policy and refund me", "Can you remove the bank's name?").
    A question that only mentions such a thing ("Is the loan paid off by the insurer if the car is
    stolen?", "Does the renewal price change if I change my address next month?") is not one. The
    reason says what the message asked for and names no change the owner did not ask for.
    """
    words = " ".join((text or "").split())
    if ABOUT_STOPPING.search(words):
        return None  # "Will opting out cancel my policy?" asks about the messages
    sentences = [sentence for sentence in _CHANGE_SENTENCE.findall(text or "") if sentence.strip()]
    stated = [sentence for sentence in sentences if not _is_a_question(sentence)]
    live = {sentence: _live_part(sentence) for sentence in stated}      # what each sentence asks for, refused clauses out
    about_bank = [sentence for sentence in stated if BANK.search(live[sentence])]
    about_other = [sentence for sentence in stated if OTHER_CHANGE.search(live[sentence])]
    asking = [
        sentence for sentence in stated
        if (_POLITE_ASK.search(live[sentence]) or _ASKS_FOR.search(live[sentence]))
        and (sentence in about_bank or sentence in about_other or _CHANGE_VERB.search(live[sentence]))
    ]
    if not asking:
        return None
    if about_bank:
        asked_for = " ".join(_live_part(sentence) for sentence in sentences)
        return HANDOFF_BANK if BANK_REMOVAL.search(asked_for) else HANDOFF_LOAN
    if about_other:
        return HANDOFF_CHANGE
    # "Don't remove the bank's name, just correct it.": the instruction names nothing, so it is about what was refused: a change to the
    # bank's name, never its removal.
    refused = " ".join(_refused_part(sentence) for sentence in sentences)
    bare = [sentence for sentence in asking if _BARE_OBJECT.search(live[sentence]) and not _RENEWAL_PART.search(live[sentence])]
    if refused and bare:
        if BANK.search(refused):
            return HANDOFF_LOAN
        if OTHER_CHANGE.search(refused):
            return HANDOFF_CHANGE
    # "I want to know if the bank's name can be removed. Please remove it.": the instruction names nothing, so it is about what
    # the owner just asked about.
    if any(_INSTRUCTION_ON_IT.search(sentence) for sentence in asking):
        asked_for = " ".join(_live_part(sentence) for sentence in sentences)
        if BANK.search(words):
            return HANDOFF_BANK if BANK_REMOVAL.search(asked_for) else HANDOFF_LOAN
        if OTHER_CHANGE.search(words):
            return HANDOFF_CHANGE
    return None


def only_mentions_a_change(text: str | None, pattern: re.Pattern[str]) -> bool:
    """Does ``pattern`` (the loan, the bank's name, another change) appear only inside questions?"""
    sentences = [sentence for sentence in _CHANGE_SENTENCE.findall(text or "") if pattern.search(sentence)]
    return bool(sentences) and all(_is_a_question(sentence) for sentence in sentences)


def only_a_question(text: str | None, pattern: re.Pattern[str]) -> bool:
    """Is ``pattern`` (the loan, the bank's name, another change) only asked about, with nothing asked of us?

    Every sentence that holds it is a question, none of those asks us to do something ("..., can you fix
    it?", "... be removed, please?"), and no other sentence of the message makes a request ("Please do it.").
    """
    sentences = [sentence for sentence in _CHANGE_SENTENCE.findall(text or "") if sentence.strip()]
    about = [sentence for sentence in sentences if pattern.search(sentence)]
    if not about or not all(_is_a_question(sentence) and not _requests_of_us(sentence) for sentence in about):
        return False
    return not any(_ASKS_FOR.search(sentence) or _POLITE_ASK.search(sentence)
                   for sentence in sentences if not _is_a_question(sentence))


def only_asks_about_a_change(text: str | None) -> bool:
    """Does the owner's message only ASK ABOUT the loan, the bank's name or a change to the policy ("Can the
    bank's name be removed later, after renewal?", "Is a refund possible if I cancel my policy?"), and ask
    for no change, for no person, and report no claim?

    Nothing is handed to a person on such a message, whoever answers: the owner asked a question and made
    no request. The reply says that a person can answer it and how to ask for one.
    """
    words = " ".join((text or "").split())
    if policy_change_reason(text) or consent.wants_person(words) or PERSON.search(words) or CLAIM_PAST.search(words):
        return False
    return only_a_question(text, CHANGE_TOPIC)


def asks_which_to_take(text: str | None) -> bool:
    """Is this "which one should I take?" (PRD 4.6), in the words this assistant reads it by?"""
    words = " ".join((text or "").split())
    return bool(WHICH.search(words) or (WHICH_LOOSE.search(words) and (RENEWAL_WORD.search(words) or len(words.split()) <= 4)))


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


def _last_reply(conn: Any, renewal_id: int) -> tuple[int, str, str] | None:
    """The last message sent to the owner in this conversation, whoever sent it: its id, who answered
    (``system`` for the engine, ``model``, ``simulated``, ``operator``) and its text. None when there is none."""
    row = conn.execute(
        "SELECT id, answered_by, body FROM messages WHERE renewal_id = ? AND direction = 'out' ORDER BY id DESC LIMIT 1",
        (renewal_id,),
    ).fetchone()
    if row is None:
        return None
    body = db.from_json(row["body"], {}) or {}
    return int(row["id"]), str(row["answered_by"]), str(body.get("text", ""))


class _Stated:
    """The ToolBox as the templates see it: every result comes back tracked (``app.ai.claims.track``), so a
    template that writes a figure writes the reference to its field, and code fills the value in."""

    def __init__(self, tools: ToolBox) -> None:
        self._tools = tools

    def call(self, name: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
        result = self._tools.call(name, args)
        return claims.track(result, name, self._tools.calls[-1]["input"])


class SimulatedAssistant:
    """Implements ``app.interfaces.Assistant`` with rules, the ToolBox and templates."""

    answered_by = "simulated"

    def __init__(self) -> None:
        # Per renewal with a miss as its last answer: the id of the last message the owner had been sent when
        # that miss was given (0 when there was none). Forgotten on the next reply that is understood.
        self._misses: dict[int, int] = {}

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
        stated = _Stated(tools)
        partner = get_settings().partner_name
        renewal = stated.call("get_renewal")
        if "error" in renewal:
            text = render.safe_fallback(language)
            return AssistantReply(text=text, language=language, answered_by="simulated", tool_calls=tools.calls)

        # The templates write every figure as a reference to its field. Code fills the values in from this
        # turn's tool results and checks what each is said to be, as it does for the model's drafts.
        draft = self._answer(ctx, conn, stated, renewal, partner, language)
        ledger = grounding.build_ledger(tools.calls)
        checked = grounding.verify(draft, ledger, asked=ctx.text)
        if checked.unsupported or checked.misused:
            # A template bug must never put a figure nothing supports, or a figure said of the wrong thing,
            # in front of the owner.
            log.warning("simulated reply replaced: renewal=%s reason=%s", ctx.renewal_id, checked.reason)
            checked = grounding.verify(render.safe_fallback(language), ledger)
        return AssistantReply(
            text=checked.text,
            language=language,
            answered_by="simulated",
            tool_calls=tools.calls,
            sources=checked.sources,
            show_options=tools.options_requested,
            handoff_reason=tools.person_reason,
        )

    def _answer(self, ctx: TurnContext, conn: Any, tools: Any, renewal: dict[str, Any], partner: str,
                language: str) -> str:
        """Pick the intent, call the tools it needs and write the reply. ``tools`` gives tracked results (``_Stated``)."""
        text = " ".join((ctx.text or "").split())
        named = find_insurers(text)
        term_key = kb.resolve(text) if TERM_CUE.search(text) else None

        def handoff(reason: str) -> None:
            tools.call("request_person", {"reason": reason})

        def understood(reply: str) -> str:
            self._misses.pop(ctx.renewal_id, None)
            return reply

        # "After a loan is closed" is said only when the owner mentioned a loan or the policy has a financier (RR-117).
        loan_known = bool(LOAN_MENTION.search(text) or renewal.get("financier_on_policy"))

        # People and safety first: they never wait behind a price answer.
        if consent.wants_person(text) or PERSON.search(text):
            handoff(HANDOFF_ASKED)
            return understood(render.person(partner, language))
        can_snooze = ctx.state in ("reminded", "engaged", "quotes_shown", "insurer_chosen")
        if ONE_THING.search(text) and not (BANK.search(text) or IDV_CHANGE.search(text) or OTHER_CHANGE.search(text)):
            # "don't text me the price": a wish about one thing. Nothing is stopped, and no card is sent.
            return understood(render.one_thing(renewal, language, can_snooze=can_snooze))
        if ABOUT_STOPPING.search(text) or ABOUT_THE_WORD_STOP.search(text):
            # "Will opting out cancel my policy?" is about the messages, not a change to the policy.
            return understood(render.about_stopping(renewal, language, can_snooze=can_snooze))
        live_text = " ".join(_live_part(sentence) for sentence in _CHANGE_SENTENCE.findall(text))
        if _REFUSAL.search(text):
            # "Don't remove the bank's name, but update my address.", "..., just correct it.": one change is refused and another is
            # asked for. What is handed over is what is asked for, never what was refused.
            forced = policy_change_reason(ctx.text)
            if forced:
                handoff(forced)
                kind = "bank_name" if forced == HANDOFF_BANK else "loan" if forced == HANDOFF_LOAN else "other"
                return understood(render.policy_change(kind, partner, language, loan_known=loan_known))
        refused = bool(_REFUSAL.search(text))

        def asked_about(pattern: re.Pattern[str]) -> bool:
            """Is the pattern in what the owner asks for, not only in a clause that refuses a change? ("Don't remove the bank's
            name, just send the payment link again." is about the link.)"""
            return bool(pattern.search(text)) and (not refused or bool(pattern.search(live_text)) or not live_text.strip())

        if asked_about(BANK):
            if only_mentions_a_change(ctx.text, BANK):
                if only_a_question(ctx.text, BANK) and not CLAIM_PAST.search(text):
                    # "Is the loan paid off if the car is stolen?": asked about, not asked for. Nothing is handed over.
                    return understood(render.a_person_can_answer(partner, language))
                # "My bank's name is wrong on the policy, can you fix it?": a person answers, and no change is named.
                handoff(HANDOFF_MENTION)
                return understood(render.outside_renewal(partner, language))
            removal = bool(BANK_REMOVAL.search(live_text or text))
            handoff(HANDOFF_BANK if removal else HANDOFF_LOAN)
            return understood(render.policy_change("bank_name" if removal else "loan", partner, language,
                                                   loan_known=loan_known))
        if asked_about(IDV_CHANGE):
            handoff(HANDOFF_IDV)
            return understood(render.policy_change("insured_value", partner, language))
        if asked_about(OTHER_CHANGE):
            if only_mentions_a_change(ctx.text, OTHER_CHANGE):
                if only_a_question(ctx.text, OTHER_CHANGE) and not CLAIM_PAST.search(text):
                    return understood(render.a_person_can_answer(partner, language))
                handoff(HANDOFF_MENTION)
                return understood(render.outside_renewal(partner, language))
            handoff(HANDOFF_CHANGE)
            return understood(render.policy_change("other", partner, language))
        if CLAIM_PAST.search(text):
            if renewal["claims_in_term"] > 0:
                change = tools.call("explain_price_change")
                return understood(render.claim_on_record(renewal, change, language))
            handoff(HANDOFF_CLAIM)
            return understood(render.claim_not_on_record(partner, language))
        # RR-141: before the "who are you" check, which reads "kaun hai" in "mera current insurer kaun hai".
        direct = self._direct_question(text, named, renewal, tools, partner, language, ctx.state)
        if direct is not None:
            return understood(direct)
        if SCAM.search(text):
            return understood(render.who_are_you(renewal, partner, language))

        if NEED_AGENT.search(text):
            return understood(render.no_agent_needed(partner, language))
        if COMMISSION.search(text):
            return understood(render.commission(language))

        if ((PAY_HOW.search(text) or (named and CAN_PAY.search(text))) and not HOW_MUCH.search(text)
                and not consent.says_paid(text)):
            # Never a miss, at any step: the reply names the next tap towards the payment. Nothing is created.
            listed = bool(named) and ctx.state not in CLOSED_LIST_STATES
            reply = render.how_to_pay(ctx.state, tools.call("get_status"), language, list_follows=listed)
            if listed:
                # "how do I pay for Tata AIG?": the insurer the owner named comes with the answer, as for any
                # named insurer: its price, and the price card with its Choose row.
                facts = tools.call("compare_quotes", {"insurers": named})
                tools.call("show_options")
                if len(facts.get("options", [])) == 1:
                    reply += "\n" + render.insurer_price(facts, facts["options"][0]["insurer_code"], language)
            return understood(reply)

        said = go_ahead(text)
        if said and ctx.state == "payment_pending" and re.search(r"\bdone\b", text, re.I):
            return understood(render.status(tools.call("get_status"), language))  # "done" after the link: a status check
        if said == "yes" or (said == "ok" and ctx.state == "insurer_chosen"):
            reply = self._go_ahead(ctx.state, tools, language)
            if reply is not None:
                return understood(reply)
        if DOCUMENT.search(text) and not named:
            return understood(render.document_again(tools.call("get_status"), language))
        if LINK_AGAIN.search(text) and not named:
            if ctx.state in ("paid", "issued"):
                return understood(render.document_again(tools.call("get_status"), language))
            reply = self._go_ahead(ctx.state, tools, language)
            if reply is not None:
                return understood(reply)
        if POSITION.search(text) and not named:
            reply = self._closed_list(ctx.state, tools, language)
            if reply is None and ctx.state in ("quotes_shown", "insurer_chosen"):
                tools.call("show_options")
                reply = render.choose_from_list(language)
            if reply is not None:
                return understood(reply)

        if OUT_OF_SCOPE.search(text) and not named and kb.resolve(text) is None:
            return understood(render.out_of_scope(renewal, partner, language))

        reply = self._price_answer(text, named, renewal, tools, partner, language, ctx.state)
        if reply is not None:
            reply = self._expired_hold_first(ctx.state, tools, reply, language)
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
        if only_asks_about_a_change(ctx.text) or (refused and live_text.strip() and any(
                pattern.search(text) and not pattern.search(live_text) for pattern in (BANK, OTHER_CHANGE, IDV_CHANGE))):
            # "Can my address be changed after renewal?": no pattern above holds it, but it is such a question, not a miss.
            return understood(render.a_person_can_answer(partner, language))
        plain = self._plain_question(text, tools, language, ctx.state, partner, renewal, handoff)
        if plain is not None:
            # RR-10: an everyday question that no pattern above holds gets the answer it already has elsewhere.
            return understood(plain)
        # A second miss in a row hands over. "In a row" means that the last thing the owner was sent is this
        # assistant's "I didn't follow": a reply from the engine in between (a card after a tap, the break reply,
        # the confirm card, the reply to START) or from a person ends the run. Where the replies are not stored
        # (the assistant used on its own), nothing new has been sent since the miss this object remembers.
        last = _last_reply(conn, ctx.renewal_id)
        last_id = last[0] if last else 0
        if last is not None and last[1] in ("model", "simulated") and last[2] in render.NOT_UNDERSTOOD.values():
            second = True
        else:
            second = self._misses.get(ctx.renewal_id) == last_id
        if second:
            self._misses.pop(ctx.renewal_id, None)
            handoff(HANDOFF_NOT_UNDERSTOOD)
            return render.not_understood_twice(partner, language)
        self._misses[ctx.renewal_id] = last_id
        return render.not_understood(language)

    @staticmethod
    def _direct_question(text: str, named: list[str], renewal: dict[str, Any], tools: Any, partner: str, language: str,
                         state: str) -> str | None:
        """RR-141: a direct question about cashless at the dealer's workshop, or about the current insurer, answered from the
        record. None for every other message, which goes on as before (a comparison, a term note, a price line)."""
        if CHOOSE_TEXT.search(text) and named:
            return None
        cashless = bool(CASHLESS_WORD.search(text) or (TIE_UP.search(text) and AT_DEALER.search(text)))
        if cashless:
            if (CASHLESS_ELSEWHERE.search(text) or CASHLESS_TERM.search(text) or WHICH.search(text) or WHICH_LOOSE.search(text)
                    or not ASKS_SOMETHING.search(text)
                    or (CASHLESS_GARAGES.search(text) and not AT_DEALER.search(text))):
                return None
            asked = named or ([renewal["current_insurer"]["code"]] if CURRENT_REF.search(text) else [])
            facts = tools.call("compare_quotes", {"insurers": asked} if asked else None)
            return render_direct.cashless_at_dealer(facts, asked, partner, language)
        if IDENT_ELSEWHERE.search(text) or not ASKS_SOMETHING.search(text):
            return None
        if IDENT_ANY.search(text) or (named and IDENT_NAMED.search(text)):
            if state in ("paid", "issued"):
                # The renewal is done: "current" would be read as the new policy's insurer, and the status says that.
                return render.status(tools.call("get_status"), language)
            return render_direct.current_insurer(renewal, named, language)
        return None

    def _price_answer(self, text: str, named: list[str], renewal: dict[str, Any], tools: Any, partner: str,
                      language: str, state: str = "") -> str | None:
        """Answers about prices, insurers and the price change; None when the message is about none of these.

        ``state`` is the journey state: with a payment link out or the policy issued, the price
        card is closed, so nothing here points to its list (``_closed_list``).
        """
        call: Callable[..., dict[str, Any]] = tools.call
        current_code = renewal["current_insurer"]["code"]
        listed = state not in CLOSED_LIST_STATES  # will the engine send the price card after this reply?

        def card() -> None:
            if listed:
                call("show_options")

        if named and CHOOSE_TEXT.search(text) and not WHICH.search(text):
            closed = self._closed_list(state, tools, language)
            if closed is not None:
                return closed
            facts = call("compare_quotes", {"insurers": named[:1]})
            call("show_options")
            option = (facts.get("options") or [None])[0]
            name = option["insurer_name"] if option else facts.get("not_answered", ["that insurer"])[0]
            return render.choose_by_tap(name, language)
        if KEEP_CURRENT.search(text) or (named == [current_code] and re.search(r"\b(keep|stay|continue)\b", text, re.I)):
            facts = call("compare_quotes", {"insurers": [current_code]})
            facts_all = call("compare_quotes")
            card()
            return render.keep_current({**facts_all, "options": facts["options"] or facts_all["options"]}, language,
                                       list_follows=listed)
        if ZERO_DEP.search(text) and WITHOUT.search(text):
            return self._without_zero_dep(call, language, listed)
        if DISCOUNT.search(text):
            return self._discount(call, language)
        if WHICH.search(text) or (WHICH_LOOSE.search(text) and (RENEWAL_WORD.search(text) or len(text.split()) <= 4)):
            return render.help_choose(call("compare_quotes"), partner, language)
        if named and (COMPARE.search(text) or len(named) >= 2):
            wanted = named if len(named) >= 2 else named + ([current_code] if named[0] != current_code else [])
            facts = call("compare_quotes", {"insurers": wanted})
            card()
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
            card()
            if len(facts.get("options", [])) == 1:
                return render.insurer_price(facts, facts["options"][0]["insurer_code"], language, list_follows=listed)
            return render.compare_options(facts, language)
        if OPTIONS.search(text):
            closed = self._closed_list(state, tools, language)
            if closed is not None:
                return closed
            quotes = call("get_quotes")
            call("show_options")
            return render.options(quotes, language, asked_for_all=bool(ALL_INSURERS.search(text)))
        if COMPARE.search(text) and re.search(r"\b(compare|difference|farak|fark)\b", text, re.I):
            facts = call("compare_quotes")
            card()
            return render.compare_options(facts, language)
        return None

    def _plain_question(self, text: str, tools: Any, language: str, state: str, partner: str,
                        renewal: dict[str, Any], handoff: Callable[[str], None]) -> str | None:
        """RR-10 (KNOWN_ISSUES item 12): plain questions that were a miss, each with a reply this assistant
        already gives elsewhere; None for anything else, which stays a miss. Reached only after every other
        pattern, so no message that was understood before is answered differently."""
        if CLAIM_HOW.search(text) and CLAIM_EVENT.search(text):
            # "My car was stolen today, how do I make a claim?": an event the record cannot show, so a person checks it
            # (FR-24), also when the record already has a claim (review of c9d9eb0). Nothing reads as confirming it.
            handoff(HANDOFF_CLAIM)
            if renewal["claims_in_term"] > 0:
                return render.person(partner, language)
            return render.claim_not_on_record(partner, language)
        if CLAIM_EVENT.search(text):
            return None  # an event with no claims question: as before this branch, a miss
        key = kb.resolve(text)
        if key == "ncb" and NCB_WORDS.search(text):
            # "How does the no claim bonus work?": the bonus, not a claim (gate round 1).
            return render.term(tools.call("explain_term", {"term": key}), language)
        if CLAIM_HOW_ONLY.search(text):
            # Claims are phase 2: a person can answer. Nobody is brought in and nothing changes.
            return render.a_person_can_answer(partner, language)
        if CLAIM_HOW.search(text):
            return None  # a claims question with more in it: as before this branch, a miss (gate of c9d9eb0)
        if POLICY_END.search(text):
            if state in ("paid", "issued"):
                return render.status(tools.call("get_status"), language)
            note = tools.call("explain_term", {"term": "lapse"})
            reply, general = render.term(note, language), note.get("text") or ""
            if general and reply.startswith(general) and reply != general:
                # The owner's own end date first, then the general sentence about a lapse (gate round 1 nit).
                reply = reply[len(general):].strip() + " " + general
            return reply
        if POLICY_WHEN.search(text):
            return render.how_to_pay(state, tools.call("get_status"), language)
        if MY_PREMIUM.search(text):
            closed = self._closed_list(state, tools, language)
            if closed is not None:
                return closed
            quotes = tools.call("get_quotes")
            tools.call("show_options")
            return render.options(quotes, language)
        if key and (text.endswith("?") or YES_NO.search(text)):
            return render.term(tools.call("explain_term", {"term": key}), language)
        return None

    @staticmethod
    def _expired_hold_first(state: str, tools: Any, reply: str, language: str) -> str:
        """A price answer given while the payment link has run out (RR-107, PRD 4.9): the same words as for "send me the link
        again" come first, so a fresh price is never read as one the owner can pay from the chat. An answer that is already
        about the closed card or the link (``_closed_list``) is left as it is."""
        if state != "payment_pending" or reply == render.list_closed(language):
            return reply
        status = tools.call("get_status")
        payment = status.get("payment") or {}
        if payment.get("status") == "paid" or not payment.get("link_expired"):
            return reply
        expired = render.pay_on_link(status, language)
        return reply if reply.startswith(expired) else f"{expired}\n{reply}"

    @staticmethod
    def _closed_list(state: str, tools: Any, language: str) -> str | None:
        """The reply to a choice or a request for the price card when the card is closed; None when it is open.

        With a payment link out, the reply says the card is closed and the engine's own card follows
        ("A payment link for ... is already open", or that it has expired, with Talk to a person).
        After the payment, the reply is the status.
        """
        if state == "payment_pending":
            tools.call("show_options")  # the engine answers with the open-link (or expired-link) card and its button
            return render.list_closed(language)
        if state in CLOSED_LIST_STATES:
            return render.status(tools.call("get_status"), language)
        return None

    @staticmethod
    def _go_ahead(state: str, tools: Any, language: str) -> str | None:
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

    def _without_zero_dep(self, call: Callable[..., dict[str, Any]], language: str, listed: bool = True) -> str:
        with_quotes, without = self._with_and_without_zero_dep(call)
        return render.without_zero_dep(with_quotes, without, call("compare_quotes"), language, list_follows=listed)
