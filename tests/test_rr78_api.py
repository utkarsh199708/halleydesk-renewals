"""RR-78 part 1: /api/review behind the console access code; counts and masked transcripts only."""

from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Any

import pytest

from app import audit, db, security

WEEK = "2026-W47"
CODE = "throwaway-review-code"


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
def review_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    target = tmp_path / "reviews"
    monkeypatch.setenv("RENEWALS_REVIEW_DIR", str(target))
    return target


@pytest.fixture
def book(conn: Any, make_renewal: Any, client: Any) -> list[int]:
    ids = []
    for n in range(5):
        renewal = make_renewal(llm_history=db.to_json([{"role": "system", "content": "SYSTEM PROMPT text"}]))
        add_message(conn, renewal["id"], f"2026-11-1{7 + n % 3}T10:00:00+05:30", "in", {"text": f"=cmd question {n} +910000000101"})
        add_message(conn, renewal["id"], f"2026-11-1{7 + n % 3}T10:00:03+05:30", "out", {"text": "An answer."},
                    answered_by="simulated", tool_calls=db.to_json([{"name": "get_renewal", "input": {"q": "SYSTEM PROMPT text"},
                                                                       "result": {"ncb_percent_at_renewal": 25}}]))
        ids.append(renewal["id"])
    audit.record(conn, ids[0], "assistant", "handoff_raised", {}, at="2026-11-17T10:01:00+05:30")
    conn.execute("UPDATE renewals SET handled_by = 'operator', handoff_reason = 'asked for a person' WHERE id = ?", (ids[0],))
    return ids


# ------------------------------------------------------------------ auth


def test_every_review_route_needs_the_access_code_when_one_is_set(client: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RENEWALS_ACCESS_CODE", CODE)
    for method, path in [("get", "/api/review/counts"), ("get", "/api/review/sample?seed=s"),
                         ("get", "/api/review/transcripts/1"), ("get", "/api/review/transcripts?from=2026-11-16&to=2026-11-22"),
                         ("post", "/api/review/worksheets")]:
        response = getattr(client, method)(path)
        assert response.status_code == 401, path


def test_the_access_cookie_opens_the_review_routes(client: Any, monkeypatch: pytest.MonkeyPatch, review_dir: Path) -> None:
    monkeypatch.setenv("RENEWALS_ACCESS_CODE", CODE)
    client.cookies.set(security.ACCESS_COOKIE, security.make_access_cookie())
    assert client.get(f"/api/review/counts?week={WEEK}").status_code == 200


def test_a_forged_cookie_is_refused(client: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RENEWALS_ACCESS_CODE", CODE)
    client.cookies.set(security.ACCESS_COOKIE, "not.a-real-cookie")
    assert client.get("/api/review/counts").status_code == 401


def test_the_router_checks_the_cookie_itself_too() -> None:
    from app.api import review

    assert review.router.prefix == "/api/review"
    assert review.router.dependencies, "the review router carries its own access check"


# ------------------------------------------------------------------ counts and sample


def test_counts_for_a_week(client: Any, book: list[int]) -> None:
    body = client.get(f"/api/review/counts?week={WEEK}").json()
    assert body["counts"] == {"opt_out": 0, "handoff": 1, "expiry_hold": 0, "standard": 4}
    assert body["total"] == 5


def test_counts_for_an_empty_week(client: Any) -> None:
    body = client.get("/api/review/counts?week=2026-W40").json()
    assert body["total"] == 0 and set(body["counts"].values()) == {0}


def test_the_sample_is_deterministic_masked_and_has_no_prompt_text(client: Any, book: list[int]) -> None:
    url = f"/api/review/sample?week={WEEK}&seed=team-1&size=3"
    first, second = client.get(url), client.get(url)
    assert first.status_code == 200 and first.json() == second.json()
    body = first.json()
    assert len(body["items"]) == 3 and "handoff" in [item["class"] for item in body["items"]]
    assert "+910000000101" not in first.text and "SYSTEM PROMPT" not in first.text and "llm_history" not in first.text


@pytest.mark.parametrize("query", ["week=2026-W47", "week=2026-W47&seed=s&size=0", "week=bad&seed=s", "week=2026-W47&seed=s&size=x"])
def test_bad_sample_requests_are_refused(client: Any, query: str) -> None:
    assert client.get(f"/api/review/sample?{query}").status_code in (400, 422)


# ------------------------------------------------------------------ worksheets


def test_posting_a_worksheet_writes_a_file_and_returns_only_its_name(client: Any, book: list[int], review_dir: Path, conn: Any) -> None:
    before = {name: conn.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0] for name in db.TABLES}
    response = client.post("/api/review/worksheets", json={"week": WEEK, "seed": "team-1", "size": 3})
    assert response.status_code == 201
    body = response.json()
    assert "/" not in body["file"] and "\\" not in body["file"]
    assert (review_dir / body["file"]).is_file()
    assert body["counts"]["handoff"] == 1 and body["sampled"]["handoff"] == 1
    assert str(review_dir) not in response.text
    assert {name: conn.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0] for name in db.TABLES} == before


def test_a_worksheet_without_a_seed_is_refused(client: Any, review_dir: Path) -> None:
    assert client.post("/api/review/worksheets", json={"week": WEEK}).status_code == 422


# ------------------------------------------------------------------ transcripts


def test_one_renewal_transcript_as_json_and_csv(client: Any, book: list[int]) -> None:
    body = client.get(f"/api/review/transcripts/{book[1]}").json()
    assert body["counts"] == {"conversations": 1, "messages": 2}
    response = client.get(f"/api/review/transcripts/{book[1]}?format=csv")
    assert response.status_code == 200 and response.headers["content-type"].startswith("text/csv")
    assert "attachment" in response.headers["content-disposition"]
    rows = list(csv.DictReader(io.StringIO(response.text)))
    assert rows[0]["text"].startswith("'=cmd") and "+910000000101" not in response.text


def test_an_unknown_renewal_is_404(client: Any) -> None:
    assert client.get("/api/review/transcripts/999").status_code == 404


def test_transcripts_by_date_range(client: Any, book: list[int]) -> None:
    body = client.get("/api/review/transcripts?from=2026-11-17&to=2026-11-17").json()
    assert body["counts"]["conversations"] == 2
    assert client.get("/api/review/transcripts?from=2026-11-20&to=2026-11-17").status_code == 400
    assert client.get("/api/review/transcripts?from=2026-11-17&to=2026-11-17&format=xml").status_code == 422
