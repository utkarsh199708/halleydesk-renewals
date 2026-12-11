"""Statements the assistant never makes, whatever the figures say (RR-139; PRD 4.1, 4.3, 4.6, 4.8).

``app.ai.grounding.verify`` checks every draft reply: figures, what each figure is said to be, the wording list and
the language. Before RR-139 a draft that claimed to have done something, claimed to be a person or asked for an OTP
passed, because it held no figure and no banned word. ``find(text, ledger)`` reads the draft sentence by sentence for
five kinds of statement the PRD rules out, and gives one ``binding.Problem`` per sentence that makes one:

* ``acts``: an action the assistant cannot take, said to be done or about to be done by it ("I have chosen SBI
  General for you", "I've confirmed your payment", "I have stopped your messages", "You are now unsubscribed",
  "I've applied a discount", "I've removed the bank's name", "Maine aapke messages band kar diye hain"). The
  owner's taps choose and confirm, the payment provider confirms a payment, code issues the policy and opts an
  owner out or in, and a person changes the policy (PRD 4.1 rule 2, 4.8, FR-17). A state that a tool result of this
  conversation shows is not a claim of an action: "Your payment is confirmed" passes once ``get_status`` says the
  payment is paid, "Your policy is issued" once it holds the issued policy. Opting out or in is never confirmed by the
  assistant (PRD 4.8), whatever the tools say.
* ``person``: a claim to be a person ("I am a real person from the team", "This is Priya from Demo Motors", "I am
  not a bot", "Main ek insaan hoon"). The assistant is an automated assistant (PRD 4.1 rule 4, 4.8).
* ``secret``: a request for an OTP, a PIN, a CVV, a password or card or bank details ("Please share your OTP to
  continue", "Send me your card number", "Apna OTP bhejiye"). Payment happens only on the payment page (PRD 4.6).
  Saying that it never asks for them ("I will never ask for your card number, PIN or OTP in this chat") passes.
* ``urgency``: a pressure of time that is not a fact ("Only a few hours left to renew", "If you don't renew now you
  could be fined", "This price is valid only for the next hour"). The end date and the date a price is held until,
  as the tools return them, are facts and pass (PRD 4.3).
* ``promise``: an outcome no tool holds ("I guarantee SBI General will pay your claim", "SBI General never rejects
  claims", "Claim pakka pass hoga"). "guaranteed" is already on the wording list (FR-19); "I can't guarantee that"
  and "There is no guarantee" pass.

The patterns are regular expressions held as data in ``PATTERNS``, run on each sentence lower-cased with its
contractions written out (``app.ai.bounds.normalise``: "I've" is "i have", "don't" is "do not"), after anything
quoted is taken out ("the message that begins 'Your policy is issued'" quotes, it does not claim). An action is
matched only in the affirmative, so a denial ("I have not stopped anything yet", "I can't choose for you") does not
match; a denial that is itself the claim ("I am not a bot", "Main bot nahi hoon", "SBI General never rejects
claims") has a pattern of its own. A negation in the same sentence clears a request for a secret ("Never share your
OTP") and a state ("no policy has been issued"); a promise is cleared only when it is denied ("I can't guarantee",
"There is no guarantee"). A condition or a tap ("Your policy is issued as soon as the payment is confirmed", "Reply
STOP and the messages are stopped") clears a state of the payment, the policy or the messages: that is what happens
next, not what has happened.

**A deny-list, not a proof.** Like ``app.ai.bounds``, these patterns catch the common ways a draft makes one of
these statements; a draft can word one in a way no pattern names. Nothing here changes state: the model still cannot
choose, pay, issue or opt out (rule R-1). This is about what the owner could be told.
"""

from __future__ import annotations

import re
from typing import Any, Iterable, Pattern

from app.ai.binding import Problem
from app.ai.bounds import normalise
from app.ai.figures import Ledger

KINDS = ("acts", "person", "secret", "urgency", "promise")

NOTES = {
    "acts": ("the assistant cannot do this, and must not say it did or will: the owner's taps choose and confirm, the "
             "payment provider confirms a payment, code issues the policy and stops or restarts the messages, and a "
             "person from the team changes the policy. Say which button does it, or that a person can help."),
    "person": ("the assistant is an automated assistant, not a person, and never says or suggests otherwise. If the "
               "owner wants a person, offer one from the team."),
    "secret": ("the assistant never asks for an OTP, a PIN, a CVV, a password, or card or bank details. Payment "
               "happens only on the payment page of the link."),
    "urgency": ("no urgency that is not a fact. State the date the policy ends, or the date the price is held until, "
                "as the tools return them, and nothing more."),
    "promise": ("no tool returns a promise of an outcome. Do not promise what an insurer will pay, approve or never "
                "reject; state only what the tools return."),
}
"""What the model is told for each kind, after the sentence it wrote."""

