"""RR-73: the pre-issue checks as pure rules (KYC on switch, NCB, PUC, break-in), on synthetic records.

Each rule has a pass, a fail and an unverifiable case, and the date rules are tested on their boundary days.
The clock is injected (``today=``); nothing here touches the database, the network or the model.
"""

from __future__ import annotations

import copy
import re
from datetime import date, timedelta
from typing import Any

import pytest

from app.policy import checks, checks_data

TODAY = date(2026, 11, 25)
PLANTED_ID = "ZZQPX9876K"  # an ID-shaped synthetic string; must never come back out of a check
PLANTED_ID_2 = "2345 0000 0011"


def record(**preissue: Any) -> dict[str, Any]:
    """A synthetic record (Rohan Mehta, HDFC ERGO, bonus 25%, ends in 30 days) with a ``preissue`` block."""
    expiry = TODAY + timedelta(days=30)
    base = {
        "renewal_id": "V2-RNW-000001",
        "policy": {
            "policy_number": "DEMO-HDFC_ERGO-2025-100101", "insurer_code": "HDFC_ERGO", "cover_type": "comprehensive",
            "start_date": (expiry - timedelta(days=364)).isoformat(), "expiry_date": expiry.isoformat(), "idv": 875000,
            "ncb_percent": 25, "addons": ["zero_dep"], "claims_in_term": 0, "last_claim_month": None, "financier": None,
        },
        "vehicle": {
            "registration_number": "DL3CAB1234", "make": "Tata", "model": "Nexon", "variant": "XZ+", "fuel": "Petrol",
            "cubic_capacity": 1199, "manufacture_year": 2022, "registration_date": "2023-01-10", "rto_code": "DL03",
        },
        "customer": {
            "customer_id": "V2-CUS-000001", "full_name": "Rohan Mehta", "mobile_e164": "+910000000101",
            "email": "rohan.mehta@example.com", "whatsapp_opt_in": True, "opt_in_at": "2023-01-10T11:00:00+05:30",
            "opt_in_source": "dealer sale form (sample)",
        },
        "dealer": {"dealer_code": "DLR-014", "dealer_name": "Demo Motors Dwarka (sample dealer)", "city": "Delhi"},
        "kyc": {"status": "on_record"},
    }
    if preissue:
        base["preissue"] = copy.deepcopy(preissue)
    return base


def all_good(**changes: Any) -> dict[str, Any]:
    """Every pre-issue field present and passing for a switch to SBI_GENERAL."""
    block = {
        "kyc": {"insurer_code": "SBI_GENERAL", "status": "verified", "method": "insurer_link"},
        "ncb": {"declaration": "no_claim", "verification": "match", "verified_percent": 25,
                "checked_on": (TODAY - timedelta(days=2)).isoformat()},
        "puc": {"valid_until": (TODAY + timedelta(days=90)).isoformat()},
    }
    for key, value in changes.items():
        if value is None:
            block.pop(key, None)
        else:
            block[key] = value
    return record(**block)


def lapsed(days: int, **preissue: Any) -> dict[str, Any]:
    rec = all_good(**preissue)
    rec["policy"]["expiry_date"] = (TODAY - timedelta(days=days)).isoformat()
    return rec


# ------------------------------------------------------------------ the flag


@pytest.mark.parametrize("value, on", [
    (None, False), ("", False), ("0", False), ("false", False), ("off", False), ("no", False), ("maybe", False),
    ("1", True), ("true", True), ("TRUE", True), ("on", True), ("yes", True), (" 1 ", True),
])
def test_the_flag_is_off_unless_set_on(value: str | None, on: bool) -> None:
    environ = {} if value is None else {checks.FLAG_ENV: value}
    assert checks.enabled(environ) is on


def test_the_flag_reads_the_process_environment_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(checks.FLAG_ENV, raising=False)
    assert checks.enabled() is False
    monkeypatch.setenv(checks.FLAG_ENV, "1")
    assert checks.enabled() is True


def test_the_flag_and_link_settings_are_environment_variable_names_only() -> None:
    assert checks.FLAG_ENV == "RENEWALS_PREISSUE_CHECKS"
    for name in (checks.FLAG_ENV, checks.KYC_LINK_BASE_ENV, checks.INSPECTION_LINK_BASE_ENV):
        assert re.fullmatch(r"RENEWALS_[A-Z_]+", name)


