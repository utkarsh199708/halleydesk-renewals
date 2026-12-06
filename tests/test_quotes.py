"""Quote, rules and price-hold tests (RR-03). No key, no network; the clock is fixed at 25 Nov 2026."""

from __future__ import annotations

import hashlib
from datetime import date, timedelta

import pytest

from app import clock
from app.models import PremiumBreakdown
from app.quotes import catalog, pricing, rules, store

TODAY = date(2026, 11, 25)

# The ten premiums (rupees including GST) on 25 Nov 2026, in panel-file order.
ROHAN_TOTALS = {
    "BAJAJ_ALLIANZ": 15102, "HDFC_ERGO": 15508, "ICICI_LOMBARD": 15995, "TATA_AIG": 15642, "SBI_GENERAL": 14948,
    "DIGIT_GENERAL": 16481, "ROYAL_SUNDARAM": 15795, "CHOLA_MS": 15411, "NEW_INDIA": 15256, "IFFCO_TOKIO": 15719,
}
ANANYA_TOTALS = {
    "BAJAJ_ALLIANZ": 32328, "HDFC_ERGO": 33315, "ICICI_LOMBARD": 34501, "TATA_AIG": 33642, "SBI_GENERAL": 31953,
    "DIGIT_GENERAL": 35686, "ROYAL_SUNDARAM": 34017, "CHOLA_MS": 33079, "NEW_INDIA": 32704, "IFFCO_TOKIO": 33829,
}


@pytest.fixture
def ananya(renewal_record):
    """Ananya Deshpande: Tata Harrier 2021 diesel, ICICI Lombard, one claim, bonus 20%, ends in 5 days."""
    return renewal_record(
        renewal_id="V2-RNW-000002",
        policy={"insurer_code": "ICICI_LOMBARD", "idv": 1000000, "ncb_percent": 20, "claims_in_term": 1,
                "start_date": "2025-12-01", "expiry_date": "2026-11-30", "last_claim_month": "2026-03"},
        vehicle={"registration_number": "MH12AB1234", "model": "Harrier", "variant": "XZ+", "fuel": "Diesel",
                 "cubic_capacity": 1956, "manufacture_year": 2021, "ex_showroom_price": 2000000, "rto_code": "MH12"},
        customer={"full_name": "Ananya Deshpande", "mobile_e164": "+910000000102", "email": "ananya.deshpande@example.com"},
        dealer={"dealer_code": "DLR-027", "dealer_name": "Demo Motors Baner (sample dealer)", "city": "Pune"},
    )


@pytest.fixture
def defender(renewal_record):
    """Arjun Desai: Land Rover Defender 2024, insured value above two insurers' limit."""
    return renewal_record(
        renewal_id="V2-RNW-000004",
        policy={"insurer_code": "ICICI_LOMBARD", "idv": 11475000, "ncb_percent": 20,
                "addons": ["zero_dep", "roadside_assistance", "engine_protect"]},
        vehicle={"make": "Land Rover", "model": "Defender", "variant": "110 X-Dynamic HSE", "fuel": "Diesel",
                 "cubic_capacity": 2997, "manufacture_year": 2024, "ex_showroom_price": 13500000},
        dealer={"dealer_code": "DLR-L03", "brand_tier": "luxury"},
    )


def check_adds_up(breakdown: PremiumBreakdown) -> None:
    net = breakdown.own_damage - breakdown.ncb_discount + breakdown.addons + breakdown.third_party
    assert net == breakdown.net
    assert breakdown.net + breakdown.gst == breakdown.total
    assert breakdown.addons == sum(breakdown.addon_lines.values())


# ---------------------------------------------------------------- catalog


def test_panel_has_ten_insurers_and_no_excluded_one():
    codes = catalog.insurer_codes()
    assert len(codes) == 10 and len(set(codes)) == 10
    # The excluded insurer is matched by digest so its name never appears in the repository.
    excluded = "0fb7124a0f14c68a22b8a801ce8cf21e40860174173c2eb474c1ce72eb20f2c0"  # as in test_hygiene.py
    words = " ".join(codes + [i["name"] for i in catalog.insurers()]).lower().replace("_", " ").split()
    assert excluded not in {hashlib.sha256(word.encode("utf-8")).hexdigest() for word in words}


def test_alias_matcher_finds_insurers_in_free_text():
    assert catalog.insurer_by_alias("show me Tata AIG please") == "TATA_AIG"
    assert catalog.insurer_by_alias("what about hdfc?") == "HDFC_ERGO"
    assert catalog.insurer_by_alias("New India Assurance") == "NEW_INDIA"
    assert catalog.insurer_by_alias("go digit") == "DIGIT_GENERAL"
    assert catalog.insurer_by_alias("which one is cheapest") is None
    assert catalog.insurer_by_alias("") is None


