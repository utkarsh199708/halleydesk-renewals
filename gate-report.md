GATE PASSED

# Cloud gate: rr-fix-82-multitenant (PR #63 fix branch), round 3

- Gated commit: `ba500b3` (detached `origin/rr-fix-82-multitenant`)
- Base: `origin/rr-82-multitenant`
- origin/main: `7ccfaa9`
- Writer's own work this round: `eee03dc` ("write each synthetic tenant's review worksheets into its own folder").
- `ba500b3` is a plain merge of origin/main. Its tree is identical to `git merge-tree --write-tree eee03dc 7ccfaa9` (`3870453`), so the merge added no edits of its own.

## Results

| Check | Result |
|---|---|
| Finding 1 repro: same seed, week and size as orchid, then demo, then cedar, unpinned server :4662 | **Fixed.** 201 / 201 / 201 (was 201 / 201 / 409). Files went to `<R>/orchid-mobility/`, `<R>/` (demo, unchanged) and `<R>/cedar-auto/`. |
| Same-tenant repeat | cedar repeat 409, demo repeat 409. Each refusal names only that tenant's own file. |
| Scope (`git diff 643c0b3 HEAD`, writer's round) | Writer changed `app/review/sampling.py` (+6 lines, the one-line hook the previous finding asked for, disclosed in the commit message), `docs/multi-tenancy.md` and new `tests/test_rr82_review.py`. The other files in the range (`docs/KNOWN_ISSUES.md`, `docs/security/*`, `tests/test_security_pack_docs.py`) are byte-identical to origin/main, so they come from the merge. |
| Protected files | `scripts/llm_smoke.py` shows in the diff against the base, but it equals origin/main (from the merge). No change from the writer to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/demo_check.py`, `scripts/*smoke*` or `docs/KNOWN_ISSUES.md`. |
| Net PR effect vs origin/main | 30 files. All are on the writer's list, except `app/review/sampling.py`, which is the justified hook above. |
| Full no-key pytest (`env -u ANTHROPIC_API_KEY`); run because the fix touched a file outside the original list | **6887 passed**, 0 failed, 0 skipped (412.8 s). The real-Chrome ui_smoke tests ran and passed. |
| `tests/test_hygiene.py` alone | 35 passed |
| Touched and importing tests: `test_rr82_*`, `test_rr78_*`, `test_tenancy`, `test_security_pack_docs` | 281 passed |
| New test against the pre-fix tree `643c0b3` | All 4 tests in `tests/test_rr82_review.py` FAIL there and pass on the branch. |
| New test against `origin/rr-82-multitenant` | Cannot be collected: `app.review` does not exist on the base, because it came from the RR-78 merge of main. This is expected; the pre-fix tree above is the meaningful base. |
| Simulated demo_check (:4651, temp DB, throwaway code) | **15/15 passed** (1.3 s) |
| Merge-readiness `git merge-tree --write-tree origin/main HEAD` | Clean, no conflicts. origin/main is already an ancestor of HEAD. |
| Claude-mode demo_check and llm_smoke | **Not run here.** No Anthropic key exists in this VM, so the separate local key step must run them. |

### Adversarial probes (real HTTP path unless noted)

**Header tenant ids.** `../demo`, `orchid-mobility/../cedar-auto`, `..`, `Demo`, `CEDAR-AUTO`, `cedar-auto%2F..` and `orchid-mobility,cedar-auto` each got 404 at both login and worksheet POST, and wrote nothing. `"  cedar-auto  "` is trimmed to cedar and writes into `<R>/cedar-auto/`, which is consistent with round 2's whitespace fix.

**Seed traversal as orchid.** `../cedar-auto/x` was written as `orchid-mobility/review-2026-W47-_cedar-auto_x-….md`, and `../../escape` as `orchid-mobility/review-2026-W47-_escape-….md`. Both stayed inside orchid's folder.

**Cross-tenant cookies.** An orchid cookie sent with `X-Tenant-ID: cedar-auto` got 401, and a demo cookie sent as orchid got 401.

**Pinned instance** (`RENEWALS_TENANT_ID=cedar-auto`, :4663, sharing the same review dir):
- The unpinned instance's cedar seed was refused with 409, which is correct because it is the same tenant.
- A new seed was written into `<R>/cedar-auto/`.
- `X-Tenant-ID: demo` got 404.

**`scripts/transcript_export.py sample`:**
- `RENEWALS_TENANT_ID=../../../../tmp/gate-escape-r3` and `nonexistent` both fail with ConfigError ("must name a configured tenant"). Nothing is written and no folder is created.
- `cedar-auto` writes into `<R>/cedar-auto/`.
- Unpinned writes into `<R>/`, which matches the new doc text.

All servers bound to 127.0.0.1 on 4651, 4662 and 4663, and all were stopped. The temp DB and review folders under /tmp were removed.

## Findings

(none)

### Observations (not blocking)

- The worksheet JSON still carries no `tenant_id` field. The previous gate marked this optional. The per-tenant folder now gives the separation, so this is left as a possible nit.
- Round-1 and round-2 observations (one shared access-cookie name, background work runs in the deployment tenant) are now written down in `docs/multi-tenancy.md`.

## Doc lines for the orchestrator

- PR body: "Claude-mode demo_check and llm_smoke not run in the cloud gate (no key in the VM); run by the local key step."
- None needed in `docs/KNOWN_ISSUES.md`.