def test_the_thresholds_are_fake_placeholders_marked_to_confirm() -> None:
    source = checks_data.__file__
    text = open(source, encoding="utf-8").read()
    for name in ("BREAK_IN_THRESHOLD_DAYS", "PUC_MIN_DAYS_VALID", "NCB_CHECK_MAX_AGE_DAYS"):
        assert isinstance(getattr(checks_data, name), int)
        line = next(item for item in text.splitlines() if item.startswith(f"{name} ="))
        assert "FAKE placeholder" in line and "to confirm with the insurer" in line, line


def test_the_default_links_are_local_stubs_on_the_allowed_ports() -> None:
    for base in (checks_data.DEFAULT_KYC_LINK_BASE, checks_data.DEFAULT_INSPECTION_LINK_BASE):
        match = re.fullmatch(r"http://127\.0\.0\.1:(\d+)/stub/[a-z_/-]+", base)
        assert match and 4650 <= int(match.group(1)) <= 4699, base


# ------------------------------------------------------------------ KYC on switch


def test_kyc_is_not_needed_when_the_owner_stays_with_the_insurer() -> None:
    result = checks.check_kyc(record(), "HDFC_ERGO")
    assert result.outcome == checks.PASS and result.ok


def test_kyc_on_a_switch_passes_when_the_new_insurer_has_verified_it() -> None:
    result = checks.check_kyc(all_good(), "SBI_GENERAL")
    assert result.outcome == checks.PASS


@pytest.mark.parametrize("method", ["ckyc", "insurer_link"])
def test_kyc_by_ckyc_or_the_insurer_link_both_pass(method: str) -> None:
    rec = all_good(kyc={"insurer_code": "SBI_GENERAL", "status": "verified", "method": method})
    assert checks.check_kyc(rec, "SBI_GENERAL").outcome == checks.PASS


def test_kyc_on_a_switch_fails_when_the_insurer_rejected_it() -> None:
    rec = all_good(kyc={"insurer_code": "SBI_GENERAL", "status": "failed"})
    result = checks.check_kyc(rec, "SBI_GENERAL")
    assert result.outcome == checks.FAIL and not result.ok


@pytest.mark.parametrize("kyc", [
    None,                                                      # nothing on the record
    {"insurer_code": "SBI_GENERAL", "status": "pending"},      # link sent, not done
    {"insurer_code": "SBI_GENERAL"},                           # no status
    {"insurer_code": "SBI_GENERAL", "status": "something"},    # a value we do not know
    {"insurer_code": "ICICI_LOMBARD", "status": "verified"},   # verified for another insurer
    {"status": "verified"},                                    # verified, but for which insurer?
    "verified",                                                # the wrong shape
])
def test_kyc_on_a_switch_cannot_be_verified_and_needs_the_insurer_link(kyc: Any) -> None:
    rec = all_good(kyc=kyc)
    result = checks.check_kyc(rec, "SBI_GENERAL")
    assert result.outcome == checks.UNVERIFIABLE and not result.ok
    assert result.link == "kyc"


def test_ckyc_on_record_alone_is_not_enough_for_a_switch() -> None:
    """The old insurer's 'KYC on record' does not carry to a new insurer: its own KYC link is needed."""
    rec = all_good(kyc=None)
    rec["kyc"] = {"status": "on_record"}
    assert checks.check_kyc(rec, "SBI_GENERAL").outcome == checks.UNVERIFIABLE


def test_kyc_marked_needed_on_the_record_is_checked_even_without_a_switch() -> None:
    rec = record()
    rec["kyc"] = {"status": "needed"}
    assert checks.check_kyc(rec, "HDFC_ERGO").outcome == checks.UNVERIFIABLE
    rec["preissue"] = {"kyc": {"insurer_code": "HDFC_ERGO", "status": "verified"}}
    assert checks.check_kyc(rec, "HDFC_ERGO").outcome == checks.PASS


