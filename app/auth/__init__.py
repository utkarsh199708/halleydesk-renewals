"""Console sign-in: local users, roles, sessions and per-tenant settings (RR-22, T-44).

Off unless ``RENEWALS_AUTH`` is on. While it is off nothing here runs on a request: the demo and the
access code (D-19) behave exactly as before. While it is on, the access gate in ``app.security`` hands
every request to ``app.auth.gate``, which asks for a signed-in user, checks the route's minimum role
(``app.auth.roles``) and the CSRF check, and the access cookie alone opens nothing.

* Local usernames and passwords only: no single sign-on, no outside service, no email.
* Passwords are kept as salted scrypt hashes (``app.auth.passwords``), never in clear text.
* Five wrong passwords for one name within 15 minutes lock that name for 15 minutes.
* A session ends after 30 idle minutes, after 12 hours, or at sign-out.
* The first admin is made with ``python -m app.auth.bootstrap``, which prints nothing secret. After
  that an admin adds users, changes roles, switches users off and on and resets passwords under
  "Users and roles" on the /login page (``/api/auth/users`` and the routes under it).
* The demo users (``app.auth.demo``) exist and sign in only while ``RENEWALS_AUTH_DEMO_USERS`` is on.
* The Halley Desk shared sign-in (X-04, ``app.auth.shared``) is a second way in, off unless ``HD_SSO`` is on.
  See docs/halley-desk-sign-in.md.

Tenants: until the tenant id of RR-82 lands there is one tenant, ``default``.
"""

from __future__ import annotations

import os

from app.auth.roles import ROLES
from app.config import ConfigError

DEFAULT_TENANT = "default"

AUDIT_ACTIONS = (
    "auth_signed_in",           # detail {username, role, tenant_id}
    "auth_signed_out",          # detail {username, tenant_id, why}
    "auth_sign_in_failed",      # detail {username (a known name only, else None), known, reason}
    "auth_locked_out",          # detail {username (a known name only, else None), known, until}
    "auth_user_created",        # detail {username, role, tenant_id, by}
    "auth_role_changed",        # detail {username, from, to, by, tenant_id}
    "auth_user_switched_off",   # detail {username, by, tenant_id}; the user's open sessions end
    "auth_user_switched_on",    # detail {username, by, tenant_id}
    "auth_password_reset",      # detail {username, by, tenant_id}; the user's open sessions end
    "tenant_settings_changed",  # detail {tenant_id, by, changes: {field: {from, to}}}
    # X-04, the Halley Desk shared sign-in (app.auth.shared). hd_sub is the person's id there, never a token.
    "auth_hd_signed_in",        # detail {username, role, tenant_id, halley_desk_tenant, shared_roles, amr}
    "auth_hd_signed_out",       # detail {username, tenant_id, why}: signed out, back-channel, ended at a check
    "auth_hd_refused",          # detail {reason, tenant_id, hd_sub}: a dealer, a switched-off account, ...
    "auth_hd_user_linked",      # detail {username, tenant_id, matched_by: "email", hd_sub}
    "auth_hd_user_created",     # detail {username, role, tenant_id, hd_sub, by}
    "auth_user_email_set",      # detail {username, tenant_id, email_set, unlinked, by}; never the address
)
"""The audit actions this package writes. Never a password, a hash, a session id or a CSRF token."""

__all__ = ["AUDIT_ACTIONS", "DEFAULT_TENANT", "ROLES", "demo_users_enabled", "enabled"]

_ON = ("1", "true", "yes", "on")
_OFF = ("", "0", "false", "no", "off")


def _flag(name: str) -> bool:
    raw = (os.environ.get(name) or "").strip().lower()
    if raw in _ON:
        return True
    if raw in _OFF:
        return False
    raise ConfigError(f"{name} must be on or off, not {raw!r}.")


def enabled() -> bool:
    """True when console sign-in is on (``RENEWALS_AUTH``). Off by default; a bad value is an error."""
    return _flag("RENEWALS_AUTH")


def demo_users_enabled() -> bool:
    """True when the demo users may exist and sign in (``RENEWALS_AUTH_DEMO_USERS``). Off by default."""
    return _flag("RENEWALS_AUTH_DEMO_USERS")
