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
