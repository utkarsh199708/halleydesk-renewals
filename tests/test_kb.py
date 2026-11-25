"""Knowledge notes (app/data/kb) and app.ai.kb.explain. Stand-alone: runs with 'pytest --noconftest'."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from app.ai import kb  # noqa: E402
from app.ai.kb import SOURCE_LINE, TERMS, explain  # noqa: E402
from app.ai.language import detect  # noqa: E402

KB_DIR = ROOT / "app" / "data" / "kb"
NOTES = ("idv", "ncb", "zero_dep", "roadside_assistance", "engine_protect", "consumables", "comprehensive", "third_party",
         "own_damage", "lapse", "claims_paid_share", "cashless_garage")
FORBIDDEN_WORDING = ("best", "recommended", "top pick", "should buy", "guaranteed", "last chance", "hurry", "only today")
RUPEES = re.compile(r"₹|\brs\.?\s*\d|\brupees?\b|\binr\b|\blakh\b|\bcrore\b", re.IGNORECASE)


def insurer_phrases() -> list[str]:
    panel = json.loads((ROOT / "app" / "data" / "insurer_panel.json").read_text(encoding="utf-8"))["insurers"]
    phrases = set()
    for i in panel:
        phrases.update(p.lower() for p in [i["name"], i["short_name"], *i["aliases"]])
    return sorted(phrases)


def test_there_are_exactly_the_twelve_notes():
    assert sorted(p.stem for p in KB_DIR.glob("*.md")) == sorted(NOTES)
    assert set(TERMS) == set(NOTES)


@pytest.mark.parametrize("key", NOTES)
def test_each_note_is_short_bilingual_and_ends_with_its_source(key):
    text = (KB_DIR / f"{key}.md").read_text(encoding="utf-8")
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    assert lines[0].startswith("# ")
    assert "## English" in lines and "## Hinglish" in lines
    assert lines.index("## English") < lines.index("## Hinglish")
    assert lines[-1] == SOURCE_LINE
    body = [line for line in lines if not line.startswith("#") and line != SOURCE_LINE]
    assert len(" ".join(body).split()) < 60, "the note (both versions together) must stay under 60 words"
    note = kb.load_note(key)
    assert note["en"] and note["hinglish"] and note["source"] == SOURCE_LINE
    assert detect(note["en"]) == "en"
    assert detect(note["hinglish"]) == "hinglish"


@pytest.mark.parametrize("key", NOTES)
def test_no_note_holds_a_rupee_amount_an_insurer_name_or_sales_wording(key):
    text = (KB_DIR / f"{key}.md").read_text(encoding="utf-8")
    lowered = f" {re.sub(r'[^a-z0-9 ]+', ' ', text.lower())} "
    assert not RUPEES.search(text)
    assert not re.search(r"\d", text), "notes carry no figures: figures come from tools"
    for phrase in insurer_phrases():
        assert f" {phrase} " not in lowered, phrase
    for word in FORBIDDEN_WORDING:
        assert f" {word} " not in lowered, word


def test_the_lapse_note_names_the_bonus_window_without_a_number():
    text = (KB_DIR / "lapse.md").read_text(encoding="utf-8")
    assert "the bonus window" in text
    assert not re.search(r"\d", text)


def test_explain_zero_dep_in_english():
    result = explain("zero dep", "en")
    assert result["found"] is True and result["term"] == "zero_dep"
    assert result["text"] == kb.load_note("zero_dep")["en"]
    assert result["source"] == SOURCE_LINE


def test_explain_insured_value_in_hinglish():
    result = explain("insured value", "hinglish")
    assert result["found"] is True and result["term"] == "idv"
    assert result["text"] == kb.load_note("idv")["hinglish"]
    assert result["source"] == SOURCE_LINE
    assert explain("insured value", "hi")["text"] == result["text"]


def test_an_unknown_term_is_not_found():
    result = explain("warp drive", "en")
    assert result == {"found": False, "term": "warp drive", "text": None, "source": None}
    assert explain("", "en")["found"] is False
    assert explain(None, "en")["found"] is False


@pytest.mark.parametrize("term, key", [
    ("zero dep", "zero_dep"), ("Zero-Dep", "zero_dep"), ("bumper to bumper", "zero_dep"), ("insured value", "idv"),
    ("IDV", "idv"), ("no claim bonus", "ncb"), ("NCB", "ncb"), ("csr", "claims_paid_share"),
    ("claim settlement ratio", "claims_paid_share"), ("roadside_assistance", "roadside_assistance"), ("RSA", "roadside_assistance"),
    ("engine protection", "engine_protect"), ("consumables", "consumables"), ("comprehensive", "comprehensive"),
    ("third party", "third_party"), ("own damage", "own_damage"), ("lapsed policy", "lapse"), ("bonus window", "lapse"),
    ("cashless garage", "cashless_garage"), ("network garages", "cashless_garage"), ("What is zero dep?", "zero_dep"),
])
def test_aliases_resolve(term, key):
    assert explain(term, "en")["term"] == key


def test_every_note_resolves_by_its_own_key_in_both_languages():
    for key in NOTES:
        en, hi = explain(key, "en"), explain(key, "hinglish")
        assert en["found"] and hi["found"] and en["text"] != hi["text"]
