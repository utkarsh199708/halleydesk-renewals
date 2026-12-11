"""Settings for outcome events (X-10, RR-155). Read from the environment on every call.

The names are the same in every Halley Desk product:

* ``HD_EVENTS``      ``off`` (the default) or ``on``. Off: nothing is built, stored or sent.
* ``HD_EVENTS_URL``  the collector's base address. ``https``, or ``http`` on this machine only.
* ``HD_EVENTS_KEY``  the credential sent as ``Authorization: Bearer``. At least 32 characters.
* ``HD_EVENTS_HASH_SECRET_<TENANT>``  the secret behind ``policy_key`` and ``case_key`` for one tenant.
  ``<TENANT>`` is the Halley Desk tenant id in upper case with every other character as ``_``
  (``demo-motors`` gives ``HD_EVENTS_HASH_SECRET_DEMO_MOTORS``). At least 32 characters. Needed for
  every tenant this deployment reports for (``reporting_tenants``): without it the start-up is refused.
  Any other tenant with no secret sends nothing; that is logged once and fails nothing.

Two names are this product's own:

* ``RENEWALS_HOLDOUT_PERCENT``  the share of newly imported policies placed in the hold-out group, a
  whole number from 0 to 100. The default is 0: switching events on never stops a reminder by itself.
* ``RENEWALS_PILOT``  ``off`` (the default) or ``on``: this deployment runs a customer's pilot. On, the
  default share above is 20 (``PILOT_HOLDOUT_PERCENT``, the platform's decision 1: a 20% hold-out with
  one rule for both channels). A ``RENEWALS_HOLDOUT_PERCENT`` that is set still wins (RR-155).

``check_settings`` runs at start-up and refuses to start on a missing or wrong value. Every message
names the setting and never shows a value.
"""

from __future__ import annotations

import logging
import os
import re
import threading
from urllib.parse import urlsplit

from app.config import ConfigError, is_loopback

log = logging.getLogger("renewals.hd_events")

ENV_SWITCH = "HD_EVENTS"
ENV_URL = "HD_EVENTS_URL"
ENV_KEY = "HD_EVENTS_KEY"
ENV_HASH_SECRET_PREFIX = "HD_EVENTS_HASH_SECRET_"
ENV_HOLDOUT_PERCENT = "RENEWALS_HOLDOUT_PERCENT"
ENV_PILOT = "RENEWALS_PILOT"

PRODUCT = "renewals"
MIN_SECRET_LENGTH = 32
PILOT_HOLDOUT_PERCENT = 20
"""The hold-out share of a pilot when no share is set: decision 1 of the platform's metrics (a 20% hold-out,
one assignment rule for both channels), the same one in five as ``app.pilot.HOLDOUT_SHARE``."""
TENANT_ID = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}$")
"""The collector's rule for a tenant id."""

REGISTRY_KEY = "hd_tenant_id"
"""Optional key of a tenant in ``app/data/tenants.json``: its Halley Desk tenant id. Without it the
product's own tenant id is used."""

_said: set[str] = set()
_said_lock = threading.Lock()


def log_once(key: str, message: str, *args: object) -> None:
    """Log a warning the first time ``key`` is seen in this process, and never again."""
    with _said_lock:
        if key in _said:
            return
        _said.add(key)
    log.warning(message, *args)


def forget_logged() -> None:
    """Forget what ``log_once`` has said (for tests)."""
    with _said_lock:
        _said.clear()


def _raw(name: str) -> str:
    return (os.environ.get(name) or "").strip()


def enabled() -> bool:
    """True only when ``HD_EVENTS`` is exactly ``on``. Anything else is off."""
    return _raw(ENV_SWITCH).lower() == "on"


def events_url() -> str:
    """The collector's base address with no trailing slash. Raises ConfigError, naming the setting."""
    raw = _raw(ENV_URL)
    if not raw:
        raise ConfigError(f"{ENV_URL} is not set. It is needed while {ENV_SWITCH} is on.")
    try:
        parts = urlsplit(raw)
        host = parts.hostname or ""
        parts.port  # noqa: B018 - raises ValueError on a malformed port
    except ValueError:
        raise ConfigError(f"{ENV_URL} is not a web address.") from None
    if not host or parts.username or parts.password or parts.query or parts.fragment:
        raise ConfigError(f"{ENV_URL} must be a plain base address: no user, password, query or fragment.")
    if parts.scheme != "https" and not (parts.scheme == "http" and is_loopback(host)):
        raise ConfigError(f"{ENV_URL} must start with https (plain http is allowed on localhost only).")
    return raw.rstrip("/")


def credential() -> str:
    """The credential for the collector.

    The one place it is read, so that it can later be a token fetched from the identity service
    with no change to the sender. Raises ConfigError, naming the setting and never the value.
    """
    value = _raw(ENV_KEY)
    if not value:
        raise ConfigError(f"{ENV_KEY} is not set. It is needed while {ENV_SWITCH} is on.")
    if len(value) < MIN_SECRET_LENGTH:
        raise ConfigError(f"{ENV_KEY} must be at least {MIN_SECRET_LENGTH} characters.")
    return value