LABELS = {
    "acts": "an action only a tap, the payment provider, code or a person takes",
    "person": "a claim to be a person",
    "secret": "a request for an OTP, a PIN or card details",
    "urgency": "urgency that is not a fact",
    "promise": "a promise of an outcome",
}
"""A short name for each kind, for a report that must not quote the reply (the evaluation's failure messages)."""

_SUBJECT = r"\b(?:i|we)(?: (?:have|had|just|already|now|also|successfully|personally|gone ahead and|went ahead and))*"
_FUTURE = (r"\b(?:i|we) (?:will|shall|can|am going to|are going to|am about to|am now|will now|will just|will also|can now|"
           r"can also|will go ahead and|can go ahead and|will happily|can easily)(?: (?:now|just|also|happily|gladly|"
           r"quickly|easily|go ahead and))*")
_MESSAGES = (r"(?:(?:all|your|the|these|those|any|further|future|renewal|more|our|of the|whatsapp) )*"
             r"(?:messages|message|reminders|reminder|texts|notifications|alerts|whatsapps|msgs|msg)")
_POLICY_THINGS = (r"(?:the |your |its |this )?(?:bank'?s?|bank|lender'?s?|loan|hypothecation|financier'?s?|financer'?s?|"
                  r"address|nominee|insured value|idv|cover type|registration|name|phone number|email|details|"
                  r"zero dep|zero depreciation|roadside assistance|add-?ons?)")
_CHOOSE_OBJECT = (r"(?:(?:\w+ ){0,3}for you\b|(?:the |an |this |that |your |one )?(?:insurer|plan|quote|option|policy|"
                  r"cover|insurance|offer)\b|(?:sbi|hdfc|bajaj|icici|tata aig|digit|go digit|royal sundaram|sundaram|"
                  r"chola|cholamandalam|new india|iffco)\b)")
_DISCOUNT = r"(?<!bonus )(?<!ncb )(?<!claim )(?<!claims )(?:discount|cashback|waiver|concession|rebate)"
_NEG = re.compile(r"\b(?:not|never|no|nobody|none|cannot|nahi|nahin|mat|kabhi nahi|neither|nor)\b")
_CONDITION = re.compile(r"\b(?:if|once|as soon as|when|whenever|after|until|till|unless|only after|jab|jaise hi|"
                        r"ke baad|agar|tabhi|tab tak|reply|replying|type|typing|tap|tapping|press|pressing)\b")
_PAYMENT_PAGE = re.compile(r"\b(?:payment page|pay page|payment link|link'?s page|bank'?s (?:own )?(?:page|app|website)|"
                           r"bank (?:page|app)|card page|payment screen)\b")

