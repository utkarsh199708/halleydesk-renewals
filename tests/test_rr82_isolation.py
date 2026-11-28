"""RR-82 follow-up: tenant isolation gaps found in review of the multi-tenant work.

* One ``RENEWALS_SECRET`` must not give every tenant the same signing key, or a
  pay link or a signed payment event made for one tenant would verify (and act
  on the same numeric id) in another.
* ``RENEWALS_PARTNER_NAME`` overrides the deployment's own tenant only; it must
  not rename the brokers of the other configured tenants.
* The seeder's worker thread keeps the caller's tenant scope.
* A refused tenant still gets the standard safety headers.

All data here is synthetic.
"""

from __future__ import annotations

import asyncio

import pytest

from app import security, seed
from app.config import get_settings
from app.tenancy import current_tenant_id, tenant_scope

SHARED = "synthetic-shared-test-secret-not-real-0123456789"


def test_one_configured_secret_gives_each_tenant_its_own_signing_key(monkeypatch) -> None:
    monkeypatch.setenv("RENEWALS_SECRET", SHARED)

    with tenant_scope("demo"):
        assert get_settings().secret == SHARED  # the demo tenant keeps the configured value as it is
        demo_key = security.derive_key("link")
    with tenant_scope("orchid-mobility"):
        orchid_key = security.derive_key("link")
        orchid_token = security.sign_token({"payment_id": 1}, 3600)
        orchid_event = security.hmac_sign(b'{"payment_id":1}', "payment")
    with tenant_scope("cedar-auto"):
        cedar_key = security.derive_key("link")

    assert len({demo_key, orchid_key, cedar_key}) == 3

    with tenant_scope("orchid-mobility"):
        assert security.verify_token(orchid_token)["payment_id"] == 1
        assert security.hmac_verify(b'{"payment_id":1}', orchid_event, "payment")
    for other in ("demo", "cedar-auto"):
        with tenant_scope(other):
            with pytest.raises(security.TokenInvalid):
                security.verify_token(orchid_token)
            assert not security.hmac_verify(b'{"payment_id":1}', orchid_event, "payment")


def test_a_pay_link_from_one_tenant_does_not_open_in_another(client, monkeypatch) -> None:
    monkeypatch.setenv("RENEWALS_SECRET", SHARED)
    with tenant_scope("orchid-mobility"):
        token = security.sign_token({"payment_id": 1}, 3600)

    # Opened with no tenant header (the demo) or as the other synthetic tenant: not a valid link.
    assert client.get(f"/pay/{token}").status_code == 400
    assert client.get(f"/pay/{token}", headers={"X-Tenant-ID": "cedar-auto"}).status_code == 400


def test_the_partner_name_override_applies_to_the_deployment_tenant_only(monkeypatch) -> None:
    monkeypatch.setenv("RENEWALS_PARTNER_NAME", "Synthetic Override Broking")

    with tenant_scope("demo"):
        assert get_settings().partner_name == "Synthetic Override Broking"
    with tenant_scope("orchid-mobility"):
        assert get_settings().partner_name == "Orchid Mobility Insurance (sample broker)"
    with tenant_scope("cedar-auto"):
        assert get_settings().partner_name == "Cedar Auto Cover (sample broker)"

    # An instance pinned to one tenant is that tenant's deployment: the override names its broker.
    monkeypatch.setenv("RENEWALS_TENANT_ID", "cedar-auto")
    assert get_settings().partner_name == "Synthetic Override Broking"


def test_the_partner_name_defaults_are_unchanged_without_an_override() -> None:
    assert get_settings().partner_name == "Demo Motors Insurance Broking"
    with tenant_scope("orchid-mobility"):
        assert get_settings().partner_name == "Orchid Mobility Insurance (sample broker)"


def test_the_seeder_worker_thread_keeps_the_tenant_scope() -> None:
    async def which_tenant() -> str:
        return current_tenant_id()

    async def caller() -> str:
        # A running loop makes ``_run`` hand the coroutine to a worker thread.
        with tenant_scope("orchid-mobility"):
            return seed._run(which_tenant())

    assert asyncio.run(caller()) == "orchid-mobility"


def test_a_refused_tenant_still_gets_the_safety_headers(client) -> None:
    response = client.get("/api/console/renewals", headers={"X-Tenant-ID": "not-configured"})
    assert response.status_code == 404
    assert response.headers.get("x-content-type-options") == "nosniff"
    assert response.headers.get("cache-control") == "no-store"
