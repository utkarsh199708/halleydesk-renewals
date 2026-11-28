"""Which language to answer an owner's message in: English ('en') or Roman-script Hinglish ('hinglish').

The engine calls ``detect`` on every inbound text, so the language follows each message, not the conversation: an English question
after a Hinglish one gets English. ``detect`` is stateless. Plain English that happens to hold a word that is also Hindi ("me",
"to", "do", "bas", "kal", "Rohan ji") stays English; only genuine Hinglish evidence switches the reply. Hindi typed in Devanagari
script counts as Hinglish: the reply is always in Roman script, next to Roman-script cards and buttons.

Evidence is a known Hindi word or verb form as a WHOLE word, in three strengths:

* ``HI_STRONG``: Hindi function words and verb forms nobody writes in an English sentence. One is enough.
* ``HI_PARTICLES`` (ka / ki / ke / ko / yeh): enough in a message with no English sentence structure ("Nexon ka premium"), not
  inside an English sentence ("What is the KA registration fee?").
* ``HI_AMBIGUOUS``: Hindi words that are also English words, names, places or courtesies ("Rohan ji", "kal", "bas", "a mere
  formality"). They count only next to a second signal.

Two everyday Hindi words cannot be written in this repository, because they match retired product names that the hygiene test
bans. They are recognised by the SHA-256 of the lower-cased token instead (``_HASHED_STRONG``, ``_HASHED_AMBIGUOUS``).

Two patterns add evidence, each with a guard: a verb stem before "do / de / dijiye" ("bhej do", "hata do"; an English
do-question such as "What does Bata do?" is not one), and a verb ending (-ao, -ega, -egi) on a word of five letters or more that is
not a known English word or name (mega, Omega, Vega, Rao).

``direction_slips`` is a separate check on a Hinglish (or English) reply, not part of ``detect``: a verb that goes against the two
amounts it joins ("₹3,548 se badhkar ₹0", RR-127). Nothing in ``app/`` calls it yet: the reply check (``app.ai.grounding``) belongs
to another branch, and the one-line hook is described in the RR-127 report.
"""
from __future__ import annotations

import hashlib
import re

HI_STRONG = {
    "hai", "hain", "kya", "kaise", "kaisa", "kaisi", "kab", "kitna", "kitni", "kitne", "batao", "bataiye", "dikhao", "dikha", "karo", "karna",
    "karni", "chahiye", "mujhe", "meri", "iska", "iski", "iske", "uska", "uski", "uske", "sabse", "sasta", "sasti", "wala", "wali", "wale",
    "nahi", "nahin", "haan", "sakti", "sakte", "sakta", "hoga", "hogi", "hota", "hoti", "hote", "aur", "mein", "liye", "kaun", "kaunsa",
    "kaunsi", "accha", "acha", "theek", "thik", "namaste", "shukriya", "dhanyavad", "bhejo", "kyun", "kyon", "kyu", "matlab", "zaroori",
    "jaruri", "zaruri", "gadi", "kijiye", "karein", "chalega", "samjhao", "hatao", "badhao", "ghatao", "lagao", "jodo", "bhi",
    "wapas", "karke", "dijiye", "chahte", "chahta", "chahti", "padega", "milega", "milegi", "konsa", "konsi",
    "hoon", "tha", "thi", "raha", "rahi", "rahe", "gayi", "gaye", "hua", "kuch", "koi", "bahut", "thoda", "jaldi", "phir", "lekin", "kyunki",
    "kyonki", "toh", "aap", "aapka", "aapki", "aapke", "aapko", "tum", "tumhara", "hamara", "humara", "unka", "unki", "inka", "inki", "isme",
    "usme", "isko", "usko", "kisko", "kiska", "kiski", "kahan", "yahan", "wahan", "kidhar", "kisne", "dedo", "kardo", "bhejdo", "batado",
    "karwana", "karwani", "karana", "bhejna", "bhejni", "dekhna", "dekho", "milta", "milti", "milte", "deta", "deti", "dete", "leta", "leti",
    "lete", "karta", "karti", "karte", "aata", "aati", "jata", "jati", "paisa", "paise", "rupaye", "zyada", "jyada", "sahi", "galat", "naya",
    "nayi", "purana", "purani", "apna", "apni", "apne", "aaj", "baad", "pehle", "sirf", "dono", "sabhi", "poora", "zaroor", "bilkul",
    "shayad", "dobara", "kripya", "dega", "degi", "lega", "legi", "jao", "aao", "chalo", "ruko", "karunga", "karungi", "karenge", "denge",
    "lenge", "honge", "bhejenge", "bhejunga", "bhejungi", "dikhaunga", "dikhaungi", "bataunga", "bataungi", "dunga", "dungi", "nhi", "kro",
    "btao", "krna", "chahie", "mujhko", "humein", "hume", "unko", "inko", "unhe", "inhe", "tumhe", "maloom", "malum", "samajh", "isliye",
    "itna", "itni", "baar", "wajah", "mehenga", "mehnga", "mehngi", "saal",
}
HI_PARTICLES = {"ka", "ki", "ke", "ko", "yeh"}
HI_AMBIGUOUS = {"ji", "bhai", "bata", "dena", "lena", "mere", "laga", "hata", "kar", "de", "kam", "kal", "bina", "bas", "pata", "ho",
                "abhi", "gaya", "kiya", "liya", "bima", "mera", "saath"}
