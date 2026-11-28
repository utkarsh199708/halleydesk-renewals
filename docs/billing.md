# Billing and usage (RR-84)

Price = a **flat fee per renewed case** + **Meta message cost passed through at cost**.
It is never a share of premium or brokerage; `build_invoice` has no such input and refuses usage
data that carries one. Money is integer paise (rates are Decimal), never floats.

## What is counted (read-only)
- **Renewed case**: renewal in state `issued` whose policy `issued_at` falls in the month.
- **Not renewed closures** (audit action `closed`): reported, not billed.
- **Messages**: every outbound message that did not fail, sent in the month, priced the same way as the console cost panel
  (`app/metrics.py`, RR-100), so the invoice and the console agree:
  - an outbound **template** is charged at its category rate (utility or marketing), **with no free allowance**;
  - every other outbound message is a **service** message: the first 1,000 per sender number per month are free, later ones cost the service rate;
  - inbound messages and failed messages are not charged; the optional BSP mark-up (`RENEWALS_BSP_MARKUP_INR`) is added to each charged message.
- Tenant is a parameter (`demo` only for now; the tables have no tenant column, so another id reports zero).

## Known limits
- **Category is decided at report time.** The `messages` table does not store Meta's category, so the category comes from the template name
  and `RENEWALS_REMINDER_STYLE` when the report runs (as in the console). Run a month's report with the style the month was sent under. Follow-up for the owner
  of `app/db.py` / `app/channel`: record the category on each outbound template message.
- Tenant ids are `[a-z0-9_]+` (anything else is refused, so one id gives one invoice number); months must be exactly `YYYY-MM` (ASCII digits).
- The flat fee must be whole paise (at most 2 decimal places); finer amounts are refused, not rounded.

## Rates
Not copied here. Template rates come from `app/channel/templates.py` (utility Rs 0.115, marketing Rs 0.8631 at the time of writing), and the service
rate and free allowance from `PRICE_TABLE` in `app/config.py`. `app/billing/rates.json` holds only the source note: *list price, 1 Oct 2026, to be re-verified*.
Rounding: per line, half up to whole paise.

## Flat fee (private)
Halley Desk's real price is not stored in the repository. Set `RENEWALS_BILLING_FLAT_FEE_INR` or pass `--flat-fee`.
With neither, a fake **DEMO** placeholder of Rs 1.00 is used and the invoice is marked `demo_fee: true`.

## Invoices
Number `HD-<TENANT>-<YYYYMM>` (e.g. `HD-DEMO-202611`). No clock input: the same month, tenant and inputs give identical files.

    python scripts/usage_report.py --month 2026-11 [--tenant demo] [--flat-fee 1.00] [--out var/billing]

Writes `usage-*.json`, `invoice-*.json`, `.txt` and `.csv`. Not included: tax, BSP mark-up (list prices only, an estimate).
