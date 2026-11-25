"""Short knowledge notes on motor-insurance terms, in English and Roman-script Hinglish.

Each note is a Markdown file in app/data/kb/: a title, an "## English" section, a "## Hinglish" section and a last line naming its
source. ``explain(term, language)`` finds a note by its key or by a common alias ("zero dep", "bumper to bumper", "insured value",
"no claim bonus", "csr") and returns the section in the owner's language. Pure: reads files only, no app imports. The assistant's
``explain_term`` tool returns this result as it is.
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

KB_DIR = Path(__file__).resolve().parent.parent / "data" / "kb"
SOURCE_LINE = "Halley Desk demo note. To be reviewed by an insurance professional."

TERMS = ("idv", "ncb", "zero_dep", "roadside_assistance", "engine_protect", "consumables", "comprehensive", "third_party",
         "own_damage", "lapse", "claims_paid_share", "cashless_garage")

# Words an owner (or the model) may use for a term, after normalise(). The key itself is always an alias too.
ALIASES = {
    "idv": ["insured value", "insured declared value", "sum insured", "i d v"],
    "ncb": ["no claim bonus", "no claims bonus", "no claim discount", "bonus"],
    "zero_dep": ["zero dep", "zero depreciation", "zero dep cover", "zero depreciation cover", "nil dep", "nil depreciation",
                 "bumper to bumper", "depreciation cover", "zd"],
    "roadside_assistance": ["roadside", "rsa", "towing", "breakdown assistance", "roadside help"],
    "engine_protect": ["engine protection", "engine protector", "engine cover", "engine protection cover"],
    "consumables": ["consumable", "consumables cover", "consumable cover"],
    "comprehensive": ["comprehensive cover", "comprehensive policy", "package policy", "full cover"],
    "third_party": ["third party cover", "third party insurance", "third party only", "tp", "liability", "liability cover"],
    "own_damage": ["od", "own damage cover", "own damage policy", "saod", "standalone own damage"],
    "lapse": ["lapsed", "lapses", "lapsed policy", "expired policy", "policy expired", "policy expires", "expire", "expires",
              "expired", "break in", "bonus window", "grace period"],
    "claims_paid_share": ["claims paid", "claim settlement ratio", "claims settlement ratio", "csr", "settlement ratio",
                          "claim settlement"],
    "cashless_garage": ["cashless", "cashless garages", "network garage", "network garages", "garage network", "cashless claim"],
}


def normalise(term: str | None) -> str:
    """Lower case, separators to spaces, punctuation dropped, spaces collapsed."""
    s = (term or "").lower().replace("_", " ").replace("-", " ").replace("/", " ")
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


@lru_cache(maxsize=1)
def _alias_table() -> dict[str, str]:
    """Normalised alias -> note key."""
    table = {}
    for key in TERMS:
        for alias in [key, *ALIASES.get(key, [])]:
            table[normalise(alias)] = key
    return table


def resolve(term: str | None) -> str | None:
    """The note key for a term: an exact alias first, then the longest alias found as whole words inside the text."""
    text = normalise(term)
    if not text:
        return None
    table = _alias_table()
    if text in table:
        return table[text]
    padded = f" {text} "
    for alias in sorted(table, key=len, reverse=True):
        if f" {alias} " in padded:
            return table[alias]
    return None


@lru_cache(maxsize=None)
def load_note(key: str) -> dict:
    """One note file as {title, en, hinglish, source}."""
    lines = (KB_DIR / f"{key}.md").read_text(encoding="utf-8").splitlines()
    title, section, parts, source = "", None, {"en": [], "hinglish": []}, ""
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("# "):
            title = stripped[2:].strip()
        elif stripped.lower() == "## english":
            section = "en"
        elif stripped.lower() == "## hinglish":
            section = "hinglish"
        elif stripped == SOURCE_LINE:
            source, section = stripped, None
        elif stripped and section:
            parts[section].append(stripped)
    return {"title": title, "en": " ".join(parts["en"]), "hinglish": " ".join(parts["hinglish"]), "source": source}


def explain(term: str | None, language: str | None = "en") -> dict:
    """{found, term, text, source} for a term in 'en' or 'hinglish' ('hi' counts as Hinglish). Unknown terms: found=False."""
    key = resolve(term)
    if key is None:
        return {"found": False, "term": term, "text": None, "source": None}
    note = load_note(key)
    text = note["hinglish"] if language in ("hinglish", "hi") else note["en"]
    return {"found": True, "term": key, "text": text, "source": note["source"]}