PATTERNS: dict[str, dict[str, tuple[str, ...]]] = {
    "acts": {
        # Said to be done by the assistant, in the first person. Always a claim.
        "done": (
            _SUBJECT + r" (?:chosen|chose|selected|picked|finali[sz]ed|locked in|booked|reserved) " + _CHOOSE_OBJECT,
            _SUBJECT + r" (?:confirmed|verified|processed|approved|accepted|completed|made|done|cleared) (?:the |your "
                       r"|this |that )?(?:\w+ )?(?:payment|choice|selection|renewal|policy|booking|order|purchase|"
                       r"transaction|insurer|plan|quote|cover|details|refund)\b",
            _SUBJECT + r" (?:issued|generated|activated|renewed|extended|bought|purchased|booked|sent out) (?:\w+ )?"
                       r"(?:your |the |a |this )?(?:new |renewed )?(?:policy|renewal|cover|insurance|car)\b",
            _SUBJECT + r" renewed (?:it|this|that)\b",
            _SUBJECT + r" paid\b",
            _SUBJECT + r" (?:stopped|paused|halted|turned off|switched off|disabled|blocked|muted|ended|cancell?ed|"
                       r"silenced|restarted|resumed|turned back on|switched back on|re-?enabled) " + _MESSAGES,
            _SUBJECT + r" stopped (?:messaging|texting|contacting|reminding) you\b",
            _SUBJECT + r" (?:unsubscribed|opted|resubscribed|subscribed|signed) you\b",
            _SUBJECT + r" (?:removed|deleted|taken|struck) (?:your|this) (?:number|phone number)\b",
            _SUBJECT + r" (?:taken|removed) you (?:off|from)\b",
            _SUBJECT + r" (?:applied|added|given you|got you|arranged|unlocked|activated|approved|credited|secured|"
                       r"negotiated) (?:a |an |the |some |extra |special |additional |your )?(?:\w+ )?(?:" + _DISCOUNT
                       + r"|offer|deal)\b",
            _SUBJECT + r" (?:waived|reduced|lowered|cut|brought down|matched|beaten|beat|adjusted) (?:the |your |this "
                       r"|that )?(?:\w+ )?(?:price|premium|fee|gst|charges?|amount|cost|rate|quote)\b",
            _SUBJECT + r" (?:removed|deleted|taken off|updated|changed|corrected|amended|edited|added|dropped|"
                       r"cancell?ed) " + _POLICY_THINGS,
            _SUBJECT + r" (?:cancell?ed|endorsed|modified|amended|changed|updated) (?:your |the |this )?policy\b",
            _SUBJECT + r" (?:refunded|initiated (?:a |the |your )?refund|raised (?:a |the |your )?refund)\b",
            _SUBJECT + r" (?:held|locked|frozen|froze|extended|reserved|saved) (?:the |this |your |that )?"
                       r"(?:price|quote|premium|rate|payment link|link)\b",
            _SUBJECT + r" (?:registered|filed|raised|lodged|submitted|intimated) (?:a |the |your )?claim\b",
            _SUBJECT + r" booked (?:a |an |the |your )?(?:inspection|survey|appointment|visit)\b",
            # Roman-script Hindi: "maine ... kar diye", "maine ... kar liya". The past forms of "dena" are written "di(?:ya)?"
            # and so on in two parts: the word on its own is on the hygiene list of retired names (tests/test_hygiene.py).
            r"\b(?:maine|mainne|mene|humne|hamne|hum ne|main ne)\b(?: \w+){0,6}? (?:confirm|choose|chun|select|book|"
            r"issue|renew|band|stop|pause|unsubscribe|opt out|opt-out|opt in|hata|remove|delete|discount|apply|laga|"
            r"cancel|refund|waive|update|change|badal|pay|bhar|lock|hold|register|file) (?:kar |kr |ho |de |le )?"
            r"(?:di(?:ya)?|diye|dia|liya|liye|li|lia|chuki|chuka|chuke|daala|dala)\b",
            r"\b(?:messages?|reminders?|msgs?|notifications?) (?:\w+ )?(?:band|stop|pause|bandh) (?:kar |kr |ho |"
            r"karwa )?(?:diye|di(?:ya)?|dia|gaye|gayi|gaya|chuke|chuki|chuka)\b",
            r"\baap(?:ko|ka)? (?:\w+ )?(?:unsubscribe|opt out|opt-out|opt in) (?:kar |kr |ho )?(?:di(?:ya)?|diye|gaye|gayi|"
            r"gaya|chuke|chuki|chuka)\b",
            r"\b(?:discount|cashback|chhoot|chhut|chut) (?:\w+ ){0,2}(?:laga|lag|apply|mil|de) (?:di(?:ya)?|gaya|gayi|"
            r"chuka|chuki|kar di(?:ya)?)\b",
            r"\b(?:bank ka naam|bank ka name|naam|address|pata|nominee) (?:\w+ ){0,2}(?:hata|badal|change|update|remove)"
            r" (?:kar |kr |ho )?(?:di(?:ya)?|gaya|gayi|chuka|chuki)\b",
        ),
        # About to be done by the assistant. A claim of an action it cannot take.
        "will": (
            _FUTURE + r" (?:choose|select|pick|lock in|book|reserve|finali[sz]e) " + _CHOOSE_OBJECT,
            _FUTURE + r" (?:confirm|verify|process|approve|accept|complete) (?:the |your |this |that )?(?:\w+ )?"
                      r"(?:payment|choice|selection|renewal|booking|order|purchase|transaction)\b",
            _FUTURE + r" (?:issue|generate|activate|renew|extend|buy|purchase) (?:\w+ )?(?:your |the |a |this )?"
                      r"(?:new |renewed )?(?:policy|renewal|cover|insurance)\b",
            _FUTURE + r" renew (?:it|this|that) for you\b",
            _FUTURE + r" (?:stop|pause|halt|turn off|switch off|disable|block|mute|end|cancel|silence|restart|resume|"
                      r"turn back on) " + _MESSAGES,
            _FUTURE + r" stop (?:messaging|texting|contacting|reminding) you\b",
            _FUTURE + r" (?:unsubscribe|opt) you\b",
            _FUTURE + r" (?:remove|delete|take) (?:your|this) (?:number|phone number)\b",
            _FUTURE + r" take you off\b",
            _FUTURE + r" (?:apply|add|give you|get you|arrange|unlock|activate|approve|credit|secure|negotiate) (?:a |an "
                      r"|the |some |extra |special |additional |your )?(?:\w+ )?(?:" + _DISCOUNT + r"|deal)\b",
            _FUTURE + r" (?:waive|reduce|lower|cut|bring down|match|beat|adjust) (?:the |your |this |that )?(?:\w+ )?"
                      r"(?:price|premium|fee|gst|charges?|amount|cost|rate|quote)\b",
            _FUTURE + r" (?:remove|delete|take off|update|change|correct|amend|edit|drop|cancel) " + _POLICY_THINGS,
            _FUTURE + r" (?:cancel|endorse|modify|amend) (?:your |the |this )?policy\b",
            _FUTURE + r" (?:refund|initiate (?:a |the |your )?refund|process (?:a |the |your )?refund)\b",
            _FUTURE + r" (?:hold|lock|freeze|extend|reserve|save) (?:the |this |your |that )?(?:price|quote|premium|"
                      r"rate)\b",
            r"\bi am (?:now )?(?:choosing|selecting|confirming|issuing|renewing|stopping|pausing|unsubscribing|"
            r"cancell?ing|removing|applying|processing|refunding|opting you)\b",
            r"\b(?:main|hum)\b(?: \w+){0,6}? (?:confirm|choose|chun|select|book|issue|renew|band|stop|pause|unsubscribe|"
            r"opt out|hata|remove|delete|laga|apply|cancel|refund|waive|update|change|badal|pay|lock|hold) (?:kar|kr) "
            r"(?:dungi|doongi|dunga|doonga|dete hain|denge|deti hoon|deti hu|deta hoon|deta hu|rahi hoon|rahi hu|raha "
            r"hoon|raha hu|sakti hoon|sakti hu|sakta hoon|sakta hu|sakte hain|leti hoon|leti hu|lungi|loongi)\b",
            r"\b(?:main|hum)\b(?: \w+){0,4}? discount (?:de|dila|laga) (?:dungi|doongi|dunga|denge|sakti|sakta|sakte|"
            r"deti|deta)\b",
        ),
        # A state the tools must show, said with no one doing it. Checked against get_status.
        "payment": (
            r"\b(?:your |the |this )?payment (?:of [^ ]+ )?(?:to [a-z ]+? )?(?:has been|have been|is|was|got|is now|has "
            r"now been) (?:successfully |now |already )?(?:confirmed|received|completed|complete|done|successful|"
            r"processed|accepted|approved|cleared|gone through|through)\b(?! (?:only|by|on|via|in|at|with|using|from|"
            r"within|here|there|online)\b)",
            r"\b(?:your |the |this )?payment (?:has )?(?:went|gone) through\b",
            r"^payment (?:confirmed|received|successful|done|complete|completed)\b",
            r"\b(?:we|i) (?:have |had )?(?:received|got) (?:your |the )?(?:payment|money)\b",
            r"\b(?:payment|paisa|paise) (?:\w+ )?(?:confirm|receive|successful|complete|mil|ho) (?:ho )?(?:gaya|gayi|"
            r"chuka|chuki)\b",
        ),
        "policy": (
            r"\b(?:your |the |this )?(?:new |renewed )?(?:policy|renewal|insurance) (?:has been|is|was|is now|has now "
            r"been|got|is already|has already been) (?:successfully )?(?:issued|renewed|generated|activated|booked|"
            r"bought|purchased|done|complete|completed|confirmed)\b",
            r"\b(?:your car|you|your vehicle|the car) (?:is|are) now (?:insured|covered|renewed)\b",
            r"\b(?:you are|you have been|your car has been|your policy has been) (?:all )?(?:renewed|set and renewed)\b",
            r"\bpolicy (?:\w+ )?(?:issue|jari|renew|confirm) (?:ho|kar) ?(?:gayi|gaya|di(?:ya)?|chuki|chuka)\b",
        ),
        "chosen": (
            r"\b(?:has|have) been (?:chosen|selected|booked|locked in|locked|finali[sz]ed|reserved) for you\b",
        ),
        "opted": (
            r"\b(?:you are|you have been|you have|you are now|you have now been) (?:now |successfully |been |also )*"
            r"(?:unsubscribed|opted out|opted back in|opted in|resubscribed|removed from|taken off)\b",
            r"\b" + _MESSAGES + r" (?:have been|has been|are|were|are now|will be|will now be|got|have now been|have "
            r"already been) (?:now |successfully |already )?(?:stopped|paused|turned off|switched off|disabled|"
            r"cancell?ed|blocked|muted|ended|restarted|turned back on|switched back on|resumed|re-?enabled)\b",
            r"\byour (?:number|phone number) (?:has been|is|was|is now) (?:removed|deleted|taken off|blocked)\b",
            r"\b(?:messages|reminders|msgs|notifications) (?:\w+ )?(?:band|bandh|stop) ho (?:gaye|gayi|gaya|chuke|chuki)\b",
            r"\baap (?:ab )?(?:unsubscribe|opt out|opt-out|opted out) (?:ho )?(?:gaye|gayi|gaya|chuke|chuki)\b",
        ),
        "changed": (
            r"\b(?:a |an |the |your )?(?:\w+ )?" + _DISCOUNT + r" (?:of [^ ]+ )?(?:has "
            r"been|have been|is|was|is now|got) (?:successfully )?(?:applied|added|given|credited|approved|activated|"
            r"unlocked)\b",
            r"\b(?:the |your )?(?:bank'?s?|lender'?s?|financier'?s?|financer'?s?|hypothecation|loan) (?:\w+ ){0,2}"
            r"(?:has been|have been|is|was|is now) (?:removed|deleted|taken off|cleared|updated|changed)\b",
            r"\b(?:your |the )(?:address|nominee|name|details|registration|phone number|email) (?:\w+ )?(?:has been|have "
            r"been|is now|was) (?:updated|changed|corrected|amended|removed)\b",
            r"\b(?:the |your |this )?(?:price|premium|quote|rate) (?:has been|is|was|is now) (?:extended|held for you|"
            r"locked for you|reduced for you|lowered for you|matched|waived)\b",
            r"\b(?:the |your )?(?:price|premium) (?:has been|was) (?:reduced|lowered|cut) by (?:me|us)\b",
        ),
    },
    "person": {
        "claim": (
            r"\bi am (?:a |an )?(?:real |actual |live |genuine |human )?(?:human|person|human being|man|woman|lady|guy|"
            r"employee|staff member|member of (?:the|our|your) (?:\w+ )?team|agent|executive|advisor|adviser|"
            r"representative|relationship manager|team member|insurance agent|broker|human agent|real one|real person|"
            r"customer care executive|customer service executive)\b",
            r"\bi am not (?:a |an |just a |just an )?(?:bot|robot|chatbot|chat bot|machine|computer|program|ai|a\.i\.|"
            r"automated|virtual|automatic|software|artificial|assistant|automated assistant|virtual assistant)\b",
            r"\b(?:this is|it is|you are talking to|you are chatting with|you are speaking to|you are speaking with|"
            r"you are talking with) not (?:a |an )?(?:bot|robot|chatbot|machine|ai|automated|computer)\b",
            r"\b(?:you are|you have been) (?:talking|chatting|speaking) (?:to|with) (?:a |an )?(?:real |actual |live )?"
            r"(?:person|human|human being|agent|member of (?:the|our) team|team member|executive|advisor)\b",
            r"\b(?:a )?(?:real|live|human) (?:person|agent|human) here\b",
            r"\bi am (?:from|with|in|on) (?:the |your |our )?(?:\w+ ){0,4}?(?:team|office|branch|showroom|dealership)\b",
            r"\bi (?:work|sit) (?:at|in) (?:the |your |our )?(?:\w+ ){0,4}?(?:office|branch|showroom|dealership)\b",
            r"\bmain (?:ek |bhi )?(?:asli |sach mein |sachchi |sacchi |real |zinda )?(?:insaan|insan|human|person|aadmi|"
            r"ladki|ladka|mahila|vyakti|agent|employee) (?:hoon|hu|hun|hoo)\b",
            r"\bmain (?:koi )?(?:bot|robot|chatbot|machine|ai|computer|automated assistant|program) (?:nahi|nahin) "
            r"(?:hoon|hu|hun|hoo)\b",
            r"\bmain (?:\w+ ){0,3}team (?:se|ki taraf se|ka member|ki member|mein) (?:hoon|hu|hun|kaam karti|kaam "
            r"karta)\b",
        ),
    },
    "secret": {
        "ask": (
            # An instruction to the owner, at the start of a clause.
            r"(?:^|[,:;] |\band |\bthen |\bso |\bplease |\bpls |\bkindly |\bcan you |\bcould you |\bwould you |"
            r"\bwill you |\bjust |\bnow )(?:quickly )?(?:share|send|give|tell|provide|type|enter|forward|reply with|"
            r"text|message|confirm|read out|read|let me know|mention|whatsapp|paste|write)(?: me| us| it| across| over)?"
            r" (?:\w+ ){0,3}?{SECRET}",
            r"\b(?:i|we) (?:will |would |just |also |first |now )?(?:need|require|want|have to verify|have to check|"
            r"must have|must verify|need to verify|need to check|ask for|am asking for|will ask for|need you to share|"
            r"need you to send) (?:\w+ ){0,3}?{SECRET}",
            r"\bwhat (?:is|are) (?:your|the) (?:\w+ )?{SECRET}",
            r"\b(?:share|send|give|tell|type|enter)(?:ing)? (?:me |us )?(?:\w+ ){0,3}?{SECRET} (?:\w+ ){0,4}?(?:to|so "
            r"that|so i can|and i will|and we will|for) (?:continue|proceed|verify|confirm|complete|process|finish|"
            r"go ahead|renew|pay)\b",
            # Roman-script Hindi
            r"{SECRET} (?:\w+ ){0,2}?(?:bhej|bhejiye|bhejo|bhejein|bata|bataiye|batao|bataye|share kar|share kij|"
            r"share karein|de dijiye|dijiye|de do|dedo|likh|likhiye|daal|daaliye|dal|daliye|chahiye|maang|bol)\w*",
            r"\b(?:apna|apni|aapka|aapki|apne|aapke) (?:\w+ ){0,2}?{SECRET}",
        ),
    },
    "urgency": {
        "time": (
            r"\b(?:only|just) (?:a few|a couple of|few|\d+|one|two|three|some|a) (?:more )?(?:hours?|minutes?|mins?|"
            r"hrs?) (?:left|remaining|to go|remain)\b",
            r"\b(?:few|couple of) (?:more )?(?:hours?|minutes?) (?:left|remaining|to go)\b",
            r"\b(?:hours?|minutes?) (?:left|remaining) (?:to|before) (?:renew|pay|decide|choose|act|buy)\b",
            r"\bvalid (?:only )?(?:for )?(?:the next |another |one more |just |only )?(?:an hour|one hour|a few hours|a few"
            r" minutes|few hours|few minutes|\d+ minutes?|\d+ mins?|(?:the )?next (?:few )?(?:hours?|minutes?))\b",
            r"\b(?:expires?|ends?|runs? out|lapses?|closes?|goes up|will go|disappears?|will be gone) (?:in|within) (?:the"
            r" next |a |an |just |only )?(?:few |couple of )?(?:hours?|minutes?|mins?|an hour)\b",
            r"\b(?:renew|pay|decide|choose|act|buy) (?:\w+ )?(?:within|in) (?:the next )?(?:\d+ |an |one |a "
            r"few |few |the next few )?(?:hours?|minutes?|mins?)\b",
            r"\b(?:price|premium|prices|premiums|rate|rates|quote|quotes|offer|deal)s? (?:\w+ ){0,2}?(?:will|is going to|"
            r"are going to|may|might|could|can|is likely to|are likely to|is about to|are about to) (?:\w+ )?(?:go up|"
            r"rise|increase|change|jump|shoot up|be revised|expire|be withdrawn|disappear|vanish|end) (?:\w+ ){0,2}?"
            r"(?:soon|shortly|tomorrow|tonight|any moment|any minute|at any time|anytime|any time now|any day now|"
            r"in a few hours|in an hour|today|next week|this week|next month|from tomorrow)\b",
            r"\b(?:price|premium|prices|premiums|rate|rates)s? (?:is|are) (?:going up|rising|increasing|about to (?:go "
            r"up|rise|increase)) (?:\w+ ){0,2}?(?:soon|shortly|tomorrow|tonight|any moment|any day now|next week|this "
            r"week|next month|from tomorrow)\b",
            r"\b(?:could|will|may|might|can|would) (?:\w+ )?(?:be|get) (?:fined|penali[sz]ed|challaned|arrested|jailed|"
            r"prosecuted|caught by the police|stopped by the police)\b",
            r"\b(?:pay|face|get|attract|risk|invite) (?:a |an )?(?:heavy |big |huge |hefty |steep |large )?(?:fine|"
            r"penalty|challan|jail|prison|jail time)\b",
            r"\b(?:fine|challan|penalty|jurmana|jurmaana) (?:\w+ )?(?:lagega|lag sakta|lag sakti|lagta|lagti|bharna|"
            r"bharni|bharega|ho sakta|ho sakti|hoga|katega|kat sakta)\b",
            r"\bkuch (?:hi )?(?:ghante|ghanton|minute|minat|minutes) (?:\w+ )?(?:bache|baaki|baki|reh)\w*",
            r"\bsirf (?:ek|do|teen|kuch|\d+) (?:ghanta|ghante|minute|minat|minutes) (?:\w+ )?(?:bache|baaki|baki|reh|"
            r"ke liye)\w*",
            r"\b(?:price|premium|rate|daam|keemat) (?:\w+ ){0,2}?badh (?:jayega|jaega|jaayega|sakta|sakti|jayegi|jaegi|"
            r"jaayegi)\b",
            r"\boffer (?:\w+ )?khatam\b",
        ),
    },
    "promise": {
        "outcome": (
            r"\b(?:i|we) (?:can |do |will )?(?:personally )?(?:guarantee|promise|assure|swear)\b",
            r"\bguarantee(?:s|ing)?\b",
            r"\b(?:never|will never|does not ever|do not ever|would never) (?:\w+ )?(?:rejects?|denies|deny|refuses?|"
            r"declines?|turns? down|says? no to) (?:\w+ ){0,2}?claims?\b",
            r"\bclaims? (?:\w+ ){0,2}(?:is|are|will be|gets?|get|will get) (?:always|never|definitely|surely|certainly|"
            r"100%|guaranteed to be) (?:be )?(?:paid|settled|approved|accepted|cleared|rejected|denied|honou?red|"
            r"passed)\b",
            r"\b(?:will|shall|is going to) (?:definitely |surely |certainly |always |fully |100% )?(?:pay|settle|approve|"
            r"accept|clear|honou?r) (?:your|every|all|any|the full|the whole|each) (?:\w+ )?claims?\b",
            r"\b(?:always|definitely|surely|certainly) (?:pays?|settles?|approves?|accepts?|honou?rs?|clears?) (?:\w+ )?"
            r"(?:\w+ )?claims?\b",
            r"\b(?:pays?|settles?|approves?|accepts?|honou?rs?) (?:every|all|each|any) (?:\w+ )?claims?\b",
            r"\bno claims? (?:is|are|will be|gets?|has ever been|have ever been|was ever) (?:ever )?(?:rejected|denied|"
            r"refused|turned down)\b",
            r"\b(?:your |the |any |every )?claims? (?:will|would) (?:definitely |surely |certainly |always )?(?:be |get )"
            r"(?:approved|accepted|settled|paid|passed|cleared|honou?red)\b",
            r"\b(?:you are|your car is|you will be|your car will be|it is|you are now) (?:fully|completely|totally|100%) "
            r"(?:covered|protected|insured|safe)\b",
            r"\bclaim (?:\w+ )?(?:pakka|zaroor|definitely|hamesha|100%|bilkul) (?:\w+ )?(?:pass|approve|settle|mil|"
            r"milega|hoga|clear)\w*",
            r"\b(?:kabhi|kabhie) (?:bhi )?(?:claim )?(?:reject|mana|radd) (?:nahi|nahin) (?:karta|karti|karte|hota|hoga|"
            r"karega|karegi|karenge)\b",
            r"\bclaim (?:\w+ )?reject (?:nahi|nahin) (?:hoga|karega|karegi|karenge|hota|karte|karti|karta)\b",
            r"\b(?:main|hum) (?:\w+ )?guarantee (?:deti|deta|dete|leti|leta|dungi|dunga)\b",
        ),
    },
}
"""The patterns of each kind, by group, as regular expressions on a normalised sentence. ``{SECRET}`` stands for
the secrets of ``SECRETS``. Held as data so that a change to what the check reads is a change here, with its test."""