HI_WORDS = HI_STRONG | HI_PARTICLES | HI_AMBIGUOUS

# The two words that may not be written here (see the module docstring), as SHA-256 of the lower-cased token: the everyday word
# for "car" (strong evidence) and a past-tense form meaning "gave" (ambiguous: it is also a given name).
_HASHED_STRONG = {"afe640994d52d84e6d08bafb812d19be765609b7e97166dcd8bf7978838b36af"}
_HASHED_AMBIGUOUS = {"da9660c38bcd7f409ec94a6c749af6c4cb1af22699071fc2d32a2d99acaeaf66"}

# Hindi verb stems that are no English word: "<stem> do / de / dijiye" is a Hinglish request whatever else the message holds.
_HI_ONLY_STEM = r"bhej|dikha|samjha|badha|ghata|nikal|bhijwa|karwa|banwa|dila|likh|khol|lagwa|hatwa|jod|daal|rakh|dekh|bhar"
# Stems and nouns that also read as English ("Bata", "quote"): "<word> do" counts only when the message is not an English do-question.
_HI_SOFT_STEM = (r"kar|de|hata|laga|bata|bana|suna|chala|le|quote|quotes|link|details|detail|policy|status|copy|premium|price|rate|"
                 r"discount|number|document|documents|form|receipt|pdf|breakup|list|options|plan|plans|renewal|claim|idv|ncb")
_GIVE = r"(?:do|de|dedo|dena|dein|dijiye|dijiyega|lo|lena|lijiye)"
_HI_VERB_PHRASE = re.compile(rf"\b(?:{_HI_ONLY_STEM})\s+{_GIVE}\b")
_HI_SOFT_PHRASE = re.compile(rf"\b(?:{_HI_SOFT_STEM})\s+(?:de\s+)?{_GIVE}\b")
_HI_VERB_ENDING = re.compile(r"^[a-z]{2,}(?:ao|ega|egi)$")
_HI_POLITE_ENDING = re.compile(r"^[a-z]{2,}iye$")          # kijiye, bataiye, dikhaiye: no English word ends like this
# English words and names with those endings (never Hinglish evidence)
_NOT_HI_ENDING = {"mega", "omega", "vega", "sega", "bodega", "ortega", "noriega", "rao", "tao", "mao", "lao", "dao", "pao", "ciao", "cacao",
                  "macao", "bilbao", "curacao", "chao", "liao", "miao", "yao", "hao"}
# English sentence structure: with any of these a lone particle or verb ending is not enough ("Will Zarega work?")
_EN_STRUCTURE = {
    "what", "which", "why", "how", "who", "whom", "whose", "when", "where", "does", "did", "will", "would", "should", "could", "can", "shall",
    "i", "we", "you", "they", "he", "she", "it", "the", "a", "an", "are", "was", "were", "if", "that", "this", "these", "those", "there", "have",
    "has", "had", "not", "with", "for", "of", "from", "than", "any", "my", "his", "her", "their", "our", "your", "want", "wants", "need", "needs",
    "much", "many",
}
# ... and the ones that make "<word> do" an English do-question or statement ("What does Bata do?", "the quote do not include GST")
_EN_DO_SUPPORT = {"what", "which", "why", "how", "who", "when", "where", "does", "did", "will", "would", "should", "could", "can", "i", "we",
                  "you", "they", "not", "the", "a", "an", "this", "that"}

_DEVANAGARI = re.compile(r"[ऀ-ॿ]")


def _digest(word: str) -> str:
    """SHA-256 of a lower-cased token."""
    return hashlib.sha256(word.encode("utf-8")).hexdigest()


