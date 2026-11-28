"""RR-78 gate round 3: a phone number after an upper-case label and a dash, or with letters glued to it.

Owners write ``MOB NO-0000000182``, ``PH-+910000000181``, ``WA-910000000179`` and ``0000000180pls``.
Every one is masked to its last two digits, in the export and in the worksheet. The product's own ids
(policy numbers, payment references, v2.0 ids, quote ids, registrations) are still left alone.
The other numbers below are built at run time, so no real-looking mobile number sits in this file.
"""

from __future__ import annotations

import csv
import io
import re
from pathlib import Path
from typing import Any

import pytest

from app.review import masking, sampling

TEN = "98765" + "43210"  # a ten-digit mobile shape, built at run time
TWELVE = "91" + TEN


def masked_ok(text: str, digits: str) -> bool:
    """None of ``digits`` survives except its last two."""
    flat = re.sub(r"[^\d]", "", text)
    return digits not in flat and digits[:-2] not in flat


@pytest.mark.parametrize(
    "raw",
    [
        f"MOB-{TEN}", f"PH-{TEN}", f"NO-{TEN}", f"M-{TEN}", f"MOB-+{TWELVE}", f"MOB NO-{TEN}", f"MOB NO - {TEN}",
        f"call {TEN}x", f"ph{TEN}", f"{TEN[:5]}/{TEN[5:]}", f"{TEN[:5]}_{TEN[5:]}", f"PH-+{TWELVE}", f"WA-{TWELVE}",
        f"call me {TEN}pls", f"MOB:{TEN}", f"Mobile-{TEN}", f"Mob No-{TEN}", f"CONTACT_{TEN}", f"ID{TEN}ok",
    ],
)
def test_a_labelled_or_glued_phone_number_is_masked(raw: str) -> None:
    text = masking.scrub_text(raw)
    assert masked_ok(text, TEN), text
    assert text.count("•") >= 8 and re.sub(r"[^\d]", "", text).endswith("10")


def test_the_letters_around_a_masked_number_stay() -> None:
    assert masking.scrub_text("MOB NO-0000000182") == "MOB NO-••••••••82"
    assert masking.scrub_text("PH-+910000000181") == "PH-+••••••••••81"
    assert masking.scrub_text("call me 0000000180pls") == "call me ••••••••80pls"


@pytest.mark.parametrize(
    "keep",
    [
        "Policy DEMO-HDFC_ERGO-2025-100101, DEMO-SBI_GENERAL-2026-000101 and payment DEMO-PAY-0A1B2C.",
        "Renewal V2-RNW-000101, customer V2-CUS-000001, quote q-12-SBI_GENERAL, car HR26DM0404 and DL3CAB1234.",
        "Premium ₹14,267; insured value ₹1,08,00,000; a big one ₹1200000000 or Rs. 1200000000 or INR 1200000000.",
        "Ends 2026-12-16 at 23:59; sent 2026-11-23T15:15:19+05:30; paid 16/11/2026 10:30.",
    ],
)
def test_the_products_own_ids_amounts_and_dates_are_still_not_masked(keep: str) -> None:
    assert masking.scrub_text(keep) == keep


def test_labelled_numbers_are_masked_through_the_phone_into_the_export_and_the_worksheet(
    client: Any, make_renewal: Any, conn: Any, tmp_path: Path
) -> None:
    rid = make_renewal()["id"]
    sent = ("MOB NO-0000000182", "PH-+910000000181", "WA-910000000179", "call me 0000000180pls")
    for text in sent:
        assert client.post(f"/api/sim/conversations/{rid}/inbound", json={"kind": "text", "text": text}).status_code == 200
    as_json = client.get(f"/api/review/transcripts/{rid}")
    as_csv = client.get(f"/api/review/transcripts/{rid}?format=csv")
    assert as_json.status_code == 200 and as_csv.status_code == 200
    for digits in ("0000000182", "910000000181", "910000000179", "0000000180"):
        assert digits not in as_json.text and digits not in as_csv.text, digits
    texts = [m["text"] for m in as_json.json()["conversations"][0]["messages"] if m["direction"] == "in"]
    assert texts == ["MOB NO-••••••••82", "PH-+••••••••••81", "WA-••••••••••79", "call me ••••••••80pls"]
    rows = [row for row in csv.DictReader(io.StringIO(as_csv.text)) if row["direction"] == "in"]
    assert [row["text"] for row in rows] == texts

    worksheet = sampling.write_worksheet(sampling.draw_sample(conn, seed="s", week="2026-W48"), tmp_path)
    for path in (worksheet, worksheet.with_suffix(".json")):
        body = path.read_text(encoding="utf-8")
        for digits in ("0000000182", "910000000181", "910000000179", "0000000180"):
            assert digits not in body, (path.suffix, digits)


def test_a_year_below_1000_keeps_four_digits_in_the_week_label(conn: Any) -> None:
    assert sampling.parse_week("0001-W01")[0] == "0001-W01"
    assert sampling.week_counts(conn, "0001-W02")["week"] == "0001-W02"
