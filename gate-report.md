GATE PASSED

# Cloud gate: RR-84 billing usage (`rr-84-billing-usage`), round 2

Head judged: `2ae8b5a` (diff `origin/main...HEAD`). Commits since the round-1 gate: `a467fc7` (merge of origin/main) and `2ae8b5a` ("price Meta cost like the console: templates at category rate, free allowance on service messages; rates from templates.py and PRICE_TABLE").

Claude-mode demo_check and llm_smoke were **not run here**, because no Anthropic key exists in this VM. A separate local step runs them.

## Results

| # | Check | Result |
|---|-------|--------|
| 0 | Previous findings re-probe | None to re-probe: round 1 had no blocking findings |
| 1 | `git diff origin/main...HEAD --stat` scope | 8 files, all in scope: `app/billing/{__init__,config,invoice,usage}.py`, `app/billing/rates.json`, `docs/billing.md`, `scripts/usage_report.py`, `tests/test_rr84_billing.py`. No edits to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/demo-script.md, scripts/*smoke*, scripts/demo_check.py, app/config.py, or docs/KNOWN_ISSUES.md. The merge commit adds nothing outside main. |
| 2a | Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 pytest -q -p no:cacheprovider`) | **4842 passed**, 0 failed, 0 errors (127.5 s) |
| 2b | `tests/test_hygiene.py` alone (with test_rr84_billing.py) | 73 passed |
| 3 | Simulated demo_check (port 4651, temp DB under /tmp, throwaway access code) | **15/15 passed**. Server stopped afterwards (the `python -m app` child process was confirmed stopped; /healthz no longer answers). |
| 4a | New tests on a `git archive origin/main` copy | Fail: collection error, because `app.billing` does not exist on main |
| 4b | New test file on the pre-fix code (`a467fc7`) | 10 failed / 28 passed. The fix's tests (console match, templates get no free allowance, free tier for service messages, rates from the console source, rounding, renderers, category by style) fail before the fix and pass after it |
| 4c | Branch: tests/test_rr84_billing.py | 38 passed (inside the full run) |
| 4d | Adversarial probes (real engine/HTTP DB and CLI) | See below. No blocking issue found |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean: tree `a37d0483…`, exit 0, no conflicting files |

### Adversarial probes (run against the DB that the 15-step demo_check produced over HTTP, plus the CLI)
- **Console match on live data:** `/api/console/summary` cost.whatsapp gives 23 utility + 22 service messages (22 of them free), Rs 2.645 for all time. The invoice gives Nov: 22 utility = Rs 2.53 and 22 free service messages; Oct: 1 utility = Rs 0.12. The months add up to the console total, give or take per-line rounding. With `RENEWALS_BSP_MARKUP_INR=0.05`, the utility line is 22 × 0.165 = Rs 3.63, which is correct.
- **No premium or brokerage pricing:** a `commission` or `premium_inr` key in the usage dict is refused with ValueError. A `brokerage=` keyword is refused with TypeError. A `premium` key nested inside `billable_messages` is ignored, because only rate categories are read. The SQL never selects amount, premium or brokerage.
- **Money is never a float:** a float fee is refused, as are a bool or Decimal `flat_fee_paise`, `flat_fee_paise(1.5)` (TypeError), `NaN` and `Infinity`. CLI `--flat-fee 1.005`, `-1` and `abc` all exit with rc 2 and a clean message.
- **Free tier and rounding:** 999, 1000, 1001, 1002 and 2000 service messages give 0, 0, 12, 23 and 11500 paise. 1000 utility messages give 11500 paise, since templates get no free allowance. 1 marketing message gives 86 paise; 3 give 259.
- **Tenant and month:** `acme` gives an empty report. `Demo`, `demo;drop` and `''` are refused. Months `2026-11-01`, `11-2026` and `2026-11%` are refused. CLI `--tenant ../x` and `--month 2026-13` exit with rc 2 and write no files.
- **Idempotence and read-only:** two CLI runs give byte-identical output directories. The DB sha256 is unchanged after the runs. A missing DB exits with rc 1 and writes no files.

## Findings

None blocking. Non-blocking notes for the orchestrator:

1. **Change from the original writer brief (needs orchestrator confirmation).** The original brief put the rate table "as DATA in a config file you add", with "first 1,000 free per number per month". Commit `2ae8b5a` changed two things to match the console cost panel (`app/metrics.py`, RR-100):
   - Rates now come from `app/channel/templates.CATEGORY_RATE_INR` and `PRICE_TABLE` (read, not edited). `rates.json` now holds only the source note.
   - The 1,000 free messages now apply to **service** messages only. Templates are always charged.

   The commit message says this was deliberate, and it is tested against the console. If the fix round did not ask for it, it needs sign-off.
2. **Doc contradiction.** `docs/billing.md:38` says "Not included: tax, BSP mark-up", but `docs/billing.md:14` and `load_rates()` add `RENEWALS_BSP_MARKUP_INR` to every charged message. The invoice also does not show that a mark-up was applied.
3. **Dead code.** `app/billing/config.py:71` `reminder_style()` is never used, and it is imported but not used in `app/billing/usage.py:24`.
4. **Negative counts accepted.** `build_invoice` accepts negative counts: `utility=-10` gives -115 paise, and `closed_cases=-3` gives -300. No real path produces them, because `collect_usage` returns COUNT(*).
5. **Traceback on a missing rates file.** If `RENEWALS_BILLING_RATES_PATH` points to a missing file, the CLI stops with a FileNotFoundError traceback instead of a clean rc 2 message.
6. **Seeded demo history is not billed.** After a demo reset, 24 renewals are `issued` (the console funnel says "Policy issued 24"), but only 3 have a `policies` row. Those 3 came through the real flow; the other 21 are seeded history in `app/seed.py` with only an audit row. So the Nov invoice bills 3 renewed cases. This is correct under the documented rule. The engine guard (`app/engine/state.py:108`) requires a policy row for a real transition to `issued`. It will look inconsistent if anyone compares the two numbers in a demo.
7. **Same number, different content on a rerun.** Re-running a month after late data arrives overwrites the invoice with the same number and a different total. That follows from "deterministic number per month/tenant"; there is no versioning.

## Doc lines the orchestrator may add
- docs/billing.md: remove "BSP mark-up" from the "Not included" line. The mark-up from `RENEWALS_BSP_MARKUP_INR` is included.
- docs/billing.md, Known limits: "Seeded demo history (app/seed.py) marks renewals issued without a policies row, so they are not billed; only renewals issued through the real flow are counted."
- Not run in this gate: Claude-mode demo_check and llm_smoke (no key in the VM). They go to the local step.
