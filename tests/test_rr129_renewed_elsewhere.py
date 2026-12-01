"""RR-129: renewed-elsewhere is its own bucket; lapsed counts true lapses only."""

from __future__ import annotations

from datetime import date, timedelta

from app import clock
from app.dealer import credit, report

WEEK = date(2026, 11, 23)


def _expiry(offset):
    return (clock.today() + timedelta(days=offset)).isoformat()


def _row(conn):
    return {r["dealer_code"]: r for r in credit.weekly_summary(conn, WEEK)["dealers"]}["DLR-027"]


def test_renewed_elsewhere_is_not_lapsed(conn, make_renewal):
    make_renewal(dealer_code="DLR-027", expiry_date=_expiry(-1), state="closed", closed_reason="renewed_elsewhere")
    make_renewal(dealer_code="DLR-027", expiry_date=_expiry(-1), state="engaged")
    row = _row(conn)
    assert row["due"] == 2 and row["lapsed"] == 1 and row["renewed_elsewhere"] == 1


def test_other_closures_still_lapse(conn, make_renewal):
    make_renewal(dealer_code="DLR-027", expiry_date=_expiry(-1), state="closed", closed_reason="sold")
    row = _row(conn)
    assert row["lapsed"] == 1 and row["renewed_elsewhere"] == 0


def test_report_keeps_old_columns_first_and_adds_new_last(conn, make_renewal):
    make_renewal(dealer_code="DLR-027", expiry_date=_expiry(-1), state="closed", closed_reason="renewed_elsewhere")
    header = report.to_csv(credit.weekly_summary(conn, WEEK)).splitlines()[0]
    assert header.startswith('"dealer_code","dealer_name","due","reminded","engaged","renewed","lapsed"')
    assert header.endswith('"renewed_elsewhere"')
    assert "renewed_elsewhere" in report.to_text(credit.weekly_summary(conn, WEEK))


def test_text_report_columns_line_up(conn, make_renewal):
    make_renewal(dealer_code="DLR-027", expiry_date=_expiry(-1), state="closed", closed_reason="renewed_elsewhere")
    lines = report.to_text(credit.weekly_summary(conn, WEEK)).splitlines()
    header = next(l for l in lines if l.startswith("Dealer"))
    data = next(l for l in lines if l.startswith("DLR-027"))
    assert len(header) == len(data)
    assert header.endswith("renewed_elsewhere") and data.endswith(" 1")


async def test_owner_tap_lands_in_the_bucket_not_lapsed(conn, make_renewal):
    from app.engine.conversation import handle_inbound

    r = make_renewal(dealer_code="DLR-027", expiry_date=_expiry(-1), state="reminded")
    from tests.test_engine import StubAssistant, tap
    from tests.test_rr_engine_bugs_optout import offer_card

    offer_card(r["id"], "snooze:3d", "renewed_elsewhere", "sold", "stop_reminders")  # the Remind me later list (RR-102)
    await handle_inbound(r["id"], tap("renewed_elsewhere"), assistant=StubAssistant())
    row = _row(conn)
    assert row["renewed_elsewhere"] == 1 and row["lapsed"] == 0