def test_tables_and_catalogue():
    assert catalog.third_party_premium(999) == 2094
    assert catalog.third_party_premium(1199) == 3416
    assert catalog.third_party_premium(1500) == 3416
    assert catalog.third_party_premium(1956) == 7897
    assert catalog.third_party_premium(0, electric=True) == 2904
    assert catalog.depreciation(4) == 0.40 and catalog.depreciation(12) == 0.75
    assert catalog.vehicle_price("Land Rover", "Defender") == 13500000
    assert catalog.vehicle_price("Tata", "Unknown") is None


# ---------------------------------------------------------------- rules


def test_next_ncb_steps_and_resets():
    assert rules.next_ncb(25, 0, 0, 90) == 35
    assert [rules.next_ncb(n, 0, 0, 90) for n in (0, 20, 25, 35, 45, 50)] == [20, 25, 35, 45, 50, 50]
    assert rules.next_ncb(35, 1, 0, 90) == 0  # a claim in the term
    assert rules.next_ncb(35, 0, 91, 90) == 0  # lapsed past the grace period
    assert rules.next_ncb(35, 0, 90, 90) == 45  # exactly on the last day of grace keeps the bonus
    assert rules.next_ncb(20, 2, 0, 90) == 0


def test_next_ncb_uses_the_grace_setting_by_default(monkeypatch):
    assert rules.next_ncb(25, 0, 60) == 35
    monkeypatch.setenv("RENEWALS_NCB_GRACE_DAYS", "30")
    assert rules.next_ncb(25, 0, 60) == 0


def test_lapse_and_period(renewal_record):
    live = renewal_record(policy={"expiry_date": "2026-12-25"})
    assert not rules.is_lapsed(live, TODAY)
    assert rules.policy_period(live, TODAY) == (date(2026, 12, 26), date(2027, 12, 25))
    on_expiry_day = renewal_record(policy={"expiry_date": "2026-11-25"})
    assert not rules.is_lapsed(on_expiry_day, TODAY)
    assert rules.policy_period(on_expiry_day, TODAY)[0] == date(2026, 11, 26)
    lapsed = renewal_record(policy={"expiry_date": "2026-11-13"})
    assert rules.is_lapsed(lapsed, TODAY)
    assert rules.policy_period(lapsed, TODAY) == (TODAY, date(2027, 11, 24))  # never backdated
    leap = renewal_record(policy={"expiry_date": "2027-02-27"})
    assert rules.policy_period(leap, TODAY) == (date(2027, 2, 28), date(2028, 2, 27))


def test_renewal_ncb_from_the_record(renewal_record):
    assert rules.renewal_ncb(renewal_record(), TODAY) == 35
    assert rules.renewal_ncb(renewal_record(policy={"claims_in_term": 1, "ncb_percent": 20}), TODAY) == 0
    long_lapse = renewal_record(policy={"expiry_date": (TODAY - timedelta(days=100)).isoformat()})
    assert rules.renewal_ncb(long_lapse, TODAY) == 0
    short_lapse = renewal_record(policy={"expiry_date": (TODAY - timedelta(days=12)).isoformat()})
    assert rules.renewal_ncb(short_lapse, TODAY) == 35


def test_renewal_idv_follows_age(renewal_record):
    assert rules.renewal_idv(renewal_record(), TODAY) == 750000  # 12.5 lakh, four years old, 40% less
    no_price = renewal_record(vehicle={"ex_showroom_price": None})
    assert rules.renewal_idv(no_price, TODAY) == 750000  # from the vehicle catalogue
    unknown = renewal_record(vehicle={"ex_showroom_price": None, "model": "Mystery"})
    assert rules.renewal_idv(unknown, TODAY) == 875000  # keeps the expiring value


# ---------------------------------------------------------------- pricing


@pytest.mark.parametrize("which, expected", [("rohan", ROHAN_TOTALS), ("ananya", ANANYA_TOTALS)])
def test_fixed_figures_are_the_same_on_every_run(which, expected, renewal_record, ananya):
    record = renewal_record() if which == "rohan" else ananya
    first = pricing.price_renewal(record, today=TODAY)
    again = pricing.price_renewal(record, today=TODAY)
    assert {q.insurer_code: q.premium.total for q in first.quotes} == expected
    assert [q.premium.model_dump() for q in first.quotes] == [q.premium.model_dump() for q in again.quotes]
    assert len(first.quotes) == 10 and first.unanswered == []
    for quote in first.quotes:
        check_adds_up(quote.premium)


