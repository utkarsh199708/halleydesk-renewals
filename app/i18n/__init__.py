"""Languages beyond English: Hindi ('hi') and Marathi ('mr') string tables, the remembered choice, and a lookup with English fallback.

English stays the default and the demo path: with no language chosen nothing in this package is used, so every message is
byte-identical to what it was. A language is chosen once by the owner (the choose-language card, ``app.engine.cards_lang``)
and stored on the renewal's ``language`` column. ``hinglish`` (Roman script) is an older code that keeps working elsewhere.

Every Hindi and Marathi line is marked ``pending native-speaker review`` (``REVIEW``) and listed by ``pending_review_keys``.
Nothing here invents an insurer term. The insurer's own translated CIS sheet is only a hook: ``cis_path`` returns the file path
the insurer supplied, or None.
"""
from __future__ import annotations

import sqlite3
from typing import Mapping

from app import clock

from app.i18n import hi, mr

DEFAULT = "en"
CHOICES = ("en", "hi", "mr")          # what an owner can pick
REVIEW = "pending native-speaker review"
NAMES = {"en": "English", "hi": "हिंदी", "mr": "मराठी"}

_TABLES: dict[str, Mapping[str, str]] = {"hi": hi.STRINGS, "mr": mr.STRINGS}

# English reference text for the keys that only this package adds (the card of the language choice and the template bodies).
ENGLISH_EXTRA: dict[str, str] = {
    "lang.ask": "Which language would you like to chat in?",
    "lang.button": "Choose language",
    "lang.set": "Okay, I will chat in English now. Tap Choose language any time to change it.",
    "row.lang_en": "English",
    "row.lang_hi": "हिंदी",
    "row.lang_mr": "मराठी",
    "tpl.intro": "Hi {first_name}, this is {name}, the automated renewal assistant of {partner}.",
    "tpl.name_first": "Ria",
    "tpl.name_again": "Ria again",
    "tpl.ends_in": "The insurance policy on your {vehicle} ends on {date}, in {days} days.",
    "tpl.ends_tomorrow": "The insurance policy on your {vehicle} ends tomorrow at midnight, on {date}.",
    "tpl.ends_today": "The insurance policy on your {vehicle} ends today at midnight, on {date}.",
    "tpl.expires": "Your policy expires on {date}; cover ends on that date.",
    "tpl.bought_through": "You bought this policy through {dealer}.",
    "tpl.followup_body": "After the end date the car is not insured. The buttons below show your policy details, or you can ask to be reminded later.",
    "tpl.ncb_grace": "No Claim Bonus is kept only if the policy is renewed within {grace} days of expiry.",
    "tpl.ncb_lapsed": "No Claim Bonus is kept only if the policy is renewed within {grace} days of expiry; your policy expired on {date}.",
    "tpl.lapsed": "The insurance policy on your {vehicle} ended on {date}, so the car is not insured now.",
    "tpl.third_party_law": "Third-party cover is required by law to drive.",
    "tpl.buttons_below": "The buttons below show your policy details.",
    "tpl.stop": "Reply STOP at any time to stop these messages.",
    "tpl.payment_received": "Payment of {amount} received. Reference {reference}. (Demo: simulated payment.)",
    "tpl.policy_issued": "Your policy is issued. {insurer}, policy number {number}, valid {start} to {end}.",
    "tpl.policy_doc": "The policy document is attached.",
    "tpl.policy_demo": "(Demo: issued by the simulator, standing in for the v2.0 platform. This is a sample policy, not a real one.)",
    "tpl.policy_footer": "Renewed through {dealer}. Reply here any time if you need help.",
    "tpl.payment_failed": "The payment did not go through. No money was taken.\nYou can try again with the same payment link.",
    "tpl.person_followup": "Hi {first_name}, a member of the {partner} team has an update on the renewal of your {vehicle}. Reply here to continue.",
    "tpl.btn.see_options": "View policy details",
    "tpl.btn.remind_later": "Remind me later",
    "tpl.btn.not_my_car": "Not my car",
    "tpl.btn.report_claim": "Report a claim",
    "tpl.link_retry": "Try payment again",
}


def normalise(code: str | None) -> str:
    """'en', 'hi' or 'mr'; anything else (None, 'fr', 'hinglish') is English for this package."""
    value = (code or "").strip().lower()
    return value if value in _TABLES else DEFAULT


