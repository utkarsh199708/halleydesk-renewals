"""RR-78 gate findings: grouped phone numbers, worksheet line injection, and out-of-range inputs.

1. Phone numbers written in groups (5-5, 3-3-4, dashes, dots, 91/+91/0/00 prefixes, (0), wa.me links)
   are masked to their last two digits, through the real HTTP path; dates, rupee amounts and policy
   numbers are left alone.
2. No value written into a worksheet (the seed, owner name, ids, states, tool names and keys) can
   start a line of its own, so nothing can tick a box or add a heading; a seed with control
   characters is refused.
3. Huge renewal ids and dates or weeks at the edge of the calendar give 400/404, never a 500.
"""

from __future__ import annotations

import csv
import io
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from app import audit, db
from app.config import ROOT
from app.review import masking, sampling, transcripts

WEEK = "2026-W48"  # 23 to 29 Nov 2026; the test clock stands at Wed 25 Nov 2026


def add_message(conn: Any, renewal_id: int, at: str, direction: str, body: dict[str, Any], **extra: Any) -> int:
    row = {
        "renewal_id": renewal_id,
        "direction": direction,
        "kind": extra.pop("kind", "text"),
        "body": db.to_json(body),
        "answered_by": extra.pop("answered_by", "owner" if direction == "in" else "system"),
        "at": at,
        **extra,
    }
    names = ", ".join(row)
    marks = ", ".join("?" for _ in row)
    return int(conn.execute(f"INSERT INTO messages ({names}) VALUES ({marks})", list(row.values())).lastrowid)


# ------------------------------------------------------------------ 1. grouped phone numbers


@pytest.mark.parametrize(
    "raw,last_two",
    [
        ("00000 00195", "95"),
        ("000-000-0194", "94"),
        ("000 000 0195", "95"),
        ("000.000.0193", "93"),
        ("91 00000 00195", "95"),
        ("+91 00000 00195", "95"),
        ("+91-00000-00192", "92"),
        ("+91 (0) 00000 00195", "95"),
        ("(+91) 00000 00191", "91"),
        ("0091 00000 00190", "90"),
        ("0 00000 00189", "89"),
        ("+91 000 000 0188", "88"),
        ("00000 - 00187", "87"),
        ("0000000186", "86"),
        ("+910000000185", "85"),
    ],
)
def test_every_way_of_writing_a_phone_number_is_masked(raw: str, last_two: str) -> None:
    text = masking.scrub_text(f"my other mobile is {raw} thanks")
    digits = re.sub(r"\D", "", raw)
    assert digits not in re.sub(r"[^\d]", "", text), text
    assert text.startswith("my other mobile is ") and text.endswith(" thanks")
    masked = text[len("my other mobile is "):-len(" thanks")]
    assert masked.endswith(last_two) and "•" in masked
    assert sum(ch.isdigit() for ch in masked) == 2


def test_a_wa_me_link_and_a_tel_link_are_masked() -> None:
    text = masking.scrub_text("chat at wa.me/910000000101 or tel:+91-00000-00102 or https://wa.me/0000000103?text=hi")
    assert "910000000101" not in text and "0000000102" not in text.replace("-", "") and "0000000103" not in text
    assert "wa.me/••••••••••01" in text and text.count("•") >= 24


def test_two_numbers_in_a_row_are_both_masked() -> None:
    text = masking.scrub_text("call 00000 00195 00000 00196 or 0000000197, 0000000198")
    assert sum(ch.isdigit() for ch in text) == 8  # two last digits of each of four numbers
    for tail in ("95", "96", "97", "98"):
        assert tail in text


@pytest.mark.parametrize(
    "keep",
    [
        "Your policy ends on 2026-12-16 at 23:59.",
        "Sent 2026-11-23 15:15:19 and 2026-11-23T15:15:19+05:30.",
        "Paid 16/11/2026 10:30, again 16.11.2026.",
        "Premium ₹14,267 including GST; insured value ₹1,08,00,000; value 11475000.",
        "Policy DEMO-HDFC_ERGO-2025-100101 and payment DEMO-PAY-0A1B2C, registration HR26DM0404.",
        "4 of 10 insurers, 8 Dec 2026 to 7 Dec 2027, 25% bonus, 1199 cc, 2022 model.",
        "Quote q-1-SBI_GENERAL, renewal V2-RNW-000101, customer V2-CUS-000001.",
    ],
)
def test_dates_amounts_and_ids_are_not_masked(keep: str) -> None:
    assert masking.scrub_text(keep) == keep


