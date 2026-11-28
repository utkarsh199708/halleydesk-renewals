GATE PASSED

# Cloud gate: RR-84 billing usage (`rr-84-billing-usage`), round 2

Judged: `origin/main...origin/rr-84-billing-usage` at `540f01b` (4 commits; the fix commit for this round is `540f01b`, "RR-84 month check accepts ASCII digits only").
Claude-mode demo_check and llm_smoke were NOT run here (no Anthropic key in this VM). A separate local step runs them.

## Results

| Check | Result |
|---|---|
| Diff scope (`git diff origin/main...HEAD --stat`) | 8 files, all on the allowed list: `app/billing/{__init__,config,invoice,usage}.py`, `app/billing/rates.json`, `docs/billing.md`, `scripts/usage_report.py`, `tests/test_rr84_billing.py`. No edits to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/demo-script.md, scripts/*smoke*, scripts/demo_check.py, docs/KNOWN_ISSUES.md. |
| Fix commit `540f01b` scope | 2 lines: `app/billing/usage.py` (regex) and `tests/test_rr84_billing.py` (4 new parametrized cases). Nothing outside scope. |
| Round-1 finding 1 re-probe (see below) | PASS: every non-ASCII-digit month is refused, exit 2, no files written |
| `tests/test_rr84_billing.py` (only test file touched or importing a changed module) | 39 passed |
| `tests/test_hygiene.py` | 35 passed |
| Simulated demo_check (port 4651, temp DB, throwaway access code) | 15/15 passed. Server stopped afterwards. |
| New tests vs `git archive origin/main` | Collection error (`app.billing` does not exist), so they fail on base as required |
| New test cases vs pre-fix branch code (`f7fb4fa`) | The 3 new non-ASCII-year cases fail (fullwidth, Arabic-Indic, Devanagari), the other 36 pass. So the new cases test the fix. |
| Full no-key suite | Not run. Under the round-2 rule it is needed only if the fix touched files outside the original list, or in round 3. Neither applies. |
| Merge-readiness (`git merge-tree --write-tree origin/main HEAD`) | Clean, tree `e466752`, no conflicts |

### Round-1 finding 1: re-probe on the live demo_check database
`scripts/usage_report.py --month <m> --out out2`:

| month | before (round 1) | now |
|---|---|---|
| `２０２６-11` (fullwidth) | exit 0, file `invoice-HD-DEMO-２０２６11.*` | exit 2, `month must look like 2026-11`, no file |
| `٢٠٢٦-11` (Arabic-Indic) | exit 0 | exit 2, no file |
| `२०२६-11` (Devanagari) | `HD-DEMO-२०२६11` via collect_usage | exit 2. `collect_usage` raises ValueError |
| `2026-１１`, `2026-١١`, `૨૦૨૬-11` (Gujarati), `𝟐𝟎𝟐𝟔-11` (math bold) | (extra probes) | all exit 2 |
| `2026-11\n`, `2026​-11` via `collect_usage` | (extra probes) | ValueError |
| `build_invoice` with usage month `２０２６-11` | (extra probe) | ValueError |
| `2026-11` (control) | exit 0 | exit 0, `HD-DEMO-202611`, 3 renewed cases |

`out2` afterwards contains only `invoice-HD-DEMO-202611.{csv,json,txt}` and `usage-demo-2026-11.json`.

### Other adversarial probes through `scripts/usage_report.py` (live DB)
- Tenant: `ＤＥＭＯ`, `ｄｅｍｏ`, `Demo`, `demo\n`, `../x`: all exit 2 and refused.
- Flat fee: `1.005` refused (sub-paisa). `NaN` refused. `-1` refused by argparse. `١٫٠٠` refused.
- Idempotency: two runs for 2026-11 give byte-identical output files (sha1 match).

### Round-1 nits (not blocking): not addressed
- `test_free_tier_through_collect_usage_mixed_and_out_of_id_order` still has the no-op `UPDATE messages SET template_name = 'renewal_first'`.
- The same test still sets and deletes `os.environ["RENEWALS_REMINDER_STYLE"]` by hand, not with `monkeypatch`.

### New observations (not blocking)
- A very large flat fee crashes the script with a traceback. `--flat-fee 1e28` or `1e30` raises an uncaught `decimal.InvalidOperation` from `rupees_to_paise` (`app/billing/config.py:36`, quantize overflows the context precision). The script exits 1 and writes no files, so it does not cause a wrong invoice. The fix would be to catch `InvalidOperation` there and refuse the value with a clear message.
- A flat fee written in fullwidth digits (`--flat-fee １.５０`) is accepted, because `Decimal` parses Unicode digits. The value comes out right (Rs 1.50) and the invoice number is ASCII, so this is harmless. It is listed only to be consistent with the month rule.

## Findings
(none blocking)

## Doc lines for the orchestrator
- RR-84 billing: `scripts/usage_report.py --month YYYY-MM` accepts ASCII digits only. Non-ASCII months and tenants exit 2 with no files written.
- Gate note: `run.py` starts a child `python -m app`. Stopping the server means killing that child as well as the `run.py` PID.