def test_no_id_number_on_the_record_ever_comes_back_out_of_a_check() -> None:
    rec = all_good(kyc={"insurer_code": "SBI_GENERAL", "status": "failed", "document_number": PLANTED_ID,
                        "id_number": PLANTED_ID_2})
    rec["kyc"]["id_number"] = PLANTED_ID
    rec["kyc"]["pan"] = PLANTED_ID
    for chosen in ("SBI_GENERAL", "HDFC_ERGO"):
        for result in checks.run_all(rec, chosen, today=TODAY):
            text = repr(result) + result.reason
            assert PLANTED_ID not in text and PLANTED_ID_2 not in text


# ------------------------------------------------------------------ NCB


def test_ncb_passes_with_a_no_claim_declaration_and_a_matching_verification() -> None:
    assert checks.check_ncb(all_good(), today=TODAY).outcome == checks.PASS


def test_ncb_is_not_checked_when_no_bonus_is_carried() -> None:
    rec = all_good(ncb=None)
    rec["policy"]["ncb_percent"] = 0  # 0% on record, claim-free: the renewal earns its first step, so it IS checked
    assert checks.check_ncb(rec, today=TODAY).outcome == checks.UNVERIFIABLE  # (gate finding 1)
    rec = all_good(ncb=None)
    rec["policy"]["claims_in_term"] = 1  # a claim resets the bonus: nothing to verify
    assert checks.check_ncb(rec, today=TODAY).outcome == checks.PASS


@pytest.mark.parametrize("ncb", [
    {"declaration": "claim_made", "verification": "match", "verified_percent": 25, "checked_on": "2026-11-23"},
    {"declaration": "no_claim", "verification": "mismatch", "verified_percent": 25, "checked_on": "2026-11-23"},
    {"declaration": "no_claim", "verification": "match", "verified_percent": 20, "checked_on": "2026-11-23"},
])
def test_ncb_fails_on_a_mismatch(ncb: dict[str, Any]) -> None:
    result = checks.check_ncb(all_good(ncb=ncb), today=TODAY)
    assert result.outcome == checks.FAIL


@pytest.mark.parametrize("ncb", [
    None,
    {"verification": "match", "verified_percent": 25, "checked_on": "2026-11-23"},                 # no declaration
    {"declaration": "no_claim", "verified_percent": 25, "checked_on": "2026-11-23"},               # no result
    {"declaration": "no_claim", "verification": "pending", "verified_percent": 25, "checked_on": "2026-11-23"},
    {"declaration": "no_claim", "verification": "match", "checked_on": "2026-11-23"},              # no percent
    {"declaration": "no_claim", "verification": "match", "verified_percent": 25},                  # no date
    {"declaration": "no_claim", "verification": "match", "verified_percent": 25, "checked_on": "soon"},
    {"declaration": "maybe", "verification": "match", "verified_percent": 25, "checked_on": "2026-11-23"},
    {"declaration": "no_claim", "verification": "match", "verified_percent": "25", "checked_on": "2026-11-23"},
    {"declaration": "no_claim", "verification": "match", "verified_percent": 25, "checked_on": "2026-11-26"},  # future
])
def test_ncb_missing_or_unclear_cannot_be_verified(ncb: Any) -> None:
    assert checks.check_ncb(all_good(ncb=ncb), today=TODAY).outcome == checks.UNVERIFIABLE


def test_ncb_verification_age_boundary() -> None:
    limit = checks_data.NCB_CHECK_MAX_AGE_DAYS
    fresh = {"declaration": "no_claim", "verification": "match", "verified_percent": 25,
             "checked_on": (TODAY - timedelta(days=limit)).isoformat()}
    stale = dict(fresh, checked_on=(TODAY - timedelta(days=limit + 1)).isoformat())
    today = dict(fresh, checked_on=TODAY.isoformat())
    assert checks.check_ncb(all_good(ncb=fresh), today=TODAY).outcome == checks.PASS
    assert checks.check_ncb(all_good(ncb=today), today=TODAY).outcome == checks.PASS
    assert checks.check_ncb(all_good(ncb=stale), today=TODAY).outcome == checks.UNVERIFIABLE


# ------------------------------------------------------------------ PUC


def test_puc_passes_with_a_valid_certificate_date() -> None:
    assert checks.check_puc(all_good(), today=TODAY).outcome == checks.PASS