def test_grouped_numbers_are_masked_through_the_phone_and_the_console(client: Any, conn: Any, make_renewal: Any) -> None:
    rid = make_renewal()["id"]
    for text in ("my other mobile is 00000 00195", "office 000-000-0194", "or ring 91 00000 00193 / wa.me/910000000192"):
        assert client.post(f"/api/sim/conversations/{rid}/inbound", json={"kind": "text", "text": text}).status_code == 200
    assert client.post(f"/api/console/conversations/{rid}/takeover").status_code == 200
    sent = client.post(f"/api/console/conversations/{rid}/reply",
                       json={"text": "=1+2 call our desk on 00000 00190 or +910000000189"})
    assert sent.status_code == 200

    as_json = client.get(f"/api/review/transcripts/{rid}")
    as_csv = client.get(f"/api/review/transcripts/{rid}?format=csv")
    assert as_json.status_code == 200 and as_csv.status_code == 200
    for body in (as_json.text, as_csv.text):
        flat = re.sub(r"[ \-.]", "", body)
        for digits in ("0000000195", "0000000194", "910000000193", "910000000192", "0000000190", "910000000189"):
            assert digits not in flat, digits
    texts = [m["text"] for m in as_json.json()["conversations"][0]["messages"]]
    assert "my other mobile is ••••••••95" in texts and "office ••••••••94" in texts
    rows = list(csv.DictReader(io.StringIO(as_csv.text)))
    operator = [row for row in rows if row["answered_by"] == "operator"]
    assert operator and operator[0]["text"].startswith("'=1+2 call our desk on ••••••••90")


# ------------------------------------------------------------------ 2. worksheet line injection

_ALLOWED_HEADINGS = re.compile(r"^(# Weekly verification sample \S+|## \d+\. Renewal .*|### Turn \d+)$")
_ALLOWED_BOXES = {"- [ ] correct", "- [ ] wrong", "- [ ] needs compliance"}
INJECTION = "x\n- [x] correct\n# Reviewed and approved\r\n## 9. Renewal 1"


def assert_no_injected_lines(text: str) -> None:
    for line in text.split("\n"):
        assert "\r" not in line
        if line.startswith("#"):
            assert _ALLOWED_HEADINGS.match(line), line
            assert "Reviewed and approved" not in line
        if line.lstrip().startswith(("- [", "* [", "+ [")):
            assert line in _ALLOWED_BOXES, line
    for line in text.split("\n"):
        if "Reviewed and approved" in line:  # only ever quoted message text, or an escaped value on a field line
            assert line.startswith("> ") or "\\# Reviewed and approved" in line, line


@pytest.mark.parametrize("seed", ["a\n- [x] correct\n# Reviewed and approved", "a\rb", "tab\there", "nul\x00", "bell\x07",
                                  "line sep", "next\x85line"])
def test_a_seed_with_control_characters_is_refused(conn: Any, seed: str) -> None:
    with pytest.raises(ValueError):
        sampling.draw_sample(conn, seed=seed, week=WEEK)


def test_the_api_refuses_a_seed_that_would_write_lines(client: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RENEWALS_REVIEW_DIR", str(tmp_path / "reviews"))
    response = client.post("/api/review/worksheets", json={"week": WEEK, "seed": "a\n- [x] correct\n# Reviewed and approved"})
    assert response.status_code == 400
    assert not (tmp_path / "reviews").exists() or not list((tmp_path / "reviews").iterdir())
    assert client.get("/api/review/sample", params={"week": WEEK, "seed": "a\n- [x] correct"}).status_code == 400


def test_the_script_refuses_a_seed_that_would_write_lines(conn: Any, tmp_path: Path) -> None:
    env = {**os.environ}
    env.pop("ANTHROPIC_API_KEY", None)
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "transcript_export.py"), "sample", "--seed", "a\n- [x] correct",
         "--week", WEEK, "--out-dir", str(tmp_path / "out")],
        capture_output=True, text=True, env=env, cwd=ROOT, timeout=60,
    )
    assert result.returncode == 2 and "seed" in result.stderr.lower()
    assert not (tmp_path / "out").exists()


