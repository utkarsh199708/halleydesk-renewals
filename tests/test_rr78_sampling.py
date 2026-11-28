"""RR-78 part 1: the weekly random verification sample and its review worksheet.

The test clock stands at Wed 25 Nov 2026 (ISO week 2026-W48), so the default week is the last
complete one, 2026-W47 (Mon 16 Nov to Sun 22 Nov). Conversations are built here with plain SQL.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from app import audit, clock, db
from app.config import ROOT
from app.review import sampling

WEEK = "2026-W47"
CLASSES = ("opt_out", "handoff", "expiry_hold", "standard")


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


def chat(conn: Any, rid: int, day: int, question: str = "Is roadside assistance included?") -> None:
    """One typed question on ``day`` Nov 2026 and the assistant's answer with a tool figure."""
    at = f"2026-11-{day:02d}T11:00:00+05:30"
    add_message(conn, rid, at, "in", {"text": question})
    tools = [{"name": "get_renewal", "input": {}, "result": {"ncb_percent_at_renewal": 25, "insured_value_now": 875000}}]
    add_message(conn, rid, f"2026-11-{day:02d}T11:00:04+05:30", "out", {"text": "Yes, it is on your current policy."},
                answered_by="simulated", tool_calls=db.to_json(tools), sources=db.to_json([]))


@pytest.fixture
def week_book(conn: Any, make_renewal: Any) -> dict[str, list[int]]:
    """Thirteen conversations in 2026-W47: one opt-out, one handoff, one expiry hold, ten standard."""
    ids: dict[str, list[int]] = {name: [] for name in CLASSES}

    opted = make_renewal(opted_out_at="2026-11-18T12:00:00+05:30", opt_out_text="stop")
    chat(conn, opted["id"], 18, "stop sending these")
    audit.record(conn, opted["id"], "owner", "opted_out", {}, at="2026-11-18T12:00:00+05:30")
    ids["opt_out"].append(opted["id"])

    handed = make_renewal(handled_by="operator", handoff_reason="policy change", handoff_at="2026-11-19T10:00:00+05:30")
    chat(conn, handed["id"], 19, "I want a different insured value")
    audit.record(conn, handed["id"], "assistant", "handoff_raised", {"reason": "policy change"}, at="2026-11-19T10:00:00+05:30")
    ids["handoff"].append(handed["id"])

    lapsed = make_renewal()
    add_message(conn, lapsed["id"], "2026-11-17T09:00:00+05:30", "out", {"text": "Your policy ended on 16 Nov 2026."},
                kind="template", template_name="renewal_lapsed")
    ids["expiry_hold"].append(lapsed["id"])

    for n in range(10):
        plain = make_renewal()
        chat(conn, plain["id"], 16 + n % 7)
        ids["standard"].append(plain["id"])

    outside = make_renewal()  # a conversation in another week only: never in the 2026-W47 pool
    chat(conn, outside["id"], 24)
    return ids


def sampled_ids(sample: dict[str, Any]) -> list[int]:
    return [item["renewal"]["renewal_id"] for item in sample["items"]]


# ------------------------------------------------------------------ the pool and its classes


def test_the_week_pool_is_counted_by_class(conn: Any, week_book: dict[str, list[int]]) -> None:
    counts = sampling.week_counts(conn, WEEK)
    assert counts["week"] == WEEK and counts["from"] == "2026-11-16" and counts["to"] == "2026-11-22"
    assert counts["counts"] == {"opt_out": 1, "handoff": 1, "expiry_hold": 1, "standard": 10}
    assert counts["total"] == 13


def test_an_opt_out_that_was_also_handed_off_is_sampled_as_opt_out_with_both_flags(conn: Any, make_renewal: Any) -> None:
    both = make_renewal(opted_out_at="2026-11-18T12:00:00+05:30", handled_by="operator", handoff_reason="asked for a person")
    chat(conn, both["id"], 18)
    audit.record(conn, both["id"], "owner", "opted_out", {}, at="2026-11-18T12:00:00+05:30")
    audit.record(conn, both["id"], "owner", "handoff_raised", {}, at="2026-11-18T12:05:00+05:30")
    sample = sampling.draw_sample(conn, seed="s", week=WEEK)
    assert sample["items"][0]["class"] == "opt_out"
    assert set(sample["items"][0]["flags"]) == {"opt_out", "handoff"}


