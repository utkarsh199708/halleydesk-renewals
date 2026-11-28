"""RR-19: strict contract validation of what v2.0 sends us and what we send v2.0 (app/v2/validate.py).

Synthetic fixtures only (tests/fixtures/v2_contract). No key, no network.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from app.models import RenewalDue
from app.v2 import validate

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "v2_contract"


def _load(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _items() -> list[dict]:
    return _load("renewals_due.json")["items"]


def _set(doc: dict, path: str, value) -> None:
    *parents, last = path.split(".")
    for part in parents:
        doc = doc[part]
    doc[last] = value


def _delete(doc: dict, path: str) -> None:
    *parents, last = path.split(".")
    for part in parents:
        doc = doc[part]
    del doc[last]


# ------------------------------------------------------------------ IN: RenewalDue


def test_every_fixture_item_is_valid():
    for raw in _items():
        report = validate.check_renewal_due(raw)
        assert report.ok, (raw["renewal_id"], report.problems)


def test_the_live_mock_feed_passes_the_strict_check_too():
    """The demo's sample file and the strict check agree; only the mock-only block is listed as extra."""
    from app.v2.mock import load_feed, rebase_item

    for raw in load_feed():
        report = validate.check_renewal_due(rebase_item(raw))
        assert report.ok, (raw["renewal_id"], report.problems)
        assert all(path == "_demo" or path.startswith("_demo.") for path in report.extra_fields)


CASES = _load("invalid_renewals.json")["cases"]


@pytest.mark.parametrize("case", CASES, ids=[case["name"] for case in CASES])
def test_a_bad_record_is_refused_with_the_field_and_the_reason(case):
    raw = copy.deepcopy(_items()[0])
    for path, value in case.get("set", {}).items():
        _set(raw, path, value)
    for path in case.get("delete", []):
        _delete(raw, path)
    report = validate.check_renewal_due(raw)
    assert not report.ok
    found = {(problem.path, problem.code) for problem in report.problems}
    for path, code in case["expect"].items():
        assert (path, code) in found, (case["name"], report.problems)


def test_a_refusal_names_fields_and_never_repeats_their_values():
    raw = copy.deepcopy(_items()[0])
    raw["customer"]["mobile_e164"] = "0000000111"
    raw["policy"]["idv"] = 450000.5
    report = validate.check_renewal_due(raw)
    text = report.summary() + " ".join(problem.message for problem in report.problems)
    assert "customer.mobile_e164" in text and "policy.idv" in text
    assert "0000000111" not in text and "450000.5" not in text


def test_not_opted_in_needs_no_consent_record():
    raw = _items()[6]
    assert raw["customer"]["whatsapp_opt_in"] is False
    assert "opt_in_at" not in raw["customer"]
    assert validate.check_renewal_due(raw).ok


def test_unknown_extra_fields_are_accepted_kept_and_listed():
    raw = _items()[2]
    report = validate.check_renewal_due(raw)
    assert report.ok
    assert report.extra_fields == [
        "branch_code",
        "customer.alternate_contact_ref",
        "policy.previous_insurer_ref",
        "vehicle.chassis_last4",
    ]
    record, report2 = validate.parse_renewal_due(raw)
    assert isinstance(record, RenewalDue)
    assert report2.extra_fields == report.extra_fields
    kept = record.to_record()
    assert kept["branch_code"] == "BR-SYN-01"
    assert kept["policy"]["previous_insurer_ref"] == "SYN-PREV-0003"
    assert kept["customer"]["alternate_contact_ref"] == "SYN-ALT-0003"


def test_parse_raises_a_contract_error_carrying_the_report():
    raw = copy.deepcopy(_items()[0])
    raw["policy"]["expiry_date"] = "2026-02-30"
    with pytest.raises(validate.ContractError) as caught:
        validate.parse_renewal_due(raw)
    assert any(problem.path == "policy.expiry_date" for problem in caught.value.report.problems)


def test_a_record_that_is_not_an_object_is_refused():
    for raw in (None, [], "V2-RNW-1", 7):
        assert not validate.check_renewal_due(raw).ok


def test_a_page_must_have_items_and_a_cursor():
    assert validate.check_page({"items": [], "next_cursor": None}).ok
    assert validate.check_page({"items": [], "next_cursor": "abc"}).ok
    assert not validate.check_page({"next_cursor": None}).ok
    assert not validate.check_page({"items": {}, "next_cursor": None}).ok
    assert not validate.check_page({"items": [], "next_cursor": 25}).ok
    assert validate.check_page({"items": [], "next_cursor": None, "total": 3}).extra_fields == ["total"]


# ------------------------------------------------------------------ OUT: StatusUpdate, RenewedPolicy, Ack


