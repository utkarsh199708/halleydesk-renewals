# Billing and usage (RR-84)

Price = a **flat fee per renewed case** + **Meta message cost passed through at cost**.
It is never a share of premium or brokerage; `build_invoice` has no such input and refuses usage
data that carries one. Money is integer paise (rates are Decimal), never floats.

## What is counted (read-only)
- **Renewed case**: renewal in state `issued` whose policy `issued_at` falls in the month.
- **Not renewed closures** (audit action `closed`): reported, not billed.
- **Billable message**: outbound `template` message, status not `failed`, sent in the month. Session replies are free.
  Template category comes from `app/billing/rates.json`; `RENEWALS_REMINDER_STYLE=marketing` prices the four reminders as marketing.
- Tenant is a parameter (`demo` only for now; the tables have no tenant column, so another id reports zero).

## Rates (data: `app/billing/rates.json`)
utility Rs 0.115, marketing Rs 0.8631 per message; first 1,000 messages per sender number per month free
(applied chronologically: the earliest messages of the month, by time sent, are the free ones, whatever their category). Source note: *list price, 1 Oct 2026, to be re-verified*.
Rounding: per line, half up to whole paise.

## Flat fee (private)
Halley Desk's real price is not stored in the repository. Set `RENEWALS_BILLING_FLAT_FEE_INR` or pass `--flat-fee`.
With neither, a fake **DEMO** placeholder of Rs 1.00 is used and the invoice is marked `demo_fee: true`.

## Invoices
Number `HD-<TENANT>-<YYYYMM>` (e.g. `HD-DEMO-202611`). No clock input: the same month, tenant and inputs give identical files.

    python scripts/usage_report.py --month 2026-11 [--tenant demo] [--flat-fee 1.00] [--out var/billing]

Writes `usage-*.json`, `invoice-*.json`, `.txt` and `.csv`. Not included: tax, BSP mark-up (list prices only, an estimate).