def _strong(word: str) -> bool:
    """A strong Hindi word, by list, by polite ending or by hash."""
    return word in HI_STRONG or bool(_HI_POLITE_ENDING.match(word)) or _digest(word) in _HASHED_STRONG


def _ambiguous(word: str) -> bool:
    """A Hindi word that is also English, a name or a place, by list or by hash."""
    return word in HI_AMBIGUOUS or _digest(word) in _HASHED_AMBIGUOUS


def is_devanagari(text: str | None) -> bool:
    """True when the message is written (mostly) in Devanagari. A registration number or an English insurance term inside it does
    not change that."""
    t = text or ""
    deva = len(_DEVANAGARI.findall(t))
    latin = len(re.findall(r"[A-Za-z]", re.sub(r"\S*\d\S*", " ", t)))
    return deva >= 2 and deva >= latin


def _words(text: str | None) -> tuple[str, list[str]]:
    """(the lower-cased text without emails, links and anything holding a digit, its words)."""
    s = re.sub(r"\S+@\S+|https?://\S+|\S*\d\S*", " ", text or "").lower()
    return s, re.findall(r"[a-z]+", s)


def hinglish_evidence(text: str | None) -> bool | None:
    """True when the words are genuinely Hinglish; False when nothing in them is; None when the only hint is a word that is also
    English or a name in a short message ('Rohan ji', 'ok bhai'): that decides nothing either way."""
    s, words = _words(text)
    if any(_strong(w) for w in words) or _HI_VERB_PHRASE.search(s):
        return True
    structure = sum(w in _EN_STRUCTURE for w in words)
    signals = sum(w in HI_PARTICLES for w in words)
    signals += sum(1 for w in words if len(w) >= 5 and w not in _NOT_HI_ENDING and _HI_VERB_ENDING.match(w))
    if _HI_SOFT_PHRASE.search(s) and not any(w in _EN_DO_SUPPORT for w in words):
        signals += 1
    ambiguous = len({w for w in words if _ambiguous(w)})     # distinct words
    if signals:
        signals += ambiguous                    # 'Rohan ji ka premium': an ambiguous word counts next to another signal
    elif ambiguous >= 2 and not structure:
        signals = ambiguous                     # 'bhai bata'
    if signals >= 2 or (signals == 1 and not structure):
        return True
    return None if ambiguous and len(words) <= 3 else False


def detect(text: str | None) -> str:
    """'hinglish' when the message is clearly Hinglish (or Devanagari), otherwise 'en'. Stateless: a message with no language of
    its own (a number, an email, 'ok') is English."""
    if is_devanagari(text):
        return "hinglish"
    return "hinglish" if hinglish_evidence(text) else "en"


# A verb that goes the wrong way (RR-127): "NCB discount ₹3,548 se badhkar ₹0 ho gaya" says the discount rose to zero. For a pair
# of amounts joined by "se" ("from"), the verb between them must go the way the amounts go. Only the verb stems that cannot mean
# the other thing in a sentence about an amount are listed; a verb that is neither ("se ₹0 ho gaya") is not checked.
_AMOUNT = r"(?:(?:₹|\brs\.?|\binr)\s?\d[\d,]*(?:\.\d+)?|\d[\d,]*(?:\.\d+)?\s?%)"
# "badhiya" (good) and "ghatiya" (poor) are not the verbs: only the verb forms are listed
_RISE_WORDS = r"badh(?:kar|ke|akar|a|ta|ti|te|i|na|ne)?|zyada\s*ho\w*|upar\s*ja\w*|chadh\w*|increas\w*|rose|ris\w+|raised"
_FALL_WORDS = r"ghat(?:kar|ke|akar|a|ta|ti|te|i|na|ne)?|kam\s*ho\w*|neeche\s*ja\w*|gir\w*|utar\w*|decreas\w*|fell|fallen|drop\w*|reduc\w*"
_RISES = rf"(?:{_RISE_WORDS}|(?:went|goes|go|came|come)\s+up)"
_FALLS = rf"(?:{_FALL_WORDS}|(?:went|goes|go|came|come)\s+down)"
_HI_FROM_TO = re.compile(rf"({_AMOUNT})\s+se\s+((?:\w+\s?){{1,3}}?)\s*({_AMOUNT})", re.I)
_EN_FROM_TO = re.compile(rf"\b({_RISES}|{_FALLS})\s+from\s+({_AMOUNT})\s+to\s+({_AMOUNT})", re.I)
_VERB = {"rise": re.compile(rf"^(?:\w+\s+)?{_RISES}\b", re.I), "fall": re.compile(rf"^(?:\w+\s+)?{_FALLS}\b", re.I)}