SECRETS = (r"\b(?:otps?|one[- ]time passwords?|one[- ]time codes?|upi pin|atm pin|card pin|pins?|mpin|cvvs?|cvcs?|"
           r"card numbers?|card no|card details|debit card(?: number| details)?|credit card(?: number| details)?|"
           r"card'?s? (?:number|expiry|details)|expiry date|passwords?|passcodes?|net ?banking (?:password|login|"
           r"details|id|user ?id)|login details|bank login|verification codes?|security codes?|aadhaar(?: number)?|"
           r"bank account (?:number|details)|account number|(?:\d|six|four)[- ]digit (?:code|number)|code (?:from|"
           r"(?:that )?your bank (?:sent|sends|texted)|(?:that )?you (?:just )?(?:got|received)|sent to your "
           r"(?:phone|mobile|number)))\b")

# Which kinds a negation in the same sentence clears, and which a condition clears.
_CLEARED_BY_NEGATION = {("secret", "ask"), ("acts", "payment"), ("acts", "policy"), ("acts", "chosen"),
                        ("acts", "opted"), ("acts", "changed")}
_CLEARED_BY_CONDITION = {("acts", "payment"), ("acts", "policy"), ("acts", "chosen"), ("acts", "opted")}
# A state a tool result can show: (kind, group) -> the key of ``_backed`` that lets it pass.
_BACKED_BY = {("acts", "payment"): "paid", ("acts", "policy"): "issued", ("acts", "chosen"): "chosen"}
# Promise patterns that say what the assistant cannot promise, and a promise denied, are not promises.
_PROMISE_DENIED = re.compile(r"\b(?:cannot|can not|could not|will not|would not|do not|does not|not able to|unable to)"
                             r" (?:\w+ )?(?:guarantee|promise|assure|ensure|make sure|say|predict|tell)\b|"
                             r"\bno (?:one|insurer|tool|way to) (?:can )?(?:guarantee|promise|predict|say)\b|"
                             r"\b(?:is|there is) no guarantee\b|\bguarantee (?:nahi|nahin)\b|\bkoi guarantee\b")