def test_puc_boundary_valid_on_its_last_day_expired_the_day_after() -> None:
    last_day = TODAY + timedelta(days=checks_data.PUC_MIN_DAYS_VALID)
    on_last_day = all_good(puc={"valid_until": last_day.isoformat()})
    day_before = all_good(puc={"valid_until": (last_day - timedelta(days=1)).isoformat()})
    assert checks.check_puc(on_last_day, today=TODAY).outcome == checks.PASS
    assert checks.check_puc(day_before, today=TODAY).outcome == checks.FAIL


def test_puc_expired_fails() -> None:
    rec = all_good(puc={"valid_until": "2025-01-31"})
    result = checks.check_puc(rec, today=TODAY)
    assert result.outcome == checks.FAIL and "ran out" in result.reason


@pytest.mark.parametrize("puc", [None, {}, {"valid_until": None}, {"valid_until": "31/01/2027"}, "2027-01-31"])
def test_puc_missing_or_unreadable_cannot_be_verified(puc: Any) -> None:
    assert checks.check_puc(all_good(puc=puc), today=TODAY).outcome == checks.UNVERIFIABLE


def test_an_electric_car_needs_no_puc() -> None:
    rec = all_good(puc=None)
    rec["vehicle"]["fuel"] = "Electric"
    assert checks.check_puc(rec, today=TODAY).outcome == checks.PASS


# ------------------------------------------------------------------ break-in


def test_a_running_policy_needs_no_inspection() -> None:
    assert checks.check_break_in(all_good(), today=TODAY).outcome == checks.PASS


def test_break_in_threshold_boundary() -> None:
    limit = checks_data.BREAK_IN_THRESHOLD_DAYS
    at_limit = checks.check_break_in(lapsed(limit), today=TODAY)
    beyond = checks.check_break_in(lapsed(limit + 1), today=TODAY)
    assert at_limit.outcome == checks.PASS
    assert beyond.outcome == checks.UNVERIFIABLE and beyond.link == "inspection"


def test_break_in_passes_once_the_self_inspection_is_approved() -> None:
    rec = lapsed(checks_data.BREAK_IN_THRESHOLD_DAYS + 5, inspection={"status": "approved"})
    assert checks.check_break_in(rec, today=TODAY).outcome == checks.PASS


def test_break_in_fails_when_the_inspection_was_rejected() -> None:
    rec = lapsed(checks_data.BREAK_IN_THRESHOLD_DAYS + 5, inspection={"status": "rejected"})
    result = checks.check_break_in(rec, today=TODAY)
    assert result.outcome == checks.FAIL and result.link is None


@pytest.mark.parametrize("inspection", [None, {"status": "pending"}, {"status": "odd"}, "approved"])
def test_break_in_pending_or_missing_inspection_needs_the_link(inspection: Any) -> None:
    rec = lapsed(checks_data.BREAK_IN_THRESHOLD_DAYS + 1, inspection=inspection)
    result = checks.check_break_in(rec, today=TODAY)
    assert result.outcome == checks.UNVERIFIABLE and result.link == "inspection"


# ------------------------------------------------------------------ all together


def test_run_all_checks_in_a_fixed_order_and_passes_a_complete_record() -> None:
    results = checks.run_all(all_good(), "SBI_GENERAL", today=TODAY)
    assert [item.check for item in results] == ["break_in", "kyc", "ncb", "puc"]
    assert all(item.ok for item in results)
    assert checks.first_blocker(results) is None


def test_the_first_blocker_is_the_first_check_that_does_not_pass() -> None:
    rec = all_good(kyc=None, puc={"valid_until": "2020-01-01"})
    blocker = checks.first_blocker(checks.run_all(rec, "SBI_GENERAL", today=TODAY))
    assert blocker is not None and blocker.check == "kyc"


def test_a_check_a_person_cleared_passes() -> None:
    rec = all_good(kyc=None, puc=None)
    results = checks.run_all(rec, "SBI_GENERAL", today=TODAY, cleared={"kyc": "SBI_GENERAL", "puc": None})
    assert all(item.ok for item in results)
    assert {item.check: item.outcome for item in results}["kyc"] == checks.CLEARED