def table(lang: str) -> Mapping[str, str]:
    """The strings of a language (empty for English: English lives in the cards and templates themselves)."""
    return _TABLES.get(lang, {})


def template_keys(lang: str) -> Mapping[str, str]:
    """Reference text of the package's own keys: English for 'en', else that language's ``tpl.*`` and ``lang.*`` lines."""
    if lang == DEFAULT:
        return ENGLISH_EXTRA
    return {k: v for k, v in table(lang).items() if k.startswith(("tpl.", "lang.", "row.lang_"))}


def t(key: str, lang: str | None = DEFAULT, **params: object) -> str:
    """The line ``key`` in ``lang`` filled with ``params``; English when the language or the key is missing."""
    code = normalise(lang)
    english = ENGLISH_EXTRA.get(key)
    text = table(code).get(key)
    if text is None:
        from app.engine import cards     # cards owns the English card strings (late import: cards imports this package)
        english = english if english is not None else cards.STRINGS[DEFAULT][key]
        text = english
    try:
        return text.format(**params)
    except (KeyError, IndexError, ValueError):
        fallback = english if english is not None else text
        return fallback.format(**params)


def table_status(lang: str) -> dict[str, object]:
    """Review status and key count of a table, for the report and the console."""
    return {"language": lang, "review": REVIEW, "keys": len(table(lang))}


def pending_review_keys(lang: str) -> list[str]:
    """Every key of the table: all of them are pending native-speaker review."""
    return sorted(table(lang))


# --------------------------------------------------------------------------
# The remembered choice (renewals.language)
# --------------------------------------------------------------------------


def get_language(conn: sqlite3.Connection, renewal_id: int) -> str:
    """The language this owner picked: 'en', 'hi' or 'mr' ('en' when none, or for the older 'hinglish' code)."""
    found = conn.execute("SELECT language FROM renewals WHERE id = ?", (renewal_id,)).fetchone()
    return normalise(found["language"]) if found else DEFAULT


def set_language(conn: sqlite3.Connection, renewal_id: int, code: str) -> None:
    """Remember the owner's choice and lock it, so a typed message never changes it. Takes ``conn`` and never commits."""
    if code not in CHOICES:
        raise ValueError(f"'{code}' is not a language the owner can choose.")
    conn.execute("UPDATE renewals SET language = ? WHERE id = ?", (code, renewal_id))
    conn.execute(
        "INSERT INTO settings (key, value, updated_at) VALUES (?, '1', ?) "
        "ON CONFLICT(key) DO UPDATE SET value = '1', updated_at = excluded.updated_at",
        (_lock_key(renewal_id), clock.iso(clock.now())),
    )


def _lock_key(renewal_id: int) -> str:
    return f"language_locked:{int(renewal_id)}"


def is_locked(conn: sqlite3.Connection, renewal_id: int) -> bool:
    """True when the owner picked a language: the engine then stops guessing it from each typed message."""
    return conn.execute("SELECT 1 FROM settings WHERE key = ?", (_lock_key(renewal_id),)).fetchone() is not None


def register_cards(register) -> None:
    """Add the Hindi and Marathi card strings to ``cards.STRINGS`` (the language-choice and template lines stay in this package).

    ``register`` is ``cards.register_language``. Keys the tables lack fall back to English at lookup time.
    """
    for code, strings in _TABLES.items():
        register(code, {k: v for k, v in strings.items() if not k.startswith(("tpl.", "lang.", "row.lang_"))})


# --------------------------------------------------------------------------
# The insurer's own translated CIS (customer information sheet): a hook only
# --------------------------------------------------------------------------

_CIS: dict[tuple[str, str], str] = {}


def register_cis(lang: str, insurer_code: str, path: str) -> None:
    """Record the file path of an insurer's own translated CIS. We never translate a CIS ourselves."""
    _CIS[(lang, insurer_code)] = path


def unregister_cis(lang: str, insurer_code: str) -> None:
    _CIS.pop((lang, insurer_code), None)


def cis_path(lang: str, insurer_code: str) -> str | None:
    """The insurer's own translated CIS file for this language, or None when the insurer gave us none."""
    return _CIS.get((lang, insurer_code))
