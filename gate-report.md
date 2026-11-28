GATE FAILED

# Cloud gate: RR-22 console sign-in, roles and tenant settings (`rr-22-console-auth`), round 2

Head checked: `fa263b9` (detached, read-only). Diff: `git diff origin/main...HEAD`. The branch is 0 commits behind origin/main.

**No fix round has landed.** `origin/rr-22-console-auth` is still at `fa263b9`. That is the same commit round 1 gated (see `origin/gate-rr-22-console-auth-r1`, report commit `4a9ef38`, parent `fa263b9`). Nothing was committed after `fa263b9 RR-22 Give the RR-24 pilot report routes a minimum role`. So the round-1 finding still stands, unchanged.

No Anthropic key in this VM: Claude-mode demo_check and llm_smoke were **not run here**. The orchestrator's local key step runs them.

## Results

| # | Check | Result |
|---|-------|--------|
| R1 | Round-1 finding 1 (no way to add a user after the first admin) | **Still fails.** Reproduced live, details below. |
| 1 | Diff scope (`--stat`) | Same 17 files as round 1, all in the writer's list. No fix commits, so nothing was added outside scope. No edits to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/demo-script.md, docs/KNOWN_ISSUES.md, scripts/*smoke* or scripts/demo_check.py. |
| 2a | Tests that fix commits touched or that import changed modules | There are no fix commits. The branch's own files were re-run: `tests/test_rr44_auth_api.py`, `tests/test_rr44_auth_passwords.py`, `tests/test_rr44_auth_routes.py` and `tests/test_hygiene.py` together gave **179 passed**. |
| 2b | tests/test_hygiene.py on its own | Pass: 35 passed. |
| 2c | Full no-key suite | Not re-run. This is round 2, and nothing changed outside the original list, because nothing changed at all. Round 1 ran it on this same commit: 6611 passed. |
| 3 | Simulated demo_check, auth off (port 4651, temp DB, throwaway access code) | Pass: **15/15** in 0.5 s. Server stopped. |
| 4 | Adversarial probes | Round 1's 63 HTTP probes ran on this same commit and were not repeated. Only the finding-1 probe was re-run (below). |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean (exit 0), no conflicting files. |

### Finding 1 reproduced (port 4652, temp DB, `RENEWALS_AUTH=on`, no demo flag)
- `python -m app.auth.bootstrap --username gate-admin --password-stdin` exited 0 and printed only the name and tenant.
- A second bootstrap (`gate-second`) exited 1 with "No admin was made: this tenant already has an admin. Ask them to add users."
- Signed in as `gate-admin` (200). `GET /api/auth/users` returned `['gate-admin']`.
- Tried to create `gate-viewer`, with a valid session, Origin and CSRF token. POST and PUT to each of these got 403, because no route with a role exists:
  - `/api/auth/users`
  - `/api/auth/users/gate-viewer`
  - `/api/auth/users/create`
  - `/api/auth/user`
- The CSRF token itself was valid: `POST /api/auth/users/gate-viewer/role` got 404 "There is no such user."
- `/login` and `web/js/login.js` still have no control to add, switch off or reset a user.
- `GET /api/auth/users` afterwards still returned `['gate-admin']`.
- The messages that point at the missing feature are all still present:
  - `app/auth/bootstrap.py:48`: "Ask them to add users."
  - `app/auth/bootstrap.py:7`: "later users and roles are managed by that admin on the sign-in page"
  - `app/auth/service.py:230`: "Make another admin first."
- Server stopped.

## Findings

1. **Should-fix (carried over from round 1, not addressed): there is no way to create a user after the first admin, so the roles cannot be used in a real deployment.**
   - **What is missing:** `service.create_user` is called only by `app/auth/bootstrap.py` and `app/auth/demo.py`. There is no API route and no page control to add a user, switch one off or reset a password.
   - **Why the roles are unreachable:** the bootstrap refuses once an admin exists, and the demo users are for demos only. So with `RENEWALS_AUTH=on` and no demo flag, the only account that can ever exist is the first admin. The viewer, operator and reviewer roles, and the role-change audit, cannot be reached.
   - **Messages that point at missing features:** the three listed above, all still present.
   - **Fix:** add an admin-only create-user route, for example `POST /api/auth/users` with {username, role, password}. It needs its own row in `app/auth/roles.py`, a pin in `tests/test_rr44_auth_routes.py`, CSRF, and an `auth_user_created` audit with `by`. Better still, also add switch-off. Or let the bootstrap CLI add further users when the machine's operator runs it. Either way, make the three messages match what exists.
   - **Writer must push a fix commit on `rr-22-console-auth`** before round 3.

## Doc lines for the orchestrator
- None new. Round 1's route -> minimum role table (in `origin/gate-rr-22-console-auth-r1:gate-report.md`) still holds for `fa263b9`. Extend it with the create-user row once that route exists.
