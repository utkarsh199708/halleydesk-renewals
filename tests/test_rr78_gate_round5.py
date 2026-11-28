"""RR-78 gate round 5: invisible format characters inside a phone number.

A zero-width space, a directional mark, a word joiner, a byte-order mark or a soft hyphen between the
digit groups (web pages add them to stop auto-linking, and copy-paste keeps them) must not stop the
masking. Every Unicode format character (category Cf) counts as invisible, however many stand in a row.
The characters are written as escapes, so none sits invisibly in this file.
"""

from __future__ import annotations

import csv
import io
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any

import pytest

from app.review import masking

A, B = "98765", "43210"
TEN = A + B

ZWSP, LRM, RLM, ZWNJ, ZWJ, WJ, LRI, PDI, BOM, SHY = (
    "​", "‎", "‏", "‌", "‍", "⁠", "⁦", "⁩", "﻿", "­",
)
LRE, PDF = "‪", "‬"


def digits_of(text: str) -> str:
    return re.sub(r"\D", "", text)


def assert_masked(text: str, digits: str) -> None:
    flat = digits_of(text)
    assert digits[:-2] not in flat, ascii(text)
    assert "•" in text and flat.endswith(digits[-2:]), ascii(text)


@pytest.mark.parametrize("mark", [ZWSP, LRM, RLM, ZWNJ, ZWJ, WJ, LRI, PDI, BOM, SHY, "᠎", "⁡", "͏",
                                  "⠀", "️", "\U000e0020"])
def test_an_invisible_character_between_the_groups_does_not_stop_masking(mark: str) -> None:
    assert_masked(masking.scrub_text(f"ring {A}{mark}{B} now"), TEN)
    assert_masked(masking.scrub_text(f"ring {A}{mark} {B} now"), TEN)
    assert_masked(masking.scrub_text(f"ring {A} {mark}{mark}{mark} - {mark}{mark} {B} now"), TEN)


def test_a_zero_width_space_between_every_digit_is_masked() -> None:
    assert_masked(masking.scrub_text("ring " + ZWSP.join(TEN) + " now"), TEN)
    assert_masked(masking.scrub_text("ring " + (ZWSP * 8).join(TEN) + " now"), TEN)


def test_directional_marks_around_a_grouped_number_are_masked() -> None:
    assert_masked(masking.scrub_text(f"+91{LRE} {A}{PDF} {B}"), "91" + TEN)
    assert_masked(masking.scrub_text(f"{LRI}+91 {A} {B}{PDI}"), "91" + TEN)


def test_every_format_character_in_unicode_is_treated_as_invisible() -> None:
    missed = []
    for code in range(sys.maxunicode + 1):
        ch = chr(code)
        if unicodedata.category(ch) != "Cf":
            continue
        if digits_of(masking.scrub_text(f"x {A}{ch}{B} y"))[:-2] == TEN[:-2]:
            missed.append(f"U+{code:04X}")
    assert not missed, missed


def test_invisible_characters_do_not_unmask_the_keep_list() -> None:
    for keep in ("Paid 16/11/2026 10:30.", "Premium ₹14,267; Rs. 1200000000.", "Policy DEMO-HDFC_ERGO-2025-100101."):
        assert masking.scrub_text(keep) == keep


PROBES = (
    (f"{A}{ZWSP}{B[:4]}1", A + B[:4] + "1"),
    (f"{A}{LRM}{B[:4]}2", A + B[:4] + "2"),
    (f"{A}{WJ} {B[:4]}3", A + B[:4] + "3"),
    (f"{A}{SHY}{B[:4]}4", A + B[:4] + "4"),
    (f"+91{LRE} {A}{PDF} {B[:4]}5", "91" + A + B[:4] + "5"),
)


def test_the_probes_are_masked_everywhere_a_transcript_leaves(
    client: Any, make_renewal: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RENEWALS_REVIEW_DIR", str(tmp_path / "reviews"))
    ids = []
    for text, _ in PROBES:  # one conversation per probe, as the gate ran it
        rid = make_renewal()["id"]
        ids.append(rid)
        assert client.post(f"/api/sim/conversations/{rid}/inbound", json={"kind": "text", "text": text}).status_code == 200

    bodies = []
    for rid, (_, digits) in zip(ids, PROBES):
        as_json = client.get(f"/api/review/transcripts/{rid}")
        as_csv = client.get(f"/api/review/transcripts/{rid}?format=csv")
        assert as_json.status_code == 200 and as_csv.status_code == 200
        owner = [m["text"] for m in as_json.json()["conversations"][0]["messages"] if m["direction"] == "in"]
        assert len(owner) == 1
        assert_masked(owner[0], digits)
        rows = [row for row in csv.DictReader(io.StringIO(as_csv.text)) if row["direction"] == "in"]
        assert rows[0]["text"] == masking.csv_cell(owner[0])
        bodies += [as_json.text, as_csv.text]

    for url in ("/api/review/transcripts?from=2026-11-23&to=2026-11-29", "/api/review/transcripts?from=2026-11-23&to=2026-11-29&format=csv",
                "/api/review/sample?week=2026-W48&seed=probe&size=20"):
        response = client.get(url)
        assert response.status_code == 200, url
        bodies.append(response.text)

    posted = client.post("/api/review/worksheets", json={"week": "2026-W48", "seed": "probe", "size": 20})
    assert posted.status_code == 201
    for name in (posted.json()["file"], posted.json()["json_file"]):
        bodies.append((tmp_path / "reviews" / name).read_text(encoding="utf-8"))

    for body in bodies:
        flat = digits_of(body)
        for _, digits in PROBES:
            assert digits[:-2] not in flat, digits


def test_a_long_run_of_spaces_between_the_groups_still_counts_as_one_separator() -> None:
    assert_masked(masking.scrub_text(f"ring {A}{' ' * 9}{B} now"), TEN)
    assert_masked(masking.scrub_text(f"ring {A} \t      {B} now"), TEN)


def test_a_joiner_between_letters_is_left_alone() -> None:
    hindi = "क्‍ष and क्‌ष"  # a Devanagari half form and its non-joining twin
    family = "\U0001f468‍\U0001f469‍\U0001f467"
    assert masking.scrub_text(f"{hindi} {family} done") == f"{hindi} {family} done"
