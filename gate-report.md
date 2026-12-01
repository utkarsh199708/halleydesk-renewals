GATE PASSED

# Gate report: rr-fix-82-multitenant, round 3

Checked out read-only at `origin/rr-fix-82-multitenant` = `bcb295d`. Base `origin/main` = `48b30b7`.

**The branch has no changes of its own.** The parent PR #63 (`838355f`) and the earlier fix PR #82 (`908fdab`) are already merged into main. The only commits on the branch that main lacks are two plain merges of main into it (`8d5b362`, `bcb295d`). The branch's tree `a22b5e41` is byte-identical to main's tree, so `git diff origin/main...HEAD` and `git diff origin/main HEAD` are both empty. Every result below is therefore also a result for main as it stands.

## Results

| # | Check | Result |
|---|---|---|
| 0 | Previous findings to reproduce | None were filed against this branch. The observations are unchanged and are listed below. |
| 1 | `git diff origin/main...HEAD --stat` | Empty: no files, so nothing is outside scope. Hygiene, hashes, demo-script, smoke and demo_check files are untouched. |
| 2a | RR-82 tests: `tests/test_tenancy.py`, `tests/test_rr82_*.py` (5 files), `tests/test_foundation.py` | 142 passed |
| 2b | `tests/test_hygiene.py` on its own | 35 passed |
| 2c | Full no-key suite (`env -u ANTHROPIC_API_KEY nice -n 10 .venv/bin/python -m pytest -q -p no:cacheprovider`) | pytest rc=0: **11948 passed, 42 skipped, 8 xfailed** in 12 min 28 s; 0 failed, 0 errors. The skips all come from this VM: 15 in `test_rr21_postgres` (no Postgres here), plus `test_rr91_eval_gate` and `test_rr98_deploy_files` (no PyYAML here; the CI job installs it). The 8 xfails are drills for defects already listed. Real-Chrome ui_smoke ran and passed: `tests/test_ui_smoke*.py` 21 passed, not skipped. |
| 3 | Simulated demo_check (port 4651, temp DB, throwaway code) | **15/15 passed** in 1.3 s; partner "Demo Motors Insurance Broking"; the demo tenant is unchanged. |
| 4a | New tests fail on base and pass on branch | Not applicable: the branch adds no tests or code, since base equals branch. The RR-82 tests are already on main and pass there (2a). |
| 4b | Adversarial HTTP probes | All held; details below. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean (rc=0), tree `a22b5e41…`, no conflicts. |
| — | Claude-mode demo_check and llm_smoke | **Not run here**: this VM has no Anthropic key. The orchestrator's separate local key step runs them. |

### Adversarial probes (real HTTP, 127.0.0.1:4652 unpinned and :4653 pinned to `orchid-mobility`, temp DBs under /tmp)

Tenant header rule (`/healthz`, which reports the tenant's broker name):
- Unpinned instance:
  - No header and `demo` both get 200 with the demo broker.
  - `orchid-mobility` and `cedar-auto` each get 200 with their own sample broker.
  - These all get 404 "tenant not available" and never fall back to demo: `nope`, `Orchid-Mobility`, `DEMO`, `../demo`, an empty value, `__proto__`, `orchid-mobility.db`, non-ASCII `é`, two headers (`demo`+`cedar-auto`), and the same header sent twice.
- Pinned to orchid:
  - No header and `orchid-mobility` get 200 with the orchid broker.
  - `demo`, `cedar-auto` and every malformed value above get 404.

Cross-tenant reads:
- Each tenant has its own DB file: `renewals.db`, `renewals.orchid-mobility.db` and `renewals.cedar-auto.db`.
- After a reset, the books hold 60, 2 and 2 renewals, and no records overlap between tenants.
- A cookie from one tenant used against another gets 401. That covers demo→orchid, orchid→demo (no header) and orchid→cedar.
- A reminder sent to orchid renewal 1 makes orchid's live summary active ("Orchid X1", `ORC0AA0110`). The demo and cedar live summaries stay inactive.

DB identity binding:
- I copied orchid's DB file over cedar's DB path (temp dir only).
- The cedar book then answered 500 with the generic message, and the log shows `TenantScopeError: The selected database belongs to a different tenant.` No orchid data was served.
- The orchid tenant on the same instance kept answering 200.
- I restored the file afterwards.

All servers (4651, 4652, 4653) are stopped; `pgrep` finds none.

## Findings

(none)

### Observations (not blocking, carried over, unchanged)

1. RR-22 auth (from main) stores `tenant_id: "default"` for users and tenant settings in every RR-82 tenant database. Isolation still holds because each tenant has its own DB file. Mapping the auth tenant to the RR-82 tenant id is a follow-up for the auth owner.
2. These are documented in `docs/multi-tenancy.md`:
   - All tenants share one access-cookie name.
   - Background work runs in the deployment tenant only.
   - The worksheet JSON carries no `tenant_id`.
3. New this round: this fix branch is now a no-op on top of main, because both PRs are already merged. The orchestrator can close or retire the branch instead of opening a PR from it.
4. New this round: when a tenant's DB file is swapped for another tenant's, the request is refused with a generic 500 instead of a 404/409. This is safe because nothing leaks, but the status code is coarse. Fix only if wanted.

## Doc lines for the orchestrator

- RR-82 round 3 gate: branch tree identical to main (`a22b5e41`). No-key suite 11948 passed / 42 skipped / 8 xfailed. Simulated demo_check 15/15. Hygiene 35/35. Claude-mode demo_check and llm_smoke left to the local key step.
