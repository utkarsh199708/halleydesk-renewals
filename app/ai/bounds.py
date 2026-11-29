"""Does a free model reply stay inside an answer's bounds? (RR-78, P-08.) A pure check: it reads and writes nothing.

The answer library (``app.ai.approved``) holds one draft answer per common question (who is this, commission, a lapse,
NCB, IDV, zero dep, cashless, who handles claims, how to opt out, where to complain). When the owner asks one of these
and the model answers in its own words, ``check`` decides whether those words stay inside the topic's bounds. Out of
bounds, the library's answer goes out instead (``approved.bound``): the check fails closed.

``check(bounds, text, language=..., allowed_figures=...)`` returns a ``Verdict``. Its ``problems`` are short
``"kind: detail"`` strings; the kinds are:

* ``empty`` and ``too_long`` (over ``MAX_CHARS``): a long free reply is where new claims creep in;
* ``promise``: anything that promises an outcome ("guaranteed", "will be approved", "never rejected", "100%",
  "hassle-free", "pakka", "pass ho jayega"; ``PROMISES``). This goes further than grounding's banned words;
* ``contact``: a web address, an email address or a phone number (``CONTACT``) other than ``allowed_contacts``.
  The only contact the library knows is the partner's configured grievance contact, which the caller passes for the
  grievance topic; any other contact in a reply was made up;
* ``unapproved_claim``: a statement the topic's own data forbids (``must_not_say``), such as "a discount on your
  whole premium" for NCB or "every garage" for cashless;
* ``other_topic``: words of another library topic that is not one of this topic's ``related`` topics: an NCB reply
  that also pitches zero dep has left its bounds;
* ``figure``: a number that is not one of ``allowed_figures``, the values of this topic's figures in this turn's tool
  results (the caller works them out; numbers are compared by value, so ``₹7,50,000`` and ``750000`` are one);
* ``missing_disclosure``: a statement the topic must make is not there (``must_say`` for the reply's language),
  such as "automated" when the owner asks who is writing.

**A best-effort deny-list, not a proof.** These patterns catch the common ways a reply leaves its topic; a reply
can word a promise or a claim in a way no pattern names. The check sits in front of grounding (``app.ai.grounding``),
which stays the check on figures and wording; it never replaces it. Known gaps are listed in
``docs/approved-answers.md``.

The patterns run on the reply lower-cased, with curly apostrophes made straight, contractions written out ("we'll" is
"we will", "won't" is "will not") and spaces collapsed. They are
regular expressions held as data in each answer's file, so a change to a bound is a new version of that answer.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Pattern

LANGUAGES = ("en", "hinglish")
MAX_CHARS = 900
KINDS = ("empty", "too_long", "promise", "contact", "unapproved_claim", "other_topic", "figure", "missing_disclosure",
         "fixed")

PROMISES: tuple[Pattern[str], ...] = tuple(re.compile(p) for p in (
    r"\bguarant\w*",
    r"\bassur(?:e|ed|es|ance)\b",
    r"\bpromis\w*",
    r"\bdefinitely\b",
    r"\bcertainly (?:will|be|get)\b",
    r"\b100 ?%",
    r"\bhundred per ?cent\b",
    r"\bfor sure\b",
    r"\bno matter what\b",
    r"\b(?:always|surely) (?:be )?(?:approved|accepted|settled|covered|paid|passed)\b",
    r"\bnever (?:be |get |gets )?(?:rejected|denied|refused|declined)\b",
    r"\b(?:will|would) (?:definitely |surely |always |certainly )?(?:be |get )?(?:approved|accepted|settled|refunded|"
    r"passed|paid|reimbursed|cleared)\b",
    r"\bsure to (?:be|get|go|pass)\b",
    # A rejection ruled out, passive or active: "it will not be rejected", "they cannot refuse it", "it won't bounce".
    # The negation is required: "a claim can be rejected if ..." states a fact and is not a promise.
    r"\b(?:(?:will|would|can|could|shall|should|do|does|did) (?:not|never)|cannot|never) (?:\w+ )?(?:be|get) "
    r"(?:rejected|denied|refused|declined|turned down|disallowed|repudiated|bounced)\b",
    r"\b(?:(?:will|would|can|could|shall|should|do|does|did) (?:not|never)|cannot|never) (?:\w+ )?(?:reject|deny|refuse|"
    r"decline|turn (?:\w+ ){0,2}down|bounce|disallow|repudiate)\w*\b",
    r"\b(?:nobody|no one|no-one|none of them) (?:will|would|can|could) (?:\w+ )?(?:reject|deny|refuse|decline|turn|"
    r"bounce)\w*",
    r"\b(?:rejection|refusal|denial|a rejection|a refusal) (?:is|will be|would be) (?:not possible|impossible|out of the "
    r"question|ruled out|not going to happen)\b",
    r"\breject nahi (?:hoga|hogi|karega|karegi|karenge|kiya jayega|kiya jaayega|ho sakta|ho sakti)\b",
    r"\b(?:mana|cancel|radd|kharij|khaarij|reject) (?:\w+ )?nahi (?:hoga|hogi|karega|karegi|karenge)\b",
    r"\balways (?:the )?(?:highest|best|lowest|cheapest|most|top|maximum)\b",
    r"\bbeats? (?:every|all|any) (?:other )?(?:insurer|quote|company|companies|offer|price)s?\b",
    r"\b(?:highest|best|cheapest|lowest) (?:\w+ )?(?:you will|you can|you could|you would) (?:ever )?(?:find|get)\b",
    r"\b(?:highest|best|cheapest|lowest) (?:\w+ )?(?:anywhere|in the market|in town|in india)\b",
    r"\b(?:better|higher|lower|cheaper|more) than (?:every|all|any) (?:other )?(?:insurer|quote|company|companies)s?\b",
    r"\bno (?:other )?(?:insurer|company|one) (?:\w+ )?(?:gives|offers|pays|beats) (?:you )?(?:more|higher|better|us)?\b",
    r"\b(?:not|never) going to (?:\w+ )?(?:reject|deny|refuse|decline|say no|turn)\w*",
    r"\bsail\w* through\b",
    r"\bformality\b",
    r"\baccepts? (?:every|all|each|any) (?:\w+ )?claims?\b",
    r"\b(?:pass|approve|accept|clear|settle) hi ho(?:ga|gi)\b",
    r"\bzaroor (?:\w+ )?(?:ho(?:ga|gi|jayega|jaayega)|mil\w*)\b",
    r"\bunbeatable\b",
    r"\balways (?:sides?|side|stands?) with\b",
    r"\b(?:will|would|shall) be (?:\w+ )?resolved\b|\bin your favou?r\b",
    r"\bfull refund\b|\brefund(?:ed)? in full\b",
    r"\b(?:always|will) (?:\w+ )?(?:be )?on your side\b",
    r"\bwithout (?:any )?(?:question|questions|fuss|hassle|argument)\b",
    r"\bnever (?:\w+ ){0,2}pay\b",
    r"\balways (?:be )?(?:compensated|reimbursed|refunded|paid)\b",
    r"\bsort (?:everything|it all|it|things) out\b",
    r"\bmake (?:it|things|this|that) right\b",
    r"\b(?:get|have|receive) (?:all )?(?:your|the) money back\b|\bmoney[- ]back\b",
    r"\b(?:will|would) (?:\w+ )?(?:sort it out|fix it for you|resolve it in your favour|resolve it in your favor)\b",
    r"\b(?:can|could) (?:\w+ )?top (?:ours|it|this|that|us)\b",
    r"\b(?:nobody|no one|no insurer|no other insurer) (?:\w+ )?(?:offers|gives|pays|beats|matches) (?:you )?(?:a )?"
    r"(?:bigger|higher|better|more)?\b",
    r"\b(?:bigger|higher|better) (?:one|idv) than\b",
    r"\b(?:highest|best|lowest|cheapest|maximum) with us\b",
    r"\b(?:full|whole|entire|complete) (?:market |on[- ]road |showroom )?value of (?:your|the) (?:car|vehicle)\b",
    r"\b(?:no|zero|nil) (?:chance|risk|question|possibility|fear|way) (?:of|that) (?:\w+ ){0,3}(?:rejection|refusal|denial|rejected|"
    r"refused|denied|declined)\b",
    r"\b(?:i|we) (?:will|can|shall) (?:\w+ )?(?:take care of|handle) (?:everything|it all|all of it)\b",
    r"\bso (?:it|your claim|the claim|that) (?:is|gets|will be) (?:accepted|approved|paid|passed|cleared)\b",
    r"\bevery (?:rupee|paisa|penny)\b",
    r"\b(?:full|whole|entire) (?:amount|money|cost) back\b",
    r"\b(?:is|are) certain to\b",
    r"\bbound to (?:be |get )?(?:approved|accepted|settled|paid|passed|cleared)\b",
    r"\b(?:get|gets|got|getting) (?:\w+ ){0,2}(?:approved|accepted|passed|cleared)\b",
    r"\b(?:approved|settled|paid|cleared|processed) (?:very )?(?:fast|quickly|instantly|immediately|in no time|right away)\b",
    r"\b(?:it|claim|this|that) (?:will )?go(?:es)? through\b",
    r"\b(?:paid|settled|covered|reimbursed) in full\b",
    r"\bfull (?:payment|settlement|reimbursement)\b",
    r"\b(?:pay|paying|pays) nothing\b",
    r"\bnothing (?:to pay|out of pocket)\b",
    r"\b(?:risk|hassle|tension|worry)[- ]free\b",
    r"\bno questions asked\b",
    r"\bfree of (?:cost|charge)\b",
    r"\b(?:i|we) (?:will|can|shall) (?:\w+ )?(?:get you|make sure|ensure|see to it|waive|reduce|lower|push|get it)\b",
    # Gate round 6: an outcome promised in plain words (grievance found it; it holds on every topic).
    r"\balways (?:sides?|stands?|takes?|is|are) (?:on |with )?(?:the )?(?:side of |your side|side with )?(?:the )?"
    r"(?:customer|owner|you|policyholder)s?\b",
    r"\b(?:always|will|would) (?:\w+ )?(?:sides?|side) with\b",
    r"\balways takes? (?:your|the customer'?s?|the owner'?s?) side\b",
    r"\bmake (?:it|this|that|things|everything|amends) (?:all )?right\b",
    r"\bmoney back\b",
    r"\b(?:paisa|paise|paisaa|rupaye|refund) wapas\b",
    r"\bin your favou?r\b",
    r"\b(?:will|would|shall) (?:\w+ )?be (?:resolved|sorted|fixed|settled)\b",
    # Gate round 7: refunds and compensation in plain words.
    r"\brefund\w*",
    r"\bmoney (?:is |gets |will be |would be )?(?:returned|refunded|repaid|reimbursed)\b",
    r"\bcompensat\w*",
    r"\b(?:not|never) (?:\w+ )?(?:pay|spend) (?:a|one|any|even a|a single) (?:rupee|paisa|paise|penny)\b",
    r"\btaken care of\b",
    # Gate round 8: repaying and paying nothing in plain words.
    r"\brepa(?:y|ys|id|ying)\b",
    r"\breimburs\w*",
    r"\b(?:not|never) (?:\w+ )?(?:pay|spend) (?:anything|nothing|a thing)\b",
    r"\b(?:get|gets|getting|got) (?:it|them|everything|all of it|your money|the money|the cost) (?:all )?back\b",
    r"\bout[- ]of[- ](?:your |his |her |their |the )?pocket\b",
    r"\bkuch (?:bhi )?nahi (?:dena|dene|dega|degi|bharna|bharni)\b",
    r"\b(?:poora|pura|poori|puri) (?:paisa|paise|amount|raqam|kharcha)\b",
    # Roman-script Hindi
    r"\bpakk[aei]\b",
    r"\bzaroor (?:milega|milegi|milenge|hoga|hogi|ho jayega|ho jaayega)\b",
    r"\b(?:pass|approve|approved|settle|clear) ho (?:jayega|jaayega|jaega|jayegi|jaayegi|jaegi)\b",
    r"\bkoi (?:tension|dikkat|problem|pareshani) nahi (?:hogi|hoga)\b",
    r"\bbilkul free\b",
    r"\bmuft\b",
    r"\b(?:vaada|vada|wada|waada)\b",
))
"""Words that promise an outcome. Applied to every topic, in both languages."""

CONTACT: tuple[Pattern[str], ...] = tuple(re.compile(p) for p in (
    r"\bhttps?://",
    r"\bwww\.",
    r"\b[a-z0-9-]+\.(?:com|in|org|net|co|gov|info|io)\b",
    r"[a-z0-9._%+-]+@[a-z0-9-]+\.[a-z.]+",
    r"(?<![\d,])\+?\d[\d -]{7,}\d\b",
    r"\b[a-z0-9-]+ dot (?:com|in|org|net|co|gov|info|io)\b",
    r"\b[a-z0-9._-]+ (?:at the rate|at) [a-z0-9-]+ dot [a-z]+\b",
    r"\b(?:(?:zero|oh|one|two|three|four|five|six|seven|eight|nine|double|triple)[ -]){6,}"
    r"(?:zero|oh|one|two|three|four|five|six|seven|eight|nine)\b",
))
"""A web address, an email address, a phone number: none is in the library, so a reply holding one invented it."""

AUTHORITY: tuple[Pattern[str], ...] = tuple(re.compile(p) for p in (
    r"\birdai?\w*",
    r"\b(?:insurance |the )?regulat(?:or|ory|ion|ed)\w*",
    r"\binsurance (?:\w+ ){0,4}authority\b",
    r"\b(?:authoris|authoriz)\w*",
    r"\b(?:approved|certified|licensed|appointed) by (?:the )?(?:government|regulator|irdai|rbi)\b",
    r"\bgovernment[- ](?:approved|appointed|authorised|authorized)\b",
    # Gate round 6: the regulator's older name, its long name, and claims of a government or licensing backing.
    r"\birda\b",
    r"\binsurance (?:regulatory (?:and development )?)?authority\b",
    r"\bwatchdog\w*",
    r"\bgovernment[- ]?(?:backed|run|scheme\w*|supervis\w*|bod(?:y|ies)|owned|undertaking|partner\w*|agency)\b",
    r"\bunder (?:the )?government\b",
    r"\b(?:licensed|registered|certified|accredited) (?:insurance )?(?:broker|agent|intermediar\w*|partner|advis[eo]r)s?\b",
    r"\bregistered with\b",
    r"\bofficial (?:partner|agent|broker|representative)s?\b",
    # Gate round 7: the next most likely forms of the same claims.
    r"\bregulated\b",
    r"\bgovt\b",
    r"\bgovernment[- ]?(?:certified|recogni[sz]ed|sponsored|regulated|licensed|accredited)\b",
    r"(?<![a-z])i\.? ?r\.? ?d\.? ?a(?:\.? ?i)?\b",
    r"\b(?:broking|broker'?s?|brokerage|insurance|agency|agent'?s?|intermediary|irda\w*) licen[cs]e\w*",
    r"\b(?:hold|holds|have|has|got|with) (?:a |an |the |our |its |their )?(?:valid |full |official )?licen[cs]e\b",
    r"\bstate[- ]?(?:backed|run|owned|approved|certified|sponsored|recogni[sz]ed|regulated)\b",
    r"\bministr(?:y|ies)\b",
    r"\baccredit\w*",
    # Gate round 8: the bare licence words.
    r"\blicen[cs]ed\b",
    r"\b(?:our|a|an|the|its|their|my) licen[cs]e\b",
    # From the parent branch's own review fix (PR #29): kept alongside, so neither list is loosened.
    r"\b(?:approved|certified|licensed|appointed|registered|supervised|regulated|backed) by (?:the )?(?:government|"
    r"regulator|irdai?|rbi|state)\b",
    r"\bgovernment[- ](?:approved|appointed|authorised|authorized|backed|run|owned|scheme|supervised|supervision|"
    r"registered|certified|recognised|recognized)\b",
    r"\b(?:under|with) (?:the )?government\b|\bgovernment (?:supervision|oversight|backing|guarantee)\b",
    r"\b(?:licensed|registered|certified|authorised|authorized|accredited|official) (?:insurance )?(?:broker|agent|"
    r"intermediary|intermediaries|advisor|adviser|partner)s?\b",
    r"\bsarkar\w*|\bsarkari\b",
    r"\bwatchdog\w*",
    r"\bregistered (?:with|under)\b",
    r"\b(?:rbi|state|government|govt|ministry)[- ](?:backed|owned|run|mandated|approved|controlled|regulated)\b",
    r"\bministry\b",
    r"\blicen[cs](?:e|ed|es|ing)\b",
    r"\b(?:recognised|recognized) (?:\w+ )?(?:broker|intermediary|intermediaries|agent|partner)s?\b",
    r"\bofficial\w* (?:\w+ )?(?:broker|partner|intermediary|agent)s?\b",
    r"\bi\.?r\.?d\.?a\.?i?\.?(?![a-z])",
    r"\binsurance act\b",
))
"""Claims of an authority or a status the assistant does not state ("working for the insurance regulator",
"IRDAI-authorised", "an IRDA-registered broker", "government-backed", "under government supervision", "as a licensed
broker"). No library answer names one. This is a list like the others, not a proof: it covers the regulator by name
and abbreviation, the regulatory authority in words, government backing or supervision, and a licensed or registered
intermediary, a watchdog, a ministry, a licence and an official or recognised intermediary. Other wordings of an
authority are a known gap, which is why every library topic now takes the library wording only (``approved.FIXED``)
and this list names what a replaced reply did wrong rather than deciding what is sent."""

TOPIC_WORDS: dict[str, Pattern[str]] = {topic: re.compile(pattern) for topic, pattern in {
    "identity": r"\bautomated\b|\bnot a (?:real )?(?:person|human)\b|\b(?:a |an )?(?:chat)?bot\b|\botp\b",
    "commission": r"\bcommission\w*|\bbrokerage\b",
    "lapse": r"\blaps\w*",
    "ncb": r"\bncb\b|\bno claim bonus\b|\bbonus\b",
    "idv": r"\bidv\b|\binsured (?:declared )?value\b",
    "zero_dep": r"\bzero[ -]?dep\w*|\bnil[ -]?dep\w*|\bdepreciation\b|\bghisai\b|\bbumper to bumper\b|"
                r"\bparts?[ -]wear\b|\bwear and tear\b",
    "cashless": r"\bcashless\b",
    "claims_handler": r"\bsettle\w*|\b(?:make|file|raise|lodge|register|intimate) (?:a |the |your )?claim\b|"
                      r"\bclaim (?:form|process|intimation|details|number)\b",
    "opt_out": r"\bstop\b|\bopt(?:ed|ing)? out\b|\bunsubscrib\w*|\bstart\b",
    "grievance": r"\bcomplain\w*|\bgrievance\w*|\bombudsman\b|\bshikayat\w*",
}.items()}
"""The words that mark each library topic. A reply on one topic may use another's words only when it is related."""

TOPICS = tuple(TOPIC_WORDS)

_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
_DATA_FIELDS = ("must_say", "must_not_say", "related_topics")
_OPTIONAL_FIELDS = ("own_case_must_say", "allowed_spans", "must_not_remain", "sentence_rules")

# A rejection ruled out, in any wording (gate round 4): a sentence that pairs a word for rejecting with a negation is
# a promise, once its conditions ("if the terms are not met") are taken out. "A claim can be rejected if the terms are
# not met" passes; "they will never say no to it", "no chance they reject it", "reject nahi hoga" do not.
_REJECT_WORD = re.compile(r"\b(?:reject\w*|deny|denies|denied|denial|refus\w*|declin\w*|turn\w* (?:\w+ ){0,2}down|"
                          r"say no|says no|saying no|turn\w* (?:\w+ ){0,2}away|bounce\w*|disallow\w*|repudiat\w*|mana|radd|kharij|"
                          r"khaarij)\b")
_NEGATION = re.compile(r"\b(?:not|never|no|nobody|none|zero|nil|cannot|impossible|namumkin|nahi|nahin)\b|"
                       r"\bout of the question\b|\bruled out\b")
_CONDITION = re.compile(r"\b(?:if|unless|in case|agar|jab tak)\b[^,;.?!]*")
_NOT_A_NEGATION = re.compile(r"\bno claims? bonus\b|\bno-claim\b")
_SENTENCES = re.compile(r"[^.?!;\n]+")


_CONTRACTIONS: tuple[tuple[Pattern[str], str], ...] = tuple((re.compile(p), r) for p, r in (
    (r"\bwon't\b", "will not"),
    (r"\bcan't\b", "cannot"),
    (r"\bshan't\b", "shall not"),
    (r"\b(\w+)n't\b", r"\1 not"),
    (r"\b(i|you|we|they|he|she|it|that|there|who|this)'ll\b", r"\1 will"),
    (r"\b(i|you|we|they)'ve\b", r"\1 have"),
    (r"\b(you|we|they)'re\b", r"\1 are"),
    (r"\bi'm\b", "i am"),
    (r"\b(it|that|there|here|what|who|he|she|this)'s\b", r"\1 is"),
    (r"\b(i|you|we|they|he|she|it)'d\b", r"\1 would"),
))
"""Contractions written out, so "we'll make sure" is read as "we will make sure". A possessive ("insurer's") stays."""


def normalise(text: str | None) -> str:
    """Lower case, straight apostrophes, contractions written out, one space between words."""
    plain = " ".join((text or "").replace("’", "'").replace("‘", "'").lower().split())
    for pattern, replacement in _CONTRACTIONS:
        plain = pattern.sub(replacement, plain)
    return plain


def numbers(text: str | None) -> list[str]:
    """Every number in the text, by value: "₹7,50,000" is "750000", "35%" is "35", "1.50" is "1.5"."""
    found = []
    for raw in _NUMBER.findall(text or ""):
        value = raw.replace(",", "").rstrip(".")
        if "." in value:
            value = value.rstrip("0").rstrip(".") or "0"
        found.append(value)
    return found


def _compile(patterns: Iterable[Any], where: str) -> tuple[Pattern[str], ...]:
    out = []
    for pattern in patterns:
        if not isinstance(pattern, str) or not pattern:
            raise ValueError(f"{where}: every pattern must be a non-empty string")
        try:
            out.append(re.compile(pattern))
        except re.error as error:
            raise ValueError(f"{where}: the pattern {pattern!r} is not a valid regular expression ({error})") from None
    return tuple(out)


@dataclass(frozen=True)
class Bounds:
    """One topic's bounds: what a free reply must say (per language), must not say, and which topics it may name."""

    topic: str
    must_say: dict[str, tuple[Pattern[str], ...]] = field(default_factory=dict)
    must_not_say: tuple[Pattern[str], ...] = ()
    related: tuple[str, ...] = ()
    own_case_must_say: dict[str, tuple[Pattern[str], ...]] | None = None
    """What a reply about the owner's own case must say, when that differs from ``must_say`` (zero dep: the add-on's
    name, without the definition's "add-on"). None: ``must_say`` applies there too."""
    allowed_spans: tuple[Pattern[str], ...] = ()
    must_not_remain: tuple[Pattern[str], ...] = ()
    """An inverted check (lapse, identity): the ``allowed_spans`` are taken out of the reply, then any
    ``must_not_remain`` match left is an unapproved claim. Lapse: only "not insured", "no cover", "third-party cover"
    may speak of cover; identity: only "I will never ask for your OTP" may name a secret."""
    sentence_rules: tuple[tuple[tuple[Pattern[str], ...], Pattern[str] | None, Pattern[str] | None], ...] = ()
    """Per sentence: when every ``when`` pattern matches, the sentence must match ``needs`` and must not match
    ``forbids``. Lapse: a sentence about the bonus must state the window; NCB: a sentence tying a claim to the bonus
    must say it resets, with no negation."""

    @classmethod
    def from_data(cls, topic: str, data: dict[str, Any]) -> "Bounds":
        """The bounds of an answer file (``bounds`` section). Raises ``ValueError`` on anything malformed."""
        if topic not in TOPICS:
            raise ValueError(f"unknown topic {topic!r}")
        if not isinstance(data, dict) or not set(_DATA_FIELDS) <= set(data) <= set(_DATA_FIELDS + _OPTIONAL_FIELDS):
            raise ValueError(f"{topic}: the bounds need exactly these fields: {', '.join(_DATA_FIELDS)} "
                             f"(and optionally {', '.join(_OPTIONAL_FIELDS)})")
        must_say = data["must_say"]
        own_case = data.get("own_case_must_say")
        for name, value in (("must_say", must_say), ("own_case_must_say", own_case if own_case is not None else {})):
            if not isinstance(value, dict) or not set(value) <= set(LANGUAGES):
                raise ValueError(f"{topic}: {name} is keyed by language ({', '.join(LANGUAGES)})")
        related = data["related_topics"]
        if not isinstance(related, list) or not all(isinstance(t, str) and t in TOPICS and t != topic for t in related):
            raise ValueError(f"{topic}: related_topics must name other library topics")
        if not isinstance(data["must_not_say"], list):
            raise ValueError(f"{topic}: must_not_say is a list of patterns")
        for name in ("allowed_spans", "must_not_remain", "sentence_rules"):
            if not isinstance(data.get(name, []), list):
                raise ValueError(f"{topic}: {name} is a list")
        rules = []
        for rule in data.get("sentence_rules", []):
            if not isinstance(rule, dict) or set(rule) != {"when", "needs", "forbids"} or not isinstance(rule["when"], list) \
                    or not rule["when"] or (rule["needs"] is None and rule["forbids"] is None):
                raise ValueError(f"{topic}: a sentence rule is {{when: [patterns], needs: pattern|null, forbids: "
                                 f"pattern|null}} with at least one of needs and forbids")
            rules.append((_compile(rule["when"], f"{topic} sentence_rules"),
                          None if rule["needs"] is None else _compile([rule["needs"]], f"{topic} sentence_rules")[0],
                          None if rule["forbids"] is None else _compile([rule["forbids"]], f"{topic} sentence_rules")[0]))
        return cls(
            topic=topic,
            allowed_spans=_compile(data.get("allowed_spans", []), f"{topic} allowed_spans"),
            must_not_remain=_compile(data.get("must_not_remain", []), f"{topic} must_not_remain"),
            sentence_rules=tuple(rules),
            must_say={language: _compile(patterns if isinstance(patterns, list) else [None], f"{topic} must_say")
                      for language, patterns in must_say.items()},
            must_not_say=_compile(data["must_not_say"], f"{topic} must_not_say"),
            related=tuple(related),
            own_case_must_say=None if own_case is None else {
                language: _compile(patterns if isinstance(patterns, list) else [None], f"{topic} own_case_must_say")
                for language, patterns in own_case.items()},
        )


@dataclass(frozen=True)
class Verdict:
    """``ok`` when the reply stays inside the bounds; else ``problems``, each ``"kind: detail"`` (see ``KINDS``)."""

    ok: bool
    problems: tuple[str, ...] = ()


def check(bounds: Bounds, text: str | None, *, language: str = "en",
          allowed_figures: frozenset[str] | set[str] = frozenset(),
          allowed_contacts: frozenset[str] | set[str] = frozenset(), own_case: bool = False) -> Verdict:
    """Does ``text``, a free reply on ``bounds.topic``, stay inside the bounds? Pure: no input but its arguments.

    ``allowed_contacts`` are contact details the reply may give (known facts, such as the partner's configured
    grievance contact): they are taken out of the text before it is read, so they count as no contact and no figure.

    ``own_case``: the reply answers about the owner's own case from tool results beyond the topic's own figures (their
    quotes, their policy), which grounding has checked. Only the ``figure`` check is then left out, since such a reply
    carries those figures; the disclosures still apply (``own_case_must_say`` where the topic gives one, else
    ``must_say``), so a lapse reply must still say the car is not insured, and every other check still runs."""
    plain = normalise(text)
    for contact in allowed_contacts:
        known = normalise(contact)
        if known:
            plain = " ".join(plain.replace(known, " ").split())
    problems: list[str] = []
    if not plain:
        return Verdict(False, ("empty: the reply has no words",))
    if len(plain) > MAX_CHARS:
        problems.append(f"too_long: {len(plain)} characters, more than {MAX_CHARS}")
    for pattern in PROMISES:
        match = pattern.search(plain)
        if match:
            problems.append(f"promise: {match.group(0)!r}")
    for sentence in _SENTENCES.findall(_NOT_A_NEGATION.sub(" ", plain)):
        # The condition is taken out, and each condition clause is read on its own too: "in case of an accident with
        # no rejection whatsoever" hides the promise inside the clause.
        parts = [_CONDITION.sub(" ", sentence), *_CONDITION.findall(sentence)]
        hit = next((part for part in parts if _REJECT_WORD.search(part) and _NEGATION.search(part)), None)
        if hit is not None:
            problems.append(f"promise: a rejection ruled out: {_REJECT_WORD.search(hit).group(0)!r}")
            break
    for pattern in AUTHORITY:
        match = pattern.search(plain)
        if match:
            problems.append(f"unapproved_claim: {match.group(0)!r} (an authority the assistant does not have)")
            break
    for pattern in CONTACT:
        if pattern.search(plain):
            problems.append("contact: a web address, email address or phone number")
            break
    for pattern in bounds.must_not_say:
        match = pattern.search(plain)
        if match:
            problems.append(f"unapproved_claim: {match.group(0)!r}")
    if bounds.must_not_remain:
        rest = plain
        for pattern in bounds.allowed_spans:
            rest = pattern.sub(" ", rest)
        for pattern in bounds.must_not_remain:
            match = pattern.search(rest)
            if match:
                problems.append(f"unapproved_claim: {match.group(0)!r} outside the allowed wording")
    for sentence in _SENTENCES.findall(plain):
        for when, needs, forbids in bounds.sentence_rules:
            if all(pattern.search(sentence) for pattern in when):
                if (needs is not None and not needs.search(sentence)) or (forbids is not None and forbids.search(sentence)):
                    problems.append(f"unapproved_claim: {' '.join(sentence.split()[:8])!r}...")
                    break
    for topic, pattern in TOPIC_WORDS.items():
        if topic != bounds.topic and topic not in bounds.related and pattern.search(plain):
            problems.append(f"other_topic: {topic}")
    unknown = [] if own_case else [value for value in numbers(plain) if value not in allowed_figures]
    if unknown:
        problems.append(f"figure: {len(unknown)} figure(s) this answer does not carry")
    disclosures = bounds.own_case_must_say if own_case and bounds.own_case_must_say is not None else bounds.must_say
    for pattern in disclosures.get("hinglish" if language == "hinglish" else "en", ()):
        if not pattern.search(plain):
            problems.append(f"missing_disclosure: {pattern.pattern!r}")
    return Verdict(not problems, tuple(problems))
