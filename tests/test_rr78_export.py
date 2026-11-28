"""RR-78 part 1: transcript export (masking, CSV safety, no keys or prompt text, read-only).

Every renewal, message and audit row here is built in the test's own temporary database.
"""

from __future__ import annotations

import csv
import io
import json
from typing import Any

import pytest

from app import audit, db
from app.review import masking, transcripts

FAKE_KEY = "sk-" + "ant-" + "x" * 30  # built at run time so no key-shaped string sits in the file
PROMPT_TEXT = "SYSTEM PROMPT: you are Ria, internal instructions follow"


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


@pytest.fixture
def chat(conn: Any, make_renewal: Any) -> dict[str, Any]:
    """Rohan's renewal with a short conversation on 23 Nov 2026 and one older message on 10 Nov."""
    renewal = make_renewal(llm_history=db.to_json([{"role": "system", "content": PROMPT_TEXT}]), llm_history_key="k1")
    rid = renewal["id"]
    add_message(conn, rid, "2026-11-10T09:00:00+05:30", "out", {"text": "Hi Rohan, your policy ends soon."},
                kind="template", template_name="renewal_first")
    add_message(conn, rid, "2026-11-23T10:00:00+05:30", "in", {"text": "=HYPERLINK(\"http://x.example.com\") call me on +910000000101"})
    tools = [{
        "name": "get_renewal",
        "input": {"note": PROMPT_TEXT},
        "result": {"insured_value_now": 875000, "ncb_percent_at_renewal": 25, "api_key": FAKE_KEY,
                   "system_prompt": PROMPT_TEXT, "owner_mobile": "+910000000101"},
    }]
    add_message(conn, rid, "2026-11-23T10:00:05+05:30", "out", {"text": "Your insured value is ₹8,75,000. We will call +910000000101."},
                answered_by="simulated", tool_calls=db.to_json(tools), sources=db.to_json([]))
    add_message(conn, rid, "2026-11-23T10:01:00+05:30", "out",
                {"text": "Here is your link.", "link_title": "Pay", "link_url": "http://127.0.0.1:4601/pay/abc.DEF-ghi_123"},
                kind="link_button")
    audit.record(conn, rid, "owner", "message_in", {"kind": "text"}, at="2026-11-23T10:00:00+05:30")
    return renewal


# ------------------------------------------------------------------ masking rules


def test_a_phone_number_keeps_only_its_last_two_digits() -> None:
    assert masking.mask_phone("+910000000101") == "+••••••••••01"
    assert masking.mask_phone("+91 00000 00142") == "+••••••••••42"
    assert masking.mask_phone("") == ""


def test_phone_numbers_inside_text_are_masked_and_dates_and_amounts_are_not() -> None:
    text = masking.scrub_text("Call +910000000101 or 0000000142 before 2026-12-16; premium ₹14,267, value 11475000.")
    assert "+910000000101" not in text and "0000000142" not in text
    assert "+••••••••••01" in text and "••••••••42" in text
    assert "2026-12-16" in text and "₹14,267" in text and "11475000" in text


def test_signed_links_and_key_shaped_strings_are_cut_out() -> None:
    text = masking.scrub_text(f"pay at http://h/pay/abc.DEF-ghi_123?t=zzz key {FAKE_KEY}")
    assert "abc.DEF-ghi_123" not in text and "zzz" not in text and FAKE_KEY not in text
    assert "/pay/(signed link hidden)" in text


@pytest.mark.parametrize("raw", ["=1+2", "+1", "-1", "@SUM(A1)", "\tcmd", "\rcmd", "  =cmd", " =x"])
def test_a_csv_cell_that_a_spreadsheet_would_run_is_quoted(raw: str) -> None:
    assert masking.csv_cell(raw).startswith("'")


def test_a_plain_csv_cell_is_left_alone() -> None:
    assert masking.csv_cell("Rohan asked about the price") == "Rohan asked about the price"
    assert masking.csv_cell(25) == "25"
    assert masking.csv_cell(None) == ""


# ------------------------------------------------------------------ export per renewal


def test_the_export_for_one_renewal_has_every_message_in_order(conn: Any, chat: dict[str, Any]) -> None:
    with transcripts.open_readonly() as ro:
        exported = transcripts.export_renewal(ro, chat["id"])
    assert exported is not None
    assert [m["direction"] for m in exported["messages"]] == ["out", "in", "out", "out"]
    assert exported["renewal"]["owner_name"] == "Rohan Mehta"
    assert exported["renewal"]["mobile"] == "+••••••••••01"
    assert exported["messages"][2]["answered_by"] == "simulated"


