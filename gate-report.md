GATE FAILED

# Cloud gate: RR-22 console sign-in, roles and tenant settings (`rr-22-console-auth`), round 1

Head checked: `fa263b9` (detached, read-only). Diff: `git diff origin/main...HEAD`. The branch is 0 commits behind origin/main.
No Anthropic key in this VM: Claude-mode demo_check and llm_smoke were **not run here**. The orchestrator's local key step runs them.

## Results

| # | Check | Result |
|---|-------|--------|
| 1 | Diff scope (`--stat`, 17 files) | Pass. Every file is in the writer's list. `app/api/auth.py` and `web/login.html` were listed as NEW but already existed on main (they serve `/login`). Extending them is justified. `app/main.py` is unchanged because the auth router was already included. No edits to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/demo-script.md, docs/KNOWN_ISSUES.md, scripts/*smoke*, scripts/demo_check.py, app/engine, app/ai, app/payments, web/js/console*.js or existing test_rr22*.py files. |
| 2a | Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 .venv/bin/python -m pytest -q -p no:cacheprovider`) | Pass: **6611 passed** in 343 s, 0 failed, 0 skipped. The real-Chrome ui_smoke tests also passed. |
| 2b | tests/test_hygiene.py on its own (run with the 3 new files) | Pass: 179 passed. |
| 3 | Simulated demo_check, auth off (port 4651, temp DB, throwaway access code) | Pass: **15/15** in 0.6 s. Server stopped. |
| 4a | New tests against a `git archive origin/main` copy | Fail as expected: all 3 files (`test_rr44_auth_api.py`, `_passwords.py`, `_routes.py`) error at collection with `ModuleNotFoundError: app.auth`. |
| 4b | New tests on the branch | Pass. |
| 4c | Adversarial checks over real HTTP, auth on (port 4652, temp DB, bootstrap admin) | 63/63 behaved correctly (details below). Server stopped. |
| 4d | Real Chrome, auth on with demo users (port 4653) | Pass. Signed-out /console goes to /login. A viewer reads the console, but a viewer POST gets 403 and the CSV gets 403. An operator's same-origin browser fetch POST without a token gets 200 (the Origin fallback works for console.js). An operator demo reset gets 403. Sign-out works, then the API returns 401. No page errors. Server stopped. |
| 4e | Bootstrap CLI | Pass. Prints only the username and tenant. Exit 1 when an admin already exists. Exit 2 for a bad name or weak password. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean (exit 0), no conflicting files. |

Adversarial inputs tried over HTTP (all refused or handled as the rules say):
- **Gate, signed out:** API 401, pages and static files go to /login (303). Also tried: HEAD, OPTIONS, a trailing slash, `//api/...`, `/pay/..%2Fapi%2Fdemo%2Freset`, `/pay/x/y`, and a valid access-code cookie alone. The PDF route without a token gets 403.
- **Forged session cookies:** `x.y`, a well-formed but unsigned value, `..`, `a.b.c`, `%00.%00`. All 401.
- **Sign-in:**
  - A name with mixed case and spaces is normalised and accepted.
  - Bodies that are not JSON (400), a list (422), a null password (422) or a 100 kB password (413 from the body cap) are refused.
  - A cross-site Origin, `Sec-Fetch-Site: cross-site`, and a cross-site no-script form post all get 403.
- **Cookies:** HttpOnly + SameSite=Strict session cookie. The CSRF cookie is readable by script, as designed.
- **CSRF:** These all get 403:
  - no token
  - a wrong token
  - an empty token header
  - `Origin: null`
  - a look-alike Referer host
  - another port
  - an https/http scheme mismatch
  - an Origin-only request to an `/api/auth/*` route

  A same-origin request without a token, outside `/api/auth`, gets 200.
- **Tenant settings:** These all get 422:
  - a newline in the display name
  - 81 characters
  - an unknown mode
  - 25:00
  - trailing SQL text
  - an unknown field (`tenant_id`)
  - `{}`
  - `[1]`
  - an empty name

  A display name `<img onerror>` is stored as text, and login.js writes it with textContent.
- **Roles:** An unknown user gets 404, a bad role 422. Demoting the last admin gets 409. `..%2F` in the user path gets 403 (no role). An uppercase username is normalised.
- **Sign-out:** The old cookie is dead after sign-out (401).
- **Lockout:** After 5 wrong passwords the right password gets 429, also for a case variant of the name.

## Route -> minimum role (as implemented in `app/auth/roles.py`, pinned by `tests/test_rr44_auth_routes.py`)
- **open:**
  - `/healthz` and `/api/healthz`
  - GET and POST `/login`
  - GET `/pay/{token}` and POST `/pay/{token}/submit`
  - GET `/api/policies/{id}/pdf`
  - POST `/api/auth/login` and GET `/api/auth/me`
  - the login static files