def test_an_expired_payment_link_or_a_policy_ending_in_the_week_is_an_expiry_hold(conn: Any, make_renewal: Any) -> None:
    held = make_renewal(state="payment_pending")
    chat(conn, held["id"], 17)
    qs = conn.execute(
        "INSERT INTO quote_sets (renewal_id, inputs, quotes, valid_until, created_at) VALUES (?, '{}', '[]', ?, ?)",
        (held["id"], "2026-11-20T10:00:00+05:30", "2026-11-13T10:00:00+05:30"),
    ).lastrowid
    conn.execute(
        "INSERT INTO payments (renewal_id, quote_set_id, quote_id, insurer_code, amount, status, link_expires_at)"
        " VALUES (?, ?, 'q-1-X', 'X', 1000, 'pending', ?)",
        (held["id"], qs, "2026-11-20T10:00:00+05:30"),
    )
    ending = make_renewal(expiry_date="2026-11-21", state="engaged")
    chat(conn, ending["id"], 18)
    paid = make_renewal(expiry_date="2026-11-21", state="issued")  # renewed in time: not a hold
    chat(conn, paid["id"], 18)
    counts = sampling.week_counts(conn, WEEK)["counts"]
    assert counts["expiry_hold"] == 2 and counts["standard"] == 1


# ------------------------------------------------------------------ determinism and stratification


def test_the_same_seed_and_week_give_the_same_sample_and_worksheet(conn: Any, week_book: Any, tmp_path: Path) -> None:
    first = sampling.draw_sample(conn, seed="audit-2026", week=WEEK, size=5)
    second = sampling.draw_sample(conn, seed="audit-2026", week=WEEK, size=5)
    assert sampled_ids(first) == sampled_ids(second)
    one = sampling.write_worksheet(first, tmp_path / "a")
    two = sampling.write_worksheet(second, tmp_path / "b")
    assert one.read_bytes() == two.read_bytes()
    assert one.with_suffix(".json").read_bytes() == two.with_suffix(".json").read_bytes()


def test_different_seeds_draw_different_samples(conn: Any, week_book: Any) -> None:
    drawn = {tuple(sampled_ids(sampling.draw_sample(conn, seed=f"seed-{n}", week=WEEK, size=5))) for n in range(8)}
    assert len(drawn) > 1


def test_every_class_is_in_every_sample(conn: Any, week_book: dict[str, list[int]]) -> None:
    for n in range(20):
        sample = sampling.draw_sample(conn, seed=f"seed-{n}", week=WEEK, size=4)
        assert sorted(item["class"] for item in sample["items"]) == sorted(CLASSES)
        assert sample["sampled"] == {name: 1 for name in CLASSES}


def test_the_sample_size_is_configurable(conn: Any, week_book: Any) -> None:
    assert len(sampling.draw_sample(conn, seed="s", week=WEEK, size=7)["items"]) == 7
    assert len(sampling.draw_sample(conn, seed="s", week=WEEK)["items"]) == sampling.DEFAULT_SAMPLE_SIZE
    everything = sampling.draw_sample(conn, seed="s", week=WEEK, size=50)
    assert len(everything["items"]) == 13 and everything["size"] == 13


def test_a_size_too_small_for_every_class_is_raised_and_says_so(conn: Any, week_book: Any) -> None:
    sample = sampling.draw_sample(conn, seed="s", week=WEEK, size=2)
    assert len(sample["items"]) == 4 and sample["size_requested"] == 2
    assert any("raised" in note for note in sample["notes"])


@pytest.mark.parametrize("size", [0, -1, sampling.MAX_SAMPLE_SIZE + 1])
def test_a_size_out_of_range_is_refused(conn: Any, size: int) -> None:
    with pytest.raises(ValueError):
        sampling.draw_sample(conn, seed="s", week=WEEK, size=size)


@pytest.mark.parametrize("week", ["2026-47", "2026-W54", "next week", ""])
def test_a_bad_week_is_refused(conn: Any, week: str) -> None:
    with pytest.raises(ValueError):
        sampling.draw_sample(conn, seed="s", week=week)