def test_an_unknown_renewal_exports_nothing(conn: Any) -> None:
    with transcripts.open_readonly() as ro:
        assert transcripts.export_renewal(ro, 999) is None


def test_the_export_shows_tool_figures_but_no_key_prompt_or_tool_input(conn: Any, chat: dict[str, Any]) -> None:
    with transcripts.open_readonly() as ro:
        exported = transcripts.export_renewal(ro, chat["id"])
    text = json.dumps(exported, ensure_ascii=False)
    assert FAKE_KEY not in text
    assert "SYSTEM PROMPT" not in text and "internal instructions" not in text
    assert "llm_history" not in text and "record" not in exported["renewal"]
    assert "+910000000101" not in text and "abc.DEF-ghi_123" not in text
    figures = exported["messages"][2]["tool_figures"]
    assert figures == [{"tool": "get_renewal", "figures": {
        "insured_value_now": 875000, "ncb_percent_at_renewal": 25, "owner_mobile": "+••••••••••01"}}]


def test_the_export_by_date_range_keeps_only_messages_in_the_range(conn: Any, chat: dict[str, Any], make_renewal: Any) -> None:
    other = make_renewal()  # no messages at all: not a conversation in any range
    with transcripts.open_readonly() as ro:
        conversations = transcripts.export_range(ro, "2026-11-20", "2026-11-23")
        older = transcripts.export_range(ro, "2026-11-01", "2026-11-10")
        empty = transcripts.export_range(ro, "2026-11-24", "2026-11-30")
    assert [c["renewal"]["renewal_id"] for c in conversations] == [chat["id"]]
    assert len(conversations[0]["messages"]) == 3
    assert [len(c["messages"]) for c in older] == [1]
    assert empty == []
    assert other["id"] not in [c["renewal"]["renewal_id"] for c in conversations]


@pytest.mark.parametrize("start,end", [("2026-11-23", "2026-11-20"), ("not a date", "2026-11-20"), ("2026-01-01", "2026-12-31")])
def test_a_bad_or_too_long_date_range_is_refused(conn: Any, start: str, end: str) -> None:
    with transcripts.open_readonly() as ro, pytest.raises(ValueError):
        transcripts.export_range(ro, start, end)


def test_the_csv_export_is_formula_safe_and_masked(conn: Any, chat: dict[str, Any]) -> None:
    with transcripts.open_readonly() as ro:
        text = transcripts.to_csv([transcripts.export_renewal(ro, chat["id"])])
    rows = list(csv.DictReader(io.StringIO(text)))
    assert len(rows) == 4
    assert rows[1]["text"].startswith("'=HYPERLINK")
    assert rows[0]["mobile"] == "'+••••••••••01"  # a leading + is quoted too
    assert "+910000000101" not in text and FAKE_KEY not in text and "SYSTEM PROMPT" not in text
    assert "insured_value_now=875000" in rows[2]["tool_figures"]
    for row in rows:
        for value in row.values():
            assert not (value or " ")[0] in "=+-@\t\r"


def test_the_json_export_carries_counts_and_a_note(conn: Any, chat: dict[str, Any]) -> None:
    with transcripts.open_readonly() as ro:
        payload = json.loads(transcripts.to_json([transcripts.export_renewal(ro, chat["id"])], scope={"renewal_id": chat["id"]}))
    assert payload["counts"] == {"conversations": 1, "messages": 4}
    assert payload["scope"] == {"renewal_id": chat["id"]}
    assert "masked" in payload["note"]


# ------------------------------------------------------------------ read only


def table_counts(conn: Any) -> dict[str, int]:
    return {name: conn.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0] for name in db.TABLES}


def test_exporting_writes_nothing_to_the_database(conn: Any, chat: dict[str, Any]) -> None:
    before = table_counts(conn)
    with transcripts.open_readonly() as ro:
        transcripts.to_csv(transcripts.export_range(ro, "2026-11-01", "2026-11-30"))
        transcripts.export_renewal(ro, chat["id"])
    assert table_counts(conn) == before


def test_the_review_connection_cannot_write(conn: Any) -> None:
    import sqlite3

    with transcripts.open_readonly() as ro, pytest.raises(sqlite3.OperationalError):
        ro.execute("INSERT INTO settings (key, value, updated_at) VALUES ('x', 'y', 'z')")
