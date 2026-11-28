"""RR-78 gate round 4: bracketed groups, 2-2-2-4 groupings and every kind of horizontal whitespace.

``(01582) 123456``, ``(98765) 43210``, ``98-76-54-3210``, ``+91 98-76-54-3210``, ``98.76.54.3210`` and
``98765<tab>43210`` are masked to their last two digits in the export (JSON and CSV) and in both
worksheet files. A d/m/yyyy date is kept only when it is a real date standing on its own, never when
it is the tail of a longer digit chain. Mobile-shaped digits are built at run time.
"""

from __future__ import annotations

import csv
import io
import re
from pathlib import Path
from typing import Any

import pytest

from app.review import masking

A, B = "98765", "43210"  # the two halves of a ten-digit mobile shape
TEN = A + B


def digits_of(text: str) -> str:
    return re.sub(r"\D", "", text)


def assert_masked(text: str, digits: str) -> None:
    flat = digits_of(text)
    assert digits not in flat and digits[:-2] not in flat, text
    assert "•" in text and flat.endswith(digits[-2:]), text


@pytest.mark.parametrize(
    "raw",
    [
        f"({A}) {B}", "(01582) 123456", f"({A[:3]}) {A[3:]} {B}", f"(0{A[:4]}) {A[4:]}{B}",
        f"{A[:2]}-{A[2:4]}-{A[4]}{B[:1]}-{B[1:]}", f"+91 {A[:2]}-{A[2:4]}-{A[4]}{B[:1]}-{B[1:]}",
        f"{A[:2]}.{A[2:4]}.{A[4]}{B[:1]}.{B[1:]}", f"{A[:2]}/{A[2:4]}/{A[4]}{B[:1]}/{B[1:]}",
        f"{A}\t{B}", f"{A} {B}", f"{A} {B}", f"{A} {B}", f"{A}  {B}", f"{A}·{B}",
        f"{A} / {B}", f"{A} . {B}", f"{A} - {B}", f"{A}−{B}", f"{A}－{B}", f"{A}–{B}",
        f"+91\t{A}\t{B}", f"+91 ({A}) {B}", f"[{A}] {B}",
    ],
)
def test_every_grouping_and_separator_is_masked(raw: str) -> None:
    out = masking.scrub_text(f"ring {raw} today")
    assert out.startswith("ring ") and out.endswith(" today")
    assert_masked(out, digits_of(raw))


@pytest.mark.parametrize(
    "keep",
    [
        "Paid 16/11/2026 10:30, again 16.11.2026 and 1-1-2027.",
        "Ends 2026-12-16 at 23:59; sent 2026-11-23T15:15:19+05:30.",
        "Policy DEMO-HDFC_ERGO-2025-100101; quote q-12-SBI_GENERAL; car HR26DM0404; renewal V2-RNW-000101.",
        "Premium ₹14,267; insured value ₹1,08,00,000; Rs. 1200000000; INR 1200000000; RS 1200000000.",
        "4 of 10 insurers, 8 Dec 2026 to 7 Dec 2027, 25% bonus, 1199 cc, 2022 model.",
    ],
)
def test_real_dates_amounts_and_our_ids_are_still_kept(keep: str) -> None:
    assert masking.scrub_text(keep) == keep


def test_a_date_shape_that_is_the_tail_of_a_longer_number_is_not_kept_as_a_date() -> None:
    out = masking.scrub_text("call 98-12-11-2026 now")  # 12-11-2026 looks like a date but follows "98-"
    assert digits_of(out) == "26"


def test_lower_case_rs_glued_to_digits_is_not_an_amount() -> None:
    assert_masked(masking.scrub_text(f"rs{TEN}"), TEN)


PROBES = (
    ("(01582) 123456", "01582123456"),
    (f"({A}) {B[:4]}1", A + B[:4] + "1"),
    (f"{A[:2]}-{A[2:4]}-{A[4]}2-{B[1:]}", A + "2" + B[1:]),
    (f"+91 {A[:2]}-{A[2:4]}-{A[4]}3-{B[1:]}", "91" + A + "3" + B[1:]),
    (f"{A[:2]}.{A[2:4]}.{A[4]}4.{B[1:]}", A + "4" + B[1:]),
    (f"{A}\t{B[:4]}5", A + B[:4] + "5"),
)


def test_the_probes_are_masked_through_the_phone_the_export_and_the_worksheet(
    client: Any, make_renewal: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RENEWALS_REVIEW_DIR", str(tmp_path / "reviews"))
    ids = []
    for text, _ in PROBES:  # one conversation per probe, as the gate ran it
        rid = make_renewal()["id"]
        ids.append(rid)
        assert client.post(f"/api/sim/conversations/{rid}/inbound", json={"kind": "text", "text": text}).status_code == 200

    for rid, (text, digits) in zip(ids, PROBES):
        as_json = client.get(f"/api/review/transcripts/{rid}")
        as_csv = client.get(f"/api/review/transcripts/{rid}?format=csv")
        assert as_json.status_code == 200 and as_csv.status_code == 200
        owner = [m["text"] for m in as_json.json()["conversations"][0]["messages"] if m["direction"] == "in"]
        assert len(owner) == 1
        assert_masked(owner[0], digits)
        rows = [row for row in csv.DictReader(io.StringIO(as_csv.text)) if row["direction"] == "in"]
        assert rows[0]["text"] == masking.csv_cell(owner[0])  # formula-safe: a leading + gets an apostrophe
        assert digits[:-2] not in digits_of(as_json.text) and digits[:-2] not in digits_of(as_csv.text)

    posted = client.post("/api/review/worksheets", json={"week": "2026-W48", "seed": "probe", "size": 20})
    assert posted.status_code == 201
    for name in (posted.json()["file"], posted.json()["json_file"]):
        body = (tmp_path / "reviews" / name).read_text(encoding="utf-8")
        flat = digits_of(body)
        for _, digits in PROBES:
            assert digits[:-2] not in flat, (name, digits)
