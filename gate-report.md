GATE FAILED

# Cloud gate: RR-82 multi-tenant and multi-OEM data model (`rr-82-multitenant`), round 2

- **Head checked:** `9684e4a` (detached `origin/rr-82-multitenant`). `origin/main` is `48b30b7`.
- **Important context:** `rr-82-multitenant` is **already merged into main**. PR #63 merged it at `838355f` on 2026-11-29 05:20 +0530. So `git diff origin/main...HEAD` is **empty**: the merge base is HEAD itself.
  - To judge the change, I used the net RR-82 change as it landed on main: `git diff 838355f^1 838355f`, 31 files.
  - Every file the probes depend on is byte-identical on `origin/main`: `app/config.py`, `app/db.py`, `app/tenancy.py`, `app/security.py`, `app/v2/mock.py`, `app/data/tenants/`, `app/billing/`, `app/api/pay.py`, `app/api/policy.py` and `docs/multi-tenancy.md`. **Every finding below is live on main.**
- **Fix round:** the r1 findings were worked on in the stacked branch `rr-fix-82-multitenant` (PR #82), which was merged into `rr-82-multitenant` at `908fdab`. Its main changes:
  - per-tenant derived signing secrets (`app/config.py::_tenant_secret`);
  - a scoped `RENEWALS_PARTNER_NAME`;
  - per-tenant review worksheet folders;
  - new docs sections.
- **No Anthropic key in this VM.** Every run used `env -u ANTHROPIC_API_KEY`. **Claude-mode demo_check and llm_smoke were NOT run here**; the separate local step runs them.

## Results

| # | Step | Result |
|---|---|---|
| 1 | Diff scope | `origin/main...HEAD` is empty (already merged). The net RR-82 change (`838355f^1..838355f`) has 31 files: the r1 list of 25, plus 5 new `tests/test_rr82_*.py`, plus `app/review/sampling.py` (a 6-line tenant hook already accepted by the rr-fix gates). The diff is **empty** for `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/`, `docs/KNOWN_ISSUES.md` and `.claude/`. PASS |
| 2 | Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 ... -p no:cacheprovider`) | **8938 passed, 42 skipped, 9 xfailed, 0 failed** (566 s), exit 0. The full suite ran because the fix touched `app/review/sampling.py`, which is outside the original list. Skips: Postgres needs `HALLEYDESK_TEST_POSTGRES_URL`; PyYAML/yaml is not installed for `rr91`/`rr98`. The real-Chrome ui_smoke tests ran and none were skipped. PASS |
| 2b | `tests/test_hygiene.py` alone | 35 passed. PASS |
| 3 | Simulated demo_check (`run.py`, 127.0.0.1:4651, temp DB, throwaway code) | **All 15 steps passed** (1.2 s). Server stopped. PASS |
| 4a | New tests fail on base, pass on branch | Run on a `git archive 838355f^1` copy (main just before the merge): `test_tenancy`, `test_rr82_isolation`, `test_rr82_scope`, `test_rr82_review` and `test_rr82_feed_path` fail at collection (`ModuleNotFoundError: app.tenancy`). `test_rr82_light_imports` fails 2 of 3. All pass on the branch. PASS |
| 4b | Adversarial probes over real HTTP (ports 4652–4662, temp DBs, every server stopped) | **FAIL**: see finding 1, a new end-to-end break. The other rules hold (below). |
| 5 | `git merge-tree --write-tree origin/main HEAD` | No conflicts. The tree equals `origin/main^{tree}` (`a22b5e4`), because HEAD is already in main. PASS (trivially) |

### Previous findings, re-probed

| Prev # | Original probe | Now |
|---|---|---|
| 1 (Blocker: links carry no tenant) | Mint a cedar link, open it with no header | **Cross-tenant leak FIXED.** Cedar and orchid payments were made through the real chat path over HTTP, and their pay links were opened in four ways. **No header**, **demo** and the **other tenant** all give **400**. Only the link's **own tenant** gives **200** (the "Cedar Auto Cover" page). The same holds with a shared `RENEWALS_SECRET`. A demo link opened under `X-Tenant-ID: cedar-auto` gives 400. Pay submit with no header gives 400. A signed callback built in cedar scope and posted with no header, or with `demo`, returns `bad_signature`. Demo payment 1 stays `pending`. The behaviour that customer links need the tenant header (ingress) or a pinned instance is documented in `docs/multi-tenancy.md`. Accepted as resolved. |
| 2 (Major: keys) | Demo cookie on `X-Tenant-ID: cedar-auto` with `RENEWALS_SECRET` set | **FIXED for secrets and cookies.** Demo cookie on cedar: **401**. Cedar cookie on orchid: 401. Cedar cookie on demo: 401. This holds in both secret modes. **Residual:** one global `RENEWALS_ACCESS_CODE` still logs in to every tenant on an unpinned instance (see finding 3). |
| 3 (Major: scope) | grep and probe | **NOT FIXED.** See finding 2. |
| 4 (Major: merge) | `git merge-tree` | Conflicts gone (merged into main). The scheduler is now documented as deployment-tenant-only. **The merge risk did materialize:** see finding 1. |
| 5 (Minor: unbound DB adopted) | Copy demo's DB to cedar's path with `application_id=0`, connect in cedar scope | **NOT FIXED.** It opens without an error or warning, is stamped with cedar's id, and demo's rows are readable as cedar. See finding 4. |

### Other adversarial probes (rules the change adds; all as intended)
- **Tenant header** (unpinned):
  - `CEDAR-AUTO`, `cedar-auto,demo`, two headers, `../demo`, empty, `acme` and `demo%00` all give **404**.
  - `" cedar-auto\t"` gives cedar (2 rows).
  - `orchid-mobility` gives 2 rows; `demo` and no header give 60.
- **Pinned** `RENEWALS_TENANT_ID=cedar-auto`:
  - no header gives cedar;
  - `demo` and `orchid-mobility` give 404;
  - only cedar's DB is created.
  - `RENEWALS_TENANT_ID=acme` refuses to start ("must name a configured tenant").
- **Partner override** `RENEWALS_PARTNER_NAME`:
  - unpinned, it renames demo only, and cedar and orchid keep their registry broker names;
  - pinned to cedar, it renames cedar.

## Findings

1. **Blocker (new): no synthetic tenant can ever issue a policy. The customer pays, then is handed off with "payment confirmed but the policy could not be issued".**
   - **Repro (HTTP, both secret modes, cedar-auto and orchid-mobility):**
     1. remind;
     2. `see_options`;
     3. choose;
     4. `confirm_pay`;
     5. open the pay link with the tenant header (200);
     6. submit `outcome=paid` (200, "Payment received").
   - **What happens next:**
     - the audit shows `payment_confirmed`, then `handoff_raised` with reason `payment confirmed but the policy could not be issued`;
     - the chat says "I've asked a member of the Cedar Auto Cover (sample broker) team to help";
     - no `document_url` is ever sent.
   - **Server log:** `PolicyRefused: No qualified person (POSP or BQP) is named for this renewal in the v2.0 data` (`app/policy/issue.py:112`).
   - **Cause:**
     - RR-68's rule (`app/policy/posp.py::resolve_person`) needs a `qualified_person` block on the feed item, or the dealer's person from `app/v2/mock.py::QUALIFIED_PERSONS`.
     - That table holds only the demo dealers (`DLR-014`, `DLR-027`, `DLR-L03`, `DLR-G41`).
     - The RR-82 tenant feeds (`app/data/tenants/cedar_renewals_due.json`, `orchid_renewals_due.json`) have no `qualified_person` blocks. Their dealers (`CED-101`, `CED-102`, `ORC-001`, `ORC-002`) are in no table.
     - So 4 of 4 synthetic renewals fail. This is the r1 finding-4 risk: RR-68 landed on main (`2682059`) while RR-82 was in flight.
   - **Same pattern, from the code only:** `RELATIONSHIP_MANAGERS` in `app/v2/mock.py` (RR-80 premium owners) is also keyed only by demo dealers. I did not probe this.
   - **Test coverage:** no test drives a non-demo tenant from pay to policy, and the demo-only demo_check cannot see this.
   - **Fix direction (writer):**
     - give each tenant's feed items, or a tenant-scoped mock table, a sample qualified person (and RM);
     - add an end-to-end pay-to-policy test per synthetic tenant.
2. **Major (r1 finding 3, unresolved): per-tenant WhatsApp numbers, billing and template text are still missing, and the docs do not say they are deferred.**
   - **Billing:**
     - `app/billing/usage.py` has `KNOWN_TENANTS = ("demo",)`;
     - its tenant pattern `[a-z0-9_]+` rejects the configured ids: `scripts/usage_report.py --tenant cedar-auto` gives `tenant id must be lower-case letters, digits and underscores, got 'cedar-auto'`;
     - it does not open the tenant's scoped DB.
   - **WhatsApp:**
     - there is one global `RENEWALS_WA_PHONE_NUMBER_ID` (`app/channel/whatsapp_cloud.py:85`);
     - `/webhooks/whatsapp` arrives with no tenant header, so inbound events land in `demo` (or the pinned tenant).
   - **Templates:** `app/channel/templates.py` varies only the partner name and panel; there is no per-tenant template text.
   - `docs/multi-tenancy.md` records none of these as out of scope.
3. **Minor (r1 finding 2 residual): one global `RENEWALS_ACCESS_CODE` admits every tenant on an unpinned instance.**
   - Probe: the same code gives login 303 and console 200 for demo, cedar-auto and orchid-mobility.
   - The docs hand shared hosting to an ingress, but they do not say plainly that the access code is shared across tenants. Either add a per-tenant code or state it.
4. **Minor (r1 finding 5, unresolved):** `db.connect()` still silently stamps the active tenant onto any file with `application_id = 0` (`app/db.py:256-257`). There is no log line or refusal.
5. **Process:** `rr-82-multitenant` was merged to main (PR #63) after the r1 gate FAILED, with no passing gate on this branch. The fix-branch gates passed only `rr-fix-82-multitenant`. Findings 1–4 are therefore live on `main` now. A fix has to go to main through a new branch, not this one.

## Doc lines for the orchestrator
- `docs/multi-tenancy.md` (or KNOWN_ISSUES, by the orchestrator):
  - "On the synthetic tenants (`cedar-auto`, `orchid-mobility`) a paid renewal is not issued: no POSP/BQP is named for their sample dealers, so every payment ends in a handoff (RR-82 gate r2, finding 1)."
  - "Billing (`scripts/usage_report.py`) and the WhatsApp Cloud sender serve the demo tenant only; per-tenant billing, sender numbers and template text are not built."
  - "One `RENEWALS_ACCESS_CODE` admits every tenant on an instance that is not pinned."
- Pay and policy links use `RENEWALS_PUBLIC_BASE_URL` when it is set. It is global, so on a shared instance behind a per-tenant-host ingress, every tenant's links would carry that one host. I inferred this from `app/config.py::base_url` and did not probe it. It is worth a line next to the "behind an ingress" sentence.
