"""RR-82 regression tests: how a request picks its tenant, and that writes stay in it.

Synthetic tenants only. These pin behaviour the multi-tenant work already has.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app import db
from app.config import ConfigError, get_settings
from app.tenancy import tenant_scope

RENEWALS = "/api/console/renewals"


def _count(tenant_id: str) -> int:
    with tenant_scope(tenant_id):
        conn = db.connect()
        try:
            return int(conn.execute("SELECT COUNT(*) FROM renewals").fetchone()[0])
        finally:
            conn.close()


@pytest.mark.parametrize("value", ["", "Orchid-Mobility", "demo;cedar-auto", "../demo", "orchid mobility"])
def test_a_malformed_or_differently_spelled_tenant_is_refused(client, value) -> None:
    assert client.get(RENEWALS, headers={"X-Tenant-ID": value}).status_code == 404


@pytest.mark.parametrize("value", ["orchid-mobility ", " orchid-mobility", "orchid-mobility\t"])
def test_surrounding_whitespace_is_ignored_as_the_real_server_does(client, value) -> None:
    # uvicorn strips header values; the app does the same so TestClient and the server agree.
    rows = client.get(RENEWALS, headers={"X-Tenant-ID": value})
    assert rows.status_code == 200
    assert client.get("/healthz", headers={"X-Tenant-ID": value}).json()["partner"] == (
        "Orchid Mobility Insurance (sample broker)"
    )


def test_two_tenant_headers_are_refused(client) -> None:
    headers = [("X-Tenant-ID", "demo"), ("X-Tenant-ID", "orchid-mobility")]
    assert client.get(RENEWALS, headers=headers).status_code == 404


def test_a_pinned_instance_serves_its_own_tenant_with_or_without_the_header(client, monkeypatch) -> None:
    monkeypatch.setenv("RENEWALS_TENANT_ID", "cedar-auto")
    assert client.get(RENEWALS).status_code == 200
    assert client.get(RENEWALS, headers={"X-Tenant-ID": "cedar-auto"}).status_code == 200
    assert client.get(RENEWALS, headers={"X-Tenant-ID": "demo"}).status_code == 404
    assert get_settings().tenant_id == "cedar-auto"


def test_an_unknown_pinned_tenant_does_not_start(monkeypatch) -> None:
    monkeypatch.setenv("RENEWALS_TENANT_ID", "not-configured")
    with pytest.raises(ConfigError):
        get_settings()


def test_the_demo_tenant_keeps_the_configured_database_file(tmp_path: Path) -> None:
    demo = get_settings()
    assert demo.tenant_id == "demo"
    assert demo.db_path == tmp_path / "var" / "renewals.db"
    assert demo.secret_path == tmp_path / "var" / "secret"
    with tenant_scope("orchid-mobility"):
        orchid = get_settings()
    assert orchid.db_path == tmp_path / "var" / "renewals.orchid-mobility.db"
    assert orchid.secret_path.parent == tmp_path / "var" / "orchid-mobility"


def test_a_reset_in_one_tenant_leaves_the_others_alone(client) -> None:
    response = client.post("/api/demo/reset", headers={"X-Tenant-ID": "orchid-mobility"})
    assert response.status_code == 200
    assert response.json()["renewals"] == 2
    assert _count("orchid-mobility") == 2
    assert _count("cedar-auto") == 0
    assert _count("demo") == 0

    rows = client.get(RENEWALS, headers={"X-Tenant-ID": "orchid-mobility"}).json()["rows"]
    assert {row["dealer_code"] for row in rows} <= {"ORC-001", "ORC-002"}
    assert client.get(RENEWALS, headers={"X-Tenant-ID": "cedar-auto"}).json()["rows"] == []