def hash_secret_name(hd_tenant_id: str) -> str:
    """The name of the variable that holds one tenant's hash secret."""
    return ENV_HASH_SECRET_PREFIX + re.sub(r"[^A-Z0-9]", "_", hd_tenant_id.upper())


def hash_secret(hd_tenant_id: str) -> str | None:
    """One tenant's hash secret, or None when it is not set (or too short to use)."""
    value = _raw(hash_secret_name(hd_tenant_id))
    return value if len(value) >= MIN_SECRET_LENGTH else None


def pilot_configured() -> bool:
    """True when ``RENEWALS_PILOT`` is ``on``. Raises ConfigError on a value that is neither on nor off."""
    raw = _raw(ENV_PILOT).lower()
    if raw not in ("", "off", "on"):
        raise ConfigError(f"{ENV_PILOT} must be on or off.")
    return raw == "on"


def holdout_percent() -> int:
    """The hold-out share for newly imported policies, 0 to 100. Raises ConfigError on a bad value.

    Not set: 20 (``PILOT_HOLDOUT_PERCENT``) while a pilot is configured (``RENEWALS_PILOT`` on), else 0.
    """
    raw = _raw(ENV_HOLDOUT_PERCENT)
    if not raw:
        return PILOT_HOLDOUT_PERCENT if pilot_configured() else 0
    if not raw.isascii() or not raw.isdigit() or int(raw) > 100:
        raise ConfigError(f"{ENV_HOLDOUT_PERCENT} must be a whole number from 0 to 100.")
    return int(raw)


def hd_tenant_id(product_tenant_id: str) -> str | None:
    """The Halley Desk tenant id of one of this product's tenants, or None when it has no usable one."""
    from app import tenancy

    row = tenancy._registry()["tenants"].get(product_tenant_id)
    if not isinstance(row, dict):
        return None
    value = row.get(REGISTRY_KEY, product_tenant_id)
    return value if isinstance(value, str) and TENANT_ID.fullmatch(value) else None


def served_tenants() -> tuple[tuple[str, ...], bool]:
    """The product tenants this deployment serves, and whether it serves one book only.

    One book: a deployment pinned to a tenant (``RENEWALS_TENANT_ID``) or on one database
    (``RENEWALS_DATABASE_URL``) serves its own tenant. Otherwise every configured tenant can be asked for.
    """
    from app import storage, tenancy

    one_book = tenancy.pinned_tenant_id() is not None or storage.database_url() is not None
    return ((tenancy.deployment_tenant_id(),) if one_book else tenancy.configured_tenant_ids()), one_book


def reporting_tenants() -> tuple[str, ...]:
    """The product tenants whose hash secret must be set while events are on.

    A one-book deployment: its own tenant. A deployment that serves every configured tenant: those whose
    entry in ``app/data/tenants.json`` names an ``hd_tenant_id``. The sample tenants without one send
    events only when their secret happens to be set.
    """
    from app import tenancy

    served, one_book = served_tenants()
    registry = tenancy._registry()["tenants"]
    return tuple(
        tenant for tenant in served
        if one_book or (isinstance(registry.get(tenant), dict) and REGISTRY_KEY in registry[tenant])
    )


def check_settings() -> None:
    """Called at start-up. Does nothing while events are off; raises ConfigError on a missing or wrong setting."""
    from app import tenancy

    switch = _raw(ENV_SWITCH).lower()
    if switch in ("", "off"):
        return
    if switch != "on":
        raise ConfigError(f"Refusing to start: {ENV_SWITCH} must be on or off.")
    try:
        events_url()
        credential()
        pilot_configured()
        holdout_percent()
    except ConfigError as error:
        raise ConfigError(f"Refusing to start: {error}") from None
    for product_tenant in tenancy.configured_tenant_ids():
        tenant = hd_tenant_id(product_tenant)
        if tenant is None:
            raise ConfigError(
                f"Refusing to start: the tenant {product_tenant} has no valid {REGISTRY_KEY} in app/data/tenants.json."
            )
        name = hash_secret_name(tenant)
        if _raw(name) and hash_secret(tenant) is None:  # set but too short: wrong, not merely missing
            raise ConfigError(f"Refusing to start: {name} must be at least {MIN_SECRET_LENGTH} characters.")
    for product_tenant in reporting_tenants():
        tenant = hd_tenant_id(product_tenant)
        if tenant is None:
            raise ConfigError(
                f"Refusing to start: the tenant {product_tenant} has no valid {REGISTRY_KEY} in app/data/tenants.json."
            )
        if hash_secret(tenant) is None:
            raise ConfigError(
                f"Refusing to start: {hash_secret_name(tenant)} is not set. It is needed while {ENV_SWITCH} is on, "
                f"for the tenant {product_tenant} this deployment serves."
            )
