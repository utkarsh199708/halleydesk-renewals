"""Tenant registry and request scope.

Each request selects one configured tenant. Database connections resolve to that
tenant's own SQLite file, so application SQL cannot read another tenant's rows.
"""

from __future__ import annotations

import json
import os
import re
from contextlib import contextmanager
from contextvars import ContextVar, Token
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterator

DATA_DIR = Path(__file__).resolve().parent / "data"
TENANTS_FILE = DATA_DIR / "tenants.json"
DEFAULT_TENANT_ID = "demo"
TENANT_HEADER = b"x-tenant-id"
_TENANT_ID = re.compile(r"^[a-z][a-z0-9_-]{1,39}$")
_current_tenant: ContextVar[str | None] = ContextVar("renewals_tenant", default=None)


class UnknownTenant(ValueError):
    """The requested tenant is not configured."""


class TenantScopeError(RuntimeError):
    """A database file belongs to a different tenant than the active scope."""


@dataclass(frozen=True)
class TenantConfig:
    """Non-secret configuration shared by one tenant's requests."""

    tenant_id: str
    broker_name: str
    brand_name: str
    dealer_group_name: str
    insurer_panel_path: Path
    dealers_path: Path
    vehicle_catalog_path: Path
    renewals_feed_path: Path


@lru_cache(maxsize=1)
def _registry() -> dict[str, Any]:
    data = json.loads(TENANTS_FILE.read_text(encoding="utf-8"))
    if data.get("default_tenant") != DEFAULT_TENANT_ID:
        raise ValueError("The tenant registry must retain the demo tenant as its default.")
    tenants = data.get("tenants")
    if not isinstance(tenants, dict) or DEFAULT_TENANT_ID not in tenants:
        raise ValueError("The tenant registry must define its default tenant.")
    for tenant_id, row in tenants.items():
        if not isinstance(tenant_id, str) or not _TENANT_ID.fullmatch(tenant_id) or not isinstance(row, dict):
            raise ValueError("The tenant registry contains an invalid tenant entry.")
        for key in ("broker_name", "brand_name", "dealer_group_name", "insurer_panel", "dealers", "vehicles", "renewals_feed"):
            if not isinstance(row.get(key), str) or not row[key].strip():
                raise ValueError("Every tenant needs a broker, brand, dealer group, panel, and dealers file.")
    return data


@lru_cache(maxsize=64)
def _data_file(name: str) -> Path:
    """A tenant data file, resolved and checked once per name (RR-137: this ran four times per settings read).

    A missing file or one outside app/data is refused, and a refusal is not remembered.
    ``clear_caches()`` forgets the files found.
    """
    candidate = (DATA_DIR / name).resolve()
    if not candidate.is_relative_to(DATA_DIR.resolve()) or not candidate.is_file():
        raise ValueError("A tenant data file is missing or outside app/data.")
    return candidate


def clear_caches() -> None:
    """Forget the resolved tenant data files and the registry, so both are read again from disk."""
    _data_file.cache_clear()
    _registry.cache_clear()


def tenant_config(tenant_id: str | None = None) -> TenantConfig:
    """Return the active tenant's config. Unknown ids never fall back to demo."""
    selected = tenant_id if tenant_id is not None else current_tenant_id()
    row = _registry()["tenants"].get(selected)
    if row is None:
        raise UnknownTenant("The requested tenant is not configured.")

    return TenantConfig(
        tenant_id=selected,
        broker_name=row["broker_name"],
        brand_name=row["brand_name"],
        dealer_group_name=row["dealer_group_name"],
        insurer_panel_path=_data_file(row["insurer_panel"]),
        dealers_path=_data_file(row["dealers"]),
        vehicle_catalog_path=_data_file(row["vehicles"]),
        renewals_feed_path=_data_file(row["renewals_feed"]),
    )


def configured_tenant_ids() -> tuple[str, ...]:
    """Stable ids for the configured synthetic tenant set."""
    return tuple(_registry()["tenants"])


HD_TENANT_KEY = "hd_tenant_id"
"""Optional key of a tenant in ``app/data/tenants.json``: its Halley Desk tenant id. It is the one key
for this in the registry: the shared sign-in (X-04) and outcome events (X-10) both read it."""

_HD_TENANT_ID = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}$")
"""The rule for a Halley Desk tenant id, the same one outcome events apply to this key."""


def halley_desk_tenants() -> dict[str, str]:
    """The Halley Desk tenant id of each registry tenant that names one (X-04).

    Read from the optional ``hd_tenant_id`` key of a registry entry; returns Halley Desk tenant id ->
    tenant id. A tenant without the key cannot be reached by the shared sign-in. Raises ValueError for
    a value that is not a Halley Desk tenant id, or one that two tenants name.
    """
    found: dict[str, str] = {}
    for tenant_id, row in _registry()["tenants"].items():
        alias = row.get(HD_TENANT_KEY)
        if alias is None:
            continue
        if not isinstance(alias, str) or not _HD_TENANT_ID.fullmatch(alias) or alias in found:
            raise ValueError(
                f"An {HD_TENANT_KEY} in the tenant registry must be a Halley Desk tenant id (2 to 63 small "
                "letters, digits or hyphens, not starting with a hyphen), named by one tenant only."
            )
        found[alias] = tenant_id
    return found


def pinned_tenant_id() -> str | None:
    """The tenant ``RENEWALS_TENANT_ID`` pins this deployment to, or None when it is not pinned."""
    return (os.environ.get("RENEWALS_TENANT_ID") or "").strip() or None


def deployment_tenant_id() -> str:
    """The deployment's own tenant: the pinned one, else the demo tenant."""
    return pinned_tenant_id() or DEFAULT_TENANT_ID


def current_tenant_id() -> str:
    """The request tenant, then a deployment-pinned tenant, then the demo tenant."""
    return _current_tenant.get() or deployment_tenant_id()


def set_tenant(tenant_id: str) -> Token[str | None]:
    """Set a validated request tenant and return the context token for reset."""
    tenant_config(tenant_id)
    return _current_tenant.set(tenant_id)


def reset_tenant(token: Token[str | None]) -> None:
    """Restore the tenant scope that was active before a request."""
    _current_tenant.reset(token)


@contextmanager
def tenant_scope(tenant_id: str) -> Iterator[TenantConfig]:
    """Context manager for tenant-scoped jobs and tests."""
    token = set_tenant(tenant_id)
    try:
        yield tenant_config(tenant_id)
    finally:
        reset_tenant(token)


class TenantScopeMiddleware:
    """Bind each HTTP request to one registry entry before other middleware runs."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        values = [value for name, value in scope.get("headers", []) if name.lower() == TENANT_HEADER]
        pinned = pinned_tenant_id()
        try:
            if len(values) > 1:
                raise UnknownTenant
            # Surrounding spaces and tabs are not part of a header value (uvicorn strips them too).
            requested = values[0].decode("ascii").strip(" \t") if values else None
            if pinned and requested and requested != pinned:
                raise UnknownTenant
            selected = requested if requested is not None else pinned or DEFAULT_TENANT_ID
            token = set_tenant(selected)
        except (UnicodeDecodeError, UnknownTenant):
            # Imported here, not at the top: app.config imports this module, and scripts that only
            # read the settings must not load the web framework (on Windows, asyncio cannot load
            # in a process started without SYSTEMROOT).
            from starlette.responses import JSONResponse

            response = JSONResponse({"detail": "The requested tenant is not available."}, status_code=404)
            await response(scope, receive, send)
            return
        try:
            await self.app(scope, receive, send)
        finally:
            reset_tenant(token)
