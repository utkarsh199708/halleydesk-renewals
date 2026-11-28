GATE FAILED

# Cloud gate: RR-82 fix branch `rr-fix-82-multitenant` (stacked on PR #63), round 2 re-gate (report r3)

- **Checked commit:** `643c0b3` (origin/rr-fix-82-multitenant).
- **Base:** `origin/rr-82-multitenant` (`dae91cd`).
- **Current `origin/main`:** `7ccfaa9`.
- **What is new since the last gate:** only `643c0b3`, a plain merge of origin/main `a49633d` into the branch. The previous gate (`gate-rr-fix-82-multitenant-r2`, GATE PASSED) checked `f5641cd`. This merge brings in main's RR-78 transcript audit (`app/review/**`, `app/api/review.py`, `scripts/transcript_export.py`) and RR-20's v2 clients. `git show --remerge-diff 643c0b3` is empty, so the merge had no conflicts and no hand resolution.
- **PREVIOUS FINDINGS:** the list in the gate prompt was empty. The r2 gate also had no findings. I therefore re-probed the r1 finding (`FEED_PATH` and merge-readiness) and the round-1 isolation fixes.
- **Claude-mode checks:** this VM has no Anthropic key. The Claude-mode demo_check and llm_smoke were **not run here**; a separate local key step runs them.

## Results

