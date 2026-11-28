GATE PASSED

# Gate rr-22-console-auth, round 3

Gated commit: `2c8c85c` (`origin/rr-22-console-auth`), base `origin/main`. Fix commits this round: `31b3f27` (failing tests) and `2c8c85c` (fix).
No Anthropic key in this VM: the Claude-mode demo_check and llm_smoke were NOT run here. The orchestrator's separate local key step runs them.

## Results

| Step | Result |
|---|---|
| 1. Scope (`git diff origin/main...HEAD --stat`) | Pass. 18 files, all in the writer's list (`app/auth/*`, `app/api/auth.py`, `app/security.py`, `web/login.html`, `web/js/login.js`, `web/css/login.css`, `tests/test_rr44_*`). The fix round touched only `app/api/auth.py`, `app/auth/{__init__,bootstrap,roles,service}.py`, `web/{login.html,js/login.js,css/login.css}`, `tests/test_rr44_auth_routes.py` and the new `tests/test_rr44_auth_users.py`. No edits to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/demo-script.md, docs/KNOWN_ISSUES.md, scripts/*smoke*, scripts/demo_check.py. Nothing outside scope. |
| 2a. Targeted no-key pytest: the 4 `test_rr44_*` files plus every test file that imports `app.auth` / `app.security` or covers `/login` / the access code (enforcement, engine, foundation, labels, payments, pilot_report, policy, rr17_console_bulk, rr25_pause_api, rr71_neutrality, rr71_ranking_rules, rr79_dealer_credit, rr81_ops_docs, seed) | 818 passed, 0 failed (38.9 s) |
| 2b. `tests/test_hygiene.py` alone | 35 passed |
| 2c. Full no-key suite | Not run, as the round-3 rule says: the fix touched only files in the original list, and this is round 3. |
| 3. Simulated demo_check (port 4651, temp DB, throwaway access code, auth off by default) | 15/15 passed (0.4 s). Server stopped. |
| 4a. New tests against base code (`git archive origin/main` + branch test files) | `test_rr44_auth_users.py` and `test_rr44_auth_routes.py` fail at collection (no `app.auth`): fail as expected |
| 4b. New tests against the pre-fix commit `fa263b9` | 24 failed, 51 passed: the new user-management tests and route pins fail before the fix, as expected |
| 4c. Same tests on the branch | 75 passed |
| 4d. Adversarial HTTP probes (live server, `RENEWALS_AUTH=on`, ports 4652/4653) | All passed; details below |
| 4e. Browser check of the new admin controls (headless Chromium) | Pass: add user, switch off, reset password all work through `/login`; status line updates; password fields are cleared after each submit |
| 5. `git merge-tree --write-tree origin/main HEAD` | Clean (tree `cf967ad`), no conflicts |

## Previous finding 1: original probe now passes

Original problem: after the first admin, no user could be created, so viewer, operator and reviewer could never be used.

Re-probed through the real HTTP path with `RENEWALS_AUTH=on`, no demo flag, first admin made by `python -m app.auth.bootstrap --password-stdin`:

- **Bootstrap:** first run exits 0. A second run exits 1 with "An admin adds users under "Users and roles" on the /login page." That route now exists, so the message matches what the product does. The module docstrings in `app/auth/__init__.py`, `app/auth/bootstrap.py` and `app/auth/roles.py`, and the page text in `web/login.html`, all describe the new routes.
- **`POST /api/auth/users` (admin):** created one user of each role (viewer, operator, reviewer, admin): 201 each.
  - Audit: each one wrote `auth_user_created` with `by: gateadmin`, the role and the tenant.
  - Role table: the route has a row in `app/auth/roles.py` and a pin in `tests/test_rr44_auth_routes.py`.
- **Each new role on real console routes:**

  | Role | `GET /api/console/renewals` | `GET /api/console/renewals.csv` | `POST /api/demo/reset` | `GET /api/auth/users` |
  |---|---|---|---|---|
  | viewer | 200 | 403 | 403 | 403 |
  | operator | 200 | 403 | 403 | 403 |
  | reviewer | 200 | 200 | 403 | 403 |

- **Role changes:** a second admin demoted the first and promoted them back. Each change wrote `auth_role_changed` with `by`.

### Adversarial inputs (at least 3 per new rule)

**Create user, `POST /api/auth/users`:**
- No CSRF token: 403.
- Wrong token: 403.
- Same-origin `Origin` with no token: 403 (token-only under `/api/auth/`).
- Duplicate name in another case (`GVIEW`): 409.
- Role `superadmin`: 422.
- Short password: 422.
- Name `<script>`: 422.
- Numeric password: 422.
- JSON array body: 422.
- Extra `tenant_id: other` and `is_demo: true` in the body: ignored. The user was made in the admin's tenant, not as a demo user.
- Viewer, operator or reviewer creating an admin: 403.

**Switch off / on, `POST /api/auth/users/{name}/active`:**
- Switching a signed-in viewer off ended their live session: `/me` then showed signed_in false, the next API call got 401, and sign-in was refused with 401.
- Switching them back on let them sign in again (200).
- Switching yourself off: 409.
- The last active admin cannot demote themselves: 409.
- `active: "false"` and `active: 0`: 422.
- Unknown user: 404.
- `..%2Fgop`: 403 (no route).
- No CSRF token: 403.
- Lower roles: 403.

**Reset password, `POST /api/auth/users/{name}/password`:**
- Short or missing password: 422.
- No CSRF token: 403.
- A reset ended the user's open session. Afterwards the old password got 401 and the new one 200.
- A reset lifted a lockout: the user got 429 before the reset and 200 after it with the new password.
- Lower roles resetting the admin's password: 403.

**Secrets:**
- No password the probes used appears in the audit rows or in the server log (0 matches).
- `auth_user_switched_off`, `auth_user_switched_on` and `auth_password_reset` record only username, `by` and tenant.

## Findings

None blocking or should-fix.

Nits (fix if trivial, not required to pass):

1. **Nit:** an admin who resets their own password, using the "Reset a password" form on their own name, ends their own session (`service.reset_password` → `_end_sessions`). The page then shows "<name> has a new password and was signed out", but leaves the admin on a page whose next call gets 401. The page could send them to the sign-in form in that case, or say so plainly.
2. **Observation:** `set_active` checks for the last admin, but `by` can never switch themselves off and must be an active admin, so that branch cannot be reached through the API today. It is harmless defence in depth.

## Doc lines for the orchestrator

- RR-22: after the first admin (made by `python -m app.auth.bootstrap`), an admin adds users, changes roles, switches users off and on, and resets passwords under "Users and roles" on `/login`. The API is `POST /api/auth/users`, `POST /api/auth/users/{name}/role`, `/active` and `/password`; every one is admin-only, needs CSRF, and is audited with `by`. Switching a user off or resetting their password ends their open sessions.
- Claude-mode demo_check and llm_smoke for rr-22-console-auth still need the local key step.
