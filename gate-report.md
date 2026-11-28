GATE FAILED

# Cloud gate: RR-82 multi-tenant and multi-OEM data model (`rr-82-multitenant`), round 1

Head checked: `dae91cd` (detached at `origin/rr-82-multitenant`). Diff judged: `git diff origin/main...HEAD` (merge base `acd0163`; `origin/main` is now `97daf13`).
All runs had no Anthropic key (`env -u ANTHROPIC_API_KEY`). **Claude-mode demo_check and llm_smoke were NOT run here**; the separate local step runs them.

## Results

| # | Step | Result |
|---|---|---|
| 1 | Diff scope (`--stat`, 25 files) | PASS. Every file is in the branch's own change set. No edit to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*` or `scripts/demo_check.py`. `tests/test_foundation.py` changes 3 startup assertions and adds `RENEWALS_TENANT_ID` to the env-name list. That matches the new startup behaviour (it now imports the synthetic tenants) and does not weaken the tests. |
| 2 | Full no-key pytest | PASS: `4058 passed in 213.18s`, exit 0, no failures or skips (the real-Chrome ui_smoke tests ran and passed). `tests/test_hygiene.py` alone: `35 passed`. |
| 3 | Simulated demo_check (`run.py`, 127.0.0.1:4651, temp DB, throwaway code) | PASS: `All 15 steps passed`. It also passed on a second server started with a shared `RENEWALS_SECRET`. |
| 4a | New tests fail on base, pass on branch | PASS. `tests/test_tenancy.py` on a `git archive origin/main` copy fails at collection (`ModuleNotFoundError: app.tenancy`). On the branch it passes. The 3 changed startup tests in `test_foundation.py` fail on the base copy, as expected. (Two schema tests also fail there, but only because `origin/main` has moved on since the merge base. That is not caused by this branch.) |
| 4b | Adversarial probes over real HTTP | FAIL: see findings 1 and 2. The `X-Tenant-ID` header handling holds up (all 7 bad inputs return 404, and pinning works). Signed customer links and the keys are not scoped to a tenant. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | FAIL: two files conflict: `app/dealer/credit.py` and `app/seed.py` (see finding 4). |

### Adversarial probes run (HTTP server on 127.0.0.1:4652–4654, temp DBs, all servers stopped)
- **Tenant header** (`GET /api/console/renewals`): `CEDAR-AUTO` → 404; `cedar-auto;demo` → 404; `../demo` → 404; empty value → 404; two `X-Tenant-ID` headers → 404; non-ASCII bytes → 404; `acme` → 404. A valid header with a login for that tenant returns only that tenant's rows (demo 60, orchid 2, cedar 2). OK.
- **Pinned deployment** (`RENEWALS_TENANT_ID=cedar-auto`): with no header the request uses cedar (2 rows); header `demo` → 404; header `cedar-auto` → 200; `/api/demo/reset` re-imports cedar only (`cast: 0`); only `renewals.cedar-auto.db` is created. With `RENEWALS_TENANT_ID=acme` the server refuses to start ("must name a configured tenant"). OK.
- **DB binding** (`application_id`): opening orchid's file in cedar's scope raises `TenantScopeError` (covered by the branch's test). OK.
- **Signed customer links across tenants:** FINDING (1).
- **Session and key isolation with `RENEWALS_SECRET` set:** FINDING (2).

## Findings

1. **Blocker: signed customer links do not carry a tenant, so non-demo tenants cannot pay, and with a shared secret a link opens another tenant's payment.**
   - The pay-link token holds only `{"payment_id"}` (`app/payments/provider.py:54`).
   - `/pay/...` is an open path (`app/security.py:191`). A customer's browser sends no `X-Tenant-ID`, so `TenantScopeMiddleware` resolves the request to `demo`.
   - **Default config (a secret generated per tenant):** I minted a link in `tenant_scope("cedar-auto")` with `SimulatedProvider().create_link(1)`, which is what cedar's engine sends, using the server's own env. Opened with no header it returns **400 "This link is not valid"**. Every payment link from a synthetic tenant on a shared instance is dead.
   - **With `RENEWALS_SECRET` set (an option documented in `.env.example`):** the same cedar link returns **200 and renders the demo tenant's payment 1**: `<h1>Tata AIG: payment</h1> ... Renewal arranged through Demo Motors Insurance Broking`. The Pay/Fail form on that page would act on the other tenant's payment.
   - The policy PDF token (`{"policy_id"}`, `app/api/policy.py:26`) and `POST /api/payments/callback` use the same design: neither binds the tenant. I infer this from the code; I did not probe them directly.
   - No test covers a customer-facing link in a non-demo tenant.
   - Fix direction (for the writer): put the tenant id in the signed payload, or derive the key per tenant, and resolve scope from the token on open paths.
2. **Major: tenant isolation of keys is incomplete.**
   - `RENEWALS_SECRET` and `RENEWALS_ACCESS_CODE` are global to the process.
   - With `RENEWALS_SECRET` set, a cookie from logging in to `demo` is accepted on `X-Tenant-ID: cedar-auto` (**200**).
   - Even without it, anyone holding the one access code can log in to any tenant by changing the header.
   - `docs/multi-tenancy.md` hands authentication to a trusted ingress. The ticket, though, asks for "tenant isolation of data and keys", and there is no per-tenant access code or secret override.
3. **Major: scope not finished.** The ticket requires per-tenant "settings, templates, panels, WhatsApp numbers and billing". The branch adds none of these:
   - a WhatsApp number or sender per tenant;
   - billing;
   - per-tenant template text (only the panel's insurer names change in `app/channel/templates.py`).

   The docs do not record any of them as deferred.
4. **Major: not merge-ready.**
   - `git merge-tree` reports content conflicts in `app/dealer/credit.py` and `app/seed.py` against `origin/main` `97daf13`.
   - Since the merge base, `main` has gained the scheduler (`app/scheduler/runner.py:84` starts a lifespan task outside any request scope), the WhatsApp Cloud channel and the v2 adapter client.
   - After a rebase, these would run in the default `demo` scope unless they are made tenant-aware. Synthetic tenants would get no scheduled reminders, and inbound WhatsApp events would land in demo.
   - This is a risk I could not verify, because I may not resolve the merge. The branch needs a rebase and another gate.
5. **Minor: unbound DB files are silently claimed.** `db.connect()` stamps the active tenant onto any SQLite file whose `application_id` is 0 (`app/db.py`, new block). A database from before RR-82, or a copied file, at a tenant's path is adopted by that tenant without a warning.

## Doc lines for the orchestrator
- KNOWN_ISSUES (round 1): "RR-82: pay/policy links and the payment callback are not tenant-scoped. Non-demo tenant links fail (400) and, with a shared RENEWALS_SECRET, resolve to the demo tenant's payment with the same id."
- KNOWN_ISSUES (round 1): "RR-82: RENEWALS_SECRET and RENEWALS_ACCESS_CODE are process-wide. Tenant selection relies on a trusted ingress overwriting X-Tenant-ID."
- KNOWN_ISSUES (round 1): "RR-82: per-tenant WhatsApp numbers, template text and billing are not implemented yet."
- Run log: "RR-82 r1 gate: no-key pytest 4058 passed, hygiene 35 passed, simulated demo_check 15/15. Claude-mode demo_check and llm_smoke not run in the cloud gate. Merge conflicts in app/dealer/credit.py and app/seed.py."
