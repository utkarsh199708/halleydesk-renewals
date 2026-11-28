# Dealer view (RR-79)

Read-only over the existing tables. Sample data only: the four synthetic dealers in `app/data/dealers.json`.

## Credit
Each renewed (state `issued` only; a `paid` case is not yet renewed, so it is **not** counted) or `closed` case is credited to the **selling dealer**: the `dealer_code` stored on the renewal at import. Nothing reassigns it, whoever handles the case. `app.dealer.credit.credit_per_dealer(conn)` and `GET /api/dealer/credit` return renewals, renewed and closed per dealer.

## Weekly summary
`credit.weekly_summary(conn, week)` and `GET /api/dealer/weekly?week=YYYY-MM-DD` (Monday to Sunday India time, the injectable clock's week by default):

| field | meaning |
|---|---|
| due | policy expiry date falls in the week |
| reminded / engaged / renewed (policy issued; payment alone, `paid`, is not `renewed`) | renewals with a `reminder_sent` / `owner_replied` / `policy_issued` audit row in the week, each counted once |
| lapsed | due in the week, expiry already passed, no policy issued (includes owners who renewed elsewhere) |

`python scripts/dealer_report.py --week 2026-11-23 --format csv|text`. CSV cells starting with `= + - @` tab or CR get a leading apostrophe. Text cells are always quoted. Dealer codes are compared trimmed and upper case everywhere (credit, weekly, rule). A week outside the supported dates returns 422 (script: exit 2). Reports and the API hold counts only: no owner names, no phone numbers. The API sits behind the same access gate as every `/api/` path.

## MISP / no-soliciting rule
`app.dealer.rules.may_contact_owner(renewal, contacting_dealer_code=...)` is a pure function returning `Decision(allowed, reason)`. Refused by default: allowed only when the contacting dealer is the selling dealer, the owner has not opted out, and consent is recorded (`consent_opted_in`, `consent_at` and `consent_source` all present, the same test as `reminders.can_send`; missing fields are refused). It accepts a dict or a `sqlite3.Row`, so it can be called with the row `can_send` receives. A renewal whose `dealer_code` column and record disagree is refused.

**Not wired in.** Call it from `app/engine/reminders.py` `can_send()` (after the consent check, with the dealer the reminder is sent on behalf of), and from any future dealer-initiated outbound path.
