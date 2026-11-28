GATE PASSED

# Cloud gate: RR-82 fix branch `rr-fix-82-multitenant` (stacked on PR #63), round 3 re-gate (report r6)

- **Gated commit:** `c9dd0fc` (detached `origin/rr-fix-82-multitenant`).
- **Base:** `origin/rr-82-multitenant` (`dae91cd`).
- **origin/main:** `10014f4`.
- **New since the last gate:** the last gate was `gate-rr-fix-82-multitenant-r5`, which checked `3f8e3fd` and passed. Two commits are new:
  - `e1b2cc4`: `app/tenancy.py` now imports starlette's `JSONResponse` only on the refusal path, so `app.config` no longer loads the web framework. This fixes the Windows CI failure in `tests/test_rr84_billing.py`. It adds `tests/test_rr82_light_imports.py`.
  - `c9dd0fc`: a merge of origin/main `10014f4`. Unlike r5, it has hand resolutions in `app/main.py` and `app/seed.py` (read with `git show --remerge-diff`):
    - `main.py`: main's RR-101 `new_link_generation_if_the_book_is_empty()` moved inside the per-tenant loop, so each tenant gets its own link generation.
    - `seed.py`: only the comment changed. The context-copy code is the same on both sides.
    - Both resolutions are correct, and a probe confirms the per-tenant generation (below).
- **PREVIOUS FINDINGS:** the list in this gate prompt was empty, and the r5 gate had no findings. I re-probed every earlier finding instead:
  - r1 finding 1: `FEED_PATH`.
  - r3 finding 1: review worksheets.
  - the r1 and r2 isolation fixes: secrets, partner override, refused-tenant headers, whitespace.
- **Claude-mode checks:** this VM has no Anthropic key. The Claude-mode demo_check and llm_smoke were **not run here**; the separate local key step runs them.

## Results

| Check | Result |
|---|---|
| Step 1: scope | PASS. The 3-dot diff against the base is 426 files because main was merged in. The net diff against origin/main is 31 files:<br>• the parent's 25 files<br>• 5 new `tests/test_rr82_*.py`<br>• `app/review/sampling.py`, a 6-line tenant hook for r3 finding 1, already accepted by the r4 and r5 gates; `app/review/**` came from main after the task list was written.<br>The new commit `e1b2cc4` touches only `app/tenancy.py` and a new `tests/test_rr82_light_imports.py`. Nothing outside scope was added. |
| Protected files | Net diff against origin/main is empty for `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `docs/KNOWN_ISSUES.md`, `docs/PRD.md`, `scripts/`, `.claude/` and `.github/`. `scripts/demo_check.py` and `scripts/llm_smoke.py` appear in the 3-dot diff only because of main. |
| Step 2: full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 ... -p no:cacheprovider`) | **8367 passed, 6 failed, 2 skipped, 9 xfailed** (528 s). All 6 failures exist on origin/main and are not caused by this branch: run against a `git archive origin/main` copy, the same 6 fail the same way. Details are under "Failures already on main" below. |
| Why the full suite ran | The branch touches a file outside the original list (`app/review/sampling.py`), and the main merge brought in large changes. |
| Real-Chrome ui_smoke | `tests/test_ui_smoke.py` and `tests/test_ui_smoke_tool.py` ran on their own: 21 passed. Chrome rendered in this VM. |
| `tests/test_hygiene.py` alone | PASS: 35 passed |
| Changed-module and importer tests | PASS: 391 passed. The files: `test_tenancy`, `test_foundation`, all `test_rr82_*`, `test_rr84_billing`, `test_rr78_api`, `test_rr78_sampling`, `test_rr44_auth_api`, `test_rr_pay_bugs_reseed`, `test_rr80_premium_segment`. |
| Step 3: simulated demo_check (127.0.0.1:4651, temp DB, throwaway code) | PASS: **15/15** in 1.1 s. Partner is "Demo Motors Insurance Broking", so the demo tenant is unchanged. Server stopped. |
| Step 4: new tests against a `git archive origin/rr-82-multitenant` copy | PASS. 11 fail on base and pass on the branch: `test_feed_path_names_the_demo_feed`, 5 `test_rr82_isolation` tests, 3 whitespace cases in `test_rr82_scope`, and 2 `test_rr82_light_imports` tests. The 13 others are regression pins. |
| Step 4: `test_rr82_light_imports.py` with only the `e1b2cc4` change reverted | `test_the_settings_do_not_load_the_web_framework` fails (starlette gets loaded), and the other 2 pass. This VM runs Python 3.13, where starlette does not pull in asyncio. The test file says the asyncio cases target Python 3.11 and Windows. With the fix, all 3 pass. |
| Step 4: adversarial probes over real HTTP | PASS (see below) |
| Step 5: `git merge-tree --write-tree origin/main HEAD` | CLEAN (`cf748c4`), no conflicting files. origin/main is an ancestor of HEAD. |
| Claude-mode demo_check and llm_smoke | NOT RUN here (no key); pending the orchestrator's local key step |

## Failures already on main (not findings against this branch)

All 6 fail the same way on a clean `origin/main` `10014f4` copy. They should be raised against main.

- `tests/test_rr44_auth_routes.py::test_every_served_api_route_has_a_minimum_role`
  - `GET /api/console/rm-notifications` (RR-80) and `POST /webhooks/whatsapp` (RR-136) have no minimum role in `app/auth/roles.py` (RR-22).
  - This comes from how the three PRs merged on main.
- These 4 drills fail for the same reason, through drill S1 ("63 routes, 70 method entries; 4 problems"):
  - `tests/drills/test_drills_security.py::test_security_check_passes[S1]`
  - `tests/drills/test_drills_security.py::test_no_route_answers_without_the_cookie`
  - `tests/drills/test_drills_security.py::test_every_failure_is_explained`
  - `tests/drills/test_drills_harness.py::test_run_all_writes_one_report_and_explains_every_failure`
