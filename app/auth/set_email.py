"""Set a console user's email address, for the Halley Desk shared sign-in (X-04).

    python -m app.auth.set_email --username NAME --email ADDRESS [--tenant TENANT]
    python -m app.auth.set_email --username NAME --clear [--tenant TENANT]
    python -m app.auth.set_email --username NAME --unlink [--tenant TENANT]

Users made before X-04 have no email address. At a person's first Halley Desk sign-in the console finds
their user by the verified email address, ignoring case; a user with no address is not found, and a new
user is made instead. So fill in the address of each existing user who will sign in with Halley Desk,
before they do.

* ``--email`` stores the address (trimmed, lower case). Refused when another user of the tenant has it.
* ``--clear`` removes the address.
* ``--unlink`` forgets the Halley Desk person the user was linked to (``hd_sub``), for a user linked to the
  wrong person. Their open Halley Desk sessions end; the next sign-in links again by email.

``--tenant`` is a tenant id of app/data/tenants.json (default: the deployment's own tenant, the pinned
one or demo). The database is ``RENEWALS_DB_PATH``, as for the app. The change is audited
(``auth_user_email_set``) without the address. Exit codes: 0 done, 1 refused, 2 bad input.
"""

from __future__ import annotations

import argparse
import re
import sys

from app import audit, clock, db, tenancy
from app.auth import service, store

EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[^@\s.]{1,63}$")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.auth.set_email", description=__doc__.split("\n")[0])
    parser.add_argument("--username", required=True, help="the console username")
    what = parser.add_mutually_exclusive_group(required=True)
    what.add_argument("--email", help="the person's email address")
    what.add_argument("--clear", action="store_true", help="remove the email address")
    what.add_argument("--unlink", action="store_true", help="forget the linked Halley Desk person")
    parser.add_argument("--tenant", help="a tenant id of app/data/tenants.json (default: this deployment's own)")
    args = parser.parse_args(argv)

    name = service.normalise_username(args.username)
    if name is None:
        print("That is not a username.", file=sys.stderr)
        return 2
    email = None
    if args.email is not None:
        email = args.email.strip().lower()
        if len(email) > 254 or not EMAIL.match(email):
            print("That is not an email address.", file=sys.stderr)
            return 2
    tenant_id = args.tenant or tenancy.deployment_tenant_id()
    try:
        tenancy.tenant_config(tenant_id)
    except tenancy.UnknownTenant:
        print(f"There is no tenant {tenant_id!r} in app/data/tenants.json.", file=sys.stderr)
        return 2
    with tenancy.tenant_scope(tenant_id):
        return _change(name, email, args.clear, args.unlink, tenant_id)


def _change(name: str, email: str | None, clear: bool, unlink: bool, tenant_id: str) -> int:
    conn = db.connect()
    try:
        store.ensure_schema(conn)
        with db.transaction(conn):
            row = conn.execute("SELECT * FROM auth_users WHERE username = ?", (name,)).fetchone()
            if row is None:
                print(f"There is no user {name!r} in tenant {tenant_id!r}.", file=sys.stderr)
                return 1
            if email is not None:
                taken = [
                    other["username"] for other in conn.execute(
                        "SELECT username, email FROM auth_users WHERE email IS NOT NULL AND username <> ?", (name,)
                    )
                    if str(other["email"]).strip().lower() == email
                ]
                if taken:
                    print(f"User {taken[0]!r} already has that email address.", file=sys.stderr)
                    return 1
                conn.execute("UPDATE auth_users SET email = ?, updated_at = ? WHERE username = ?",
                             (email, clock.iso(), name))
            elif clear:
                conn.execute("UPDATE auth_users SET email = NULL, updated_at = ? WHERE username = ?",
                             (clock.iso(), name))
            else:
                conn.execute("UPDATE auth_users SET hd_sub = NULL, updated_at = ? WHERE username = ?",
                             (clock.iso(), name))
                conn.execute("DELETE FROM hd_sessions WHERE username = ?", (name,))
            audit.record(
                conn, None, "system", "auth_user_email_set",
                {"username": name, "tenant_id": row["tenant_id"], "email_set": email is not None,
                 "unlinked": unlink, "by": "set_email"},
            )
    finally:
        conn.close()
    done = "unlinked from Halley Desk" if unlink else ("given an email address" if email else "left with no email address")
    print(f"User {name!r} of tenant {tenant_id!r} was {done}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
