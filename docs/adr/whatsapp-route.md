# ADR: WhatsApp route for the pilot is Meta Cloud API direct (RR-95)

Status: decided by the product manager (the founder delegated the choice). Needs the founder's review before RR-18 goes beyond the simulator.

## Context

The engine talks to owners only through the channel interface (`app/channel/`). The demo uses the simulator. The pilot needs a real route to WhatsApp. Business-started messages must be approved templates, and Meta charges per billable message by category (utility, marketing, service). A business solution provider (BSP) sits between us and Meta and usually adds a markup, a plan fee, or both.

Ria already has its own console, with the inbox and the human handoff. A BSP's inbox and agent tools would duplicate that.

No rate, price or vendor quote is written in this repository. The cost model reads every rate from the environment and refuses to print a number until one is supplied.

## Options

| | A. Meta Cloud API direct | B. BSP, enterprise plan with no per-message markup | C. BSP reseller (self-serve) |
|---|---|---|---|
| Per-message cost | Meta's rate only | Meta's rate only | Meta's rate plus a markup, often on inbound and free messages too |
| Fixed cost | none known | monthly plan fee | none or small |
| Inbox and handoff | not provided; we use the console | provided, not needed | provided, not needed |
| Template submission, webhooks, quality rating | we own them | shared with the BSP | shared with the BSP |
| Extra moving part | none | one vendor | one vendor |
| Lock-in | lowest | medium | medium |

The model compares the three with `scripts/whatsapp_cost_model.py`. Option B differs from A by the plan fee spread over volume. Option C differs from A by the markup times every message.

## Decision

Use **Meta Cloud API direct** (option A) for the pilot. No BSP.

## Consequences

We own, inside the adapter (RR-18):

- template submission and approval status, including the category we ask for;
- the webhook route: verification, signature check on the raw body, quick reply, and safe repeats by message id;
- number quality rating and messaging limits, shown in the console so a falling rating is seen early;
- the 24-hour window per owner (already modelled in `app/channel/simulator.py`);
- per-message category and billable flag, recorded from the delivery and pricing webhooks (the `pricing.category` and `billable` fields), so the cost screen (C-15) can show actual cost.

RR-18 contract items for the adapter: send template messages (outside the window) and session messages (inside it), refusing a session message outside the 24-hour window as the simulator does; receive delivery and pricing webhooks; record `pricing.category` and `billable` per message; submit templates and read their approval status; read the number quality rating.

We do not need a BSP inbox: the console already provides the inbox and the handoff.

If direct proves too heavy, the channel interface lets us move to a BSP later with one more class and no change to the engine.

## What stays simulated

- The simulator is the default channel. Nothing sends in demo mode.
- No real messages, accounts, numbers or spend until the founder says so.
- Adapter tests use recorded synthetic webhook payloads and a mock server on localhost only.
- The cost model output is illustrative: the traffic mix is assumed, and the rates are whatever the operator supplies.

## Cost model: environment variables

Rates come from these names only. Every default is the literal string `TBD`, and the script prints no number while any rate its options need is `TBD`, unset or not a plain non-negative number (ASCII digits and at most one dot, such as `0.10`; no exponent, sign, separators or other-script digits; at most 1000000000). The traffic flags are held to the same rule, and mix shares must each be between 0 and 1 and sum to 1.

| Variable | Used by | Meaning |
|---|---|---|
| `WA_RATE_UTILITY` | A, B, C | Meta charge per billable utility message |
| `WA_RATE_MARKETING` | A, B, C | Meta charge per billable marketing message |
| `WA_RATE_SERVICE` | A, B, C | Meta charge per billable service message (0 is allowed) |
| `BSP_MARKUP_PER_MSG` | C | reseller markup on each message, inbound and outbound |
| `BSP_PLAN_FEE_MONTHLY` | B | monthly plan fee, spread over monthly conversations |

Run: `python scripts/whatsapp_cost_model.py [--option direct|bsp_enterprise|bsp_reseller] [--mix ...] [--billable-msgs N] [--inbound-msgs N] [--monthly-conversations N]`.

## Open items for the customer's WhatsApp Business account

- Business verification and display name: what Meta asks for and how long it takes (to confirm).
- A phone number for Ria not used on another WhatsApp account (to confirm the rules for moving one).
- Access token kept in an environment variable on the server, never in a file or a log; how it is renewed (to confirm).
- A public HTTPS webhook address with a valid certificate.
- The templates submitted in the owners' languages, and the category each is approved under.
- The consent record shown to Meta if asked.
- The founder supplies the current rates to the operator who runs the cost model; they are not stored here.