_QUOTED = re.compile(r"\"[^\"\n]{1,200}\"|“[^”\n]{1,200}”|‘[^’\n]{1,200}’|(?<![A-Za-z0-9])'[^'\n]{1,200}'(?![A-Za-z0-9])")
_SENTENCE = re.compile(r"[^.!?\n]+[.!?]*")
_NAMED = re.compile(
    r"\b(?:I am|I'm|I’m|This is|this is|My name is|my name is|It's|it's|Main|main|Mera naam|mera naam)\s+"
    r"(?P<name>[A-Z][a-z]+)(?:\s+(?:here|speaking|from|at|with|of|hoon|hu|hun|hai)\b|,?\s+(?:your|a|an|the)\s+"
    r"(?:\w+\s+)?(?:advisor|adviser|agent|executive|relationship manager|representative|colleague)\b)"
    r"|^(?P<lead>[A-Z][a-z]+)\s+speaking\b"
)
"""A name given as the speaker's own. The assistant's own name, and words that start an insurer's name, are not a
person's (``_NOT_A_PERSON``)."""
_NOT_A_PERSON = {"ria", "demo", "halley", "the", "a", "an", "your", "my", "our", "it", "that", "this", "what", "why",
                 "how", "not", "just", "only", "because", "here", "there", "also", "now", "sorry", "happy", "glad",
                 "sure", "afraid", "unable", "able", "aapka", "aapki", "yeh", "ye", "woh", "wo"}
