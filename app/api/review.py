"""The transcript review API (RR-78 part 1), behind the console access code. Read only.

* ``GET  /api/review/counts?week=2026-W47``: conversations in the week by class. No transcripts.
* ``GET  /api/review/sample?week=&seed=&size=``: the week's verification sample, masked.
* ``POST /api/review/worksheets`` ``{week, seed, size}``: writes the worksheet files to the review folder
  (outside the repository) and returns the file name and the counts, never the folder. A worksheet that
  already exists is never overwritten: 409, and the old file (with any ticks) is kept.
* ``GET  /api/review/transcripts/{renewal_id}?format=json|csv``: one renewal's transcript.
* ``GET  /api/review/transcripts?from=&to=&format=json|csv``: every conversation in a date range.

Only counts and masked transcripts leave here: phone numbers keep their last two digits, signed links,
keys, tool inputs and the assistant's history are left out. Nothing is written to the main tables.
"""

from __future__ import annotations

import logging
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field

from app import auth, security
from app.config import get_settings
from app.review import sampling, transcripts

log = logging.getLogger("renewals.review")


def require_console_access(request: Request) -> None:
    """The console's access check, repeated here so the routes stay closed even if the gate's open list changes."""
    if auth.enabled():  # RR-22: sign-in replaces the code; app.auth.gate already checked session, role and CSRF
        return
    if get_settings().access_code and not security.access_cookie_ok(request.cookies.get(security.ACCESS_COOKIE)):
        raise HTTPException(status_code=401, detail="An access code is needed. Open /login first.")


router = APIRouter(prefix="/api/review", tags=["review"], dependencies=[Depends(require_console_access)])

Format = Literal["json", "csv"]
WEEK_QUERY = Query(None, description="ISO week such as 2026-W47; the last complete week when left out.")


class WorksheetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    seed: str = Field(min_length=1, max_length=sampling.MAX_SEED_LENGTH)
    week: str | None = None
    size: int = Field(default=sampling.DEFAULT_SAMPLE_SIZE, ge=1, le=sampling.MAX_SAMPLE_SIZE)


def _bad(error: ValueError) -> HTTPException:
    return HTTPException(status_code=400, detail=str(error))


def _readonly():
    try:
        return transcripts.open_readonly()
    except transcripts.DatabaseMissing as error:
        raise HTTPException(status_code=503, detail=str(error)) from None


def _export(conversations: list[dict[str, Any]], scope: dict[str, Any], fmt: str, filename: str) -> Response:
    if fmt == "csv":
        return Response(
            transcripts.to_csv(conversations),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}.csv"'},
        )
    return Response(transcripts.to_json(conversations, scope=scope), media_type="application/json")


@router.get("/counts")
def counts(week: str | None = WEEK_QUERY) -> dict[str, Any]:
    with _readonly() as conn:
        try:
            return sampling.week_counts(conn, week)
        except ValueError as error:
            raise _bad(error) from None


@router.get("/sample")
def sample(
    seed: str = Query(..., min_length=1, max_length=sampling.MAX_SEED_LENGTH),
    week: str | None = WEEK_QUERY,
    size: int = Query(sampling.DEFAULT_SAMPLE_SIZE, ge=1, le=sampling.MAX_SAMPLE_SIZE),
) -> dict[str, Any]:
    with _readonly() as conn:
        try:
            return sampling.draw_sample(conn, seed=seed, week=week, size=size)
        except ValueError as error:
            raise _bad(error) from None


@router.post("/worksheets", status_code=201)
def worksheet(body: WorksheetRequest) -> JSONResponse:
    with _readonly() as conn:
        try:
            drawn = sampling.draw_sample(conn, seed=body.seed, week=body.week, size=body.size)
        except ValueError as error:
            raise _bad(error) from None
    try:
        path = sampling.write_worksheet(drawn)
    except sampling.WorksheetExists as error:
        raise HTTPException(status_code=409, detail=str(error)) from None
    except ValueError as error:
        raise _bad(error) from None
    except OSError:
        log.exception("Could not write the review worksheet.")
        raise HTTPException(status_code=500, detail="The worksheet could not be written to the review folder.") from None
    return JSONResponse(
        {
            "file": path.name,
            "json_file": path.with_suffix(".json").name,
            "week": drawn["week"],
            "size": drawn["size"],
            "counts": drawn["counts"],
            "sampled": drawn["sampled"],
            "notes": drawn["notes"],
        },
        status_code=201,
    )


@router.get("/transcripts/{renewal_id}")
def renewal_transcript(renewal_id: int, format: Format = "json") -> Response:  # noqa: A002 - the query name
    with _readonly() as conn:
        exported = transcripts.export_renewal(conn, renewal_id)
    if exported is None:
        raise HTTPException(status_code=404, detail="There is no such renewal.")
    return _export([exported], {"renewal_id": renewal_id}, format, f"transcript-renewal-{renewal_id}")


@router.get("/transcripts")
def range_transcripts(
    start: str = Query(..., alias="from"),
    end: str = Query(..., alias="to"),
    format: Format = "json",  # noqa: A002 - the query name
) -> Response:
    with _readonly() as conn:
        try:
            conversations = transcripts.export_range(conn, start, end)
        except ValueError as error:
            raise _bad(error) from None
    first, last = transcripts.parse_range(start, end)
    scope = {"from": first.isoformat(), "to": last.isoformat()}
    return _export(conversations, scope, format, f"transcripts-{first.isoformat()}-to-{last.isoformat()}")
