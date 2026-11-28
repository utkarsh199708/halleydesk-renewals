GATE PASSED

# Gate report: RR-22 console sign-in, roles and tenant settings (`rr-22-console-auth`), round 4

Head checked: `417b8f7` (detached `origin/rr-22-console-auth`). Base: `origin/main` at `7ccfaa9`, which is also the merge base. This round's fix commits are `5f9fe42` (failing test) and `417b8f7` (fix).

No Anthropic key in this VM (`HALLEY_ANTHROPIC_API_KEY` is not set). **The Claude-mode demo_check and llm_smoke were NOT run here.** The orchestrator's separate local key step must run them.

## Results

| Step | Result |
|---|---|
| 1. Diff scope (`git diff origin/main...HEAD --stat`) | 20 files. Outside the list: `app/api/review.py` (new this round: 2 hook lines plus `auth` added to an import, asked for by the round-3 finding) and `tests/eval/test_providers_guards.py` (2 lines, `encoding="utf-8"`, from round 3). Both are justified. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `docs/KNOWN_ISSUES.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `app/engine`, `app/ai`, `app/payments`, `console*.js`, `PRD`, `.claude`. |
| Finding 1 re-probe (live server, `RENEWALS_AUTH=on`, access code set, port 4652) | **Fixed.** Reviewer and admin get 200 on `/api/review/counts`, `/sample`, `/transcripts/1` and `/transcripts?from=&to=`. The reviewer's `POST /api/review/worksheets` with CSRF passed the gate (201 for admin; 409 for the reviewer only because the admin had just made that week's file, which is RR-78's never-overwrite rule). Operator and viewer get 200 on `/counts` and 403 on the other four. `/api/console/summary` is 200 for all four roles. |
| Finding 1, sign-in off (port 4654, access code set) | Unchanged from main. With no cookie the review routes and the console give 401. A wrong code gives 401. The right code gives 303. With the cookie, counts and sample give 200 and worksheets gives 201. |
| Finding 1, new tests fail before the fix | At `5f9fe42` (test only), `test_with_an_access_code_set_a_reviewer_still_reaches_the_transcript_review` FAILS at line 581 (`/api/review/counts` 401); the other two new tests pass there, since they guard behaviour that was already correct. Against a `git archive origin/main` copy, all 4 `test_rr44_*` files fail at collection (no `app.auth`). On the branch they pass. |
| Nit 2 (own password reset) | **Fixed.** Checked in real headless Chromium: an admin resets their own password, lands on `/login?signed_out=password` and sees "Your password was changed and you were signed out. Sign in with the new password." `/api/auth/me` says `signed_in: false`, the old password is refused and the new one signs in. |
| Observation 3 (last-admin check in `set_active` unreachable) | Unchanged. Harmless, not required. |
| Observation 4 (`test_providers_guards.py` outside the list) | Still justified. The PR #77 body holds no writer report yet. The two outside-list edits are described only in commit messages (`1b573e0`, `417b8f7`). They must go in the final writer report / PR body (doc line below). |
| 2. Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 ... pytest -q -p no:cacheprovider`) | **7042 passed** in 287.9 s, exit 0. No failures and no skips; the ui_smoke Chrome tests passed. Run because the fix touched a file outside the original list (`app/api/review.py`). |
| `tests/test_hygiene.py` on its own | 35 passed |
| 3. Simulated demo_check (port 4651, `RENEWALS_LLM=simulated`, access code set, sign-in off) | **15/15 passed** in 0.5 s |
| 4. Adversarial probes, real HTTP, sign-in on with access code | All refused correctly: no session (counts 401, sample 401). `POST /login code=<access code>` gives 401 and sets no cookie; the sample is still 401 after it. Forged `renewals_session` gives 401. As a reviewer, a worksheet POST is 403 in each of these cases: no token plus a foreign `Origin`, a wrong `X-CSRF-Token`, or `Sec-Fetch-Site: cross-site`. `//` and `..%2f` paths give 403. The unlisted `/api/review/other` gives 403, and so does `DELETE /api/review/worksheets`. An operator with a valid CSRF token gets 403 on the worksheet POST. After sign-out the sample is 401. A bad `RENEWALS_AUTH=bogus` raises `ConfigError` in the review hook, so it fails closed. The bootstrap CLI did not print the password, and a second bootstrap is refused ("this tenant already has an admin"). |
| 5. Merge-readiness (`git merge-tree --write-tree origin/main HEAD`) | Clean: tree `c09131f`, no conflicting files |
| Servers | Every server I started (ports 4651-4655, temp DBs under /tmp, throwaway code) was stopped and its temp directory removed. No secrets were printed or written. |

## Findings

None blocking or should-fix.

## Notes (not required)

1. Observation (carried): the last-admin check in `app.auth.service.set_active` cannot be reached through the API. Harmless.
2. Observation: `HEAD /api/review/sample` returns 404 from the router after the gate has let a reviewer through (the gate counts HEAD as GET). The response has no body. Harmless.

## Doc lines for the orchestrator

- The writer's report / PR #77 body must list the outside-list edits: `app/api/review.py`, where `require_console_access` returns early while `auth.enabled()` (2 lines, a hook in RR-78's file), and `tests/eval/test_providers_guards.py` (two `read_text(encoding="utf-8")` calls).
- Claude-mode demo_check and llm_smoke are still to run in the local key step.
