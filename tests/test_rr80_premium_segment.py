"""RR-80: premium owners (listed makes or a VIP flag in the v2.0 data) go to a named relationship manager.

The automated flow does not message them first. The named manager (synthetic) is shown on the case and a
console notification entry is made. The assistant answers only when the owner writes first. Other owners
are unchanged.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

from app import audit
from app.engine import reminders, rm_route
from app.models import InboundMessage, RenewalDue
from app.policy import segment

RM = {"name": "Nisha Sample (sample RM)", "phone_e164": "+910000000199"}


def premium_record(renewal_record, **vehicle):
    record = renewal_record()
    record["vehicle"].update(make="Land Rover", model="Defender", **vehicle)
    return record


# ------------------------------------------------------------------ the rule

def test_a_listed_make_is_premium(renewal_record):
    record = premium_record(renewal_record)
    assert segment.is_premium(record) is True
    assert "Land Rover" in segment.reason(record)


def test_the_make_check_ignores_case_and_spacing(renewal_record):
    record = renewal_record()
    record["vehicle"]["make"] = "  land  rover "
    assert segment.is_premium(record) is True


def test_a_listed_model_is_premium(renewal_record, monkeypatch):
    monkeypatch.setattr(segment, "PREMIUM_MODELS", (("Tata", "Nexon"),))
    assert segment.is_premium(renewal_record()) is True  # the default record is a Tata Nexon


def test_the_vip_flag_is_premium(renewal_record):
    record = renewal_record()
    record["customer"]["vip"] = True
    assert segment.is_premium(record) is True
    assert segment.reason(record) == "VIP owner"


def test_the_list_is_config_driven(renewal_record, monkeypatch):
    monkeypatch.setattr(segment, "PREMIUM_MAKES", ("Tata",))
    assert segment.is_premium(renewal_record()) is True
    monkeypatch.setattr(segment, "PREMIUM_MAKES", ())
    assert segment.is_premium(premium_record(renewal_record)) is False


def test_the_default_owner_is_not_premium(renewal_record):
    record = renewal_record()
    assert segment.is_premium(record) is False
    assert segment.is_premium({}) is False
    assert segment.is_premium(None) is False
    record["customer"]["vip"] = "false"  # not a real true
    assert segment.is_premium(record) is False


def test_the_vip_field_is_optional_in_the_model(renewal_record):
    record = renewal_record()
    assert RenewalDue.model_validate(record).customer.vip is None
    record["customer"]["vip"] = True
    record["relationship_manager"] = dict(RM)
    item = RenewalDue.model_validate(record)
    assert item.customer.vip is True and item.relationship_manager.name == RM["name"]


# ------------------------------------------------------------------ the named manager

def test_the_manager_comes_from_the_record(renewal_record):
    record = premium_record(renewal_record)
    record["relationship_manager"] = dict(RM)
    assert rm_route.manager_for(record)["name"] == RM["name"]


def test_the_manager_falls_back_to_the_v2_list_by_dealer(renewal_record):
    record = premium_record(renewal_record)
    record["dealer"]["dealer_code"] = "DLR-L03"
    named = rm_route.manager_for(record)
    assert named and named["name"].endswith("(sample RM)")


def test_no_manager_is_made_up(renewal_record):
    record = premium_record(renewal_record)
    record["dealer"]["dealer_code"] = "DLR-999"
    assert rm_route.manager_for(record) is None


def test_the_default_owner_has_no_manager(renewal_record):
    assert rm_route.manager_for(renewal_record()) is None


# ------------------------------------------------------------------ the route

def make_premium(make_renewal, renewal_record, **extra):
    changes = {"vehicle": {"make": "Land Rover", "model": "Defender"}, "relationship_manager": dict(RM)}
    return make_renewal(record=changes, **extra)


def test_a_premium_case_is_not_sent_the_automated_reminder(conn, make_renewal, renewal_record):
    row = make_premium(make_renewal, renewal_record)
    ok, reason = rm_route.can_send_automated(row)
    assert ok is False and "relationship manager" in reason.lower()


def test_a_default_case_is_still_allowed(conn, make_renewal):
    row = make_renewal()
    assert rm_route.can_send_automated(row) == (True, None)


def test_the_manager_is_notified_once_with_a_console_entry(conn, make_renewal, renewal_record):
    row = make_premium(make_renewal, renewal_record)
    first = rm_route.notify_first(conn, row["id"])
    again = rm_route.notify_first(conn, row["id"])
    assert first is True and again is False
    entries = rm_route.notifications(conn)
    assert len(entries) == 1
    entry = entries[0]
    assert entry["renewal_id"] == row["id"] and entry["manager"]["name"] == RM["name"]
    assert entry["reason"] == "Land Rover"
    assert entry["kind"] == "premium_rm_first"


def test_a_default_case_makes_no_notification(conn, make_renewal):
    row = make_renewal()
    assert rm_route.notify_first(conn, row["id"]) is False
    assert rm_route.notifications(conn) == []


def test_the_view_shows_the_manager_on_the_case(conn, make_renewal, renewal_record):
    row = make_premium(make_renewal, renewal_record)
    view = rm_route.case_view(json.loads(row["record"]))
    assert view == {"premium": True, "reason": "Land Rover", "manager": {"name": RM["name"], "phone_e164": RM["phone_e164"]}}
    assert rm_route.case_view(None) == {"premium": False, "reason": None, "manager": None}


def test_the_console_shows_the_manager_and_the_notification(client, conn, make_renewal, renewal_record):
    row = make_premium(make_renewal, renewal_record)
    detail = client.get(f"/api/console/renewals/{row['id']}").json()
    assert detail["relationship_manager"]["premium"] is True
    assert detail["relationship_manager"]["manager"]["name"] == RM["name"]
    # The console's remind button does not send the automated message; it notifies the manager.
    result = client.post(f"/api/console/renewals/{row['id']}/remind").json()
    assert result["sent"] is False and "relationship manager" in result["reason"].lower()
    listing = client.get("/api/console/rm-notifications").json()
    assert [e["renewal_id"] for e in listing["items"]] == [row["id"]]
    assert conn.execute("SELECT COUNT(*) FROM messages WHERE renewal_id = ?", (row["id"],)).fetchone()[0] == 0


def test_the_default_path_reminder_is_unchanged(client, make_renewal):
    row = make_renewal()
    result = client.post(f"/api/console/renewals/{row['id']}/remind").json()
    assert result["sent"] is True
    assert client.get("/api/console/rm-notifications").json()["items"] == []
    detail = client.get(f"/api/console/renewals/{row['id']}").json()
    assert detail["relationship_manager"] == {"premium": False, "reason": None, "manager": None}


def test_the_assistant_answers_when_the_premium_owner_writes_first(conn, make_renewal, renewal_record):
    from app.engine import conversation

    row = make_premium(make_renewal, renewal_record)
    sent = asyncio.run(conversation.handle_inbound(row["id"], InboundMessage(kind="text", text="Hello, what are my options?")))
    assert sent, "the assistant answers a premium owner who writes first"


def test_the_import_notifies_the_manager_for_premium_cases(conn):
    from app.v2.importer import import_due

    import_due(conn)
    entries = rm_route.notifications(conn)
    assert entries, "the sample feed holds luxury cases"
    assert all(e["manager"] and e["manager"]["name"].endswith("(sample RM)") for e in entries)
    premium_ids = {
        r["id"] for r in conn.execute("SELECT id, record FROM renewals")
        if segment.is_premium(json.loads(r["record"]))
    }
    assert {e["renewal_id"] for e in entries} == premium_ids
    import_due(conn)
    assert len(rm_route.notifications(conn)) == len(entries)


def test_the_feed_names_synthetic_managers_only():
    from app.v2.mock import RELATIONSHIP_MANAGERS

    for name_ in (m["name"] for m in RELATIONSHIP_MANAGERS.values()):
        assert name_.endswith("(sample RM)")
    for m in RELATIONSHIP_MANAGERS.values():
        assert m["phone_e164"].startswith("+9100000")


# ------------------------------------------------------------------ gate findings (round 2)

def _premium(make_renewal, **extra):
    return make_premium(make_renewal, None, **extra)


def test_bulk_reminder_does_not_bypass_the_hold(client, conn, make_renewal):
    row = _premium(make_renewal)
    out = client.post("/api/console/reminders/bulk", json={"renewal_ids": [row["id"]]}).json()
    assert out["sent"] == 0 and out["refused"] == 1
    assert "relationship manager" in out["results"][0]["reason"].lower()
    assert conn.execute("SELECT COUNT(*) FROM messages WHERE renewal_id = ?", (row["id"],)).fetchone()[0] == 0
    assert len(rm_route.notifications(conn)) == 1


def test_the_send_path_itself_holds_a_premium_case(conn, make_renewal):
    row = _premium(make_renewal)
    result = reminders.send_reminder(row["id"], "operator")
    assert result.sent is False and "relationship manager" in result.reason.lower()


def test_an_opted_out_premium_owner_keeps_the_opt_out_reason_and_gets_no_entry(client, conn, make_renewal):
    row = _premium(make_renewal, opted_out_at="2026-11-20T10:00:00+05:30")
    for result in (
        client.post(f"/api/console/renewals/{row['id']}/remind").json(),
        client.post("/api/console/reminders/bulk", json={"renewal_ids": [row["id"]]}).json()["results"][0],
    ):
        assert result["sent"] is False and result["reason"] == reminders.OPTED_OUT
    assert rm_route.notifications(conn) == []
    assert rm_route.notify_first(conn, row["id"]) is False


def test_a_premium_owner_with_no_consent_keeps_that_reason_and_gets_no_entry(client, conn, make_renewal):
    row = make_renewal(
        record={"vehicle": {"make": "Land Rover"}, "relationship_manager": dict(RM), "customer": {"whatsapp_opt_in": False, "opt_in_at": None, "opt_in_source": None}},
    )
    result = client.post(f"/api/console/renewals/{row['id']}/remind").json()
    assert result["sent"] is False and result["reason"] == reminders.NO_CONSENT
    assert rm_route.notifications(conn) == []


@pytest.mark.parametrize("name", ["​​", "ㅤ", " ‍ ", "﻿", "...", ""])
def test_an_invisible_manager_name_is_no_name_and_the_dealer_list_is_asked(renewal_record, name):
    record = premium_record(renewal_record)
    record["dealer"]["dealer_code"] = "DLR-L03"
    record["relationship_manager"] = {"name": name, "phone_e164": "+910000000199"}
    assert rm_route.manager_for(record)["name"].endswith("(sample RM)")
    record["dealer"]["dealer_code"] = "DLR-999"
    assert rm_route.manager_for(record) is None


def test_invisible_characters_inside_a_manager_name_are_dropped(renewal_record):
    record = premium_record(renewal_record)
    record["relationship_manager"] = {"name": "Nisha​ Sample", "phone_e164": ""}
    assert rm_route.manager_for(record)["name"] == "Nisha Sample"


def test_the_book_and_detail_report_the_hold(client, make_renewal):
    row = _premium(make_renewal)
    plain = make_renewal()
    book = {r["id"]: r for r in client.get("/api/console/renewals").json()["rows"]}
    assert book[row["id"]]["contactable"] is False and "relationship manager" in book[row["id"]]["reason"].lower()
    assert book[plain["id"]]["contactable"] is True and book[plain["id"]]["reason"] is None
    detail = client.get(f"/api/console/renewals/{row['id']}").json()
    assert detail["contactable"] is False and "relationship manager" in detail["reason"].lower()


def test_the_import_notifies_only_where_the_hold_applies(conn, renewal_record, monkeypatch):
    from app.v2.importer import import_due

    class Fake:
        def fetch_renewals_due(self, *a, **k):
            vip = renewal_record(renewal_id="V2-RNW-900001")
            vip["customer"]["vip"] = True
            noconsent = renewal_record(renewal_id="V2-RNW-900002")
            noconsent["vehicle"]["make"] = "Jaguar"
            noconsent["customer"].update(whatsapp_opt_in=False, opt_in_at=None, opt_in_source=None)
            return {"items": [RenewalDue.model_validate(vip), RenewalDue.model_validate(noconsent)], "next_cursor": None}

    monkeypatch.setattr("app.v2.importer.get_adapter", lambda: Fake())
    import_due(conn)
    ids = {e["renewal_id"] for e in rm_route.notifications(conn)}
    vip_id = conn.execute("SELECT id FROM renewals WHERE v2_renewal_id = 'V2-RNW-900001'").fetchone()[0]
    assert ids == {vip_id}


def test_the_demo_seed_writes_no_first_contact_entries_for_finished_cases(conn):
    from app import seed

    seed.reset()
    assert rm_route.notifications(conn) == []


@pytest.mark.parametrize("make", ["Jaguar Land Rover", "JLR", "Land​Rover", "JAGUAR ", "land rover"])
def test_group_names_and_invisible_characters_are_still_premium(renewal_record, make):
    record = renewal_record()
    record["vehicle"]["make"] = make
    assert segment.is_premium(record) is True


def test_the_seeder_works_when_called_with_an_event_loop_running(conn):
    """seed._run drives the cast in a thread when a loop is running; the premium hold switch must follow it there."""
    from app import seed

    async def inside_a_loop():
        return seed.reset()

    result = asyncio.run(inside_a_loop())
    assert result["renewals"] == 60
    assert conn.execute("SELECT COUNT(*) FROM renewals").fetchone()[0] == 60


# ------------------------------------------------------------------ gate findings (round 3)

def test_a_protocol_only_adapter_means_no_manager_not_a_crash(client, conn, make_renewal, monkeypatch):
    from app.v2.importer import import_due

    class Bare:  # only the PlatformAdapter protocol, no relationship_manager_for
        def fetch_renewals_due(self, *a, **k):
            return {"items": [], "next_cursor": None}

    monkeypatch.setattr("app.v2.get_adapter", lambda: Bare())
    row = make_renewal(record={"vehicle": {"make": "Jaguar"}})  # a premium record with no manager block
    assert rm_route.manager_for(json.loads(row["record"])) is None
    assert client.get("/api/console/renewals").status_code == 200
    assert client.get(f"/api/console/renewals/{row['id']}").json()["relationship_manager"]["manager"] is None
    assert rm_route.notify_first(conn, row["id"]) is True  # still held and notified; the entry says no manager is named
    monkeypatch.setattr("app.v2.importer.get_adapter", lambda: Bare())
    import_due(conn)


@pytest.mark.parametrize("make", ["Land-Rover", "Jaguar-Land Rover", "Range Rover", "land_rover", "Land.Rover", "J.L.R."])
def test_punctuation_in_the_make_does_not_hide_a_premium_owner(renewal_record, make):
    record = renewal_record()
    record["vehicle"]["make"] = make
    assert segment.is_premium(record) is True


def test_a_punctuation_only_make_is_not_premium(renewal_record):
    record = renewal_record()
    record["vehicle"]["make"] = "-."
    assert segment.is_premium(record) is False
    monkey = pytest.MonkeyPatch()
    monkey.setenv("RENEWALS_PREMIUM_MAKES", "-,,.")
    try:
        assert segment.is_premium(record) is False  # an entry with no letter or digit is ignored
    finally:
        monkey.undo()


@pytest.mark.parametrize("block", [{"name": 5}, {"name": ["x"]}, {"name": True}])
def test_a_manager_name_that_is_not_text_is_no_name(renewal_record, block):
    record = premium_record(renewal_record)
    record["dealer"]["dealer_code"] = "DLR-999"
    record["relationship_manager"] = block
    assert rm_route.manager_for(record) is None


@pytest.mark.parametrize("phone,kept", [("call me", ""), ("+910000000199", "+910000000199"), ("+91 00000 00199", "+910000000199"), (12345, "")])
def test_the_manager_phone_is_kept_only_when_it_is_e164(renewal_record, phone, kept):
    record = premium_record(renewal_record)
    record["relationship_manager"] = {"name": "Nisha Sample (sample RM)", "phone_e164": phone}
    assert rm_route.manager_for(record)["phone_e164"] == kept


# ------------------------------------------------------------------ gate findings (round 4)

BAD_MANAGERS = ["Asha Rao", {"name": 5}, ["x"], 7, True, {"name": None, "phone_e164": ["x"]}]
BAD_VIPS = ["maybe", 2, "yes", "on", 1, [], {}]


@pytest.mark.parametrize("block", BAD_MANAGERS)
def test_a_badly_shaped_manager_block_never_stops_a_record(renewal_record, block):
    record = renewal_record()
    record["relationship_manager"] = block
    RenewalDue.model_validate(record)  # must not raise


@pytest.mark.parametrize("vip", BAD_VIPS)
def test_a_badly_shaped_vip_value_never_stops_a_record_and_is_not_made_true(renewal_record, vip):
    record = renewal_record()
    record["customer"]["vip"] = vip
    item = RenewalDue.model_validate(record)
    assert segment.is_premium(item.to_record()) is False  # only a real true counts, the same as on a raw record


def test_one_malformed_item_does_not_stop_the_import_of_the_good_ones(conn, renewal_record, monkeypatch):
    from app.v2.importer import import_due

    items = []
    for number, (block, vip) in enumerate([(None, None), ("Asha Rao", None), ({"name": 5}, "maybe"), (None, 2)], start=1):
        record = renewal_record(renewal_id=f"V2-RNW-91000{number}")
        if block is not None:
            record["relationship_manager"] = block
        if vip is not None:
            record["customer"]["vip"] = vip
        items.append(record)

    class Feed:
        def fetch_renewals_due(self, *a, **k):
            return {"items": [RenewalDue.model_validate(r) for r in items], "next_cursor": None}

    monkeypatch.setattr("app.v2.importer.get_adapter", lambda: Feed())
    assert import_due(conn) == 4
    assert conn.execute("SELECT COUNT(*) FROM renewals").fetchone()[0] == 4


def test_the_mock_feed_page_survives_one_malformed_item(monkeypatch):
    from app.v2 import mock

    raw = mock.load_feed()
    bad = json.loads(json.dumps(raw[0]))
    bad["renewal_id"] = "V2-RNW-919999"
    bad["relationship_manager"] = "Asha Rao"
    bad["customer"]["vip"] = "maybe"
    monkeypatch.setattr(mock, "load_feed", lambda: [*raw, bad])
    page = mock.MockAdapter().fetch_renewals_due(*(__import__("datetime").date(2000, 1, 1), __import__("datetime").date(2100, 1, 1)))
    assert len(page["items"]) == len(raw) + 1


# ------------------------------------------------------------------ round 5: the shared gate and the scheduler

def test_blocked_returns_a_plain_reason_string_for_a_held_premium_case(conn, make_renewal):
    row = _premium(make_renewal)
    assert reminders.blocked(row) == rm_route.HELD
    ok, reason = reminders.can_send(row)
    assert ok is False and reason == rm_route.HELD and isinstance(reason, str)
    assert reminders.blocked(make_renewal()) is None


def test_the_scheduler_does_not_send_the_first_reminder_to_a_due_premium_case(conn, make_renewal):
    from app.scheduler import tick

    premium = _premium(make_renewal)
    plain = make_renewal()  # due the same day: the default path still goes out
    result = tick()
    assert (plain["id"], 1) in result.sent and all(item[0] != premium["id"] for item in result.sent)
    assert conn.execute("SELECT COUNT(*) FROM messages WHERE renewal_id = ?", (premium["id"],)).fetchone()[0] == 0
    assert conn.execute("SELECT reminders_sent FROM renewals WHERE id = ?", (premium["id"],)).fetchone()[0] == 0