- `tests/drills/test_drills_idempotency.py::test_idempotency_known_defect[I8]`: an XPASS(strict).
  - F-IDEM-1 ("a paid event after the price hold ended is issued at the expired price") is now fixed on main, but the strict-xfail pin was not updated.

## Re-probes of earlier findings

- **r1 finding 1 (`FEED_PATH`):** still fixed.
  - `mock.FEED_PATH` names the demo feed file.
  - `load_feed` reads `get_settings().renewals_feed_path`.
  - Nothing in `app/` or `scripts/` reads `FEED_PATH`, `PANEL_FILE` or `VEHICLES_FILE` directly.
  - Main's new RR-80 `with_manager()` and RR-68 qualified-person maps are keyed on demo `DLR-*` codes, so `ORC-*` and `CED-*` rows get none. Nothing leaks.
- **r3 finding 1 (review worksheets):** still fixed. Unpinned server on :4654 with a temp `RENEWALS_REVIEW_DIR`. I sent the same seed, week and size as orchid, then demo, then cedar.
  - Result: 201 / 201 / 201.
  - Files went to `<R>/orchid-mobility/`, `<R>/` (demo) and `<R>/cedar-auto/`.
  - An orchid repeat got 409, and the refusal names only orchid's file.
  - A demo cookie sent as orchid got 401.
- **Per-tenant signing:**
  - A demo pay link opens as demo (200) and is refused as orchid or cedar (400).
  - Pinned cedar with a random throwaway `RENEWALS_SECRET` (not printed or saved) wrote no secret file. Only `renewals.cedar-auto.db` and its `.link-generation` file were created.
- **Partner override:**
  - Unpinned: demo shows "Demo Motors Insurance Broking", orchid and cedar show their registry broker names.
  - Pinned cedar with `RENEWALS_PARTNER_NAME` set: the override applies to cedar.
- **Refused-tenant safety headers:** an unknown tenant's 404 carries `nosniff`, `x-frame-options: SAMEORIGIN` and `cache-control: no-store`.

## Adversarial probes (real uvicorn server, 127.0.0.1)

**Unpinned server (:4651), one access cookie per tenant:**
- Each tenant's cookie works only for its own tenant. All 6 cross combinations get 401.
- `/login` with an unknown tenant gets 404.
- Header values sent with orchid's cookie:
  - 404: `ORCHID-MOBILITY`, `orchid-mobility,`, `orchid_mobility`, `cedar-auto;demo`, `../demo`, `démo`, an empty value, and two identical headers.
  - 400 from uvicorn: a value containing a NUL.
  - 401: `"demo "` and `"\tdemo"`. They are stripped to demo, and orchid's cookie is refused there.

**Cross-tenant reads:**
- Demo has 60 renewals. Orchid has 2 (`ORC-RNW-*`, dealers `ORC-001` and `ORC-002`), and cedar has 2 (`CED-RNW-*`, `CED-101` and `CED-102`).
- Orchid and cedar asking for renewal 3 or 60 get 404. Orchid renewal 1 is `ORC-RNW-000110`, and demo renewal 1 is `V2-RNW-000040`.
- Each tenant's `audit.csv` contains only its own codes.

**Reset isolation and link generation (RR-101 path from the merge):**
- Resetting orchid twice left demo at 60 and cedar at 2.
- Only `renewals.orchid-mobility.db.link-generation` changed, and demo's pay link still opens afterwards.

**RR-22 sign-in, newly arrived from main (`RENEWALS_AUTH=on` with demo users, :4652):**
- `demo-admin` signed in to each tenant separately. Each session works only for its own tenant; the 6 cross combinations get 401.
- An orchid display-name change shows only in orchid.
- A user added in cedar is listed only in cedar, signs in to cedar (200) and is refused by demo (401).

**Pinned cedar server (:4653):**
- No header, `cedar-auto`, `" cedar-auto"` and `"cedar-auto\t"` return 200.
- `demo`, `orchid-mobility`, `Cedar-Auto`, an empty value and `cedar-auto,demo` return 404.
- `/login` as demo returns 404.

All servers (4651, 4652, 4653, 4654) were stopped, and their temp folders under /tmp were removed.

## Findings

(none against this branch)

### Observations (not blocking)

1. RR-22 auth (from main) records `tenant_id: "default"` for users and tenant settings in every RR-82 tenant's database, so orchid's API answers say `"tenant_id":"default"`. Isolation holds because each tenant has its own database file. Mapping the auth tenant to the RR-82 tenant id is a follow-up for the auth owner; auth is not in this task's scope.
2. Carried over from r5 and documented in `docs/multi-tenancy.md`:
   - All tenants share one access-cookie name, so on an unpinned instance logging in to a second tenant replaces the first session.
   - Background work runs in the deployment tenant only.
   - The worksheet JSON carries no `tenant_id`.

## Doc lines for the orchestrator

- PR body: "Claude-mode demo_check and llm_smoke not run in the cloud gate (no key in the VM); run by the local key step."
- RR-82 round 3 re-gate (r6) at `c9dd0fc`:
  - Full no-key suite: 8367 passed. The 6 failures also fail on origin/main `10014f4`: the RR-22 route roles for `/api/console/rm-notifications` and `/webhooks/whatsapp`, drill S1, and an I8 strict XPASS.
  - Simulated demo_check: 15/15.
  - Merges cleanly with main.
- For main, outside RR-82: give `GET /api/console/rm-notifications` and `POST /webhooks/whatsapp` a minimum role in `app/auth/roles.py`, and update the F-IDEM-1/I8 drill pin now that the defect is fixed.
