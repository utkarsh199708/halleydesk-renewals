"""The outcome-feed import: renewals made outside Ria, from the customer's system (RR-155, X-10).

* ``POST /api/console/outcome-feed``: the body is the CSV file itself (``Content-Type: text/csv``, at
  most 5 MB). Each row is relayed as ``renewal.completed`` with ``closed_by`` ``customer_process``
  (``app.hd_events.outside_feed``). Answers the report: counts by outcome and one result per row. A
  file that cannot be read at all is refused with 422 and nothing is imported. Adds one
  ``outcome_feed_imported`` audit row with the counts (no row of the file).
* ``GET  /api/console/outcome-feed/sample.csv``: the synthetic sample feed for the demo, its dates moved
  to today (``outside_feed.sample_for_today``), as the demo book's end dates are.

Who may call them is in ``app.auth.roles``: an operator, like every other change to the book. With
sign-in off the console's access code guards them, as it guards every console route. Only
``text/csv`` is taken, so a browser on another site cannot post a file here without asking first.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response

from app import audit, db
from app.hd_events import outside_feed
from app.tenancy import DATA_DIR

router = APIRouter(prefix="/api/console", tags=["outcome-feed"])

CONTENT_TYPE = "text/csv"
SAMPLE_FILE = DATA_DIR / "outcome_feed_sample.csv"


async def _body(request: Request) -> bytes:
    """The posted file, refused (413) as soon as it is larger than the import takes."""
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > outside_feed.MAX_BYTES:
        raise HTTPException(status_code=413, detail="The file is larger than 5 MB. Split it and import each part.")
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > outside_feed.MAX_BYTES:
            raise HTTPException(status_code=413, detail="The file is larger than 5 MB. Split it and import each part.")
        chunks.append(chunk)
    return b"".join(chunks)


def _import(raw: bytes) -> dict[str, Any]:
    conn = db.connect()
    try:
        report = outside_feed.import_feed(conn, raw)
        with db.transaction(conn):
            audit.record(conn, None, "operator", "outcome_feed_imported", {
                "events": report["events"], "rows": report["rows"],
                **{outcome: report[outcome] for outcome in outside_feed.OUTCOMES},
            })
        return report
    finally:
        conn.close()


@router.post("/outcome-feed")
async def import_outcome_feed(request: Request) -> dict[str, Any]:
    """Import a feed of renewals made outside Ria. The body is the CSV file."""
    media_type = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    if media_type != CONTENT_TYPE:
        raise HTTPException(status_code=415, detail="Send the feed as a CSV file (Content-Type: text/csv).")
    raw = await _body(request)
    try:
        return await run_in_threadpool(_import, raw)
    except outside_feed.FeedRefused as error:
        raise HTTPException(status_code=422, detail=str(error)) from None


@router.get("/outcome-feed/sample.csv")
def outcome_feed_sample() -> Response:
    """The synthetic sample feed: policies of the demo book, one already issued here, one not in the
    book and one with a bad date, so an import shows every outcome. Its dates move with today."""
    return Response(
        outside_feed.sample_for_today(SAMPLE_FILE.read_text(encoding="utf-8")).encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="outcome-feed-sample.csv"', "Cache-Control": "no-store"},
    )