def test_the_two_outbound_samples_are_valid():
    assert validate.check_status_update(_load("status_update.json")).ok
    assert validate.check_renewed_policy(_load("renewed_policy.json")).ok


def test_payment_amount_must_be_whole_rupees():
    payload = _load("renewed_policy.json")
    payload["payment"]["amount"] = 21830.5
    report = validate.check_renewed_policy(payload)
    assert ("payment.amount", "not_whole_rupees") in {(p.path, p.code) for p in report.problems}


def test_every_premium_line_must_be_whole_rupees():
    for line in ("own_damage", "ncb_discount", "addons", "third_party", "net", "gst", "total"):
        payload = _load("renewed_policy.json")
        payload["new_policy"]["premium"][line] = "100"
        report = validate.check_renewed_policy(payload)
        assert (f"new_policy.premium.{line}", "not_whole_rupees") in {(p.path, p.code) for p in report.problems}


def test_outbound_dates_and_times_are_strict():
    payload = _load("renewed_policy.json")
    payload["new_policy"]["end_date"] = "12/12/2027"
    payload["payment"]["paid_at"] = "2026-11-25 10:51"
    found = {(p.path, p.code) for p in validate.check_renewed_policy(payload).problems}
    assert ("new_policy.end_date", "bad_date") in found
    assert ("payment.paid_at", "bad_datetime") in found

    status = _load("status_update.json")
    status["occurred_at"] = "2026-11-25T10:42:10"
    assert ("occurred_at", "bad_datetime") in {(p.path, p.code) for p in validate.check_status_update(status).problems}


def test_a_new_policy_must_end_after_it_starts():
    payload = _load("renewed_policy.json")
    payload["new_policy"]["end_date"] = "2026-12-01"
    assert ("new_policy.end_date", "order") in {(p.path, p.code) for p in validate.check_renewed_policy(payload).problems}


def test_status_event_and_key_are_required():
    status = _load("status_update.json")
    status["event"] = "teleported"
    del status["idempotency_key"]
    found = {(p.path, p.code) for p in validate.check_status_update(status).problems}
    assert ("event", "bad_value") in found
    assert ("idempotency_key", "missing") in found


def test_ack_shapes():
    assert validate.check_ack({"accepted": True, "v2_reference": "V2-ACK-1", "received_at": "2026-11-25T10:42:11+05:30"}).ok
    assert validate.check_ack({"accepted": False, "code": "DUPLICATE", "message": "seen"}).ok
    assert not validate.check_ack({"accepted": "yes"}).ok
    assert not validate.check_ack({"accepted": False, "code": "TEAPOT"}).ok
    assert validate.check_ack({"accepted": True, "trace": "x"}).extra_fields == ["trace"]


# ------------------------------------------------------------------ the field list behind the doc


def test_the_field_list_covers_every_contract_table():
    paths = {(kind, path) for kind, path, _spec in validate.assumed_fields()}
    for path in ("renewal_id", "policy.expiry_date", "policy.idv", "customer.whatsapp_opt_in", "customer.opt_in_at",
                 "customer.opt_in_source", "dealer.dealer_code", "dealer.workshop_cashless_insurers", "kyc.status"):
        assert ("RenewalDue", path) in paths, path
    for path in ("event", "occurred_at", "idempotency_key", "detail"):
        assert ("StatusUpdate", path) in paths, path
    for path in ("new_policy.premium.total", "payment.amount", "journey.engaged_tat_seconds", "documents.url_expires_at"):
        assert ("RenewedPolicy", path) in paths, path
    for path in ("accepted", "code", "v2_reference"):
        assert ("Ack", path) in paths, path


# ------------------------------------------------------------------ the bonus discount sign (settled: a positive amount taken off)


def test_a_negative_bonus_discount_is_refused_coming_in():
    """The product reads ncb_discount as an amount taken off (net = own_damage - ncb_discount + ...).
    A negative line would be read the wrong way round, so it is refused rather than misread."""
    raw = copy.deepcopy(_items()[0])
    raw["policy"]["premium_breakdown"]["ncb_discount"] = -1200
    found = {(p.path, p.code) for p in validate.check_renewal_due(raw).problems}
    assert ("policy.premium_breakdown.ncb_discount", "bad_value") in found


def test_a_negative_bonus_discount_never_leaves():
    payload = _load("renewed_policy.json")
    payload["new_policy"]["premium"]["ncb_discount"] = -3000
    found = {(p.path, p.code) for p in validate.check_renewed_policy(payload).problems}
    assert ("new_policy.premium.ncb_discount", "bad_value") in found