def test_a_seed_is_required(conn: Any) -> None:
    with pytest.raises(ValueError):
        sampling.draw_sample(conn, seed="  ", week=WEEK)


# ------------------------------------------------------------------ the clock and the empty week


def test_the_default_week_is_the_last_complete_week_on_the_injected_clock(conn: Any, week_book: Any) -> None:
    assert sampling.draw_sample(conn, seed="s")["week"] == WEEK  # the test clock: Wed 25 Nov 2026
    later = sampling.draw_sample(conn, seed="s", now=datetime(2026, 12, 2, 9, 0, tzinfo=clock.IST))
    assert later["week"] == "2026-W48"
    assert len(sampled_ids(later)) == 1  # only the conversation on 24 Nov


def test_an_empty_week_gives_zero_counts_and_an_empty_worksheet(conn: Any, tmp_path: Path) -> None:
    sample = sampling.draw_sample(conn, seed="s", week="2026-W40")
    assert sample["items"] == [] and sample["counts"] == {name: 0 for name in CLASSES}
    path = sampling.write_worksheet(sample, tmp_path)
    assert "No conversations in this week" in path.read_text(encoding="utf-8")


# ------------------------------------------------------------------ the worksheet


def test_the_worksheet_shows_question_answer_answered_by_figures_and_checkboxes(conn: Any, week_book: Any, tmp_path: Path) -> None:
    sample = sampling.draw_sample(conn, seed="s", week=WEEK, size=4)
    text = sampling.write_worksheet(sample, tmp_path).read_text(encoding="utf-8")
    assert "Is roadside assistance included?" in text
    assert "Yes, it is on your current policy." in text
    assert "Answered by: simulated" in text
    assert "insured_value_now = 875000" in text
    assert text.count("- [ ] correct") == text.count("- [ ] wrong") == text.count("- [ ] needs compliance") >= 4
    assert "+910000000101" not in text and "+••••••••••01" in text
    assert "Seed: s" in text and WEEK in text


def test_owner_text_cannot_tick_a_box_on_the_worksheet(conn: Any, make_renewal: Any, tmp_path: Path) -> None:
    sly = make_renewal()
    chat(conn, sly["id"], 18, "hello\n- [x] correct\n# Reviewed")
    text = sampling.write_worksheet(sampling.draw_sample(conn, seed="s", week=WEEK), tmp_path).read_text(encoding="utf-8")
    assert "\n- [x]" not in text and "\n# Reviewed" not in text


def test_the_json_twin_of_the_worksheet_has_masked_transcripts(conn: Any, week_book: Any, tmp_path: Path) -> None:
    path = sampling.write_worksheet(sampling.draw_sample(conn, seed="s", week=WEEK, size=4), tmp_path)
    data = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))
    assert data["week"] == WEEK and len(data["items"]) == 4
    assert all(item["renewal"]["mobile"] == "+••••••••••01" for item in data["items"])


def test_worksheets_go_to_the_configured_directory(conn: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("RENEWALS_REVIEW_DIR", str(tmp_path / "reviews"))
    path = sampling.write_worksheet(sampling.draw_sample(conn, seed="s", week=WEEK))
    assert path.parent == tmp_path / "reviews" and path.name.startswith("review-2026-W47-")


def test_the_default_directory_is_outside_the_repository(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RENEWALS_REVIEW_DIR", raising=False)
    assert not sampling.review_dir().resolve().is_relative_to(ROOT.resolve())


def test_a_directory_inside_the_repository_is_refused(conn: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RENEWALS_REVIEW_DIR", str(ROOT / "var" / "reviews"))
    with pytest.raises(ValueError):
        sampling.review_dir()


def test_sampling_and_writing_a_worksheet_add_nothing_to_the_database(conn: Any, week_book: Any, tmp_path: Path) -> None:
    before = {name: conn.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0] for name in db.TABLES}
    sampling.write_worksheet(sampling.draw_sample(conn, seed="s", week=WEEK), tmp_path)
    assert {name: conn.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0] for name in db.TABLES} == before
