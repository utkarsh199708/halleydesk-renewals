GATE FAILED

# Cloud gate: RR-82 fix branch `rr-fix-82-multitenant` (PR #63 stack), round 1

Judged: `git diff origin/rr-82-multitenant...origin/rr-fix-82-multitenant` at `32a83bd` (3 commits on top of parent `dae91cd`).
This VM has no Anthropic key. The Claude-mode demo_check and llm_smoke were **not run here**; the separate local key step runs them.

## Results

| # | Check | Result |
|---|-------|--------|
| 1 | Files changed vs parent (8): `.env.example`, `app/config.py`, `app/main.py`, `app/seed.py`, `app/tenancy.py`, `docs/multi-tenancy.md`, new `tests/test_rr82_isolation.py`, new `tests/test_rr82_scope.py` | PASS. All 8 are on the writer's allowed list. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `docs/KNOWN_ISSUES.md`, `scripts/*smoke*` or `scripts/demo_check.py` |
| 2a | Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 .venv/bin/python -m pytest -q -p no:cacheprovider`) | PASS. 4074 collected, all passed, 0 failures or errors (run with `-x`, so it would have stopped at the first failure). Real-Chrome ui_smoke tests ran in that suite and passed |
| 2b | `tests/test_hygiene.py` on its own (plus `test_rr82_*` and `test_tenancy.py`) | PASS. 55 passed |
| 3 | Simulated demo_check on 127.0.0.1:4651, temp DB, throwaway access code | PASS. 15/15 in 0.5 s. Server stopped afterwards |
| 4a | New fix tests against a `git archive origin/rr-82-multitenant` copy | PASS. All 5 tests in `test_rr82_isolation.py` fail on the parent (secret per tenant, cross-tenant pay link, partner override scope, seeder thread scope, safety headers on a refused tenant) and pass on the branch. The 11 tests in `test_rr82_scope.py` pass on both; they are labelled regression pins of behaviour the parent already had, which is acceptable |
| 4b | Adversarial probes over real HTTP and the in-process engine | PASS. Details below |
| 5 | `git merge-tree --write-tree origin/main HEAD` (main at `97daf13`) | FAIL. Text conflicts in `app/dealer/credit.py` and `app/seed.py`, plus a semantic break once those are resolved (finding 1). The parent `origin/rr-82-multitenant` has the same conflicts with main, so this branch inherited them; it did not introduce them |

### Adversarial probes (all as expected)

Live server, one unpinned process, `RENEWALS_ACCESS_CODE` set:
- Tenant header values `DEMO`, `orchid_mobility`, `nope`, `demo,orchid-mobility`, a non-ASCII `\xc3\xa9demo`: all 404 with the safety headers (`nosniff`). A NUL byte in the header gets 400 from the HTTP server.
- Access cookie from a demo login used against `orchid-mobility` or `cedar-auto`: 401. Orchid cookie used against demo or cedar: 401. Orchid cookie on orchid: 200. Orchid's book holds only `ORC-001` and `ORC-002`.
- Demo-signed pay link `/pay/<t>` and policy PDF link opened as orchid or cedar: 400 and 403. Orchid-signed tokens for a payment or policy id that exists in demo, opened as demo, with no header, or as cedar: 400 and 403. Opened as orchid: 404, because that id does not exist in orchid's DB (no cross-read).
- Each tenant got its own secret file (`var/<tenant>/secret`) and its own DB file (`renewals.<tenant>.db`).

In-process TestClient, no access code, tried with both an unset `RENEWALS_SECRET` and a shared synthetic `RENEWALS_SECRET` plus `RENEWALS_PARTNER_NAME`:
- A demo-signed payment callback sent as orchid or cedar: 400 `bad_signature`. An orchid-signed event for a demo payment sent to demo: 400 `bad_signature`. The demo event sent to demo: 200 `applied`.
- Demo renewal 60 requested as orchid: 404. A reset in cedar left demo's 60 renewals unchanged. `/healthz` as orchid reports the orchid broker even with `RENEWALS_PARTNER_NAME` set; only demo takes the override.

## Findings

1. **should-fix (merge-readiness, inherited from parent PR #63): merging main breaks a main test, beyond the 2 text conflicts.** The parent removed `app/v2/mock.py::FEED_PATH`. Main's `tests/test_rr73_gate_fixes.py:34` reads `FEED = mock.FEED_PATH`. I resolved the two text conflicts in a temp copy of the merge tree, keeping main's `simulator_only()` and `renewed_elsewhere` and the branch's tenant hooks. After that, `tests/test_rr73_gate_fixes.py` errors at collection: `AttributeError: module 'app.v2.mock' has no attribute 'FEED_PATH'`. The full suite cannot go green on main until this is fixed.
   - Minimal fix, within the allowed files: keep `FEED_PATH = ROOT / "app" / "data" / "v2_renewals_due.json"` in `app/v2/mock.py` as the demo tenant's feed. Do not use it in `load_feed`, which must stay tenant-scoped.
   - Text conflicts to resolve when main is merged:
     - `app/seed.py`: keep both imports (`simulator_only` and `get_settings`). Keep the synthetic-tenant branch inside `with _lock, simulator_only():` in `reset()`.
     - `app/dealer/credit.py`: drop `DEALERS_PATH` (and its `Path` and `ROOT` imports, if nothing else uses them) and keep main's `WEEK_COLUMNS` with `renewed_elsewhere`.
   - The writer was told to merge only its base branch, so the orchestrator should decide whether this round's writer merges main into the stacked branch or the merge happens at the PR #63 level.

Observations (not blocking, no change required):
- uvicorn strips leading and trailing whitespace from header values (standard HTTP behaviour). So `X-Tenant-ID: " demo"` or `"cedar-auto\t"` selects that tenant on the real server, while the `"orchid-mobility "` case in `test_rr82_scope.py` is refused only through TestClient. This is harmless because it is the same tenant, but that test parameter does not match the real HTTP path.
- All tenants share one access cookie name, so logging into a second tenant in the same browser replaces the first tenant's session. This is a UX point for an unpinned demo instance only.

## Doc lines for the orchestrator

- RR-82 fix r1: tenant-derived signing secrets, partner-name override limited to the deployment tenant, tenant scope kept in the seeder worker thread, and safety headers on refused-tenant 404s. All verified by tests that fail on the parent, and by HTTP probes.
- Before merging PR #63 to main: restore `app/v2/mock.FEED_PATH` as the demo feed path and resolve the `app/seed.py` and `app/dealer/credit.py` conflicts as described in finding 1.
- Claude-mode demo_check and llm_smoke: not run in the cloud gate (no key); pending the local key step.