def test_rohan_breakdown_line_by_line(renewal_record):
    quote_set = pricing.price_renewal(renewal_record(), today=TODAY)
    assert (quote_set.idv, quote_set.ncb_percent) == (750000, 35)
    assert (quote_set.period_start, quote_set.period_end) == (date(2026, 12, 26), date(2027, 12, 25))
    bajaj = next(q for q in quote_set.quotes if q.insurer_code == "BAJAJ_ALLIANZ")
    # 750,000 x 1.34% x factor 1.0 = 10,050; bonus 35% = 3,518; zero_dep 2,250 + roadside 600; third party 3,416.
    assert bajaj.premium.model_dump(exclude={"generated"}) == {
        "own_damage": 10050, "ncb_discount": 3518, "addons": 2850, "third_party": 3416, "net": 12798, "gst": 2304,
        "total": 15102, "addon_lines": {"zero_dep": 2250, "roadside_assistance": 600},
    }
    hdfc = next(q for q in quote_set.quotes if q.insurer_code == "HDFC_ERGO")
    assert hdfc.is_current_insurer and hdfc.premium.own_damage == 10579  # 10,050 x price factor 1.0526


def test_claim_in_term_prices_without_bonus(ananya):
    quote_set = pricing.price_renewal(ananya, today=TODAY)
    assert quote_set.ncb_percent == 0
    assert all(q.premium.ncb_discount == 0 for q in quote_set.quotes)


def test_all_quotes_in_a_set_are_like_for_like(renewal_record):
    quote_set = pricing.price_renewal(renewal_record(), today=TODAY)
    assert len({q.idv for q in quote_set.quotes}) == 1
    assert len({q.cover_type for q in quote_set.quotes}) == 1
    assert len({tuple(q.addons) for q in quote_set.quotes}) == 1
    assert len({q.ncb_percent for q in quote_set.quotes}) == 1
    assert quote_set.quotes[0].idv == quote_set.idv and quote_set.quotes[0].addons == quote_set.addons
    assert all(q.quote_id == "" for q in quote_set.quotes)  # ids are given when a set is stored


def test_land_rover_defender_has_eight_answers_and_two_unanswered(defender):
    quote_set = pricing.price_renewal(defender, today=TODAY)
    assert len(quote_set.quotes) == 8
    assert sorted(quote_set.unanswered) == ["DIGIT_GENERAL", "IFFCO_TOKIO"]
    assert quote_set.idv == 10800000
    assert all(q.insurer_code not in quote_set.unanswered for q in quote_set.quotes)


def test_cover_types(renewal_record):
    record = renewal_record()
    comp = pricing.price_renewal(record, today=TODAY, cover_type="comprehensive").quotes[0].premium
    own = pricing.price_renewal(record, today=TODAY, cover_type="own_damage")
    third = pricing.price_renewal(record, today=TODAY, cover_type="third_party")
    assert own.quotes[0].premium.third_party == 0 and own.quotes[0].premium.own_damage == comp.own_damage
    assert third.addons == [] and third.ncb_percent == 0
    tp = third.quotes[0].premium
    assert (tp.own_damage, tp.ncb_discount, tp.addons) == (0, 0, 0)
    assert tp.third_party == 3416 and tp.total == tp.net + tp.gst
    for quote_set in (own, third):
        for quote in quote_set.quotes:
            check_adds_up(quote.premium)


def test_third_party_is_priced_even_above_an_insurers_value_limit(defender):
    third = pricing.price_renewal(defender, today=TODAY, cover_type="third_party")
    assert len(third.quotes) == 10 and third.unanswered == []


def test_unknown_add_on_is_refused(renewal_record):
    with pytest.raises(ValueError):
        pricing.price_renewal(renewal_record(), today=TODAY, addons=["gold_plating"])


def test_removing_zero_dep_lowers_every_premium_by_its_line_plus_gst(renewal_record):
    record = renewal_record()
    with_zd = pricing.price_renewal(record, today=TODAY)
    without = pricing.price_renewal(record, today=TODAY, addons=["roadside_assistance"])
    assert without.addons == ["roadside_assistance"]
    for before, after in zip(with_zd.quotes, without.quotes):
        assert after.premium.total < before.premium.total
    current = next(q for q in with_zd.quotes if q.is_current_insurer)
    current_without = next(q for q in without.quotes if q.is_current_insurer)
    line = current.premium.addon_lines["zero_dep"]
    assert current.premium.total - current_without.premium.total == line + round(line * 0.18)
    assert current.premium.gst - current_without.premium.gst == round(line * 0.18)


def test_previous_term_is_generated_and_adds_up(renewal_record):
    breakdown = pricing.price_previous_term(renewal_record())
    assert breakdown.generated is True
    check_adds_up(breakdown)
    # Last year: insured value 875,000, bonus 25%, car aged 3 on the policy's start date.
    assert breakdown.ncb_discount == round(breakdown.own_damage * 0.25)
    assert breakdown.total == 18729