- **viewer:** every console, dealer, ranking, sim and pilot read; GET tenant-settings; logout; every page and static file.
- **operator:** baseline, remind, takeover, release, reply, bulk reminders, pause incident and check, sim inbound, `/api/payments/callback`.
- **reviewer:** the CSV and HTML exports, ranking log and export, pause resume.
- **admin:** demo reset, users list, role change, PUT tenant-settings.
- **closed:** any API path not listed (403 with a session, 401 without).

## Findings

1. **Should-fix: there is no way to create a user after the first admin, so the roles cannot be used in a real deployment.**
   - **What is missing:** `service.create_user` is called only by `app/auth/bootstrap.py` and `app/auth/demo.py`. There is no API route and no page control to add a user. There is also no way to switch a user off or reset a password.
   - **Why the roles are unreachable:** the bootstrap refuses once the tenant has an admin. The demo users are documented as "never switch on for a real deployment". So with `RENEWALS_AUTH=on` and no demo flag, the only account that can ever exist is the first admin. The viewer, operator and reviewer roles, and the role-change audit, cannot be reached.
   - **Messages that point at missing features:**
     - the bootstrap refusal: "Ask them to add users."
     - the bootstrap module text: "later users and roles are managed by that admin on the sign-in page"
     - the last-admin refusal: "Make another admin first."
   - **Seen live:** after bootstrapping `gate-admin`, `GET /api/auth/users` lists one user and nothing can add a second.
   - **Fix:** add an admin-only create-user route, with its own row in the route table and a test. It takes username, role and an initial password, and is audited as `auth_user_created` with `by`. Better still, also add switch-off. Or let the bootstrap CLI add further users when run by the operator of the machine. Either way, make the messages match.

## Observations (not blocking; for the orchestrator)
- **O1. Two open lists can drift apart.** The auth gate keeps its own open list (`roles.ROUTE_ROLES`, `OPEN_ASSETS`) and does not consult `security.is_open_path`. A route another branch opens in `is_open_path` stays closed while auth is on. For example, `rr-codexfix-59-whatsapp` opens `/webhooks/whatsapp` for Meta's callback. A non-API GET path such as that webhook's verify GET silently becomes "viewer", so the routes test will not flag it. Only its POST will fail the routes test.
- **O2. Any visitor can block all sign-ins.** The global limiter (10 wrong tries a minute across all visitors, reused from the access code) lets one anonymous client keep every sign-in refused with 429, including the admin's. This is intended and tested. The per-name lockout likewise lets anyone lock a known name for 15 minutes. It is acceptable for a pilot but worth an ops note.
- **O3. New audit actions are not in the catalogue.** The new audit actions (`auth_*`, `tenant_settings_changed`) are listed in `app/auth/__init__.py:AUDIT_ACTIONS` but not in `app/audit.py` `ACTIONS`, a file outside the writer's list. A follow-up should add them so the catalogue and any audit filter know them.
- **O4. The tenant settings are not used yet.** They are stored, served and audited, but the scheduler and the assistant still read env settings, as the module text says. One `default` tenant is used: PR #63 is not on main.
- **O5. A proxy that rewrites Host breaks console changes.** The CSRF fallback for the existing console pages compares Origin or Referer with the `Host` header (and X-Forwarded-Proto). Behind a reverse proxy that rewrites Host, every console POST would get 403. The hosting branches should keep the original Host.
- **O6. `/api/payments/callback` needs an operator session and CSRF while auth is on.** It needs the access cookie on main too, so behaviour is unchanged. A real provider callback will need it opened deliberately.

## Doc lines the orchestrator should add
- "With `RENEWALS_AUTH=on`, every new route must get a row in `app/auth/roles.py` `ROUTE_ROLES` and in `tests/test_rr44_auth_routes.py` `EXPECTED` (a pinned table), or it answers 403. Open branches that add routes: `rr-78-transcript-audit` (counts, sample, worksheets, transcripts), `rr-75-grievances` (grievances), `rr-codexfix-59-whatsapp` (`/webhooks/whatsapp`: must be `open` in the auth gate as well as in `security.is_open_path`)."
- "Console sign-in is off by default. First admin: `python -m app.auth.bootstrap --username NAME [--password-stdin]`. Demo users (`RENEWALS_AUTH_DEMO_USERS=on`) have published fake passwords. Never switch the demo flag on outside a demo."
- "Behind a reverse proxy with sign-in on, keep the original `Host` header and set `X-Forwarded-Proto`, or console changes fail the CSRF check."
- "Claude-mode demo_check and llm_smoke for rr-22-console-auth r1: not run in the cloud gate (no key). Run them in the local key step."
