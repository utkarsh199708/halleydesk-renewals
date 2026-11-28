from __future__ import annotations

import json

import pytest

from app import db
from app.ai import agent, prompt
from app.config import get_settings
from app.dealer import credit
from app.quotes import catalog
from app.tenancy import TenantScopeError, configured_tenant_ids, tenant_scope


def test_registry_has_demo_and_two_synthetic_oem_tenants() -> None:
    assert configured_tenant_ids() == ("demo", "orchid-mobility", "cedar-auto")

    with tenant_scope("demo"):
        demo = get_settings()
        assert demo.partner_name == "Demo Motors Insurance Broking"
        assert demo.insurer_panel_path.name == "insurer_panel.json"
        assert len(catalog.insurer_codes()) == 10
        assert agent._system_blocks() is agent.SYSTEM_BLOCKS
        demo_prompt_key = prompt.history_key(system_prompt=prompt.build_system_prompt(demo.partner_name))

    with tenant_scope("orchid-mobility"):
        orchid = get_settings()
        assert orchid.partner_name == "Orchid Mobility Insurance (sample broker)"
        assert orchid.brand_name == "Orchid Mobility (sample brand)"
        assert orchid.dealer_group_name == "Orchid City Dealer Group (sample)"
        orchid_prompt = agent._system_blocks()[0]["text"]
        assert "Orchid Mobility Insurance (sample broker)" in orchid_prompt
        assert "Demo Motors Insurance Broking" not in orchid_prompt
        assert prompt.history_key(system_prompt=orchid_prompt) != demo_prompt_key
        assert catalog.insurer_codes() == ["HDFC_ERGO", "ICICI_LOMBARD", "TATA_AIG", "SBI_GENERAL"]
        assert catalog.vehicle_price("Orchid", "X1") == 940000
        assert set(credit.known_dealers()) == {"ORC-001", "ORC-002"}
        orchid_secret_path = orchid.secret_path

    with tenant_scope("cedar-auto"):
        cedar = get_settings()
        assert cedar.partner_name == "Cedar Auto Cover (sample broker)"
        assert cedar.brand_name == "Cedar Auto (sample brand)"
        assert cedar.dealer_group_name == "Cedar Regional Dealer Group (sample)"
        assert catalog.insurer_codes() == ["BAJAJ_ALLIANZ", "DIGIT_GENERAL", "ROYAL_SUNDARAM", "NEW_INDIA"]
        assert catalog.vehicle_price("Cedar", "A1") == 1120000
        assert set(credit.known_dealers()) == {"CED-101", "CED-102"}
        assert cedar.secret_path != orchid_secret_path


def _insert_scoped_renewal(tenant_id: str, owner: str, dealer_code: str, dealer_name: str) -> None:
    record = {
        "vehicle": {"make": "Sample", "model": "Vehicle", "variant": "Base", "registration_number": "SYN0AA0001"},
        "dealer": {"dealer_code": dealer_code, "dealer_name": dealer_name, "brand_tier": "passenger"},
    }
    with tenant_scope(tenant_id):
        conn = db.connect()
        try:
            conn.execute(
                "INSERT INTO renewals (v2_renewal_id, record, state, expiry_date, owner_name, owner_first_name, dealer_code) "
                "VALUES (?, ?, 'due', '2026-12-25', ?, ?, ?)",
                ("SYNTHETIC-RENEWAL-1", json.dumps(record), owner, owner.split()[0], dealer_code),
            )
        finally:
            conn.close()


def test_requests_and_connections_cannot_read_another_tenant(client) -> None:
    _insert_scoped_renewal("orchid-mobility", "Sample Owner Orchid", "ORC-001", "Orchid Central (sample dealer)")
    _insert_scoped_renewal("cedar-auto", "Sample Owner Cedar", "CED-101", "Cedar North (sample dealer)")

    orchid = client.get("/api/console/renewals", headers={"X-Tenant-ID": "orchid-mobility"})
    cedar = client.get("/api/console/renewals", headers={"X-Tenant-ID": "cedar-auto"})
    demo = client.get("/api/console/renewals")
    assert [row["owner_name"] for row in orchid.json()["rows"]] == ["Sample Owner Orchid"]
    assert [row["owner_name"] for row in cedar.json()["rows"]] == ["Sample Owner Cedar"]
    assert demo.json()["rows"] == []

    detail = client.get("/api/console/renewals/1", headers={"X-Tenant-ID": "cedar-auto"})
    assert detail.status_code == 200
    assert detail.json()["renewal"]["owner_name"] == "Sample Owner Cedar"
    missing = client.get("/api/console/renewals/2", headers={"X-Tenant-ID": "cedar-auto"})
    assert missing.status_code == 404

    with tenant_scope("orchid-mobility"):
        orchid_db = get_settings().db_path
        conn = db.connect()
        assert conn.execute("PRAGMA application_id").fetchone()[0] != 0
        conn.close()
    with tenant_scope("cedar-auto"):
        with pytest.raises(TenantScopeError):
            db.connect(orchid_db)


def test_startup_seeds_demo_and_each_synthetic_tenant(monkeypatch, tmp_path) -> None:
    from app.main import _start_data

    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("RENEWALS_LLM", "simulated")
    monkeypatch.setenv("RENEWALS_DB_PATH", str(tmp_path / "renewals.db"))
    problems: list[str] = []
    _start_data(problems)
    assert problems == []

    counts = {}
    for tenant_id in configured_tenant_ids():
        with tenant_scope(tenant_id):
            conn = db.connect()
            counts[tenant_id] = conn.execute("SELECT COUNT(*) FROM renewals").fetchone()[0]
            conn.close()
    assert counts == {"demo": 60, "orchid-mobility": 2, "cedar-auto": 2}


def test_unknown_or_mismatched_tenant_never_falls_back_to_demo(client, monkeypatch) -> None:
    unknown = client.get("/api/console/renewals", headers={"X-Tenant-ID": "not-configured"})
    assert unknown.status_code == 404

    monkeypatch.setenv("RENEWALS_TENANT_ID", "orchid-mobility")
    mismatch = client.get("/api/console/renewals", headers={"X-Tenant-ID": "cedar-auto"})
    assert mismatch.status_code == 404
