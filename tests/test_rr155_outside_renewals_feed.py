"""RR-155 (X-10): the outcome-feed import of renewals made outside Ria.

The customer's system lists the policies it renewed by its own process; each row is relayed as one
``renewal.completed`` with ``closed_by`` ``customer_process`` (``hd_events.record_outside_renewal``).
The stand-in collector of ``tests/test_x10_outcome_events.py`` judges what is sent. Every key and
secret is a throwaway made up when the test starts; every policy number is synthetic.
"""

from __future__ import annotations

import csv
import io
import logging
import re
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app import audit, clock, db, hd_events
from app.auth import roles
from app.hd_events import contract, outbox, outside_feed, sender
from tests.test_x10_outcome_events import (  # noqa: F401 - fixtures are used by name
    ROHAN_POLICY, ROHAN_REF, TENANT, Collector, _clean_slate, collector, events_on, hash_secret, import_records, keyed,
    no_background_sender, outbox_rows, remind, renew_on_the_phone, stored_events, stored_names,
)

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = ROOT / "app" / "data" / "outcome_feed_sample.csv"
HEADER = "policy_number,renewal_ref,renewed_on,basis,payment_confirmed_by,person_involved\n"
SECOND_POLICY = "DEMO-HDFC_ERGO-2025-100102"
SECOND_REF = "V2-RNW-000002"


def feed(*lines: str, header: str = HEADER) -> str:
    return header + "".join(line + "\n" for line in lines)


def yesterday() -> str:
    return (clock.today() - timedelta(days=1)).isoformat()


def two_policies(conn: Any, renewal_record: Any) -> tuple[int, int]:
    first, second = import_records(conn, [
        renewal_record(), renewal_record(renewal_id=SECOND_REF, policy={"policy_number": SECOND_POLICY})])
    return first, second


def run(conn: Any, text: str) -> dict[str, Any]:
    return outside_feed.import_feed(conn, text.encode("utf-8"))


def problems_of(report: dict[str, Any], line: int) -> list[str]:
    return next(r.get("problems", []) for r in report["results"] if r["line"] == line)


def completions(conn: Any) -> list[dict[str, Any]]:
    return [e for e in stored_events(conn) if e["event_name"] == "renewal.completed"]


def post(client: TestClient, text: str | bytes, content_type: str = "text/csv") -> Any:
    body = text.encode("utf-8") if isinstance(text, str) else text
    return client.post("/api/console/outcome-feed", content=body, headers={"Content-Type": content_type})


# ==========================================================================================================
# Each row calls record_outside_renewal: closed_by customer_process
# ==========================================================================================================


def test_each_row_is_relayed_as_renewal_completed_by_the_customers_process(
    conn: Any, events_on: Collector, hash_secret: str, renewal_record: Any, no_background_sender: None
) -> None:
    two_policies(conn, renewal_record)
    when = clock.now() - timedelta(days=2)
    report = run(conn, feed(
        f"{ROHAN_POLICY},,{yesterday()},issued,insurer,yes",
        f",{SECOND_REF},{when.strftime('%Y-%m-%dT%H:%M:%S')},paid,gateway,no",
    ))
    assert report["events"] == "on" and report["rows"] == 2 and report["recorded"] == 2
    assert [r["outcome"] for r in report["results"]] == ["recorded", "recorded"]
    assert [r["renewal_ref"] for r in report["results"]] == [ROHAN_REF, SECOND_REF]

    by_key = {e["data"]["policy_key"]: e for e in completions(conn)}
    rohan = by_key[keyed(hash_secret, ROHAN_POLICY)]
    end_of_day = clock.parse(f"{yesterday()}T23:59:59+05:30")
    assert rohan["data"] == {
        "policy_key": keyed(hash_secret, ROHAN_POLICY), "closed_by": "customer_process",
        "completed_at": clock.iso(end_of_day), "basis": "issued", "person_involved": True,
        "payment_confirmed_by": "insurer",
    }
    assert rohan["event_id"] == contract.event_id(TENANT, "renewal.completed", ROHAN_REF)
    second = by_key[keyed(hash_secret, SECOND_POLICY)]["data"]
    assert second["basis"] == "paid" and second["person_involved"] is False
    assert second["payment_confirmed_by"] == "gateway"
    assert second["completed_at"] == clock.iso(when.replace(microsecond=0))
    for ref in (ROHAN_REF, SECOND_REF):
        assert outbox.facts_of(conn, ref)["completed_by"] == "customer_process"

    assert sender.send_all()["failed"] == 0 and events_on.refusals == []
    assert sorted(e["data"]["closed_by"] for e in events_on.accepted if e["event_name"] == "renewal.completed") == [
        "customer_process", "customer_process"]