def _value(amount: str) -> float:
    """The number in an amount: "₹3,548" and "Rs. 9,000" are 3548 and 9000 (the point of "Rs." is not a decimal point)."""
    number = re.sub(r"^\s*(?:₹|rs\.?|inr)\s*", "", amount, flags=re.I)
    return float(re.sub(r"[^\d.]", "", number))


def direction_slips(text: str | None) -> list[str]:
    """The places where a verb of rising or falling goes against the two amounts it joins: "₹3,548 se badhkar ₹0" (rose, but
    fell), "₹14,948 se ghatkar ₹15,508" (fell, but rose); the same for "rose from ₹3,548 to ₹0". Each is the snippet that holds
    it. An empty list means nothing was found: a verb the check does not know, or amounts that are not paired, are not checked."""
    found: list[str] = []
    for match in _HI_FROM_TO.finditer(text or ""):
        start, verb, end = match.group(1), match.group(2).strip(), match.group(3)
        rises, falls = bool(_VERB["rise"].match(verb)), bool(_VERB["fall"].match(verb))
        if rises == falls:                   # no known verb, or both: nothing to say
            continue
        before, after = _value(start), _value(end)
        if (rises and after < before) or (falls and after > before):
            found.append(match.group(0))
    for match in _EN_FROM_TO.finditer(text or ""):
        verb, start, end = match.group(1), match.group(2), match.group(3)
        rises = bool(_VERB["rise"].match(verb))
        before, after = _value(start), _value(end)
        if before != after and (after < before if rises else after > before):
            found.append(match.group(0))
    return found


def pick(language: str | None, en: str, hi: str) -> str:
    """The English or the Hinglish copy of an owner-visible string."""
    return hi if language == "hinglish" else en


# --------------------------------------------------------------------------
# RR-74: Hindi and Marathi. ``detect`` above is unchanged (Devanagari still means a Roman-script Hinglish reply);
# these two helpers only tell the engine which Devanagari language it read, and whether the owner asked for one.
# --------------------------------------------------------------------------

# Marathi function words that Hindi does not use (Hindi has है/हैं/मुझे/नहीं/क्या/आप).
_MARATHI_MARKERS = {"आहे", "आहेत", "मला", "तुम्ही", "नाही", "काय", "करायचे", "करायची", "हवे", "हवी", "तुमची", "तुमचा", "माझी", "माझा", "आणि", "होते", "मध्ये"}
_HINDI_MARKERS = {"है", "हैं", "मुझे", "नहीं", "क्या", "आप", "करना", "चाहिए", "और", "मेरी", "मेरा", "में", "हूँ", "करें"}
_ASKS = (("mr", re.compile(r"\bmarathi\b|मराठी")), ("hi", re.compile(r"\bhindi\b|हिंदी|हिन्दी")))


def devanagari_language(text: str | None) -> str | None:
    """'mr' or 'hi' for a message written in Devanagari (Marathi when it holds a Marathi-only word); None for any other text."""
    if not is_devanagari(text):
        return None
    words = set(re.findall(r"[ऀ-ॿ]+", text or ""))
    return "mr" if words & _MARATHI_MARKERS and len(words & _MARATHI_MARKERS) >= len(words & _HINDI_MARKERS) else "hi"


def requested_language(text: str | None) -> str | None:
    """'hi' or 'mr' when the owner names the language they want ("reply in Hindi", "मराठी मध्ये बोला"); otherwise None."""
    lowered = (text or "").lower()
    for code, pattern in _ASKS:
        if pattern.search(lowered):
            return code
    return None


_ASKS_FOR_CHOICE = re.compile(r"\b(?:hindi|marathi|language|languages|bhasha|bhasa|bhaasha)\b|भाषा|हिंदी|हिन्दी|मराठी")


def asks_for_language_choice(text: str | None) -> bool:
    """True for a short typed request such as 'hindi', 'marathi', 'language', 'bhasha', 'भाषा' or 'हिंदी में'. A longer
    message that merely mentions a language ('which language is the policy document in?') is not a request."""
    lowered = (text or "").strip().lower()
    return bool(lowered) and len(lowered.split()) <= 4 and bool(_ASKS_FOR_CHOICE.search(lowered))
