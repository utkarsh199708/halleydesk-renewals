# "Why not Binary Semantics?" (answer for a prospect who asks)

Purpose: give a respectful, checkable answer. Every factual claim about the other company is marked **verify before use** and must be checked against its public materials, with the date, before it is said aloud. We make no claim about their product quality, finances, customers or intentions. Nothing here has been checked from this repository (it has no outside access); the list at the end says what could not be verified.

## The answer, in one paragraph
"We are not a replacement for a platform. We do one narrow job on top of the one you already have: renewal reminders and a guided renewal chat on WhatsApp for private cars, measured against a hold-out in 90 days. If you want to know whether a WhatsApp renewal flow shortens your renewal time, a small pilot answers it."

This paragraph says nothing about any other company. Do not add "they are established" or "that is a different purchase": those describe the other company and belong in the claims table below.

## Comparison of approach (about our product only)
| # | What our product does / does not do | Source in this repo |
|---|---|---|
| A1 | Does: owner-facing WhatsApp renewal chat for private cars. | `docs/PRD.md` section 15 |
| A2 | Does not: replace v2.0, issue policies, hold money or connect to insurers. | `docs/PRD.md` section 7.4 |
| A3 | Does: ask v2.0 for quotes and issuance (proposed calls) or deep-link into its journey. | `docs/PRD.md` section 7.4 |
| A4 | Does: check every figure in code against tool results; the model cannot choose, pay or issue. | `docs/demo-script.md` |
| A5 | Does: measure against a random hold-out with exit criteria agreed in week 0. | `docs/PRD.md` section 15 |
| A6 | Does not (yet): run real WhatsApp, real insurers or real payment; these are simulated and labelled. | `docs/KNOWN_ISSUES.md` |
| A7 | Does not: cover two-wheelers, commercial vehicles, claims or endorsements in this build. | `docs/PRD.md` section 17 |

## Claims about the other company: all marked verify before use
| # | Claim to check | Status |
|---|---|---|
| C1 | What products they list on their own website for insurance distribution or renewals. | verify before use |
| C2 | Whether they offer a WhatsApp renewal channel, and in what form. | verify before use |
| C3 | Whether the prospect already has a contract with them (ask the prospect; do not assume). | verify before use |
| C4 | Their public customer list, if any (do not name customers in our material). | verify before use |

## Do not say
Anything about their quality, price, stability, finances, staff or customers; anything comparative about performance; any claim we cannot show a dated public source for.

## What I could not verify
- Everything in the claims table: no outside access from this repository session; nothing was looked up.
- Whether the prospect uses or has evaluated them (this may be the content of the VP's email, which is not in this repo).
- Any comparison of features, pricing or reference customers.