def test_a_trailing_newline_does_not_pass_a_shape_check():
    raw = copy.deepcopy(_items()[0])
    raw["customer"]["mobile_e164"] = raw["customer"]["mobile_e164"] + "\n"
    raw["policy"]["last_claim_month"] = "2026-05\n"
    found = {(p.path, p.code) for p in validate.check_renewal_due(raw).problems}
    assert ("customer.mobile_e164", "bad_value") in found
    assert ("policy.last_claim_month", "bad_value") in found


# ------------------------------------------------------------------ RR-68's qualified person (merged from main)


@pytest.mark.parametrize("block", [
    {"person_id": "POSP-DEMO-0001", "name": "Sample Person (sample POSP)", "role": "POSP"},
    {"person_id": 1234, "name": "", "role": "AGENT"},
    "POSP-DEMO-0001",
    ["POSP-DEMO-0001"],
    None,
])
def test_the_qualified_person_coming_in_never_stops_the_import(block):
    """RR-68: any shape is kept and judged at issue (fail closed there), so the strict check neither refuses
    nor lists it as an unknown field."""
    raw = copy.deepcopy(_items()[0])
    raw["qualified_person"] = block
    report = validate.check_renewal_due(raw)
    assert report.ok, report.problems
    assert not any(path.startswith("qualified_person") for path in report.extra_fields)
    record, _ = validate.parse_renewal_due(raw)
    assert "qualified_person" in record.to_record() or block is None


def test_a_renewed_policy_without_a_complete_qualified_person_never_leaves():
    payload = _load("renewed_policy.json")
    assert validate.check_renewed_policy(payload).ok
    del payload["qualified_person"]
    assert ("qualified_person", "missing") in {(p.path, p.code) for p in validate.check_renewed_policy(payload).problems}

    payload = _load("renewed_policy.json")
    payload["qualified_person"]["role"] = "AGENT"
    payload["qualified_person"]["name"] = " "
    found = {(p.path, p.code) for p in validate.check_renewed_policy(payload).problems}
    assert ("qualified_person.role", "bad_value") in found
    assert ("qualified_person.name", "missing") in found


# ------------------------------------------------------------------ gate findings: extras in every object


def test_an_unknown_premium_line_is_kept_and_listed_not_refused():
    """v2.0 may send a line we do not know (a cess, a personal-accident cover). The breakdown model has a fixed
    set of lines, so the unknown ones are kept beside it, under policy.premium_breakdown_extra, and listed
    under their own path."""
    raw = copy.deepcopy(_items()[0])
    raw["policy"]["premium_breakdown"]["cess_synthetic"] = 120
    raw["policy"]["premium_breakdown"]["pa_cover_synthetic"] = 375
    record, report = validate.parse_renewal_due(raw)
    assert report.extra_fields == ["policy.premium_breakdown.cess_synthetic", "policy.premium_breakdown.pa_cover_synthetic"]
    kept = record.to_record()
    assert kept["policy"]["premium_breakdown_extra"] == {"cess_synthetic": 120, "pa_cover_synthetic": 375}
    assert "cess_synthetic" not in kept["policy"]["premium_breakdown"]
    assert RenewalDue.model_validate(kept).policy.premium_breakdown.gst == raw["policy"]["premium_breakdown"]["gst"]
    assert raw["policy"]["premium_breakdown"]["cess_synthetic"] == 120  # the caller's record is not changed


def test_a_model_rule_failure_names_the_field_not_the_record(monkeypatch):
    from pydantic import BaseModel

    class Strict(BaseModel):
        renewal_id: int  # a rule the table does not have

    monkeypatch.setattr(validate, "RenewalDue", Strict)
    raw = copy.deepcopy(_items()[0])
    with pytest.raises(validate.ContractError) as caught:
        validate.parse_renewal_due(raw)
    problems = caught.value.report.problem_list()
    assert {"path": "renewal_id", "code": "bad_value"} in problems
    assert all(problem["path"] != "(record)" for problem in problems)
    assert raw["renewal_id"] not in caught.value.report.summary()


def test_extra_fields_inside_the_qualified_person_are_listed():
    raw = copy.deepcopy(_items()[0])
    raw["qualified_person"] = {"person_id": "POSP-DEMO-0001", "name": "Sample Person (sample POSP)", "role": "POSP",
                               "licence_no": "SYN-LIC-0001"}
    report = validate.check_renewal_due(raw)
    assert report.ok and report.extra_fields == ["qualified_person.licence_no"]
    record, _ = validate.parse_renewal_due(raw)
    assert record.to_record()["qualified_person"]["licence_no"] == "SYN-LIC-0001"


def test_a_qualified_person_of_another_shape_lists_nothing():
    raw = copy.deepcopy(_items()[0])
    raw["qualified_person"] = {"person_id": {"nested": 1}, "name": "x", "role": "POSP"}
    assert validate.check_renewal_due(raw).extra_fields == []