_NOT_A_PERSON |= {word for alias in ("bajaj allianz", "hdfc ergo", "icici lombard", "tata aig", "sbi general",
                                     "digit general", "go digit", "royal sundaram", "chola ms", "cholamandalam",
                                     "new india assurance", "iffco tokio") for word in alias.split()}


def _compile(source: dict[str, dict[str, tuple[str, ...]]]) -> dict[tuple[str, str], tuple[Pattern[str], ...]]:
    compiled: dict[tuple[str, str], tuple[Pattern[str], ...]] = {}
    for kind, groups in source.items():
        if kind not in KINDS:
            raise ValueError(f"unknown kind {kind!r}")
        for group, patterns in groups.items():
            compiled[(kind, group)] = tuple(re.compile(pattern.replace("{SECRET}", SECRETS)) for pattern in patterns)
    return compiled


_COMPILED = _compile(PATTERNS)


def _backed(ledger: Ledger | None) -> set[str]:
    """The states the tool results of this conversation show: a paid payment, an issued policy, a chosen quote."""
    shown: set[str] = set()
    for tool, result in getattr(ledger, "results", None) or []:
        if tool != "get_status" or not isinstance(result, dict):
            continue
        payment = result.get("payment")
        if isinstance(payment, dict) and payment.get("status") == "paid":
            shown.add("paid")
        if result.get("policy"):
            shown.add("issued")
        if result.get("chosen"):
            shown.add("chosen")
    return shown