| Check | Result |
|---|---|
| r1 finding 1 re-probe (`mock.FEED_PATH`, merge with main) | PASS. `git merge-tree --write-tree origin/main HEAD` is clean (tree `5a8c917`). On that tree, `test_rr73_gate_fixes`, `test_rr82_*`, `test_tenancy`, `test_hygiene`, `test_rr78_*` and `test_rr20_*` all pass: 464 passed. |
| Round-1 fixes re-probe over real HTTP (shared `RENEWALS_SECRET` and `RENEWALS_PARTNER_NAME` set, :4663) | PASS. Details under Adversarial probes. |
| Step 1: scope of the diff | PASS. The 3-dot diff is large only because main was merged in. Against the merged tree of base and main `a49633d` (`git merge-tree` → `698b7d8`), the net change touches only allowed files: `.env.example`, `app/config.py`, `app/main.py`, `app/seed.py`, `app/tenancy.py`, `app/v2/mock.py`, `docs/multi-tenancy.md`, new `tests/test_rr82_{feed_path,isolation,scope}.py`, plus the conflict resolution in `app/dealer/credit.py` and `app/seed.py`. `git diff a49633d HEAD` on `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `docs/KNOWN_ISSUES.md`, `scripts/` and `.claude/` is empty. The branch has no conflict markers. |
| Step 2: full no-key suite on HEAD | PASS: **6880 passed** in 465 s, 0 failed or errored. The real-Chrome ui_smoke tests ran and passed; Chrome rendered in this VM. |
| `tests/test_hygiene.py` on its own | PASS: 35 passed |
| Changed-module tests (`test_rr82_*`, `test_tenancy`, `test_rr73_gate_fixes`, `test_foundation`) | PASS: 151 passed |
| Step 3: simulated demo_check (127.0.0.1:4661, temp DB, throwaway code) | PASS: 15/15 in 1.2 s. Partner is "Demo Motors Insurance Broking", so the demo tenant is unchanged. It also passed 15/15 on :4663 with a shared secret and the partner override set. All servers stopped. |
| Step 4: new tests against a `git archive origin/rr-82-multitenant` copy | PASS. 9 fail on base and pass on the branch: `test_feed_path_names_the_demo_feed`, 5 `test_rr82_isolation` tests, and 3 whitespace cases in `test_rr82_scope`. The other 12 are regression pins and pass on both. |
| Step 4: adversarial probes on the newly merged review endpoints | **FAIL**: finding 1 |
| Step 5: `git merge-tree --write-tree origin/main HEAD` (main `7ccfaa9`) | CLEAN, no conflicting files |
| Claude-mode demo_check and llm_smoke | NOT RUN here (no key); pending the orchestrator's local key step |

### Adversarial probes (real uvicorn server, raw HTTP)

**`X-Tenant-ID` header (unpinned server, :4661):**
- These select the named tenant (200, correct `partner`): `" demo"`, `"cedar-auto\t"`, `"\t orchid-mobility \t"`.
- These are refused with 404: `"   "`, `"\tCedar-Auto"`, `"cedar-auto\xa0"`, `"orchid-mobility,demo"`, `"demo cedar-auto"`.
- `"cedar-auto\x0b"` gets 400 from uvicorn before the app sees it.
- On `/api/review/counts`, these get 404 with `nosniff`: `Orchid-Mobility`, `orchid-mobility;demo`, `orchid-mobility\xa0`, `../cedar-auto`, `""`.

**Review endpoints (new from main):**
- `/api/review/counts` returns each tenant's own figures: demo total 4, orchid 0, cedar 0.
- `/api/review/transcripts/60` returns 200 for demo, and 404 as orchid or cedar. There is no cross-tenant transcript read.
- An access cookie from one tenant gets 401 for another tenant: demo→orchid, orchid→demo, cedar→orchid, and orchid with no header.

**Signed links (shared `RENEWALS_SECRET`, :4663):** I minted pay tokens (`payment_id` 1) and policy-PDF tokens (`policy_id` 1) in each tenant's scope, then opened each with no header and as every tenant.
- Demo tokens open only with no header or as demo (200).
- Every cross-tenant open is refused: pay 400, policy 403.
- Orchid and cedar tokens opened as their own tenant get 404, because there is no such record in that tenant's DB. There is no fallback to demo's record 1.

**Signed payment callback (same server, logged in per tenant):**
- A demo-signed event sent to demo passes the signature check. It is then refused with `amount_mismatch`, which shows the signature verified.
- Every cross-tenant send is refused with `bad_signature` (6 cases).
- An orchid or cedar event sent to its own tenant is refused with `unknown_payment`.

**Partner override:** `/healthz` shows the override name for demo only. Orchid and cedar keep their registry broker names.

## Findings

1. **should-fix: review worksheets from all tenants share one folder. One tenant's worksheet blocks another's, and the 409 names the other tenant's file.**
   - **Introduced by:** the round-2 merge of main (RR-78). Not covered by any gate yet.
   - **Code:** `app/review/sampling.py:297` `review_dir()` returns one folder for the whole process (`RENEWALS_REVIEW_DIR`, else `~/.local/share/ria-renewals/review-worksheets`). `worksheet_name()` (`:411`) is `review-<week>-<seed>-<fp>-n<size>` and has no tenant in it. The worksheet JSON carries no tenant id either.
   - **Repro (unpinned server, :4662, `RENEWALS_REVIEW_DIR` set to a temp folder):** I sent `POST /api/review/worksheets {"seed":"gate-r3","week":"2026-W47","size":3}` as orchid, then demo, then cedar, each with its own login.
     - orchid → 201 `review-2026-W47-gate-r3-2fafcab5-n0.md`
     - demo → 201 `...-n3.md`
     - cedar → **409** "A worksheet named review-2026-W47-gate-r3-2fafcab5-n0.md already exists…"
   - **Impact:**
     - Cedar cannot write its worksheet because orchid's file exists.
     - The refusal tells cedar that another tenant drew that sample.
     - Masked transcript samples from different tenants sit in one folder, with no label saying which tenant each belongs to.
     - The ticket asks for "tenant isolation of data", and a pinned one-tenant-per-instance deployment that shares a review dir has the same collision.
   - **Minimal fix:** this is a one-line hook in a file outside the writer's list, which the orchestrator's defaults allow if listed. For non-demo tenants, make `review_dir()` (or `write_worksheet`'s target) return `<dir>/<tenant-id>/`, and keep demo's path unchanged so RR-78 tests and the demo are unaffected. Optionally add `tenant_id` to the worksheet JSON. Add a failing `tests/test_rr82_*.py` first: two tenants with the same seed, week and size both get 201, into separate folders.
   - **Related, check while fixing:** `scripts/transcript_export.py` runs in the deployment tenant (pinned, else demo) and has no tenant option. That is acceptable, but `docs/multi-tenancy.md` should say so.

### Observations (not blocking)

- Background work outside a request (the scheduler, which is off by default, and the offline export script) runs in the deployment tenant only: the pinned tenant, else demo. On an unpinned shared instance, synthetic tenants get no scheduled reminders. This is consistent with the documented "pin one tenant per deployment" model, but it is not written down in `docs/multi-tenancy.md`.
- The round-1 observation still applies: one access-cookie name is shared across tenants, which only affects an unpinned demo instance.
- The PR's diff into `rr-82-multitenant` shows all of main's merged commits. Review the writer's own work as `git diff 698b7d8 HEAD`, the merged tree of base and main `a49633d`.

## Doc lines for the orchestrator

- RR-82 fix r2 re-gate (`643c0b3`): no-key suite 6880 passed, hygiene 35 passed, simulated demo_check 15/15, merges cleanly with main `7ccfaa9`. Claude-mode demo_check and llm_smoke not run in the cloud gate (no key).
- KNOWN_ISSUES candidate: "RR-82 × RR-78: review worksheets are written to one folder for all tenants, so one tenant's worksheet blocks another's (409, naming the other's file). Needs a per-tenant subfolder."
- docs/multi-tenancy.md candidate: "Scheduled reminders and the transcript export script run in the deployment tenant only (the pinned tenant, else demo)."
