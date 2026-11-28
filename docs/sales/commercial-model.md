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
| Messaging pass-through (Meta charges) | basis (at cost or otherwise): TBD (founder) | TBD (founder) |
| Model usage | included, or pass-through | TBD (founder) |
| Hosting in India | included or separate: TBD (founder) | TBD (founder) |
| Post-pilot rollout pricing | to be agreed from the week 13 decision | {{ROLLOUT_PRICING}} |
| Payment terms and invoicing | | TBD (founder) |

## Structural facts that bear on price (no numbers)
- The broker's WhatsApp Business account, number and bill from Meta are the broker's (PRD pilot section: "their bill from Meta"). Message cost therefore does not sit inside our fee unless the founder decides otherwise.
- We never hold money and never take a share of premium (PRD 7.4). Any "per renewal" component is a service fee, not a commission. TBD (founder) whether it is offered at all.
- The pilot is measured against a hold-out; a success-linked component, if any, would use the exit criteria agreed in week 0. TBD (founder).
- Usage metering for billing is planned (rr-84, not merged); what would be charged from it is a founder decision.

## Configuration names (no values in the repository)
The `{{...}}` items above are template tokens, not environment variables. If a script ever needs a rate it must read it from an environment variable name chosen then (for example `SALES_PILOT_FEE`, set nowhere in the repository). Values live in the founder's private notes or environment, never in git.

## Before any figure is quoted
- Founder fills the tokens privately.
- The proposal's fee line is rendered outside the repository.
- Nothing priced is committed.
