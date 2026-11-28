GATE PASSED

# Cloud gate: RR-82 fix branch `rr-fix-82-multitenant` (stacked on PR #63), round 3 re-gate (report r5)

- **Gated commit:** `3f8e3fd` (detached `origin/rr-fix-82-multitenant`).
- **Base:** `origin/rr-82-multitenant` (`dae91cd`).
- **origin/main:** `c45c29d`.
- **New since the last gate:** only `3f8e3fd`. The last gate was `gate-rr-fix-82-multitenant-r4`, which checked `ba500b3` and passed. `3f8e3fd` is a plain merge of origin/main `c45c29d`:
  - `git show --remerge-diff 3f8e3fd` is empty, so there was no hand resolution.
  - Its tree equals `git merge-tree --write-tree ba500b3 origin/main`.
  - `git diff ba500b3 HEAD` touches only main's `.github/workflows/ci.yml` and `tests/eval/test_providers_guards.py`. The test change is a UTF-8 read fix.
- **PREVIOUS FINDINGS:** the list in this gate prompt was empty, and the r4 gate had no findings. I re-probed every earlier finding and fix instead:
  - r1 finding 1: `FEED_PATH` and merge with main.
  - r3 finding 1: per-tenant review worksheets.
  - the r1 and r2 isolation fixes.
- **Claude-mode checks:** this VM has no Anthropic key. The Claude-mode demo_check and llm_smoke were **not run here**; the separate local key step runs them.

## Results

| Check | Result |
|---|---|
| Step 1: scope | PASS. The 3-dot diff against the base is 300 files because main was merged in. The net change against `merge-tree(origin/main, origin/rr-82-multitenant)` is 13 files: `.env.example`, `app/config.py`, `app/main.py`, `app/seed.py`, `app/tenancy.py`, `app/v2/mock.py`, `app/dealer/credit.py` (conflict resolution only), `docs/multi-tenancy.md`, new `tests/test_rr82_{feed_path,isolation,review,scope}.py`, and `app/review/sampling.py`. |
| `app/review/sampling.py` (outside the original list) | Justified. It is a 6-line tenant hook that fixes r3 finding 1, already accepted by the r4 gate. `app/review/**` came from main after the task list was written. |
| Protected files | Net diff is empty for `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `docs/KNOWN_ISSUES.md`, `scripts/` and `.claude/`. `docs/KNOWN_ISSUES.md` and `scripts/llm_smoke.py` do appear in the 3-dot diff, but they equal origin/main. |
| Step 2: full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 ... -p no:cacheprovider`) | PASS: **6887 passed**, 0 failed or errored (492.8 s). The suite ran with `-x` and still finished. The real-Chrome ui_smoke tests ran and passed; Chrome rendered in this VM. |
| Why the full suite ran | The fix touches a file outside the original list (`app/review/sampling.py`). Also, `app/config.py` and `app/tenancy.py` are imported by almost every test. |
| `tests/test_hygiene.py` alone | PASS: 35 passed |
| Changed-module tests (`test_hygiene`, `test_tenancy`, `test_foundation`, `test_rr82_*`, `test_rr78_api`, `test_rr78_sampling`) | PASS: 215 passed |
| Test changed by the merge (`tests/eval/test_providers_guards.py`) | PASS: 13 passed |
| Step 3: simulated demo_check (127.0.0.1:4651, temp DB, throwaway code) | PASS: **15/15** in 1.5 s. Partner is "Demo Motors Insurance Broking", so the demo tenant is unchanged. Server stopped. |
| Step 4: new tests against a `git archive origin/rr-82-multitenant` copy | PASS. These 9 fail on base and pass on the branch: `test_feed_path_names_the_demo_feed`, 5 `test_rr82_isolation` tests, and 3 whitespace cases in `test_rr82_scope`. The other 12 are regression pins and pass on both. |
| Step 4: `tests/test_rr82_review.py` against base | It cannot be collected on base, because `app.review` is absent there. Against HEAD with only the `sampling.py` hook reverted, all 4 tests fail. On the branch they pass. |
| Step 4: adversarial probes over real HTTP | PASS (see below) |
| Step 5: `git merge-tree --write-tree origin/main HEAD` | CLEAN, no conflicting files. origin/main is an ancestor of HEAD. |
| Claude-mode demo_check and llm_smoke | NOT RUN here (no key); pending the orchestrator's local key step |