def test_a_row_with_no_person_column_is_reported_with_a_person(
    conn: Any, events_on: Collector, renewal_record: Any
) -> None:
    import_records(conn, [renewal_record()])
    run(conn, feed(f"{ROHAN_POLICY},,{yesterday()},,,"))
    (completed,) = completions(conn)
    assert completed["data"]["person_involved"] is True and completed["data"]["basis"] == "issued"
    assert "payment_confirmed_by" not in completed["data"]


def test_a_date_with_no_time_is_the_end_of_that_day_so_a_ria_close_that_day_comes_first(
    conn: Any, events_on: Collector, hash_secret: str, renewal_record: Any
) -> None:
    """The collector credits a policy to its earliest renewal.completed. A feed row with only a date
    must not beat a WhatsApp or Voice close made later that same day, so it is taken as the end of the
    day (23:59:59 India time), or now when the date is today."""
    two_policies(conn, renewal_record)
    report = run(conn, feed(f"{ROHAN_POLICY},,{yesterday()},,,", f"{SECOND_POLICY},,{clock.today().isoformat()},,,"))
    assert report["recorded"] == 2
    by_key = {e["data"]["policy_key"]: e["data"]["completed_at"] for e in completions(conn)}
    assert by_key[keyed(hash_secret, ROHAN_POLICY)] == f"{yesterday()}T23:59:59+05:30"
    assert by_key[keyed(hash_secret, SECOND_POLICY)] == clock.iso(clock.now())  # today: now, never the future
    a_voice_close_that_afternoon = clock.parse(f"{yesterday()}T15:00:00+05:30")
    assert clock.parse(by_key[keyed(hash_secret, ROHAN_POLICY)]) > a_voice_close_that_afternoon


# ==========================================================================================================
# Hold-out policies included
# ==========================================================================================================


