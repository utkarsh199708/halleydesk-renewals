# Commercial model (structure only)

**Pricing is private.** This file holds no real number. Each figure is `TBD (founder)` or an environment-style token the founder fills in outside the repository. Do not put a price, fee, discount, rate or example amount in any file under `docs/sales/`.

## Open choice (PRD open question 9)
Is the pilot priced as a fixed fee, per renewal issued, or both? Answer: TBD (founder).

## Items and their placeholders
| Item | Basis (options) | Value |
|---|---|---|
| Pilot fee for 90 days | fixed | {{PILOT_FEE}} |
| Per-renewal component | per policy issued through the assistant | {{PER_RENEWAL_FEE}} |
| Setup and integration (adapter to v2.0) | one-time, included or separate | {{SETUP_FEE}} |
| Discount for the pilot or a reference customer | optional | {{PILOT_DISCOUNT}} |
| Messaging pass-through (Meta charges) | at cost, billed to the broker's own WhatsApp account per the proposal | TBD (founder) |
| Model usage | included, or pass-through | TBD (founder) |
| Hosting in India | included for the pilot | TBD (founder) |
| Post-pilot rollout pricing | to be agreed from the week 13 decision | {{ROLLOUT_PRICING}} |
| Payment terms and invoicing | | TBD (founder) |

## Structural facts that bear on price (no numbers)
- The broker's WhatsApp Business account, number and bill from Meta are the broker's (PRD pilot section). Message cost therefore does not sit inside our fee unless the founder decides otherwise.
- We never hold money and never take a share of premium (PRD 7.4). Any "per renewal" component is a service fee, not a commission. TBD (founder) whether it is offered at all.
- The pilot is measured against a hold-out; a success-linked component, if any, would use the exit criteria agreed in week 0. TBD (founder).
- Usage in the product is metered by the billing module (`app/billing`); what is charged from it is a founder decision.

## Configuration names (no values in the repository)
Any rate used by a tool or script comes from an environment variable name only, for example `{{PILOT_FEE}}`, `{{PER_RENEWAL_FEE}}`. Values live in the founder's private notes or environment, never in git.

## Before any figure is quoted
- Founder fills the tokens privately.
- The proposal's fee line is rendered outside the repository.
- Nothing priced is committed.
