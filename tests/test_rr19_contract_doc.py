"""RR-19: the contract document names every field the adapter assumes, each with a question for v2.0's team."""

from __future__ import annotations

import re
from pathlib import Path

from app.v2 import client, validate

ROOT = Path(__file__).resolve().parent.parent
DOC = ROOT / "docs" / "v2-adapter-contract.md"
OPEN_ITEMS = "Open items: fields v2.0 may or may not hold"


def _text() -> str:
    return DOC.read_text(encoding="utf-8")


def _section(text: str, heading: str) -> str:
    match = re.search(rf"^(#+) [^\n]*{re.escape(heading)}[^\n]*$", text, re.M)
    assert match, heading
    level = len(match.group(1))
    rest = text[match.end():]
    end = re.search(rf"^#{{1,{level}}} ", rest, re.M)
    return rest[: end.start()] if end else rest


def test_the_open_items_section_lists_every_assumed_field_with_a_question():
    section = _section(_text(), OPEN_ITEMS)
    rows = {}
    for line in section.splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) >= 3 and cells[0].startswith("`"):
            rows[(cells[1], cells[0].strip("`"))] = line
    missing = [(kind, path) for kind, path, _spec in validate.assumed_fields() if (kind, path) not in rows]
    assert not missing, missing
    for key, line in rows.items():
        assert "?" in line, f"no question for {key}"


def test_the_doc_describes_the_adapter_transports_retries_and_validation():
    text = _text()
    adapter = _section(text, "The real-transport adapter")
    for words in ("An API we call", "A webhook they call", "A scheduled file", "idempotency", "backoff",
                  "Retry-After", "outbox", "whole rupees", "consent", "extra_fields", "contract stub", "127.0.0.1"):
        assert words.lower() in adapter.lower(), words
    for name in (client.API_TOKEN_ENV, client.WEBHOOK_SECRET_ENV, client.TRANSPORT_ENV, client.BASE_URL_ENV):
        assert name in adapter, name


def test_the_doc_names_no_real_host_brand_or_price():
    text = _text()
    for url in re.findall(r"https?://[^\s)`\"']+", text):
        assert re.match(r"https?://(demo\.example\.com|127\.0\.0\.1)", url), url
    for name in ("HDFC", "ICICI", "Bajaj", "Tata", "SBI", "Digit", "Royal", "Chola", "IFFCO", "New India"):
        assert not re.search(rf"\b{name}\b", text, re.I), name
    assert "₹" not in text and not re.search(r"\b(Rs\.?|INR)\s?\d", text)


def test_the_old_sentence_that_extras_are_ignored_is_gone():
    text = _text()
    assert "Unknown extra fields are accepted and ignored" not in text
    assert "kept and listed" in text


def test_the_renewed_policy_sample_adds_up_with_a_positive_bonus_discount():
    import json

    text = _text()
    start = text.index('"idempotency_key": "V2-RNW-000123-renewed_policy-1"')
    block = text[text.rindex("```json", 0, start) + len("```json"): text.index("```", start)]
    premium = json.loads(block)["new_policy"]["premium"]
    assert premium["ncb_discount"] >= 0
    assert premium["own_damage"] - premium["ncb_discount"] + premium["addons"] + premium["third_party"] == premium["net"]
    assert premium["net"] + premium["gst"] == premium["total"]