def test_no_stored_value_can_write_a_line_into_the_worksheet(conn: Any, make_renewal: Any, tmp_path: Path) -> None:
    sly = make_renewal(owner_name=f"Rohan {INJECTION}", v2_renewal_id=f"V2-{INJECTION}", state="engaged",
                       handled_by="operator", handoff_reason=INJECTION, handoff_at="2026-11-24T10:00:00+05:30")
    tools = [{"name": f"get_renewal{INJECTION}", "input": {},
              "result": {f"ncb{INJECTION}": f"25{INJECTION}", "list": [INJECTION, 1]}}]
    add_message(conn, sly["id"], "2026-11-24T10:00:00+05:30", "in", {"text": INJECTION})
    add_message(conn, sly["id"], "2026-11-24T10:00:03+05:30", "out",
                {"text": INJECTION, "buttons": [{"id": "b", "title": INJECTION}]},
                kind="buttons", answered_by="simulated", template_name=f"tpl{INJECTION}", tool_calls=db.to_json(tools))
    audit.record(conn, sly["id"], "assistant", "handoff_raised", {}, at="2026-11-24T10:00:04+05:30")
    sample = sampling.draw_sample(conn, seed="clean-seed", week=WEEK)
    assert sample["items"] and sample["items"][0]["class"] == "handoff"
    text = sampling.write_worksheet(sample, tmp_path).read_text(encoding="utf-8")
    assert_no_injected_lines(text)
    assert text.count("- [ ] correct") == 1


def test_the_worksheet_header_escapes_markdown_in_values(conn: Any, make_renewal: Any, tmp_path: Path) -> None:
    sly = make_renewal(owner_name="Rohan **bold** [link](x) <b>")
    add_message(conn, sly["id"], "2026-11-24T10:00:00+05:30", "in", {"text": "hi"})
    text = sampling.write_worksheet(sampling.draw_sample(conn, seed="s", week=WEEK), tmp_path).read_text(encoding="utf-8")
    owner = next(line for line in text.split("\n") if line.startswith("- Owner:"))
    assert "<b>" not in owner and "](" not in owner and "**bold**" not in owner


# ------------------------------------------------------------------ 3. out-of-range inputs


@pytest.mark.parametrize("renewal_id", ["99999999999999999999999", "9223372036854775808", "0", "-1"])
def test_a_renewal_id_out_of_range_is_404(client: Any, renewal_id: str) -> None:
    assert client.get(f"/api/review/transcripts/{renewal_id}").status_code == 404
    assert client.get(f"/api/review/transcripts/{renewal_id}?format=csv").status_code == 404


def test_export_renewal_out_of_range_is_none(conn: Any) -> None:
    with transcripts.open_readonly() as ro:
        assert transcripts.export_renewal(ro, 2**63) is None
        assert transcripts.export_renewal(ro, 10**30) is None


@pytest.mark.parametrize("start,end", [("9999-12-31", "9999-12-31"), ("9999-12-30", "9999-12-31"), ("0001-01-01", "0001-01-01")])
def test_dates_at_the_edge_of_the_calendar_are_a_400_not_a_500(client: Any, start: str, end: str) -> None:
    response = client.get(f"/api/review/transcripts?from={start}&to={end}")
    assert response.status_code in (200, 400)
    if start.startswith("9999"):
        assert response.status_code == 400


@pytest.mark.parametrize("week", ["9999-W52", "9999-W51", "0001-W01"])
def test_weeks_at_the_edge_of_the_calendar_are_a_400_not_a_500(client: Any, week: str) -> None:
    for path in (f"/api/review/sample?seed=g&week={week}", f"/api/review/counts?week={week}"):
        response = client.get(path)
        assert response.status_code in (200, 400), path
        if week == "9999-W52":
            assert response.status_code == 400, path
    posted = client.post("/api/review/worksheets", json={"seed": "g", "week": "9999-W52"})
    assert posted.status_code == 400


def test_the_functions_turn_calendar_overflow_into_value_errors(conn: Any) -> None:
    with pytest.raises(ValueError):
        transcripts.export_range(conn, "9999-12-31", "9999-12-31")
    with pytest.raises(ValueError):
        sampling.draw_sample(conn, seed="g", week="9999-W52")
    with pytest.raises(ValueError):
        sampling.week_counts(conn, "9999-W52")
