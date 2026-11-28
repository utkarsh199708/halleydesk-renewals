GATE PASSED

# Gate report: rr-22-console-auth, round 4 (cloud, no key)

Branch head judged: `cd5c865` (detached `origin/rr-22-console-auth`), base `origin/main` = `c45c29d` (merge-base equals origin/main, so the branch is not stacked).
Fix commits this round: `5f9fe42` (failing test), `417b8f7` (fix), then `cd5c865` (plain merge of origin/main).

## Results

| # | Check | Result |
|---|-------|--------|
| 0 | Previous findings | Round 3 had none blocking or should-fix. Round 4 fixes a new problem the writer found: with an access code set and sign-in on, RR-78's own `require_console_access` returned 401 to a signed-in reviewer. Reproduced on the test-only commit `5f9fe42`: `test_with_an_access_code_set_a_reviewer_still_reaches_the_transcript_review` fails (`assert 401 == 200` on `/api/review/counts`). Passes on HEAD. |
| 1 | Diff scope (`git diff origin/main...HEAD --stat`, 19 files) | Every file is in the allowed list except `app/api/review.py` (+3/-1: `from app import auth, security`, plus `if auth.enabled(): return` in `require_console_access`). That edit is allowed: the task permits "a few lines to put the existing console access-code check behind a role check ONLY when auth is enabled", and the fix commit message describes it. `app/api/auth.py` already exists on main (the D-19 access-code login) and was extended rather than created; earlier rounds accepted this. No edits to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/demo-script.md, docs/KNOWN_ISSUES.md, scripts/*smoke*, scripts/demo_check.py, app/engine, app/ai, app/payments, web/js/console*.js or .claude. |
| 2 | Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 .venv/bin/python -m pytest -q -p no:cacheprovider`) | **7042 passed** in 281.66 s, 0 failed, 0 skipped (the real-Chrome ui_smoke tests ran and passed). The full suite was run because the fix touched a file outside the original list (`app/api/review.py`). |
| 2b | tests/test_hygiene.py alone | 35 passed |
| 2c | Test files the fix touched or that import a changed module (test_rr44_auth_api/routes, test_rr78_api, test_rr78_gate_fixes, test_rr78_gate_round3..6, test_rr78_review_round7) | All pass (in the full run) |
| 3 | Simulated demo_check, port 4651, temp DB, throwaway access code, sign-in off | **15/15 passed** in 0.4 s. Server stopped. |
| 4a | New tests against base | Against a `git archive origin/main` copy, all four `tests/test_rr44_auth_*.py` fail at collection (no `app.auth`). Against `5f9fe42` (test before fix), the round-4 reviewer test fails with 401 and the other three `access_code` tests pass, as intended. |
| 4b | Adversarial probes over real HTTP (port 4660, RENEWALS_AUTH=on, demo users on, access code set, temp DB) | All as expected; details below |
| 4c | Browser check of the login.js change (headless Chromium) | An admin resetting their own password goes to `/login?signed_out=password`, which shows "Your password was changed and you were signed out. Sign in with the new password." Resetting another user's password stays on the page and shows "demo-viewer has a new password and was signed out." Signing in with the new password works. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean (tree `aaf98d7`), no conflicting files |
| - | Claude-mode demo_check and llm_smoke | **Not run here**: no Anthropic key in this VM (`HALLEY_ANTHROPIC_API_KEY` is unset). The orchestrator's separate local key step runs them. |

### Probe details (4b)

Rule 1: with sign-in on, the review routes need a session, and an access-code cookie is not one.
- No cookies: `GET /api/review/counts` and `GET /api/review/sample` both return 401 "Please sign in first."
- `POST /login` with the right access code returns 401 and sets no cookie; the review routes still return 401.
- A valid access cookie made with the same code, then a forged one: `/api/review/sample` and `/api/review/transcripts` return 401.
- A tampered viewer session cookie returns 401.
- A reviewer switched off by an admin: their existing session gets 401 at once.

Rule 2: the review routes have minimum roles (counts needs viewer; sample, transcripts and worksheets need reviewer).
- Viewer: counts 200, sample 403. Operator: transcripts/1 403, worksheets POST with a valid CSRF token 403. Reviewer: sample 200, transcripts range 200. Admin: sample 200.
- Path tricks as operator: `//sample`, `sample/`, `%2e%2e/review/sample`, `transcripts/1/` and `transcripts/..%2f..%2fsample` return 403 "No role is set"; `/API/review/sample` returns 404; HEAD sample returns 403.

Rule 3: CSRF on the review POST, as reviewer.
- No token and no Origin: 403. Wrong token: 403. Cross-site Origin: 403. Same Origin with `Sec-Fetch-Site: cross-site`: 403. Valid token: 201.

Rule 4: with sign-in off, RR-78 keeps its own access-code check (demo server on 4651).
- No cookie: `/api/review/counts` returns 401. After `POST /login` with the code: 200. `/api/auth/users` returns 404 while sign-in is off.

Own password reset (API): the admin's session ends (`/api/auth/me` returns `signed_in: false`), and the new password signs in (200).

All servers were stopped; nothing listens on ports 4650-4699 now.

## Findings

None blocking or should-fix.

Observation (nit, no action needed): while sign-in is on, `app/api/review.py:require_console_access` now leaves access entirely to `app.auth.gate`. The function's docstring, "repeated here so the routes stay closed even if the gate's open list changes", therefore only holds with sign-in off. This is low risk, because `app/auth/roles.py` refuses any route not in its table, and `tests/test_rr44_auth_routes.py` pins every route to a role.

## Doc lines for the orchestrator

- RR-22 round 4: with RENEWALS_AUTH=on, RR-78's own access-code check in `app/api/review.py` gives way to the sign-in gate (two hook lines). With sign-in off it behaves exactly as before.
- Claude-mode demo_check and llm_smoke for rr-22-console-auth still need the local key step.
