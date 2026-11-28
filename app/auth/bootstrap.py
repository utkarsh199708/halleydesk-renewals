"""Make the first admin of the console: ``python -m app.auth.bootstrap --username NAME``.

The password is asked for twice without echo, or read from the first line of standard input with
``--password-stdin`` (for a deploy script). It is never printed, logged or audited, and it is not
taken from the command line, where other users of the machine could see it.

Refuses when the tenant already has an admin. Every later user is added by an admin under
"Users and roles" on the /login page (or ``POST /api/auth/users``), where an admin also changes
roles, switches users off and on and resets passwords.
Exit codes: 0 made, 1 refused (an admin exists, or the name is taken), 2 bad input.
The database is ``RENEWALS_DB_PATH``, as for the app. Sign-in itself is switched on with RENEWALS_AUTH=on.
"""

from __future__ import annotations

import argparse
import getpass
import sys

from app import db
from app.auth import DEFAULT_TENANT, service, store


def _read_password(from_stdin: bool) -> str:
    if from_stdin:
        return sys.stdin.readline().rstrip("\r\n")
    first = getpass.getpass("Password for the first admin: ")
    second = getpass.getpass("The same password again: ")
    if first != second:
        raise ValueError("The two passwords are not the same.")
    return first


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.auth.bootstrap", description=__doc__.split("\n")[0])
    parser.add_argument("--username", required=True, help="the admin's username (3 to 40 small letters, digits, . _ -)")
    parser.add_argument("--password-stdin", action="store_true", help="read the password from standard input")
    args = parser.parse_args(argv)

    try:
        password = _read_password(args.password_stdin)
    except (ValueError, EOFError, KeyboardInterrupt) as error:
        print(f"No admin was made. {error}".strip(), file=sys.stderr)
        return 2

    conn = db.connect()
    try:
        store.ensure_schema(conn)
        if service.count_admins(conn, DEFAULT_TENANT) > 0:
            print(
                "No admin was made: this tenant already has an admin."
                ' An admin adds users under "Users and roles" on the /login page.',
                file=sys.stderr,
            )
            return 1
        try:
            user = service.create_user(conn, args.username, password, "admin", by="bootstrap")
        except service.UserError as error:
            print(f"No admin was made. {error}", file=sys.stderr)
            return 1 if error.status == 409 else 2
    finally:
        conn.close()
    print(f"Made the first admin {user.username!r} for tenant {user.tenant_id!r}. Sign in at /login.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
