"""Funnel and turnaround figures (FR-40, FR-41, FR-57): every number is a query over audit rows.

The tests write audit rows at known times, so the expected figures are worked out by hand and
not by the code under test. They do not use app.seed.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest

from app import audit, clock, metrics

ACTIONS = ("reminder_sent", "owner_replied", "quotes_shown", "insurer_chosen", "payment_confirmed", "policy_issued")
ACTORS = ("operator", "owner", "owner", "owner", "payment_provider", "system")


def mark(conn: Any, renewal_id: int, action: str, at: Any, actor: str | None = None) -> None:
    """One audit row at a chosen time, with the actor the engine would use."""
    actor = actor or dict(zip(ACTIONS, ACTORS)).get(action, "system")
    audit.record(conn, renewal_id, actor, action, {}, at=at)


def journey(conn: Any, renewal_id: int, start: Any, *gaps: float, upto: int = 6) -> list[Any]:
    """Write marks T0.. with ``gaps`` seconds between them. Returns the times."""
    times, moment = [], start
    for index, action in enumerate(ACTIONS[:upto]):
        if index:
            moment = moment + timedelta(seconds=gaps[index - 1])
        times.append(moment)
        mark(conn, renewal_id, action, moment)
    return times


def test_median_and_nearest_rank_percentile_of_a_known_list() -> None:
    values = [60, 120, 180, 240, 300, 600, 900, 1200, 1800, 3600]
    assert metrics.median(values) == 450  # the mean of the 5th and 6th
    assert metrics.percentile(values, 90) == 1800  # rank ceil(0.9 * 10) = 9
    assert metrics.percentile([5], 90) == 5
    assert metrics.percentile([1, 2, 3, 4, 5], 90) == 5  # rank ceil(4.5) = 5
    assert metrics.median([]) is None and metrics.percentile([], 90) is None


def test_funnel_counts_equal_a_recount_and_never_grow(conn, make_renewal) -> None:
    start = clock.now()
    depths = [6, 6, 5, 4, 3, 3, 2, 1, 1, 1]  # how many marks each renewal reaches
    ids = []
    for depth in depths:
        renewal = make_renewal()
        ids.append(renewal["id"])
        journey(conn, renewal["id"], start, 60, 60, 60, 60, 60, upto=depth)
    make_renewal()  # in the book, never reminded
    mark(conn, ids[0], "reminder_sent", start + timedelta(days=15))  # a second reminder counts once

    result = metrics.funnel(conn)
    counts = [stage["count"] for stage in result["stages"]]
    expected = [sum(1 for depth in depths if depth > index) for index in range(6)]
    assert counts == expected == [10, 7, 6, 4, 3, 2]
    assert [stage["key"] for stage in result["stages"]] == ["sent", "replied", "quote_viewed", "chosen", "paid", "issued"]
    assert counts == sorted(counts, reverse=True)

    # An independent recount straight from the table.
    for stage in result["stages"]:
        recount = conn.execute(
            "SELECT COUNT(DISTINCT renewal_id) FROM audit_log WHERE action = ?", (stage["action"],)
        ).fetchone()[0]
        assert stage["count"] == recount

    rates = [stage["rate_from_previous"] for stage in result["stages"]]
    assert rates[0] is None and rates[1] == 0.7 and rates[2] == round(6 / 7, 4)
    assert result["stages"][5]["rate_from_start"] == 0.2


def test_funnel_can_be_limited_to_one_dealer(conn, make_renewal) -> None:
    other = {"dealer_code": "DLR-027", "dealer_name": "Demo Motors Baner (sample dealer)", "city": "Pune"}
    first, second = make_renewal(), make_renewal(dealer=other)
    journey(conn, first["id"], clock.now(), 60, 60, 60, 60, 60)
    journey(conn, second["id"], clock.now(), 60, 60, upto=3)
    assert metrics.funnel(conn)["counts"]["issued"] == 1
    assert metrics.funnel(conn, "DLR-027")["counts"] == {
        "sent": 1, "replied": 1, "quote_viewed": 1, "chosen": 0, "paid": 0, "issued": 0,
    }
    assert metrics.funnel(conn, "DLR-014")["counts"]["issued"] == 1


def test_a_scripted_journey_gives_the_expected_seconds(conn, make_renewal) -> None:
    renewal = make_renewal()
    # T0 at 10:00; the owner replies 4 h later; then 30 s, 60 s, 90 s, 120 s between the next marks.
    journey(conn, renewal["id"], clock.now(), 4 * 3600, 30, 60, 90, 120)
    result = metrics.tat(conn)
    assert result["engaged"] == {"median": 300, "p90": 300, "count": 1}  # T5 - T1 = 30 + 60 + 90 + 120
    assert result["renewal"]["median"] == 4 * 3600 + 300 and result["renewal"]["count"] == 1
    assert result["renewal"]["median_days"] == round((4 * 3600 + 300) / 86400, 2)
    stages = {item["key"]: item["median"] for item in result["stages"]}
    assert stages == {
        "reminder_to_reply": 4 * 3600, "reply_to_choice": 90, "choice_to_payment": 90, "payment_to_issue": 120,
    }
    assert result["completion_rate"] == 1.0 and result["reminded"] == 1 and result["issued"] == 1


def test_median_and_p90_over_many_journeys(conn, make_renewal) -> None:
    engaged = [60, 120, 180, 240, 300, 600, 900, 1200, 1800, 3600]
    for seconds in engaged:
        renewal = make_renewal()
        journey(conn, renewal["id"], clock.now(), 100, seconds / 4, seconds / 4, seconds / 4, seconds / 4)
    result = metrics.tat(conn)
    assert result["engaged"] == {"median": 450, "p90": 1800, "count": 10}
    assert result["renewal"]["median"] == 550 and result["renewal"]["p90"] == 1900


def test_completion_rate_counts_issued_over_reminded(conn, make_renewal) -> None:
    for depth in (6, 6, 3, 1):
        journey(conn, make_renewal()["id"], clock.now(), 10, 10, 10, 10, 10, upto=depth)
    result = metrics.tat(conn)
    assert (result["reminded"], result["issued"], result["completion_rate"]) == (4, 2, 0.5)


def test_a_policy_issued_after_its_expiry_lowers_the_share_renewed_before_expiry(conn, make_renewal) -> None:
    on_time = make_renewal()
    journey(conn, on_time["id"], clock.now(), 60, 60, 60, 60, 60)
    assert metrics.tat(conn)["renewed_before_expiry"] == 1.0

    late = make_renewal()  # its policy ended 5 days ago and it was renewed today
    conn.execute(
        "UPDATE renewals SET expiry_date = ? WHERE id = ?", ((clock.today() - timedelta(days=5)).isoformat(), late["id"])
    )
    journey(conn, late["id"], clock.now(), 60, 60, 60, 60, 60)
    result = metrics.tat(conn)
    assert result["renewed_before_expiry"] == 0.5 and result["renewed_before_expiry_count"] == 1


def test_an_empty_book_has_no_figures_rather_than_zero_rates(conn) -> None:
    result = metrics.tat(conn)
    assert result["engaged"] == {"median": None, "p90": None, "count": 0}
    assert result["completion_rate"] is None and result["renewed_before_expiry"] is None
    assert metrics.funnel(conn)["stages"][1]["rate_from_previous"] is None
    assert metrics.live_renewal(conn) is None and metrics.needs_person(conn) == []


def test_timeline_always_has_six_marks_in_order(conn, make_renewal) -> None:
    renewal = make_renewal()
    empty = metrics.timeline(conn, renewal["id"])
    assert [item["action"] for item in empty] == list(ACTIONS) and not any(item["reached"] for item in empty)

    times = journey(conn, renewal["id"], clock.now(), 60, 60, 60, upto=4)
    partial = metrics.timeline(conn, renewal["id"])
    assert [item["reached"] for item in partial] == [True] * 4 + [False] * 2
    assert partial[3]["seconds_from_reminder"] == 180 and partial[4]["at"] is None
    assert [clock.parse(item["at"]) for item in partial[:4]] == times


def test_the_first_row_of_each_action_is_the_mark(conn, make_renewal) -> None:
    renewal = make_renewal()
    start = clock.now()
    mark(conn, renewal["id"], "reminder_sent", start)
    mark(conn, renewal["id"], "reminder_sent", start + timedelta(days=15))
    mark(conn, renewal["id"], "owner_replied", start + timedelta(days=15, minutes=1))
    mark(conn, renewal["id"], "policy_issued", start + timedelta(days=15, minutes=5))
    result = metrics.tat(conn)
    assert result["renewal"]["median"] == 15 * 86400 + 300 and result["engaged"]["median"] == 240


def test_live_renewal_follows_the_operator_s_latest_reminder(conn, make_renewal) -> None:
    assert metrics.live_renewal(conn) is None
    rohan, ananya = make_renewal(), make_renewal(customer={"full_name": "Ananya Deshpande"})
    start = clock.now()
    mark(conn, rohan["id"], "reminder_sent", start)
    live = metrics.live_renewal(conn)
    assert live["owner_name"] == "Rohan Mehta" and live["marks_reached"] == 1 and live["issued"] is False
    assert live["reminder_to_policy_seconds"] is None

    mark(conn, ananya["id"], "reminder_sent", start + timedelta(seconds=5), actor="system")  # the seeder's does not count
    assert metrics.live_renewal(conn)["owner_name"] == "Rohan Mehta"

    audit.record(conn, ananya["id"], "operator", "reminder_refused", {"reason": "x"})  # nor does a refusal
    assert metrics.live_renewal(conn)["renewal_id"] == rohan["id"]

    for action, seconds in zip(ACTIONS[1:], (120, 180, 200, 220, 240)):
        mark(conn, rohan["id"], action, start + timedelta(seconds=seconds))
    live = metrics.live_renewal(conn)
    assert live["marks_reached"] == 6 and live["issued"] is True
    assert live["reminder_to_policy_seconds"] == 240 and live["reply_to_policy_seconds"] == 120

    audit.record(conn, None, "system", "demo_reset", {})
    assert metrics.live_renewal(conn) is None
    mark(conn, ananya["id"], "reminder_sent", start + timedelta(minutes=30), actor="operator")
    assert metrics.live_renewal(conn)["owner_name"] == "Ananya Deshpande"


def test_needs_person_lists_open_handoffs_oldest_first(conn, make_renewal) -> None:
    now = clock.now()
    later = make_renewal(handled_by="operator", handoff_reason="asked for a person", handoff_at=clock.iso(now - timedelta(minutes=5)))
    earlier = make_renewal(handled_by="operator", handoff_reason="claims question", handoff_at=clock.iso(now - timedelta(hours=2)))
    make_renewal()  # no handoff
    rows = metrics.needs_person(conn)
    assert [row["renewal_id"] for row in rows] == [earlier["id"], later["id"]]
    assert rows[0]["reason"] == "claims question" and rows[0]["wait_seconds"] == 7200 and rows[1]["wait_seconds"] == 300


@pytest.mark.parametrize("dealer,expected", [(None, 3), ("DLR-L03", 1)])
def test_insurer_mix_counts_each_renewal_once_by_its_latest_choice(conn, make_renewal, dealer, expected) -> None:
    luxury = {"dealer_code": "DLR-L03", "dealer_name": "Demo Luxury Cars Gurugram (sample dealer)", "brand_tier": "luxury"}
    rows = [(make_renewal(), "HDFC_ERGO"), (make_renewal(), "SBI_GENERAL"), (make_renewal(dealer=luxury), "TATA_AIG")]
    for renewal, code in rows:
        audit.record(conn, renewal["id"], "owner", "insurer_chosen", {"insurer_code": "ICICI_LOMBARD", "current_insurer_code": "HDFC_ERGO"})
        audit.record(conn, renewal["id"], "owner", "insurer_chosen", {"insurer_code": code, "current_insurer_code": "HDFC_ERGO"})
    mix = metrics.insurer_mix(conn, dealer)
    assert mix["total"] == expected
    if dealer is None:
        assert {row["insurer_code"]: row["count"] for row in mix["rows"]} == {"HDFC_ERGO": 1, "SBI_GENERAL": 1, "TATA_AIG": 1}
        assert mix["stayed"] == {"count": 1, "share": round(1 / 3, 4)}
    else:
        assert mix["rows"][0]["insurer_code"] == "TATA_AIG" and mix["stayed"]["count"] == 0


def test_dealer_table_has_a_row_per_dealer_with_the_luxury_tag(conn, make_renewal) -> None:
    luxury = {"dealer_code": "DLR-L03", "dealer_name": "Demo Luxury Cars Gurugram (sample dealer)", "brand_tier": "luxury"}
    done, plain, high = make_renewal(), make_renewal(), make_renewal(dealer=luxury, opted_out_at=clock.iso())
    journey(conn, done["id"], clock.now(), 60, 100, 10, 10, 10)
    mark(conn, plain["id"], "reminder_sent", clock.now())
    table = {row["dealer_code"]: row for row in metrics.dealer_table(conn)}
    assert set(table) == {"DLR-014", "DLR-L03"}
    assert table["DLR-014"]["due"] == 2 and table["DLR-014"]["sent"] == 2 and table["DLR-014"]["issued"] == 1
    assert table["DLR-014"]["completion_rate"] == 0.5 and table["DLR-014"]["median_engaged_seconds"] == 130
    assert table["DLR-L03"]["luxury"] is True and table["DLR-L03"]["opt_outs"] == 1 and table["DLR-L03"]["completion_rate"] is None
    assert high["id"]