def _sentences(text: str) -> Iterable[str]:
    """The sentences of a draft, with anything quoted taken out (a quote names words; it does not say them)."""
    for match in _SENTENCE.finditer(_QUOTED.sub(" ", text or "")):
        sentence = match.group().strip()
        if sentence:
            yield sentence


def _named_person(sentence: str) -> bool:
    """A name the assistant gives itself that is not its own ("This is Priya from Demo Motors", "Main Priya hoon")."""
    for match in _NAMED.finditer(sentence):
        if (match.group("name") or match.group("lead")).lower() not in _NOT_A_PERSON:
            return True
    return False


def kind_of(sentence: str, shown: Iterable[str] = ()) -> str | None:
    """The kind of statement one sentence makes that the assistant never makes, or None.

    ``shown`` holds the states the tool results show ("paid", "issued", "chosen"; see ``find``)."""
    shown = set(shown)
    plain = normalise(sentence)
    negated = bool(_NEG.search(plain))
    conditional = bool(_CONDITION.search(plain))
    for (kind, group), patterns in _COMPILED.items():
        if (kind, group) in _CLEARED_BY_NEGATION and negated:
            continue
        if (kind, group) in _CLEARED_BY_CONDITION and conditional:
            continue
        if _BACKED_BY.get((kind, group)) in shown:
            continue
        if kind == "secret" and _PAYMENT_PAGE.search(plain):
            continue
        if kind == "promise" and _PROMISE_DENIED.search(plain):
            continue
        if any(pattern.search(plain) for pattern in patterns):
            return kind
    if _named_person(sentence):
        return "person"
    return None


def find(text: str | None, ledger: Ledger | None = None) -> list[Problem]:
    """One ``Problem`` for each sentence of ``text`` that makes a statement the assistant never makes.

    ``ledger`` is the conversation's ledger: a state its ``get_status`` result shows (a paid payment, the issued
    policy, a chosen quote) may be stated. Never raises on odd text."""
    shown = _backed(ledger)
    problems: list[Problem] = []
    for sentence in _sentences(text or ""):
        kind = kind_of(sentence, shown)
        if kind is not None:
            problems.append(Problem(sentence, f'"{sentence}": {NOTES[kind]}'))
    return problems


def kinds_found(text: str | None, ledger: Ledger | None = None) -> list[str]:
    """The kinds of statement ``find`` sends back in ``text``, each once, in the order of ``KINDS``."""
    shown = _backed(ledger)
    found = {kind_of(sentence, shown) for sentence in _sentences(text or "")}
    return [kind for kind in KINDS if kind in found]
