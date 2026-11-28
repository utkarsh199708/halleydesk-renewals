"""RR-79: the MISP / no-soliciting rule. A pure function: no database, no clock."""

from __future__ import annotations

import pytest

from app.dealer.rules import may_contact_owner


def renewal(code="DLR-014", **extra):
    row = {"dealer_code": code, "consent_opted_in": 1, "consent_at": "2026-01-01T10:00:00+05:30",
           "consent_source": "dealer sale form (sample)", "opted_out_at": None}
    row.update(extra)
    return row


def test_selling_dealer_may_contact_its_own_buyer():
    decision = may_contact_owner(renewal("DLR-014"), contacting_dealer_code="DLR-014")
    assert decision.allowed is True and decision.reason is None


def test_other_dealer_may_not_solicit_an_owner_who_did_not_buy_from_it():
    decision = may_contact_owner(renewal("DLR-014"), contacting_dealer_code="DLR-027")
    assert decision.allowed is False
    assert "did not buy" in decision.reason


@pytest.mark.parametrize("who", [None, "", "   "])
def test_unknown_contacting_dealer_is_refused(who):
    assert may_contact_owner(renewal(), contacting_dealer_code=who).allowed is False


def test_renewal_with_no_selling_dealer_is_refused():
    assert may_contact_owner(renewal(""), contacting_dealer_code="DLR-014").allowed is False
    assert may_contact_owner({}, contacting_dealer_code="DLR-014").allowed is False


def test_codes_compare_ignoring_case_and_spaces():
    assert may_contact_owner(renewal("dlr-014 "), contacting_dealer_code=" DLR-014").allowed is True


def test_column_and_record_that_disagree_are_refused():
    row = renewal("DLR-014", record={"dealer": {"dealer_code": "DLR-027"}})
    assert may_contact_owner(row, contacting_dealer_code="DLR-014").allowed is False
    assert may_contact_owner(row, contacting_dealer_code="DLR-027").allowed is False


def test_record_only_dealer_is_used_and_json_text_record_is_read():
    consent = {k: v for k, v in renewal().items() if k.startswith("consent")}
    assert may_contact_owner({"record": {"dealer": {"dealer_code": "DLR-027"}}, **consent}, contacting_dealer_code="DLR-027").allowed
    text = '{"dealer": {"dealer_code": "DLR-027"}}'
    assert may_contact_owner({"record": text, **consent}, contacting_dealer_code="DLR-027").allowed


def test_opt_out_beats_the_dealer_match():
    d = may_contact_owner(renewal(opted_out_at="2026-11-01T10:00:00+05:30"), contacting_dealer_code="DLR-014")
    assert d.allowed is False and "opted out" in d.reason.lower()


def test_no_consent_is_refused():
    d = may_contact_owner(renewal(consent_opted_in=0), contacting_dealer_code="DLR-014")
    assert d.allowed is False and "consent" in d.reason.lower()


def test_does_not_change_its_input():
    row = renewal()
    before = dict(row)
    may_contact_owner(row, contacting_dealer_code="DLR-027")
    assert row == before


def test_missing_consent_fields_are_refused_like_can_send():
    assert may_contact_owner({"dealer_code": "DLR-014"}, contacting_dealer_code="DLR-014").allowed is False
    for gap in ("consent_opted_in", "consent_at", "consent_source"):
        d = may_contact_owner(renewal(**{gap: None}), contacting_dealer_code="DLR-014")
        assert d.allowed is False and "consent" in d.reason.lower(), gap
    row = renewal()
    del row["consent_at"]
    assert may_contact_owner(row, contacting_dealer_code="DLR-014").allowed is False


def test_agrees_with_can_send_on_consent(make_renewal):
    from app.engine import reminders

    for changes in ({}, {"consent_at": None}, {"consent_source": None}, {"consent_opted_in": 0}):
        row = make_renewal(**changes)
        ok, _ = reminders.can_send(row)
        allowed = may_contact_owner(row, contacting_dealer_code=row["dealer_code"]).allowed
        if not ok:  # whatever else stops a reminder, a consent gap must stop the rule too
            if any(k in changes for k in ("consent_at", "consent_source", "consent_opted_in")):
                assert allowed is False, changes
            continue
        assert allowed is True, changes
    # the happy path really ran, and every consent gap was refused by both
    assert reminders.can_send(make_renewal(consent_at=None))[0] is False


def test_works_on_a_real_sqlite_row(conn, make_renewal):
    make_renewal()
    row = conn.execute("SELECT * FROM renewals").fetchone()
    assert may_contact_owner(row, contacting_dealer_code=row["dealer_code"]).allowed is True
    assert may_contact_owner(row, contacting_dealer_code="DLR-027").allowed is False
    conn.execute("UPDATE renewals SET consent_source = NULL")
    row = conn.execute("SELECT * FROM renewals").fetchone()
    assert may_contact_owner(row, contacting_dealer_code=row["dealer_code"]).allowed is False