def test_previous_term_needs_a_panel_insurer(renewal_record):
    with pytest.raises(ValueError):
        pricing.price_previous_term(renewal_record(policy={"insurer_code": "NOT_ON_PANEL"}))


def test_record_may_be_a_model_or_a_dict(renewal_record):
    from app.models import RenewalDue

    record = renewal_record()
    a = pricing.price_renewal(record, today=TODAY)
    b = pricing.price_renewal(RenewalDue.model_validate(record), today=TODAY)
    assert a.model_dump() == b.model_dump()


def test_service_figures_carry_labels(renewal_record, monkeypatch):
    quote = pricing.price_renewal(renewal_record(), today=TODAY).quotes[0]
    assert quote.claims_paid.label == "sample figure" and quote.garages.label == "sample figure"
    rows = tuple({**row, "claims_paid": {"value": 98.5, "source": "IRDAI annual report", "as_of": "2025-03-31"}}
                 for row in catalog.insurers())
    monkeypatch.setattr(catalog, "_panel", lambda: rows)
    sourced = pricing.price_renewal(renewal_record(), today=TODAY).quotes[0]
    assert sourced.claims_paid.label == "Source: IRDAI annual report, 2025"


# ---------------------------------------------------------------- store


def test_quote_set_is_stored_with_ids_and_held(conn, make_renewal):
    renewal = make_renewal()
    first = store.current_quote_set(conn, renewal["id"])
    assert first.id and first.renewal_id == renewal["id"]
    assert first.quotes[0].quote_id == f"q-{first.id}-BAJAJ_ALLIANZ"
    assert first.valid_until == clock.now() + timedelta(hours=168)
    again = store.current_quote_set(conn, renewal["id"])
    assert again.id == first.id
    assert [q.model_dump() for q in again.quotes] == [q.model_dump() for q in first.quotes]
    assert conn.execute("SELECT COUNT(*) FROM quote_sets").fetchone()[0] == 1


def test_a_new_row_after_the_hold_expires(conn, make_renewal):
    renewal = make_renewal()
    first = store.current_quote_set(conn, renewal["id"])
    clock.set_fixed(first.valid_until - timedelta(minutes=1))
    assert store.current_quote_set(conn, renewal["id"]).id == first.id
    clock.set_fixed(first.valid_until)
    second = store.current_quote_set(conn, renewal["id"])
    assert second.id != first.id
    assert conn.execute("SELECT COUNT(*) FROM quote_sets").fetchone()[0] == 2


def test_hold_length_follows_the_setting(conn, make_renewal, monkeypatch):
    monkeypatch.setenv("RENEWALS_QUOTE_VALID_HOURS", "24")
    stored = store.current_quote_set(conn, make_renewal()["id"])
    assert stored.valid_until == clock.now() + timedelta(hours=24)


def test_different_inputs_get_their_own_set(conn, make_renewal):
    renewal = make_renewal()
    base = store.current_quote_set(conn, renewal["id"])
    plain = store.current_quote_set(conn, renewal["id"], addons=["roadside_assistance"])
    assert plain.id != base.id and plain.addons == ["roadside_assistance"]
    assert store.current_quote_set(conn, renewal["id"], addons=["roadside_assistance"]).id == plain.id
    # Naming the policy's own add-ons (in any order) is the same set as naming none.
    assert store.current_quote_set(conn, renewal["id"], addons=["roadside_assistance", "zero_dep"]).id == base.id
    assert store.current_quote_set(conn, renewal["id"], cover_type="third_party").id not in (base.id, plain.id)


def test_stored_set_reads_back_whole(conn, make_renewal):
    renewal = make_renewal()
    first = store.current_quote_set(conn, renewal["id"])
    loaded = store.get_quote_set(conn, first.id)
    assert loaded.idv == first.idv and loaded.period_start == first.period_start and loaded.unanswered == first.unanswered
    quote = store.get_quote(conn, f"q-{first.id}-SBI_GENERAL")
    assert quote.premium.total == ROHAN_TOTALS["SBI_GENERAL"]
    assert store.get_quote(conn, "q-999-SBI_GENERAL") is None and store.get_quote(conn, "nonsense") is None


def test_store_does_not_commit(conn, make_renewal):
    renewal = make_renewal()
    conn.execute("BEGIN")
    store.current_quote_set(conn, renewal["id"])
    conn.execute("ROLLBACK")
    assert conn.execute("SELECT COUNT(*) FROM quote_sets").fetchone()[0] == 0


def test_unknown_renewal_is_an_error(conn):
    with pytest.raises(LookupError):
        store.current_quote_set(conn, 12345)