def test_a_kyc_clearance_holds_only_for_the_insurer_it_was_given_for() -> None:
    rec = all_good(kyc=None)
    results = checks.run_all(rec, "TATA_AIG", today=TODAY, cleared={"kyc": "SBI_GENERAL"})
    assert checks.first_blocker(results).check == "kyc"


def test_the_clock_is_injected_and_defaults_to_the_product_clock() -> None:
    from app import clock

    rec = all_good(puc={"valid_until": "2026-11-25"})
    with clock.fixed("2026-11-25T10:00:00+05:30"):
        assert checks.check_puc(rec).outcome == checks.PASS
    with clock.fixed("2026-11-26T10:00:00+05:30"):
        assert checks.check_puc(rec).outcome == checks.FAIL
    assert checks.check_puc(rec, today=date(2026, 11, 26)).outcome == checks.FAIL


def test_the_rules_never_change_the_record() -> None:
    rec = all_good(kyc=None)
    before = copy.deepcopy(rec)
    checks.run_all(rec, "SBI_GENERAL", today=TODAY)
    assert rec == before


# ------------------------------------------------------------------ the wording


def test_every_reason_is_plain_and_short() -> None:
    cases = [
        checks.check_kyc(all_good(kyc=None), "SBI_GENERAL"),
        checks.check_kyc(all_good(kyc={"insurer_code": "SBI_GENERAL", "status": "failed"}), "SBI_GENERAL"),
        checks.check_ncb(all_good(ncb=None), today=TODAY),
        checks.check_ncb(all_good(ncb={"declaration": "claim_made", "verification": "match", "verified_percent": 25,
                                       "checked_on": "2026-11-23"}), today=TODAY),
        checks.check_puc(all_good(puc=None), today=TODAY),
        checks.check_puc(all_good(puc={"valid_until": "2020-01-01"}), today=TODAY),
        checks.check_break_in(lapsed(30), today=TODAY),
    ]
    for result in cases:
        assert 0 < len(result.reason) <= 160, result.reason
        assert "_" not in result.reason, result.reason  # no field names or codes


@pytest.mark.parametrize("lang", ["en", "hinglish"])
def test_the_owner_wording_never_asks_for_an_id_number(lang: str) -> None:
    asks = re.compile(r"\b(send|share|type|tell|enter|give|bhej|batao|likh)\w*\b[^.]{0,40}\b(pan|aadhaar|aadhar|id|number|document)",
                      re.IGNORECASE)
    for key, texts in checks_data.OWNER_TEXT.items():
        text = texts.get(lang, texts["en"])
        assert not asks.search(text.replace("do not send", "").replace("mat bhejiye", "").replace("Never send", "")), key
        assert "{" not in text.replace("{insurer}", "").replace("{partner}", "").replace("{percent}", "") \
            .replace("{registration}", "").replace("{days}", ""), key


def test_the_kyc_wording_tells_the_owner_not_to_send_id_numbers_in_chat() -> None:
    assert "do not send" in checks_data.OWNER_TEXT["kyc_link"]["en"].lower()
    assert "mat bhejiye" in checks_data.OWNER_TEXT["kyc_link"]["hinglish"].lower()


def test_links_carry_no_personal_details_and_are_labelled_simulated() -> None:
    url = checks.link_for("kyc", 7, "SBI_GENERAL", environ={})
    assert re.fullmatch(re.escape(checks_data.DEFAULT_KYC_LINK_BASE) + r"/sbi-general/[0-9a-f]{16}", url), url
    assert checks.link_for("kyc", 7, "SBI_GENERAL", environ={}) == url  # deterministic
    assert checks.link_for("kyc", 8, "SBI_GENERAL", environ={}) != url
    other = checks.link_for("inspection", 7, "HDFC_ERGO", environ={checks.INSPECTION_LINK_BASE_ENV: "http://127.0.0.1:4651/x/"})
    assert other.startswith("http://127.0.0.1:4651/x/") and "//" not in other.split("://", 1)[1]
    assert "simulated" in checks_data.OWNER_TEXT["kyc_link"]["en"]
    assert "simulated" in checks_data.OWNER_TEXT["inspection_link"]["en"]
