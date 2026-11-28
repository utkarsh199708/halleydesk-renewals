# Pilot proposal: WhatsApp renewals, 90 days

Status: draft for the founder. Synthetic data only. No price, fee or discount appears here; every commercial item is `TBD (founder)` or a `{{TOKEN}}`. Facts come from PRD section 15 (the 90-day pilot), section 7.4 and `docs/KNOWN_ISSUES.md`.

## What we propose
A paid 90-day pilot of a WhatsApp renewal assistant for **private car renewals only**, in one region or one dealer group chosen by the broker. Policies expiring in the pilot window, sized so that at least 1,000 reminders go out (to confirm against the broker's book). About one owner in five is a random hold-out and gets today's process, so the change can be measured.

Prices, the payment link and issuance stay in the broker's platform (called v2.0). We replace nothing there. We never connect to insurers, never hold money and never issue a policy.

## What is real today and what is simulated
Say this plainly at every meeting (PRD section 8, KNOWN_ISSUES items 4, 13):
- The demo runs on synthetic owners and a sample rate card. Premiums, payment and policy issue in the demo are **stand-ins for v2.0** and are labelled so on screen.
- The turnaround time shown in the demo is a stopwatch on a simulated payment and a simulated issue. It is **not** pilot evidence. The pilot measures the real thing.
- The WhatsApp channel in the demo is a simulator. No real WhatsApp account, template or number is used yet.
- The live-model gate has not been run on the final code (KNOWN_ISSUES item 4); the demo falls back to a simulated assistant and says so.
- Insurer service figures print as "sample figure" until a source is loaded.

## Four measures (each against the hold-out and the broker's past baseline)
1. Turnaround: Engaged TAT (owner's first reply to policy, median and 90th percentile), the share renewed before expiry, and Renewal TAT in days.
2. Renewal completion rate.
3. Share of completed renewals with no person involved, and staff minutes per renewal.
4. Owner experience: opt-out rate, complaint count, one-tap rating after issue.

## What we expect to test (not promises)
Median Engaged TAT under 15 minutes for owners who finish with no person involved; a reply within 10 seconds for 9 in 10 messages; at least half of completed renewals with no person from the broker or dealer; an improvement over the hold-out whose size is set in week 0 once the baseline is known.

## Timeline
| Weeks | Work |
|---|---|
| 0 | Sign-off: scope, baseline, success thresholds, data agreement, stop conditions |
| 1 to 2 | Adapter against v2.0 test data; templates submitted; wording reviewed by the broker's compliance team |
| 3 | Internal test with staff phones only; handoff drill |
| 4 | Soft launch: one dealer, about 50 owners, every conversation read by a person afterwards |
| 5 to 11 | Full pilot scope; weekly review of the four measures and every handoff reason |
| 12 | Freeze, compare with the hold-out, written report |
| 13 | Decision meeting |

## What each side provides
**Broker:** the renewal feed and write-back route from v2.0; the quote, payment and issuance route (two proposed calls, or a deep link); the dealer workshop tie-up list; the WhatsApp Business account and number; opt-in records; two staff for handoffs; a compliance reviewer; baseline data for two quarters; one named decision-maker.
**Halley Desk:** the product, the v2.0 adapter, the WhatsApp connection, hosting in India (or inside the broker's cloud), the console, a weekly report, same-day fixes for anything that touches a customer.

## Exit criteria and stop conditions
Exit criteria are agreed in week 0 and written down: thresholds meaning **roll out**, **extend** or **stop**. Stop conditions at any time, any one pausing sends until fixed and reviewed: a policy issued without confirmed payment; the assistant stating a figure that differs from the system; a message sent to an opted-out owner; a data incident.

## Fee and terms
Pilot fee: {{PILOT_FEE}}. Structure (fixed, per renewal issued, or both): TBD (founder). Messaging: the broker's own WhatsApp Business account and Meta bill carry message charges (PRD section 15); any pass-through or other term is TBD (founder). See `commercial-model.md`.
