"""RR-19: the real-transport v2.0 client against the in-process contract stub (app/v2/client.py).

Idempotency keys, retries with backoff on an injectable clock, no double send, the outbox, strict checks
before anything leaves. Synthetic fixtures only; no key, no network, no sleeping (the clock is fake).
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta

import pytest

from app import audit, clock, db
from app.interfaces import PlatformAdapter
from app.models import Ack, RenewalDue, StatusUpdate
from app.v2 import client as v2client
from app.v2.client import RetryPolicy, V2Client, V2Unavailable
from app.v2.transport_stub import ContractStub, FakeClock, InProcessTransport, load_fixture, load_fixture_items

WIDE = (date(2020, 1, 1), date(2040, 1, 1))
V2_ID = "V2-RNW-900001"


@pytest.fixture
def stub() -> ContractStub:
    return ContractStub(load_fixture_items())


@pytest.fixture
def fake_clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def v2(stub, fake_clock) -> V2Client:
    return V2Client(InProcessTransport(stub), clock=fake_clock, policy=RetryPolicy(max_attempts=4, base_delay=1.0))


@pytest.fixture
def renewal(make_renewal):
    return make_renewal(renewal_id=V2_ID)


def _status(event: str = "insurer_chosen", n: int = 1, **changes) -> StatusUpdate:
    data = {
        "renewal_id": V2_ID,
        "event": event,
        "occurred_at": clock.now().replace(microsecond=0),
        "channel": "whatsapp",
        "detail": {"insurer_code": "INSURER_B"},
        "idempotency_key": f"{V2_ID}-{event}-{n}",
    }
    data.update(changes)
    return StatusUpdate.model_validate(data)


def _outbox(conn):
    return [dict(row) for row in conn.execute("SELECT * FROM v2_outbox ORDER BY id")]


# ------------------------------------------------------------------ shape


def test_the_client_is_a_platform_adapter(v2):
    assert isinstance(v2, PlatformAdapter)


def test_the_retry_policy_backs_off_exponentially_and_is_capped():
    policy = RetryPolicy(max_attempts=8, base_delay=1.0, multiplier=2.0, max_delay=10.0)
    assert [policy.delay(attempt) for attempt in range(1, 7)] == [1.0, 2.0, 4.0, 8.0, 10.0, 10.0]
    assert policy.delay(1, retry_after=7) == 7.0
    assert policy.delay(1, retry_after=600) == 10.0  # a Retry-After never makes us wait past the cap


# ------------------------------------------------------------------ IN


def test_fetch_pages_through_the_stub_with_the_cursor(v2):
    sizes, ids, cursor = [], [], None
    while True:
        page = v2.fetch_renewals_due(*WIDE, cursor=cursor, limit=3)
        sizes.append(len(page["items"]))
        ids += [item.renewal_id for item in page["items"]]
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert sizes == [3, 3, 1]
    assert len(ids) == len(set(ids)) == 7
    assert all(isinstance(item, RenewalDue) for item in v2.fetch_renewals_due(*WIDE)["items"])


def test_fetch_filters_by_the_window(v2):
    page = v2.fetch_renewals_due(date(2026, 12, 1), date(2026, 12, 31))
    assert [item.renewal_id for item in page["items"]] == ["V2-RNW-900001", "V2-RNW-900002", "V2-RNW-900003"]


def test_fetch_lists_unknown_extra_fields_and_keeps_them(v2):
    page = v2.fetch_renewals_due(*WIDE)
    assert page["extra_fields"] == [
        "branch_code", "customer.alternate_contact_ref", "policy.previous_insurer_ref", "vehicle.chassis_last4",
    ]
    assert page["extra_fields_by_renewal"] == {"V2-RNW-900003": page["extra_fields"]}
    item = next(item for item in page["items"] if item.renewal_id == "V2-RNW-900003")
    assert item.to_record()["branch_code"] == "BR-SYN-01"


def test_fetch_sets_aside_a_bad_record_and_returns_the_rest(stub, v2):
    bad = json.loads(json.dumps(stub.items[1]))
    bad["renewal_id"] = "V2-RNW-900099"
    bad["policy"]["idv"] = 410000.5
    bad["customer"].pop("opt_in_at")
    stub.items.append(bad)
    page = v2.fetch_renewals_due(*WIDE)
    assert len(page["items"]) == 7
    assert page["rejected"] == [
        {"renewal_id": "V2-RNW-900099", "problems": [
            {"path": "customer.opt_in_at", "code": "consent"},
            {"path": "policy.idv", "code": "not_whole_rupees"},
        ]},
    ]


def test_a_page_that_breaks_the_contract_raises(stub, v2):
    stub.page_override = {"items": "not a list", "next_cursor": None}
    with pytest.raises(v2client.ContractError):
        v2.fetch_renewals_due(*WIDE)


def test_fetch_retries_a_transient_failure_with_backoff(stub, v2, fake_clock):
    stub.fail_next(2, "unavailable")
    page = v2.fetch_renewals_due(*WIDE)
    assert len(page["items"]) == 7
    assert fake_clock.sleeps == [1.0, 2.0]
    assert stub.fetch_calls == 3


def test_fetch_gives_up_after_the_last_attempt(stub, v2, fake_clock):
    stub.fail_next(10, "timeout")
    with pytest.raises(V2Unavailable):
        v2.fetch_renewals_due(*WIDE)
    assert stub.fetch_calls == 4
    assert fake_clock.sleeps == [1.0, 2.0, 4.0]


def test_the_total_retry_budget_is_respected(stub, fake_clock):
    v2 = V2Client(InProcessTransport(stub), clock=fake_clock,
                  policy=RetryPolicy(max_attempts=10, base_delay=4.0, max_delay=60.0, max_total_seconds=10.0))
    stub.fail_next(10, "unavailable")
    with pytest.raises(V2Unavailable):
        v2.fetch_renewals_due(*WIDE)
    assert sum(fake_clock.sleeps) <= 10.0
    assert fake_clock.sleeps == [4.0]  # the next wait (8 s) would pass the budget


# ------------------------------------------------------------------ OUT: one send per key


def test_push_status_is_sent_once_with_its_key(conn, renewal, stub, v2):
    ack = v2.push_status(conn, _status())
    assert ack.accepted and ack.v2_reference.startswith("V2-ACK-")
    assert stub.deliveries == [("status", f"{V2_ID}-insurer_chosen-1")]
    assert stub.stored_count(f"{V2_ID}-insurer_chosen-1") == 1
    rows = _outbox(conn)
    assert len(rows) == 1 and rows[0]["idempotency_key"] == f"{V2_ID}-insurer_chosen-1"
    assert db.from_json(rows[0]["ack"], {})["accepted"] is True
    pushed = audit.list(conn, renewal["id"], action="v2_status_pushed")
    assert pushed and pushed[0]["detail"]["attempts"] == 1 and pushed[0]["detail"]["transport"] == "stub"


def test_a_retried_push_uses_the_same_key_every_time(conn, renewal, stub, v2, fake_clock):
    stub.fail_next(2, "unavailable")
    ack = v2.push_status(conn, _status())
    assert ack.accepted
    assert stub.deliveries == [("status", f"{V2_ID}-insurer_chosen-1")] * 3
    assert stub.stored_count(f"{V2_ID}-insurer_chosen-1") == 1
    assert fake_clock.sleeps == [1.0, 2.0]


def test_a_lost_answer_is_retried_and_stored_only_once(conn, renewal, stub, v2):
    stub.fail_next(1, "lose_ack")  # v2.0 stores the push, then the answer is lost on the way back
    ack = v2.push_status(conn, _status())
    assert ack.accepted is True
    assert ack.code == "DUPLICATE"  # the retry found it already there: delivered, not sent twice
    assert stub.stored_count(f"{V2_ID}-insurer_chosen-1") == 1
    assert len(stub.deliveries) == 2


def test_a_key_already_delivered_is_not_sent_again(conn, renewal, stub, v2):
    assert v2.push_status(conn, _status()).accepted
    again = v2.push_status(conn, _status())
    assert again.accepted and again.code == "DUPLICATE"
    assert len(stub.deliveries) == 1


def test_a_key_reused_for_a_different_payload_is_refused_without_sending(conn, renewal, stub, v2):
    assert v2.push_status(conn, _status()).accepted
    other = _status(detail={"insurer_code": "INSURER_C"})
    ack = v2.push_status(conn, other)
    assert not ack.accepted and ack.code == "VALIDATION"
    assert "idempotency_key" in ack.message
    assert len(stub.deliveries) == 1


def test_retry_after_is_honoured(conn, renewal, stub, v2, fake_clock):
    stub.fail_next(1, "rate_limited", retry_after=3)
    assert v2.push_status(conn, _status()).accepted
    assert fake_clock.sleeps == [3.0]


def test_an_outage_keeps_the_push_in_the_outbox_and_retry_pending_sends_it_later(conn, renewal, stub, v2, fake_clock):
    stub.fail_next(4, "unavailable")
    ack = v2.push_status(conn, _status())
    assert ack.accepted is False and ack.code is None
    assert "outbox" in ack.message
    rows = _outbox(conn)
    assert len(rows) == 1 and rows[0]["ack"] is None  # pending
    assert stub.stored_count(f"{V2_ID}-insurer_chosen-1") == 0

    results = v2.retry_pending(conn)
    assert [(key, result.accepted) for key, result in results] == [(f"{V2_ID}-insurer_chosen-1", True)]
    assert stub.stored_count(f"{V2_ID}-insurer_chosen-1") == 1
    assert db.from_json(_outbox(conn)[0]["ack"], {})["accepted"] is True
    assert v2.retry_pending(conn) == []  # nothing left; an acknowledged row is never sent again
    assert len(stub.deliveries) == 5


def test_a_refusal_from_v2_is_not_retried(conn, renewal, stub, v2, fake_clock):
    stub.fail_next(1, "bad_request")
    ack = v2.push_status(conn, _status())
    assert ack.accepted is False
    assert fake_clock.sleeps == []
    assert len(stub.deliveries) == 1
    assert _outbox(conn)[0]["ack"] is not None  # settled, so retry_pending leaves it alone
    assert v2.retry_pending(conn) == []


def test_unknown_renewal_from_v2_is_passed_back(conn, make_renewal, stub, v2):
    make_renewal(renewal_id="V2-RNW-123456")  # in our book, never sent by v2.0
    ack = v2.push_status(conn, _status(renewal_id="V2-RNW-123456", idempotency_key="V2-RNW-123456-replied-1",
                                       event="replied"))
    assert ack.accepted is False and ack.code == "UNKNOWN_RENEWAL"


def test_a_renewal_not_in_our_book_is_refused_before_sending(conn, stub, v2):
    ack = v2.push_status(conn, _status())
    assert ack.accepted is False and ack.code == "UNKNOWN_RENEWAL"
    assert stub.deliveries == []


def test_a_payload_that_breaks_the_contract_never_leaves(conn, renewal, stub, v2):
    payload = _status().model_dump(mode="json")
    payload["occurred_at"] = "2026-11-25T10:42:10"  # no offset
    ack = v2.push_status(conn, payload)
    assert ack.accepted is False and ack.code == "VALIDATION"
    assert "occurred_at" in ack.message
    assert stub.deliveries == [] and _outbox(conn) == []


def test_a_renewed_policy_with_paise_never_leaves(conn, renewal, stub, v2):
    payload = load_fixture("renewed_policy.json")
    payload["payment"]["amount"] = 21830.5
    ack = v2.push_renewed_policy(conn, payload)
    assert ack.code == "VALIDATION" and "payment.amount" in ack.message
    assert stub.deliveries == []


def test_a_renewed_policy_is_delivered(conn, renewal, stub, v2):
    ack = v2.push_renewed_policy(conn, load_fixture("renewed_policy.json"))
    assert ack.accepted
    assert stub.deliveries == [("renewed_policy", f"{V2_ID}-renewed_policy-1")]
    assert audit.list(conn, renewal["id"], action="v2_policy_pushed")


def test_an_ack_that_breaks_the_contract_is_kept_pending(conn, renewal, stub, v2):
    stub.ack_override = {"accepted": "maybe"}
    ack = v2.push_status(conn, _status())
    assert ack.accepted is False
    assert "accepted" in ack.message
    assert _outbox(conn)[0]["ack"] is None  # not known to be stored: kept for retry_pending, same key


# ------------------------------------------------------------------ through the engine's own path


def test_the_engine_push_path_works_with_the_client(conn, renewal, stub, v2, monkeypatch):
    import app.v2
    from app.engine import send

    monkeypatch.setattr(app.v2, "get_adapter", lambda: v2)
    assert send.push_status(conn, renewal["id"], "replied", {"kind": "text"}) is True
    assert stub.deliveries == [("status", f"{V2_ID}-replied-1")]
    assert send.push_status(conn, renewal["id"], "replied", {"kind": "text"}) is True
    assert stub.deliveries[-1] == ("status", f"{V2_ID}-replied-2")
    assert stub.stored_count(f"{V2_ID}-replied-1") == stub.stored_count(f"{V2_ID}-replied-2") == 1


# ------------------------------------------------------------------ gate finding: a non-finite wait never reaches sleep


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_a_non_finite_retry_after_is_ignored(value):
    import math

    policy = RetryPolicy(max_attempts=4, base_delay=1.0, max_delay=30.0)
    assert policy.delay(2, retry_after=value) == 2.0
    assert math.isfinite(policy.delay(1, retry_after=value))


def test_the_system_clock_never_sleeps_a_non_finite_time(monkeypatch):
    import time

    from app.v2.client import SystemClock

    slept = []
    monkeypatch.setattr(time, "sleep", lambda seconds: slept.append(seconds))
    SystemClock().sleep(float("nan"))
    SystemClock().sleep(-1)
    SystemClock().sleep(0.25)
    assert slept == [0.0, 0.0, 0.25]


def test_unknown_fields_on_the_page_itself_are_listed(stub, v2):
    stub.page_override = {"items": load_fixture_items()[:1], "next_cursor": None, "total_count": 1}
    page = v2.fetch_renewals_due(*WIDE)
    assert len(page["items"]) == 1
    assert page["extra_fields"] == ["page.total_count"]


def test_an_unknown_premium_line_is_imported_and_listed(conn, stub, v2):
    from app.v2.importer import import_due_report

    stub.items[0]["policy"]["premium_breakdown"]["cess_synthetic"] = 120
    report = import_due_report(conn, adapter=v2)
    assert report["added"] == 7 and report["rejected"] == []
    assert "policy.premium_breakdown.cess_synthetic" in report["extra_fields"]
    row = conn.execute("SELECT id, record FROM renewals WHERE v2_renewal_id = ?", (V2_ID,)).fetchone()
    assert db.from_json(row["record"], {})["policy"]["premium_breakdown_extra"] == {"cess_synthetic": 120}
    assert "policy.premium_breakdown.cess_synthetic" in audit.list(conn, row["id"], action="record_imported")[0]["detail"]["extra_fields"]
    from app.quotes.rules import as_record  # the quote path reads the stored record back with the strict model

    assert as_record(db.from_json(row["record"], {})).policy.premium_breakdown is not None
