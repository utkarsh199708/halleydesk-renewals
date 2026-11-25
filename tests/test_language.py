"""Reply language (FR-21): English unless the owner's message is clearly Roman-script Hinglish, decided for each message.

Ported from Ria's detection tests and rewritten for a vehicle owner talking about a renewal. Plain English that holds words which
look Hindi ("me", "to", "do", "bas", "kal", a name) must stay English; genuine Hinglish must be detected. Stand-alone: runs with
'pytest --noconftest'.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.ai import language  # noqa: E402
from app.ai.language import detect, hinglish_evidence, is_devanagari, pick  # noqa: E402

ENGLISH = (
    "ok show me all insurers",
    "Can you show me the price without zero dep?",
    "Please send me the payment link",
    "What extra do I get with zero dep?",
    "What does zero dep do for me?",
    "How much do I save with the No Claim Bonus?",
    "Do I need to pay today?",
    "I want to keep my current insurer",
    "Rohan Mehta here, is my policy ready?",
    "This is Rohan Mehta, my car is DL3CAB1234",
    "Ananya Deshpande here, what do I do next?",
    "Kal from the dealer told me to renew early",
    "My friend Kal says to compare insurers first",
    "Bas from my office renewed with you last year",
    "My brother Bas drives the car too",
    "Call me tomorrow, I am busy today",
    "Does the Vega garage do cashless repairs?",
    "What data do you need from me?",
    "Nothing to do with me, wrong number",
    "My father Mr Rao owns this car",
    "A mere formality, please renew it",
    "Why is it costlier than last year?",
    "Can I talk to a person?",
    "I already paid, can you check?",
    "Who are you and how did you get my number?",
    "Send it to me on email",
    "Does SBI General do cashless at my dealer workshop?",
    "I had a claim in March, does that change the price?",
    "Is roadside assistance included for me?",
    "Do you have Tata AIG prices?",
    "Please remind me in 3 days",
    "I want to go with HDFC ERGO",
    "What is IDV and how is it worked out?",
    "I sold the car last month, please stop",
    "Thanks Ria, that helps me a lot",
    "Is the mega offer open to me?",
    "Remove the bank name, my loan is closed",
    "What does Bata do?",
    "Dena Bank loan on the car",
    "Lena Mehta is the nominee",
)

HINGLISH = (
    "premium itna zyada kyun hai is baar?",
    "aur zero dep kya hota hai?",
    "premium itna zyada kyun hai is baar? aur zero dep kya hota hai?",
    "IDV kya hota hai?",
    "NCB kya hota hai, short me batao",
    "Zero dep lena chahiye kya?",
    "price bhej do",
    "zero dep hata do",
    "renewal kab tak karna hai?",
    "haan",
    "payment link bhej do please",
    "Nexon ka comprehensive quote",
    "premium kitna padega",
    "policy kab milegi",
    "claim ka status dikhaiye",
    "sabse sasta kaunsa hai",
    "mujhe kisi se baat karni hai",
    "bank ka naam hata do, loan khatam ho gaya",
    "mera claim hua tha March mein",
    "kya main apna current insurer rakh sakti hoon?",
    "theek hai, SBI General wala dikhao",
    "band karo",
    "mat bhejo",
    "Rohan ji ka quote",
    "car ki policy kab khatam hogi?",
    "मेरी car का premium कितना है",
)

NO_LANGUAGE_OF_ITS_OWN = ("12345", "rohan.mehta@example.com", "hi", "cheapest", "Lena", "Bata", "Vega", "Omega", "ok", "", None,
                          "Rohan ji")


def test_plain_english_with_hindi_looking_words_stays_english():
    assert len(ENGLISH) >= 30
    for text in ENGLISH:
        assert detect(text) == "en", text


def test_roman_script_hinglish_is_detected():
    assert len(HINGLISH) >= 20
    for text in HINGLISH:
        assert detect(text) == "hinglish", text


def test_the_two_messages_of_the_hinglish_path():
    assert detect("premium itna zyada kyun hai is baar?") == "hinglish"
    assert detect("ok show me all insurers") == "en"


def test_a_bare_value_is_english():
    for text in NO_LANGUAGE_OF_ITS_OWN:
        assert detect(text) == "en", text


def test_language_follows_each_message():
    turns = ["See renewal options", "premium itna zyada kyun hai is baar?", "ok show me all insurers", "IDV kya hota hai?",
             "What data do you need?"]
    assert [detect(t) for t in turns] == ["en", "hinglish", "en", "hinglish", "en"]


def test_detect_is_stateless():
    for _ in range(3):
        assert detect("zero dep hata do") == "hinglish"
        assert detect("What extra do I get with zero dep?") == "en"


def test_one_ambiguous_word_decides_nothing():
    for text in ("Lena Mehta", "Bata showroom", "Dena Bank", "Rohan ji"):
        assert hinglish_evidence(text) is not True, text
        assert detect(text) == "en", text


def test_devanagari_counts_as_hinglish():
    assert is_devanagari("मेरी car का premium कितना है")
    assert not is_devanagari("premium kitna hai")
    assert detect("नमस्ते") == "hinglish"


def test_pick_returns_the_copy_for_the_language():
    assert pick("hinglish", "Done.", "Ho gaya.") == "Ho gaya."
    assert pick("en", "Done.", "Ho gaya.") == "Done."
    assert pick(None, "Done.", "Ho gaya.") == "Done."


def test_the_hashed_words_are_the_banned_ones_and_not_in_clear_text():
    banned = set(json.loads((ROOT / "tests" / "hygiene_hashes.json").read_text(encoding="utf-8")))
    hashed = language._HASHED_STRONG | language._HASHED_AMBIGUOUS
    assert hashed and hashed <= banned
    clear = language.HI_WORDS
    assert not {hashlib.sha256(w.encode()).hexdigest() for w in clear} & banned


def test_the_hash_lookup_is_used_for_evidence(monkeypatch):
    planted = hashlib.sha256(b"zqxcar").hexdigest()
    monkeypatch.setattr(language, "_HASHED_STRONG", {planted})
    assert detect("zqxcar ka premium") == "hinglish"
    assert detect("zqxcar") == "hinglish"
    monkeypatch.setattr(language, "_HASHED_STRONG", set())
    assert detect("zqxcar") == "en"