## Re-probes of earlier findings

- **r1 finding 1 (`mock.FEED_PATH` and merge with main):** fixed.
  - `FEED_PATH` names the demo feed file.
  - `load_feed` stays tenant-scoped: demo 60, orchid 2 (`ORC-*`), cedar 2.
  - The merge with main is clean, and the main tests that read `FEED_PATH` pass in the full suite.
- **r3 finding 1 (review worksheets shared one folder):** fixed. Unpinned server on :4653 with a temp `RENEWALS_REVIEW_DIR`. I sent the same seed, week and size as orchid, then demo, then cedar.
  - Result: 201 / 201 / 201 (originally 201 / 201 / 409).
  - Files went to `<R>/orchid-mobility/`, `<R>/` (demo, unchanged) and `<R>/cedar-auto/`.
  - An orchid repeat got 409, and the refusal names only orchid's own file.
  - A demo cookie sent with an orchid header got 401.
  - No code lists or globs the review folder, so demo's parent folder never reads the tenant subfolders.
- **r1 and r2 isolation fixes:**
  - **Signing secrets per tenant.** Pinned cedar server on :4652, with a random throwaway `RENEWALS_SECRET` that was not printed or saved. Pay tokens signed as demo or orchid are refused (400). A cedar-signed token passes the signature check and gets 404, because there is no such payment; it does not fall back to another tenant's record.
  - **Partner-name override.** Unpinned: demo shows the override, while orchid and cedar keep their registry broker names. Pinned cedar: the override applies to cedar.
  - **Safety headers on refused tenants.** A refused tenant's 404 carries `nosniff`, `x-frame-options` and `cache-control: no-store`.

## Adversarial probes (real uvicorn server, 127.0.0.1)

**`X-Tenant-ID` on the unpinned server (:4651), each tenant logged in separately:**
- `orchid-mobility` and `" orchid-mobility "` return 200.
- These are refused with 404: `ORCHID-MOBILITY`, `orchid-mobility,`, `orchid-mobility%00`, `orchid_mobility`, `cedar-auto;demo`, a non-ASCII value, two identical headers, and an empty header value.

**Pinned cedar server (:4652):**
- No header, `cedar-auto`, `" cedar-auto"` and `"cedar-auto "` return 200.
- `demo`, `orchid-mobility`, `Cedar-Auto` and an empty header are refused with 404.
- Only `renewals.cedar-auto.db` was created.

**Cross-tenant reads:**
- A demo cookie sent as orchid gets 401, and an orchid cookie sent as demo gets 401.
- Orchid asking for demo renewal 60 gets 404.
- Orchid renewal 1 is its own record (`ORC-RNW-000110`), and demo renewal 1 is demo's (`V2-RNW-000040`).
- Orchid's dealers are only `ORC-001` and `ORC-002`.
- Orchid's `audit.csv` contains no `DLR-` codes.
- Each tenant's `ranking_log.jsonl` and secret sit under its own `var_dir`.

All servers (4651, 4652, 4653) were stopped, and their temp folders under /tmp were removed.

## Findings

(none)

### Observations (not blocking, carried over and documented in `docs/multi-tenancy.md`)

- All tenants share one access-cookie name. On an unpinned instance, logging in to a second tenant replaces the first tenant's session.
- Background work (the scheduler and `scripts/transcript_export.py`) runs in the deployment tenant only.
- The worksheet JSON carries no `tenant_id` field. The folder gives the separation, so this is an optional nit.

## Doc lines for the orchestrator

- PR body: "Claude-mode demo_check and llm_smoke not run in the cloud gate (no key in the VM); run by the local key step."
- RR-82 round 3 re-gate at `3f8e3fd`: the only change since r4 is a clean main merge. Full no-key suite: 6887 passed. Simulated demo_check: 15/15. Merges cleanly with main.
