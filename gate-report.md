GATE FAILED

# Cloud gate: RR-22 console sign-in, roles and tenant settings (`rr-22-console-auth`), round 3

Checked out read-only at `1b573e0` (origin/rr-22-console-auth). Base: origin/main `a49633d`.
Commits since round 2: `43b4021` (plain merge of origin/main, bringing in RR-78 #19 and RR-20 #55) and
`1b573e0` (roles for the RR-78 `/api/review/*` routes; UTF-8 read in `tests/eval/test_providers_guards.py`).
No Anthropic key in this VM: Claude-mode demo_check and llm_smoke were NOT run here; the orchestrator's
separate local key step runs them.

## Results

| Step | Result |
|---|---|
| 1. Diff scope (`git diff origin/main...HEAD --stat`, 19 files) | All files are in the writer's list except `tests/eval/test_providers_guards.py` (2 lines, new this round: `read_text(encoding="utf-8")`). Test-only, does not weaken a check, justified in the commit (Windows cp1252 cannot read app/ai/language.py). Observation only. No edit to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/demo-script.md, scripts/*smoke*, scripts/demo_check.py, docs/KNOWN_ISSUES.md. |
| 2a. Full no-key pytest (run because the round touched a file outside the original list) | **7036 passed** in 317 s, 0 failed, 0 errors. The real-Chrome ui_smoke tests ran and passed. |
| 2b. tests/test_hygiene.py alone | 35 passed |
| 3. Simulated demo_check (port 4651, auth off, throwaway access code) | **15/15 passed** in 0.6 s. Server stopped. |
| 4a. New tests vs base | The four `tests/test_rr44_auth_*.py` files fail on a `git archive origin/main` copy (4 collection errors: no `app.auth`); they pass on the branch. |
| 4b. Adversarial HTTP probes (live server, port 4652, `RENEWALS_AUTH=on`, demo users on, throwaway access code) | 23/27 as expected. The 4 failures are finding 1. Server stopped. |
| 5. `git merge-tree --write-tree origin/main HEAD` | Clean, exit 0 (tree `da0fbc1`), no conflicting files. |

### Previous findings, re-probed

| # | Previous finding | Now |
|---|---|---|
| 1 | Nit: an admin who resets their own password ends their own session, and the page stays put | Unchanged (not required). Live: self-reset 200, the next `/api/auth/users` call gets 401; `web/js/login.js:160` still says "has a new password and was signed out" and stays on the page. Still a nit. |
| 2 | Observation: the last-admin branch of `set_active` cannot be reached through the API | Unchanged, harmless. Live: an admin switching themselves off gets 409, and demoting the last admin gets 409. |

### Probes on the new rule (the RR-78 review routes get roles)

PASS: anonymous → 401 on counts and sample. Viewer → 403 on sample. Operator → 403 on sample, transcripts/1, the transcripts range, HEAD sample, and the worksheets POST with a valid token. Reviewer worksheets POST with no token and no Origin, with a wrong token, with a cross-site Origin, and with a same Origin but `Sec-Fetch-Site: cross-site` → 403 every time. Path tricks as an operator: `/api/review/sample/`, `/api/review//sample`, `/api/review/counts/%2e%2e/sample`, `/api/review/transcripts/1/` and `1%2F` → 403. `/API/review/sample` → 404. Earlier rules still hold: a viewer cannot remind (403), anonymous summary → 401, an operator gets 403 on the CSV export, an unknown API route → 403 for an admin, and an anonymous page request → 303 to /login.

FAIL: see finding 1. A viewer on `/api/review/counts`, and a reviewer or admin on `/api/review/sample` and `/api/review/transcripts/1`, all get 401.

## Findings

1. **Should-fix: with sign-in on and an access code set, every RR-78 transcript-review route is closed to every signed-in user, admins included.** `app/api/review.py:30-36` (merged from main) puts its own `require_console_access` dependency on the whole `/api/review` router. That dependency asks for the `renewals_access` cookie whenever `RENEWALS_ACCESS_CODE` is set. With `RENEWALS_AUTH=on`, `POST /login` goes to the username and password form (`app/api/auth.py:121`), so nothing can set that cookie any more. Sign-in sets only `renewals_session` and `renewals_csrf`. Any deployment other machines can reach must have an access code (`app/config.py:282`), so this is every real deployment that switches sign-in on.
   - Live repro: reviewer signs in (200). `GET /api/review/counts`, `/sample?seed=s`, `/transcripts/1` and `/transcripts?from=&to=`, and `POST /api/review/worksheets` with a valid CSRF token all return **401 "An access code is needed. Open /login first."** `GET /api/console/summary` returns 200 in the same session. `POST /login code=<access code>` returns 401 and sets no access cookie.
   - The new test `test_the_transcript_review_is_for_reviewers_and_its_counts_for_everyone` (`tests/test_rr44_auth_api.py`) and the route table claim reviewers can use these routes. The test passes only because its fixture sets no access code.
   - Suggested fix: inside the writer's allowance ("a few lines to put the existing console access-code check behind a role check ONLY when auth is enabled"), skip `require_console_access` while `auth.enabled()`. The gate has already checked the session, role and CSRF by then. List this as a hook line in RR-78's file. Add a test with `RENEWALS_ACCESS_CODE` set (and a non-loopback bind, as `test_with_sign_in_off_the_access_code_gate_is_unchanged` does) that shows a signed-in reviewer gets 200 on `/api/review/sample` and an operator still gets 403. With sign-in off, the RR-78 check must keep working exactly as today.

Nits / observations (not required):

2. Nit (carried from round 2, unchanged): an admin who resets their own password is left on a page whose next call gets 401. Send them to the sign-in form, or say so plainly.
3. Observation (carried, unchanged): the last-admin check in `set_active` cannot be reached through the API; harmless.
4. Observation: `tests/eval/test_providers_guards.py` is outside the file list (the UTF-8 read, 2 lines). Justified, and it must be listed in the writer's report as an outside-list edit.

## Doc lines for the orchestrator

- RR-22 route table: `/api/review/counts` is viewer; `/api/review/sample`, `/api/review/transcripts`, `/api/review/transcripts/{renewal_id}` and `POST /api/review/worksheets` are reviewer. They only work with sign-in on once finding 1 is fixed.
- Claude-mode demo_check and llm_smoke were not run in this gate (no key in this VM). The local key step runs them.
