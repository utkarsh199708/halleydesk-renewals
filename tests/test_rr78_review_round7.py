"""RR-78 review round 7: the opt-out stratum, and worksheets that are never overwritten.

1. An owner who opted out in an earlier week and writes again (the engine must answer only with the
   fixed "Messages are stopped" line), and an owner who types START, are both in the ``opt_out``
   stratum for the week, and the worksheet says whether the owner is opted out now.
2. A worksheet staff may already have ticked is never replaced: a second write for the same week,
   seed and size is refused (409 from the API, exit 2 from the script) and the file stays as it was.

The opt-out cases drive the real engine with the clock moved in-process.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from app import clock, db
from app.config import ROOT
from app.engine.conversation import handle_inbound
from app.models import AssistantReply, InboundMessage
from app.review import sampling

W46, W47, W49 = "2026-11-10T10:00:00+05:30", "2026-11-18T10:00:00+05:30", "2026-12-01T10:00:00+05:30"


class Stub:
    async def reply(self, ctx: Any) -> AssistantReply:
        return AssistantReply(text="I can help.", answered_by="simulated", tool_calls=[])


def say(renewal_id: int, text: str, at: str) -> list[dict[str, Any]]:
    clock.set_fixed(datetime.fromisoformat(at))
    return asyncio.run(handle_inbound(renewal_id, InboundMessage(kind="text", text=text), assistant=Stub()))


def stopped_earlier(make_renewal: Any) -> int:
    """An owner who typed STOP in 2026-W46 and is still opted out."""
    rid = make_renewal(state="reminded", reminders_sent=1, window_expires_at="2026-12-31T00:00:00+05:30")["id"]
    say(rid, "STOP", W46)
    return rid


def item_for(sample: dict[str, Any], rid: int) -> dict[str, Any]:
    return next(item for item in sample["items"] if item["renewal"]["renewal_id"] == rid)


# ------------------------------------------------------------------ 1. the opt-out stratum


def test_an_owner_who_opted_out_in_an_earlier_week_and_writes_again_is_in_the_opt_out_stratum(
    conn: Any, make_renewal: Any, tmp_path: Path
) -> None:
    rid = stopped_earlier(make_renewal)
    assert conn.execute("SELECT opted_out_at FROM renewals WHERE id = ?", (rid,)).fetchone()[0] is not None
    replies = say(rid, "what is my premium?", W47)
    assert any("stopped" in str(reply).lower() for reply in replies) or replies == []
    counts = sampling.week_counts(conn, "2026-W47")["counts"]
    assert counts["opt_out"] == 1 and counts["standard"] == 0
    sample = sampling.draw_sample(conn, seed="s", week="2026-W47")
    item = item_for(sample, rid)
    assert item["class"] == "opt_out" and "opt_out" in item["flags"]
    text = sampling.write_worksheet(sample, tmp_path).read_text(encoding="utf-8")
    assert "opted out: yes" in text and "Flags: opt_out" in text


def test_an_owner_who_types_start_in_the_week_is_in_the_opt_out_stratum(conn: Any, make_renewal: Any, tmp_path: Path) -> None:
    rid = stopped_earlier(make_renewal)
    say(rid, "what is my premium?", W47)
    say(rid, "START", "2026-11-19T10:00:00+05:30")
    assert conn.execute("SELECT opted_out_at FROM renewals WHERE id = ?", (rid,)).fetchone()[0] is None
    sample = sampling.draw_sample(conn, seed="s", week="2026-W47")
    item = item_for(sample, rid)
    assert item["class"] == "opt_out"
    text = sampling.write_worksheet(sample, tmp_path).read_text(encoding="utf-8")
    assert "opted out: no" in text  # restored by START, but the week's chat was under an opt-out


def test_an_owner_opted_out_during_the_week_and_restored_after_it_is_still_in_the_stratum(
    conn: Any, make_renewal: Any
) -> None:
    rid = stopped_earlier(make_renewal)
    say(rid, "what is my premium?", W47)
    say(rid, "START", W49)  # restored only after the sampled week
    assert item_for(sampling.draw_sample(conn, seed="s", week="2026-W47"), rid)["class"] == "opt_out"


def test_a_message_refused_because_the_owner_opted_out_marks_the_week(conn: Any, make_renewal: Any) -> None:
    from app import audit
    from app.engine.send import OPTED_OUT_REASON

    rid = make_renewal()["id"]
    conn.execute("INSERT INTO messages (renewal_id, direction, kind, body, answered_by, at) VALUES (?, 'in', 'text', ?, 'owner', ?)",
                 (rid, db.to_json({"text": "hello"}), W47))
    audit.record(conn, rid, "system", "send_refused", {"reason": OPTED_OUT_REASON, "kind": "text"}, at=W47)
    assert sampling.week_counts(conn, "2026-W47")["counts"]["opt_out"] == 1


def test_an_owner_who_never_opted_out_is_not_in_the_stratum_and_the_sheet_says_so(
    conn: Any, make_renewal: Any, tmp_path: Path
) -> None:
    rid = make_renewal()["id"]
    conn.execute("INSERT INTO messages (renewal_id, direction, kind, body, answered_by, at) VALUES (?, 'in', 'text', ?, 'owner', ?)",
                 (rid, db.to_json({"text": "hello"}), W47))
    sample = sampling.draw_sample(conn, seed="s", week="2026-W47")
    assert item_for(sample, rid)["class"] == "standard"
    assert "opted out: no" in sampling.write_worksheet(sample, tmp_path).read_text(encoding="utf-8")


def test_an_opt_out_after_the_week_does_not_reach_back_into_it(conn: Any, make_renewal: Any) -> None:
    rid = make_renewal(state="reminded", reminders_sent=1, window_expires_at="2026-12-31T00:00:00+05:30")["id"]
    say(rid, "what is my premium?", W47)
    say(rid, "STOP", W49)
    assert item_for(sampling.draw_sample(conn, seed="s", week="2026-W47"), rid)["class"] == "standard"


# ------------------------------------------------------------------ 2. never overwrite a worksheet


def week_with_two(conn: Any, make_renewal: Any) -> None:
    for _ in range(2):
        rid = make_renewal()["id"]
        conn.execute("INSERT INTO messages (renewal_id, direction, kind, body, answered_by, at) VALUES (?, 'in', 'text', ?, 'owner', ?)",
                     (rid, db.to_json({"text": "hello"}), W47))


def test_a_second_write_for_the_same_week_and_seed_is_refused_and_keeps_the_ticks(
    conn: Any, make_renewal: Any, tmp_path: Path
) -> None:
    week_with_two(conn, make_renewal)
    sheets = tmp_path / "sheets"  # tmp_path also holds the test database folder
    sample = sampling.draw_sample(conn, seed="team", week="2026-W47", size=2)
    path = sampling.write_worksheet(sample, sheets)
    ticked = path.read_text(encoding="utf-8").replace("- [ ] correct", "- [x] correct", 1)
    path.write_text(ticked, encoding="utf-8")
    twin = path.with_suffix(".json").read_bytes()
    with pytest.raises(sampling.WorksheetExists):
        sampling.write_worksheet(sampling.draw_sample(conn, seed="team", week="2026-W47", size=2), sheets)
    assert path.read_text(encoding="utf-8") == ticked
    assert path.with_suffix(".json").read_bytes() == twin
    assert sorted(p.name for p in sheets.iterdir()) == sorted([path.name, path.with_suffix(".json").name])


def test_a_leftover_json_twin_also_blocks_the_write_and_nothing_is_half_written(
    conn: Any, make_renewal: Any, tmp_path: Path
) -> None:
    week_with_two(conn, make_renewal)
    sample = sampling.draw_sample(conn, seed="team", week="2026-W47", size=2)
    stem = sampling.worksheet_name(sample)
    (tmp_path / f"{stem}.json").write_text("{}", encoding="utf-8")
    with pytest.raises(sampling.WorksheetExists):
        sampling.write_worksheet(sample, tmp_path)
    assert not (tmp_path / f"{stem}.md").exists()


def test_the_api_answers_409_for_a_second_worksheet_and_leaves_the_first(
    client: Any, conn: Any, make_renewal: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RENEWALS_REVIEW_DIR", str(tmp_path / "reviews"))
    week_with_two(conn, make_renewal)
    body = {"week": "2026-W47", "seed": "team", "size": 2}
    first = client.post("/api/review/worksheets", json=body)
    assert first.status_code == 201
    path = tmp_path / "reviews" / first.json()["file"]
    path.write_text(path.read_text(encoding="utf-8").replace("- [ ] correct", "- [x] correct", 1), encoding="utf-8")
    before = path.read_bytes()
    second = client.post("/api/review/worksheets", json=body)
    assert second.status_code == 409
    assert first.json()["file"] in second.json()["detail"] and str(tmp_path) not in second.text
    assert path.read_bytes() == before


def test_the_script_exits_2_for_a_second_worksheet_and_leaves_the_first(conn: Any, make_renewal: Any, tmp_path: Path) -> None:
    week_with_two(conn, make_renewal)
    env = {**os.environ}
    env.pop("ANTHROPIC_API_KEY", None)
    args = [sys.executable, str(ROOT / "scripts" / "transcript_export.py"), "sample", "--seed", "team", "--week", "2026-W47",
            "--size", "2", "--out-dir", str(tmp_path / "out")]
    first = subprocess.run(args, capture_output=True, text=True, env=env, cwd=ROOT, timeout=60)
    assert first.returncode == 0, first.stderr
    md = next((tmp_path / "out").glob("*.md"))
    md.write_text(md.read_text(encoding="utf-8").replace("- [ ] correct", "- [x] correct", 1), encoding="utf-8")
    before = md.read_bytes()
    second = subprocess.run(args, capture_output=True, text=True, env=env, cwd=ROOT, timeout=60)
    assert second.returncode == 2 and "already exists" in second.stderr
    assert md.read_bytes() == before
