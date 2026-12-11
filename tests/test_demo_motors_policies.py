"""RR-160: the read-only "Demo Motors policies" list, joined to the cast renewals.

The file app/data/demo_motors_policies.json is a copy of the five Ria Renewals policies of the shared
Demo Motors dataset (halleydesk-platform docs/demo-motors/dataset.json). These tests check the copy
against this app's own feed, so it cannot drift from what the app shows.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta

import pytest

from app import clock, db, seed
from app.quotes import pricing
from app.policy import demo_motors
from app.tenancy import DATA_DIR, tenant_scope

COPY = json.loads((DATA_DIR / "demo_motors_policies.json").read_text(encoding="utf-8"))
FEED = {row["policy"]["policy_number"]: row for row in json.loads((DATA_DIR / "v2_renewals_due.json").read_text(encoding="utf-8"))["items"]}
IDS = ["DM01", "DM02", "DM03", "DM04", "DM05"]
FULL_PHONE_PREFIX = "+9100"


def _load(conn):
    return {item["id"]: item for item in demo_motors.load(conn, "demo")}


def test_the_copy_has_the_five_renewals_policies():
    assert [item["id"] for item in COPY["items"]] == IDS
    assert COPY["dataset_version"]
    assert FULL_PHONE_PREFIX not in json.dumps(COPY)  # no full number anywhere


def test_loads_for_demo_and_is_absent_for_other_tenants(conn):
    assert [item["id"] for item in demo_motors.load(conn, "demo")] == IDS
    assert demo_motors.load(conn, "orchid-mobility") == []
    assert demo_motors.load(conn, "cedar-auto") == []


@pytest.mark.parametrize("item", COPY["items"], ids=IDS)
def test_each_item_matches_its_feed_item(item):
    feed = FEED[item["policy_number"]]
    assert feed["policy"]["policy_number"] == item["policy_number"]
    assert feed["customer"]["full_name"] == item["customer"]["full_name"]
    assert feed["vehicle"]["registration_number"] == item["vehicle"]["registration_number"]
    assert feed["vehicle"]["make"] == item["vehicle"]["make"]
    assert feed["vehicle"]["model"] == item["vehicle"]["model"]
    assert feed["policy"]["insurer_code"] == item["insurer_code"]
    assert feed["policy"]["cover_type"] == item["cover_type"]
    assert feed["policy"]["idv"] == item["idv_inr"]
    assert feed["policy"]["ncb_percent"] == item["ncb_percent"]
    assert feed["_demo"]["expires_in_days"] == item["expires_in_days"]
    assert feed["dealer"]["dealer_code"] == item["dealer_code"]
    assert feed["_demo"]["scenario"] == item["scenario"]
    assert feed["_demo"]["state_at_reset"] == item["state_at_reset"]
    assert feed["renewal_id"] == item["renewal_id"]
    assert feed["customer"]["customer_id"] == item["customer_id"]
    assert feed["customer"]["mobile_e164"].endswith(item["customer"]["last3_digits"])


def test_renewals_are_in_their_state_after_reset(conn):
    seed.reset()
    items = _load(conn)
    for item in COPY["items"]:
        row = items[item["id"]]
        assert row["state"] == item["state_at_reset"], item["id"]
        assert row["renewal_id"] is not None
        assert row["expiry_date"] == (clock.today() + timedelta(days=item["expires_in_days"])).isoformat()


def test_the_list_is_unchanged_by_a_reset(conn):
    seed.reset()
    before = _load(conn)
    seed.reset()
    assert _load(conn) == before


@pytest.mark.parametrize("load_day", ["2026-11-25T10:00:00+05:30", "2027-01-15T10:00:00+05:30"])
@pytest.mark.parametrize("dm", ["DM01", "DM02"])
def test_issued_policies_match_the_dataset(conn, load_day, dm):
    clock.set_fixed(datetime.fromisoformat(load_day))
    seed.reset()
    item = next(i for i in COPY["items"] if i["id"] == dm)
    listed = _load(conn)[dm]["renewed_policy"]
    assert listed is not None
    issued_year = clock.to_ist(clock.parse(listed["issued_at"])).year
    assert listed["policy_number"] == item["renewed_policy"]["number_pattern"].format(issue_year=issued_year)
    assert listed["policy_number"].startswith(f"DEMO-{item['insurer_code']}-{issued_year}-")
    # The price comes from the rate card at run time and moves with the date (DM01 differs between
    # 25 Nov and 11 Dec 2026, DM02 after 1 Jan 2027), so the dataset's rupee figures are NOT pinned here:
    # the stored premium must equal the rate card's figure for the current insurer on the day of issue.
    stored = conn.execute("SELECT policy FROM policies WHERE policy_number = ?", (listed["policy_number"],)).fetchone()
    premium = db.from_json(stored["policy"], {})["premium"]
    assert (listed["net_premium_inr"], listed["total_premium_inr"]) == (premium["net"], premium["total"])
    renewal = conn.execute("SELECT record FROM renewals WHERE id = ?", (_load(conn)[dm]["renewal_id"],)).fetchone()
    issued_day = clock.to_ist(clock.parse(listed["issued_at"])).date()
    quoted = pricing.price_renewal(db.from_json(renewal["record"], {}), today=issued_day)
    current = next(q for q in quoted.quotes if q.is_current_insurer)
    assert (premium["net"], premium["total"]) == (current.premium.net, current.premium.total)


def test_api_returns_masked_values(client):
    seed.reset()
    body = client.get("/api/demo-motors/policies")
    assert body.status_code == 200
    data = body.json()
    assert data["count"] == 5
    text = json.dumps(data)
    assert FULL_PHONE_PREFIX not in text
    by_id = {row["id"]: row for row in data["items"]}
    assert by_id["DM01"]["phone"] == "+91 •••••••105"
    assert by_id["DM01"]["registration"] == "HR26••0505"
    for row in data["items"]:
        assert "••" in row["phone"] and "••" in row["registration"]
        assert row["registration"] != next(i for i in COPY["items"] if i["id"] == row["id"])["vehicle"]["registration_number"]


def test_api_is_404_for_a_tenant_without_the_list(client):
    response = client.get("/api/demo-motors/policies", headers={"X-Tenant-Id": "orchid-mobility"})
    assert response.status_code == 404


def test_renewed_policy_offsets_and_unissued_items(conn):
    seed.reset()
    listed = _load(conn)
    for item in COPY["items"]:
        if item["renewed_policy"] is None:
            assert listed[item["id"]]["renewed_policy"] is None, item["id"]
            continue
        issued = clock.to_ist(clock.parse(listed[item["id"]]["renewed_policy"]["issued_at"]))
        expected = clock.now() + timedelta(days=item["renewed_policy"]["issued_offset_days"])
        assert abs((issued - expected).total_seconds()) < 36 * 3600, item["id"]


def test_api_masks_every_item_exactly(client):
    seed.reset()
    for row in client.get("/api/demo-motors/policies").json()["items"]:
        item = next(i for i in COPY["items"] if i["id"] == row["id"])
        plate = item["vehicle"]["registration_number"]
        assert row["registration"] == f"{plate[:4]}••{plate[-4:]}"
        assert row["phone"].endswith(item["customer"]["last3_digits"]) and row["phone"].startswith("+91 ")
