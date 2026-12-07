# Halley Desk sign-in for the console (X-04, Jira RR-149)

People of a Halley Desk tenant can open the Ria Renewals console with their Halley Desk account, the
same account they use for the other Halley Desk products. It is off by default. While it is off, nothing
changes: the four `/auth/hd/` addresses answer 404, the app makes no call to the identity service, and
the console sign-in (`RENEWALS_AUTH`), the demo users and the access code work exactly as before.

The code: `app/auth/shared.py` (this product's rules), `app/api/hd_sign_in.py` (the four addresses),
`app/auth/hd_sso.py` (the platform's helper, an unedited copy; see "The helper" below).

## Switching it on

1. Ask the platform team for the `renewals` client secret of the identity service, and for the tenant
   alias of the tenant this deployment serves (for the demo: `demo-motors`).
2. Link that alias to this deployment's own tenant in `app/data/tenants.json`, with the
   `hd_tenant_id` key. The demo tenant already has it:
   ```json
   "demo": { ..., "hd_tenant_id": "demo-motors", ... }
   ```
   The value is 2 to 63 small letters, digits or hyphens, and does not start with a hyphen. It is the
   one key that names a tenant's Halley Desk tenant: outcome events (X-10) read the same key.
3. Give existing users their email addresses (see "Existing users" below), so they keep their own
   user when they first sign in with Halley Desk.
4. Set the settings below and restart. The app refuses to start, with a message naming the problem, when
   a setting is missing or wrong.

The login page then shows a "Sign in with Halley Desk" button above the password form. The button
appears only when the server says the Halley Desk sign-in is on (`/api/auth/me` returns `halley_desk.on`).

## Settings

The `HD_SSO_*` names are the same in every Halley Desk product.

| Setting | Meaning |
| --- | --- |
| `HD_SSO` | `on` to switch the Halley Desk sign-in on. Default `off`. |
| `HD_SSO_ONLY` | `on` to switch the password sign-in off, so the only way in is Halley Desk. Needs `HD_SSO=on`. Default `off`. |
| `HD_SSO_ISSUER` | The identity service's address, for example `http://localhost:8180/realms/halleydesk` in development. |
| `HD_SSO_CLIENT_ID` | Must be `renewals`. |
| `HD_SSO_CLIENT_SECRET` | The `renewals` client secret. At least 32 characters. Keep it in the secret store, never in a file in the repository. |
| `HD_SSO_TENANT` | The identity service's alias of this deployment's own tenant. See "Tenants". |
| `HD_SSO_PUBLIC_URL` | The console's own address as the browser sees it, for example `http://localhost:4300`. The identity service sends people back to `<this>/auth/hd/callback`. With an `https://` address the cookies are marked Secure. |
| `RENEWALS_AUTH` | Must be `on`: the Halley Desk sign-in is a way into the console sign-in and uses its roles and checks. |

The identity service must know the console's addresses for the `renewals` client: the callback
`<HD_SSO_PUBLIC_URL>/auth/hd/callback`, the address people return to after signing out
(`<HD_SSO_PUBLIC_URL>/login`), and the back-channel sign-out address
`<HD_SSO_PUBLIC_URL>/auth/hd/backchannel-logout`.

### The access code

With `HD_SSO=on` the access code (`RENEWALS_ACCESS_CODE`) is not checked. `HD_SSO=on` needs
`RENEWALS_AUTH=on`, and with the console sign-in on the access gate (`AccessGateMiddleware` in
`app/security.py`) hands every request to the sign-in gate (`app/auth/gate.py`) and never looks at the
code or its cookie. That is how `RENEWALS_AUTH=on` already worked before X-04; the Halley Desk sign-in
does not add the code back. The console is then protected by the sign-in and the roles alone, with or
without `HD_SSO_ONLY=on`. Do not count on the access code as a second gate in front of the Halley Desk
sign-in. The app still refuses to start without an access code when other machines can reach it: the
code must be set, but it opens nothing and is not needed to reach the sign-in.

## The four addresses

| Address | What it does |
| --- | --- |
| `GET /auth/hd/login?return_to=/console` | Sets a short-lived state cookie and sends the browser to the identity service. |
| `GET /auth/hd/callback` | Checks the answer (the helper's checks, then this product's), finds or makes the person's user, starts the session and sends the browser back to `return_to`. A person who may not come in sees a plain page saying why, with a link to sign out. |
| `POST /auth/hd/backchannel-logout` | The identity service says a person signed out somewhere: their sessions here end. |
| `GET /auth/hd/logout` | Ends the session here, then sends the browser to the identity service to sign out of every product. |

They are listed as open in `app/auth/roles.py`: the person is not signed in yet when they use them, and
the back-channel address is called by the identity service, not by a browser.

## Roles

The console role comes from the person's Halley Desk role at every sign-in and every check, not from
the user's stored role. A person with several roles gets the highest console role they map to.

| Halley Desk role | Console role |
| --- | --- |
| administrator | admin |
| operations | operator |
| finance | viewer |
| compliance | reviewer |
| read-only | viewer |
| dealer | refused: "Your Halley Desk account is a dealer account. Ria Renewals has no dealer view, so a dealer account cannot open the console." |

A dealer is refused even when they also hold another role. A person with no role that maps is refused.
A person whose Halley Desk account does not list `renewals` among their products is refused.

## Tenants

The console holds several tenants in one deployment (`app/data/tenants.json`); each tenant has its own
database. The identity service tells the console which tenant a person belongs to, and that is the only
thing that decides it:

- A person is let in only when their tenant is one this deployment holds: a registry tenant whose
  `hd_tenant_id` names it. When the deployment is pinned (`RENEWALS_TENANT_ID`), only the pinned
  tenant is held. Anyone else is refused ("wrong tenant").
- The session's tenant is the person's tenant. The `X-Tenant-ID` header is ignored on every address
  for a Halley Desk session: the app replaces it with the session's tenant before anything else reads it.
  A session cookie names its tenant and is only looked up in that tenant's own database.
- `HD_SSO_TENANT` names this deployment's own tenant (the pinned one, otherwise `demo`), as the
  identity service calls it. The app refuses to start when it does not match that tenant's
  `hd_tenant_id`. It does not narrow who can sign in on a deployment that is not pinned: to serve
  one tenant only, pin the deployment.
- With `RENEWALS_DATABASE_URL` set (one shared PostgreSQL database), the app refuses to start with
  `HD_SSO=on` unless the deployment is pinned, because the tenants would not each have their own database.

The platform helper checks the tenant against one fixed `HD_SSO_TENANT`. The console subclasses the
helper's client and changes only that one check, to "a tenant this deployment holds"; every other check
of the helper runs unchanged. The helper itself was not changed.

## Sessions

- A Halley Desk session lasts at most 12 hours and ends after 30 minutes without use.
- The person's account is checked again with the identity service when the token says to (every few
  minutes). A changed role takes effect then; a removed product, a removed role, a dealer role, a moved
  tenant, a switched-off account or a session ended at the identity service ends the session here.
- If the identity service cannot be reached at a check, the session carries on for up to 10 minutes,
  trying again every 30 seconds; after that it ends.
- Signing out in the console (`/auth/hd/logout`, or the console's sign-out button, which goes there)
  ends the session here and at the identity service. Signing out in another product ends it here too,
  through the back-channel address.
- The session is kept in the `hd_sessions` table of the tenant's database. Only a digest of the cookie is
  stored; the identity service's tokens are stored sealed with the client secret.

## Existing users

Users made before X-04 have no email address, and nothing links them to a Halley Desk person. At a
person's first Halley Desk sign-in the console looks in the person's own tenant only:

1. for the user already linked to that person (`hd_sub`);
2. otherwise for the user whose email address is the person's verified email address, ignoring case.
   That user is linked to the person and the link is audited (`auth_hd_user_linked`). The user's id,
   username, stored role and password do not change; their password keeps working unless
   `HD_SSO_ONLY=on`.
3. otherwise a new user is made in that tenant, named after the email address, with no password
   (`auth_hd_user_created`).

A user is not linked, and the person sees a page saying why, when it is a demo user, is switched off,
is already linked to another person, or shares its email address with another user.

### Removing or demoting a person

Removing a person at Halley Desk does not remove their console user. The Halley Desk sign-in never
changes a user's stored role or password and never switches a user off. When a person is switched off
at Halley Desk, or loses the `renewals` product or their role there, their Halley Desk session here ends
(see "Sessions") and they cannot start a new one. What stays behind in `auth_users`:

- A user linked by email (step 2) keeps their console password and their stored role. Unless
  `HD_SSO_ONLY=on`, that person can still sign in on the password form, with the stored role, after they
  were removed at Halley Desk. A demotion at Halley Desk lowers the role of their Halley Desk session
  only: on the password form they still get the stored role.
- A user made by the Halley Desk sign-in (step 3) has no password, so the password form does not let
  them in. Its `auth_users.role` is the console role of that person's first Halley Desk sign-in and is
  not updated when their Halley Desk role changes. The stored role is what the "Users and roles" list
  shows, and what the user would get on the password form if an admin later gave it a password.

So off-boarding a person takes two steps: remove them at Halley Desk, and switch off their user in the
console ("Users and roles" on the `/login` page, or `POST /api/auth/users/{name}/active`). A switched-off
user cannot sign in with a password or with Halley Desk. To demote a person, also change the stored role
of their user. The other way is to run with `HD_SSO_ONLY=on`: the password form is then off, the only way
in is Halley Desk, and the role is the Halley Desk role at every check.

Set or change a user's email address with:

```
python -m app.auth.set_email --username sample-ops --email sample.ops@demo-motors.example
python -m app.auth.set_email --username sample-ops --clear
python -m app.auth.set_email --username sample-ops --unlink
```

`--tenant <tenant id>` picks another tenant (default: the deployment's own). `--unlink` forgets the
linked person and ends their Halley Desk sessions, for a user linked to the wrong person. Every change
is audited (`auth_user_email_set`) without the address itself.

## The database change

Migration `0149_auth_users_halley_desk` adds `email` and `hd_sub` to `auth_users` (with a unique index on
`hd_sub`) and adds the `hd_sessions` table. It is in `migrations/` for `python -m app.storage.migrate`,
and the app also applies it itself (`ensure_schema` in `app/auth/store.py`), so it works whichever runs
first. The app does not apply it at start-up. It applies it to a tenant's database on the first
`ensure_schema` call for that database: the first time the console sign-in or the Halley Desk sign-in
reads or writes users or sessions there. Each tenant has its own database, so a tenant nobody has used
since the change gets it then, not before. It is recorded once in `schema_migrations` either way. It
only adds; nothing is removed or rewritten.

## The helper

`app/auth/hd_sso.py` and `tests/hd_sso_fake.py` are byte-for-byte copies of the platform's Python helper
and its stand-in identity service (VERSION 1.0.2). A test fails if either is edited. To update them, copy
the new files from the platform and record their new digests in `tests/test_x04_shared_sign_in.py`.

## Tests

- `tests/test_x04_shared_sign_in.py` drives the real addresses against the stand-in identity service,
  inside the test process.
- `tests/test_x04_with_halley_desk_live.py` runs the sign-in through the real identity service's pages.
  It is skipped unless the service is running and `HD_IDENTITY_DIR` names the platform's `identity`
  folder of that service (or a `platform/identity` folder next to this repository has its `.env`).
  It makes its own `test-` tenant and sample people and deletes them afterwards.

## Not checked

- The back-channel sign-out from the real identity service: it needs the console listening on a port
  the service can reach. It is tested with the stand-in service only. The real flow tests sign-out
  started from the console.
- A real browser: the live test answers the identity service's pages with a small scripted browser, not
  Chrome or Safari, and does not load the console's own pages.
- PostgreSQL: the migration and the session table were run on SQLite only.
- Several app instances: the check claim (`claimed_until`) keeps two requests from checking the same
  session at once within one database, but was not tested across processes.
- A second gate in front of the Halley Desk sign-in: there is none. See "The access code" above.
- A tenant other than the demo tenant linked in `app/data/tenants.json`: only `demo` is linked. The
  tests link a second tenant for themselves.