def test_holdout_policies_are_included_and_counted_by_group(
    conn: Any, events_on: Collector, hash_secret: str, renewal_record: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RENEWALS_HOLDOUT_PERCENT", "100")
    import_records(conn, [renewal_record()])
    monkeypatch.setenv("RENEWALS_HOLDOUT_PERCENT", "0")
    import_records(conn, [renewal_record(renewal_id=SECOND_REF, policy={"policy_number": SECOND_POLICY})])
    assert outbox.facts_of(conn, ROHAN_REF)["assigned_group"] == "holdout"

    report = run(conn, feed(f"{ROHAN_POLICY},,{yesterday()},issued,staff,yes", f"{SECOND_POLICY},,{yesterday()},,,"))
    assert report["recorded"] == 2
    assert report["recorded_by_group"] == {"ria": 1, "holdout": 1, "none": 0}
    assert [r["group"] for r in report["results"]] == ["holdout", "ria"]
    assert {e["data"]["policy_key"] for e in completions(conn)} == {
        keyed(hash_secret, ROHAN_POLICY), keyed(hash_secret, SECOND_POLICY)}
    # The hold-out policy still gets no reminder: the import changes nothing in the journey.
    row = dict(conn.execute("SELECT * FROM renewals WHERE v2_renewal_id = ?", (ROHAN_REF,)).fetchone())
    assert hd_events.holdout_reason(row, conn) == hd_events.HOLDOUT_REASON


# ==========================================================================================================
# Idempotent: importing the same feed twice counts nothing twice
# ==========================================================================================================


def test_importing_the_same_feed_twice_counts_nothing_twice(
    conn: Any, events_on: Collector, renewal_record: Any, no_background_sender: None
) -> None:
    two_policies(conn, renewal_record)
    text = feed(f"{ROHAN_POLICY},,{yesterday()},issued,insurer,yes", f"{SECOND_POLICY},,{yesterday()},issued,,yes")
    first = run(conn, text)
    rows_after_first = outbox_rows(conn)
    second = run(conn, text)
    assert first["recorded"] == 2 and second["recorded"] == 0 and second["already_completed"] == 2
    assert [r["completed_by"] for r in second["results"]] == ["customer_process", "customer_process"]
    assert outbox_rows(conn) == rows_after_first
    assert len(completions(conn)) == 2

    # The same renewal twice in one file, with another date the second time: still once.
    import_records(conn, [renewal_record(renewal_id="V2-RNW-000003", policy={"policy_number": "DEMO-HDFC_ERGO-2025-100103"})])
    report = run(conn, feed("DEMO-HDFC_ERGO-2025-100103,,2026-11-20,,,", "DEMO-HDFC_ERGO-2025-100103,,2026-11-21,,,"))
    assert [r["outcome"] for r in report["results"]] == ["recorded", "already_completed"]

    sender.send_all()
    assert len([e for e in events_on.accepted if e["event_name"] == "renewal.completed"]) == 3


def test_a_renewal_issued_here_or_closed_on_a_call_is_not_counted_again(
    client: TestClient, conn: Any, events_on: Collector, hash_secret: str, renewal_record: Any,
    no_background_sender: None,
) -> None:
    first, second = two_policies(conn, renewal_record)
    remind(client, first)
    clock.advance(minutes=5)
    renew_on_the_phone(client, first)  # issued here, on WhatsApp
    with db.transaction(conn):  # Ria Voice closed the other on a call (recorded by hand: nothing in the product does yet)
        hd_events.record_outside_renewal(conn, second, closed_by="voice", completed_at=clock.now(), person_involved=True)
    before = completions(conn)

    report = run(conn, feed(f"{ROHAN_POLICY},,{yesterday()},,,", f"{SECOND_POLICY},,{yesterday()},,,"))
    assert report["recorded"] == 0 and report["already_completed"] == 2
    assert [r["completed_by"] for r in report["results"]] == ["whatsapp", "voice"]
    assert completions(conn) == before
    assert [e["data"]["closed_by"] for e in before] == ["whatsapp"]


def pay_here(conn: Any, renewal_id: int, status: str) -> None:
    """A payment through Ria's gateway for this renewal (a placeholder amount); no policy issued yet."""
    with db.transaction(conn):
        quote_set = conn.execute(
            "INSERT INTO quote_sets (renewal_id, inputs, quotes, valid_until, created_at) VALUES (?, '{}', '[]', ?, ?)",
            (renewal_id, clock.iso(), clock.iso()),
        ).lastrowid
        conn.execute(
            "INSERT INTO payments (renewal_id, quote_set_id, quote_id, insurer_code, amount, status)"
            " VALUES (?, ?, 'q', 'X', 1, ?)", (renewal_id, quote_set, status))
        if status == "paid":
            conn.execute("UPDATE renewals SET state = 'paid' WHERE id = ?", (renewal_id,))


def test_a_renewal_paid_through_ria_is_not_relayed_as_the_customers_own(
    conn: Any, events_on: Collector, renewal_record: Any
) -> None:
    """Paid through Ria's gateway, the policy held or not yet issued: the sale is Ria's. Relaying it as
    customer_process would stop the WhatsApp renewal.completed when the policy is issued here."""
    first, second = two_policies(conn, renewal_record)
    pay_here(conn, first, "paid")
    pay_here(conn, second, "failed")  # a failed payment is no sale: the feed row is relayed
    report = run(conn, feed(f"{ROHAN_POLICY},,{yesterday()},,,", f"{SECOND_POLICY},,{yesterday()},,,"))
    assert [r["outcome"] for r in report["results"]] == ["already_completed", "recorded"]
    assert report["results"][0]["completed_by"] == "whatsapp"
    assert outbox.facts_of(conn, ROHAN_REF)["completed_by"] is None  # left for the policy issued here
    assert len(completions(conn)) == 1


# ==========================================================================================================
# Invalid rows are reported and skipped
# ==========================================================================================================


def test_invalid_rows_are_reported_and_skipped_and_the_good_rows_go_on(
    conn: Any, events_on: Collector, hash_secret: str, renewal_record: Any
) -> None:
    two_policies(conn, renewal_record)
    future = (clock.today() + timedelta(days=3)).isoformat()
    long_ago = (clock.today() - timedelta(days=900)).isoformat()
    report = run(conn, feed(
        f"{ROHAN_POLICY},,next week,issued,,yes",                       # 2: not a date
        f"{ROHAN_POLICY},,{future},issued,,yes",                        # 3: in the future
        f"{ROHAN_POLICY},,{yesterday()},renewed,,yes",                  # 4: basis
        f"{ROHAN_POLICY},,{yesterday()},issued,cash,yes",               # 5: payment_confirmed_by
        f"{ROHAN_POLICY},,{yesterday()},issued,,maybe",                 # 6: person_involved
        f",,{yesterday()},issued,,yes",                                 # 7: names no policy
        f"{ROHAN_POLICY},,,issued,,yes",                                # 8: no date
        f"{SECOND_POLICY},{ROHAN_REF},{yesterday()},issued,,yes",       # 9: number and reference disagree
        f"{ROHAN_POLICY},,{long_ago},issued,,yes",                      # 10: too far from the end date
        f"{ROHAN_POLICY},,{yesterday()},issued,,yes,extra",             # 11: more cells than columns
        "DEMO-SBI_GENERAL-2025-199999,,2026-11-20,issued,staff,yes",    # 12: not in the book
        f"{SECOND_POLICY},,{yesterday()},issued,,yes,, ,",              # 13: good (blank trailing cells)
    ))
    outcomes = {r["line"]: r["outcome"] for r in report["results"]}
    assert outcomes == {**{line: "invalid" for line in range(2, 12)}, 12: "not_in_book", 13: "recorded"}
    assert report["invalid"] == 10 and report["not_in_book"] == 1 and report["recorded"] == 1
    assert problems_of(report, 11) == ["the row has more cells than the first line names"]
    problems = {r["line"]: r["problems"][0] for r in report["results"] if r["outcome"] == "invalid"}
    assert problems[2].startswith("renewed_on:") and problems[3] == "renewed_on: in the future"
    assert problems[4].startswith("basis:") and problems[5].startswith("payment_confirmed_by:")
    assert problems[6].startswith("person_involved:") and problems[7].startswith("policy_number or renewal_ref")
    assert problems[8] == "renewed_on: missing" and problems[9].startswith("policy_number: not the policy")
    assert problems[10].startswith("renewed_on: more than 400 days")
    # The report names the line and the column, never a value of the file.
    text = repr(report)
    for value in (ROHAN_POLICY, SECOND_POLICY, "DEMO-SBI_GENERAL-2025-199999", "next week", "cash", "maybe"):
        assert value not in text
    assert [e["data"]["policy_key"] for e in completions(conn)] == [keyed(hash_secret, SECOND_POLICY)]


def test_a_policy_number_held_by_two_renewals_needs_the_reference(
    conn: Any, events_on: Collector, renewal_record: Any
) -> None:
    import_records(conn, [renewal_record(), renewal_record(renewal_id=SECOND_REF)])  # same policy number twice
    report = run(conn, feed(f"{ROHAN_POLICY},,{yesterday()},,,"))
    assert report["results"][0]["outcome"] == "invalid"
    assert "more than one renewal" in report["results"][0]["problems"][0]
    report = run(conn, feed(f"{ROHAN_POLICY},{SECOND_REF},{yesterday()},,,"))
    assert report["results"][0] == {"line": 2, "renewal_ref": SECOND_REF, "group": "ria", "outcome": "recorded"}


def test_a_file_that_cannot_be_read_is_refused_whole_and_nothing_is_written(
    conn: Any, events_on: Collector, renewal_record: Any
) -> None:
    import_records(conn, [renewal_record()])
    before = outbox_rows(conn)
    for bad in (b"", b"policy_number,basis\nX,issued\n", b"\xff\xfe\x00b", "renewed_on,renewed_on,policy_number\n".encode(),
                (HEADER + f'"{ROHAN_POLICY},,{yesterday()}\n').encode()):
        with pytest.raises(outside_feed.FeedRefused):
            outside_feed.import_feed(conn, bad)
    with pytest.raises(outside_feed.FeedRefused, match="larger than 5 MB"):
        outside_feed.import_feed(conn, b"x" * (outside_feed.MAX_BYTES + 1))
    assert outbox_rows(conn) == before


def test_the_column_names_are_forgiving_and_unknown_columns_are_named(
    conn: Any, events_on: Collector, renewal_record: Any
) -> None:
    import_records(conn, [renewal_record()])
    text = "﻿Policy No,Renewed On,Branch\n" + f"{ROHAN_POLICY.lower()},{yesterday()},North\n"
    report = run(conn, text)
    assert report["recorded"] == 1 and report["ignored_columns"] == ["Branch"]


def test_a_renewal_date_column_is_not_read_as_the_day_it_was_renewed(
    conn: Any, events_on: Collector, renewal_record: Any
) -> None:
    """In broker exports "Renewal Date" is usually the day a policy falls due. Read as the day it was
    renewed, a due list would be relayed as renewals made, and the first event wins for good."""
    import_records(conn, [renewal_record()])
    with pytest.raises(outside_feed.FeedRefused, match="renewed_on"):
        run(conn, f"Policy No,Renewal Date\n{ROHAN_POLICY},{yesterday()}\n")
    assert completions(conn) == []


# ==========================================================================================================
# Nothing blocks if the events sender fails; off means off
# ==========================================================================================================


def test_a_collector_that_is_down_never_blocks_the_import(
    conn: Any, events_on: Collector, renewal_record: Any
) -> None:
    events_on.mode = 503
    two_policies(conn, renewal_record)
    report = run(conn, feed(f"{ROHAN_POLICY},,{yesterday()},,,", f"{SECOND_POLICY},,{yesterday()},,,"))
    assert report["recorded"] == 2 and events_on.hits == 0  # the import itself never calls the collector
    sender.send_all()
    assert {row["status"] for row in outbox_rows(conn) if row["event_name"] == "renewal.completed"} == {"pending"}


def test_a_row_that_cannot_be_written_is_reported_and_the_import_goes_on(
    conn: Any, events_on: Collector, renewal_record: Any, monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    two_policies(conn, renewal_record)
    real_write = outbox.write
    failures = [RuntimeError("disk full")]

    def write(connection: Any, event: dict[str, Any]) -> bool:
        if event["event_name"] == "renewal.completed" and failures:
            raise failures.pop()
        return real_write(connection, event)

    monkeypatch.setattr(outbox, "write", write)
    caplog.set_level(logging.ERROR, logger="renewals.hd_events")
    report = run(conn, feed(f"{ROHAN_POLICY},,{yesterday()},,,", f"{SECOND_POLICY},,{yesterday()},,,"))
    assert [r["outcome"] for r in report["results"]] == ["not_recorded", "recorded"]
    assert report["results"][0]["problems"] == [outside_feed.NOT_WRITTEN]
    assert outbox.facts_of(conn, ROHAN_REF)["completed_by"] is None  # rolled back with the event: can be imported again
    monkeypatch.setattr(outbox, "write", real_write)
    assert run(conn, feed(f"{ROHAN_POLICY},,{yesterday()},,,"))["recorded"] == 1


def test_a_row_another_import_recorded_first_is_already_completed_not_a_failure(
    conn: Any, events_on: Collector, renewal_record: Any, monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Two imports at the same time: the other one records the row after this one checked it."""
    import_records(conn, [renewal_record()])
    checked = outside_feed._completed_by

    def check_then_the_other_import_records_it(*args: Any) -> str | None:
        found = checked(*args)
        with db.transaction(conn):
            outbox.mark_completed(conn, ROHAN_REF, "customer_process", clock.iso())
        return found

    monkeypatch.setattr(outside_feed, "_completed_by", check_then_the_other_import_records_it)
    with caplog.at_level(logging.ERROR, logger="renewals.hd_events"):
        report = run(conn, feed(f"{ROHAN_POLICY},,{yesterday()},,,"))
    assert report["results"][0]["outcome"] == "already_completed"
    assert report["results"][0]["completed_by"] == "customer_process" and "problems" not in report["results"][0]
    assert report["not_recorded"] == 0 and completions(conn) == []


def test_with_events_off_the_feed_is_checked_but_nothing_is_written(
    conn: Any, renewal_record: Any, collector: Collector
) -> None:
    import_records(conn, [renewal_record()])
    report = run(conn, feed(f"{ROHAN_POLICY},,{yesterday()},,,", "DEMO-SBI_GENERAL-2025-199999,,2026-11-20,,,",
                            f"{ROHAN_POLICY},,soon,,,"))
    assert report["events"] == "off" and report["note"] == outside_feed.EVENTS_OFF
    assert [r["outcome"] for r in report["results"]] == ["not_recorded", "not_in_book", "invalid"]
    tables = {row["name"] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert not any(name.startswith("hd_") for name in tables)
    assert collector.hits == 0


def test_a_tenant_with_no_hash_secret_records_nothing(
    conn: Any, events_on: Collector, renewal_record: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    import_records(conn, [renewal_record()])
    monkeypatch.delenv("HD_EVENTS_HASH_SECRET_DEMO_MOTORS")
    report = run(conn, feed(f"{ROHAN_POLICY},,{yesterday()},,,"))
    assert report["results"][0]["outcome"] == "not_recorded" and report["note"] == outside_feed.NO_SECRET


# ==========================================================================================================
# The console route, its role and the sample feed
# ==========================================================================================================


def test_the_console_route_imports_a_csv_file_and_audits_the_counts(
    client: TestClient, conn: Any, events_on: Collector, renewal_record: Any, no_background_sender: None
) -> None:
    import_records(conn, [renewal_record()])
    response = post(client, feed(f"{ROHAN_POLICY},,{yesterday()},issued,insurer,yes"))
    assert response.status_code == 200, response.text
    assert response.json()["recorded"] == 1
    (row,) = audit.list(conn, action="outcome_feed_imported")
    assert row["actor"] == "operator" and row["renewal_id"] is None
    assert row["detail"]["recorded"] == 1 and row["detail"]["rows"] == 1 and ROHAN_POLICY not in str(row["detail"])

    again = post(client, feed(f"{ROHAN_POLICY},,{yesterday()},issued,insurer,yes")).json()
    assert again["recorded"] == 0 and again["already_completed"] == 1

    assert post(client, "{}", "application/json").status_code == 415
    assert post(client, feed(f"{ROHAN_POLICY},,{yesterday()}"), "text/plain").status_code == 415
    refused = post(client, "renewal_ref\nV2-RNW-000001\n")
    assert refused.status_code == 422 and "renewed_on" in refused.json()["detail"]
    too_large = post(client, b"x" * (outside_feed.MAX_BYTES + 1))
    assert too_large.status_code == 413 and too_large.json()["detail"] == outside_feed.TOO_LARGE


def test_a_feed_larger_than_the_64_kb_body_cap_imports_up_to_5_mb(
    client: TestClient, conn: Any, events_on: Collector, renewal_record: Any, no_background_sender: None
) -> None:
    """The app's 64 KB body cap (FR-56) holds for every other route; the feed may be up to 5 MB."""
    import_records(conn, [renewal_record()])
    lines = [f"{ROHAN_POLICY},,{yesterday()},issued,insurer,yes"]
    lines += [f"DEMO-NOT_HERE-2026-{n:06d},,{yesterday()},issued,insurer,yes" for n in range(1999)]
    text = feed(*lines)
    assert len(text.encode("utf-8")) > 64 * 1024

    response = post(client, text)
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["rows"] == 2000 and report["recorded"] == 1 and report["not_in_book"] == 1999

    def chunks(total: int) -> Any:  # no Content-Length: the body is counted as it arrives
        sent = 0
        while sent < total:
            piece = min(64 * 1024, total - sent)
            sent += piece
            yield b"x" * piece

    for body in (b"x" * (outside_feed.MAX_BYTES + 1), chunks(outside_feed.MAX_BYTES + 1)):
        refused = client.post("/api/console/outcome-feed", content=body, headers={"Content-Type": "text/csv"})
        assert refused.status_code == 413 and refused.json()["detail"] == outside_feed.TOO_LARGE
        assert "64 KB" not in refused.text

    # Every other route keeps the 64 KB cap, also the same path with another method.
    other = client.post("/api/console/baseline", content=b"x" * (70 * 1024), headers={"Content-Type": "text/csv"})
    assert other.status_code == 413 and "64 KB" in other.json()["detail"]
    put = client.put("/api/console/outcome-feed", content=b"x" * (70 * 1024), headers={"Content-Type": "text/csv"})
    assert put.status_code == 413 and "64 KB" in put.json()["detail"]
    assert len(completions(conn)) == 1


def raw_post(web: TestClient, path: str, chunks: int, chunk_size: int = 64 * 1024) -> tuple[int, int, bytes]:
    """POST a body in chunks straight to the ASGI app (the test client reads a body whole before the app
    sees any of it). Answers the status, how many chunks the app read, and the response body."""
    read = 0
    sent: list[dict[str, Any]] = []

    async def receive() -> dict[str, Any]:
        nonlocal read
        if read >= chunks:
            return {"type": "http.disconnect"}
        read += 1
        return {"type": "http.request", "body": b"x" * chunk_size, "more_body": read < chunks}

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST", "scheme": "http",
        "path": path, "raw_path": path.encode(), "query_string": b"", "root_path": "",
        # This machine's Host, as every TestClient sends (tests/conftest.py): with no access code RR-336 refuses others.
        "headers": [(b"host", b"127.0.0.1"), (b"content-type", b"text/csv")],
        "client": ("127.0.0.1", 50000), "server": ("127.0.0.1", 80),
    }
    assert web.portal is not None
    web.portal.call(web.app, scope, receive, send)
    status = next(m["status"] for m in sent if m["type"] == "http.response.start")
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return status, read, body


def test_a_large_feed_from_a_caller_who_is_not_signed_in_is_refused_before_it_is_read(
    app: Any, conn: Any, events_on: Collector, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The feed's larger limit does not let a stranger make the server hold 5 MB: the sign-in gate
    answers first, and the body is not read. A body with no declared length is still counted."""
    with TestClient(app, follow_redirects=False) as web:
        status, read, body = raw_post(web, "/api/console/outcome-feed", chunks=90)  # 5.6 MB, no length
        assert status == 413 and outside_feed.TOO_LARGE in body.decode() and read <= 81
        status, read, _ = raw_post(web, "/api/console/baseline", chunks=2)  # 128 KB: the 64 KB cap holds
        assert status == 413 and read == 2

        monkeypatch.setenv("RENEWALS_AUTH", "on")
        status, read, _ = raw_post(web, "/api/console/outcome-feed", chunks=40)
        assert status == 401 and read == 0


def test_the_import_needs_an_operator_and_the_sample_too(
    app: Any, conn: Any, events_on: Collector, renewal_record: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert roles.required_role("POST", "/api/console/outcome-feed") == "operator"
    assert roles.required_role("GET", "/api/console/outcome-feed/sample.csv") == "operator"
    assert "outcome_feed_imported" in audit.ACTIONS

    from app.auth import service
    from tests.test_rr44_auth_api import PASSWORD, sign_in

    monkeypatch.setenv("RENEWALS_AUTH", "on")
    import_records(conn, [renewal_record()])
    for role in ("viewer", "operator"):
        service.create_user(conn, f"test-{role}", PASSWORD, role)
    text = feed(f"{ROHAN_POLICY},,{yesterday()},,,")
    with TestClient(app, follow_redirects=False) as web:
        assert post(web, text).status_code == 401
        token = sign_in(web, "test-viewer")
        refused = web.post("/api/console/outcome-feed", content=text.encode(),
                           headers={"Content-Type": "text/csv", "X-CSRF-Token": token})
        assert refused.status_code == 403
        assert web.get("/api/console/outcome-feed/sample.csv").status_code == 403
        web.post("/api/auth/logout", headers={"X-CSRF-Token": token})
        web.cookies.clear()
        token = sign_in(web, "test-operator")
        assert web.post("/api/console/outcome-feed", content=text.encode(),
                        headers={"Content-Type": "text/csv"}).status_code == 403  # no token, no same-origin header
        done = web.post("/api/console/outcome-feed", content=text.encode(),
                        headers={"Content-Type": "text/csv", "X-CSRF-Token": token})
        assert done.status_code == 200 and done.json()["recorded"] == 1
    assert len(completions(conn)) == 1


def test_the_sample_feed_shows_every_outcome_on_the_demo_book(
    client: TestClient, conn: Any, events_on: Collector, no_background_sender: None
) -> None:
    assert client.post("/api/demo/reset").status_code == 200
    sample = client.get("/api/console/outcome-feed/sample.csv")
    assert sample.status_code == 200 and sample.content == SAMPLE.read_bytes()
    rows = list(csv.DictReader(io.StringIO(SAMPLE.read_text(encoding="utf-8"))))
    assert all(row["policy_number"].startswith("DEMO-") for row in rows)

    report = post(client, sample.content).json()
    assert report["rows"] == len(rows) == 8
    assert (report["recorded"], report["already_completed"], report["not_in_book"], report["invalid"]) == (5, 1, 1, 1)
    assert report["results"][5]["completed_by"] == "whatsapp"
    again = post(client, sample.content).json()
    assert again["recorded"] == 0 and again["already_completed"] == 6
    sender.send_all()
    assert events_on.refusals == []
    assert len([e for e in events_on.accepted if e["data"].get("closed_by") == "customer_process"]) == 5


def test_the_downloaded_sample_moves_with_today_so_the_demo_keeps_working(
    client: TestClient, conn: Any, events_on: Collector, no_background_sender: None
) -> None:
    """The demo book's end dates move with today; the sample's dates move with them when downloaded."""
    clock.advance(days=730)
    assert client.post("/api/demo/reset").status_code == 200
    sample = client.get("/api/console/outcome-feed/sample.csv")
    rows = list(csv.DictReader(io.StringIO(sample.text)))
    assert rows[0]["renewed_on"] == (clock.today() - timedelta(days=4)).isoformat()
    assert rows[2]["renewed_on"] == f"{(clock.today() - timedelta(days=3)).isoformat()}T15:40:00"
    assert rows[7]["renewed_on"] == "next week"
    report = post(client, sample.content).json()
    assert (report["recorded"], report["already_completed"], report["not_in_book"], report["invalid"]) == (5, 1, 1, 1)


def test_the_console_page_offers_the_import() -> None:
    html = (ROOT / "web" / "console.html").read_text(encoding="utf-8")
    script = (ROOT / "web" / "js" / "outcome-feed.js").read_text(encoding="utf-8")
    assert 'id="outcome-feed-file"' in html and 'src="/js/outcome-feed.js"' in html
    assert "/api/console/outcome-feed/sample.csv" in html
    assert '"/api/console/outcome-feed"' in script and '"Content-Type": "text/csv"' in script
    assert "innerHTML" not in script and not re.search(r"https?://", script)
