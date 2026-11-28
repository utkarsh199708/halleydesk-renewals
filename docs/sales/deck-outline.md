# Deck outline: 10 slides

Synthetic names only (Rohan Mehta, Ananya Deshpande, "Demo Motors Insurance Broking"). No logos. No price on any slide; fee slide shows `{{PILOT_FEE}}`. Each slide names the file in this repo that backs it.

## Slide 1
**Title:** One job: faster, measured renewals on WhatsApp
**Speaker line:** "You asked about renewal turnaround; this is built around that question, for private cars, owner-facing only."
**Bullets:**
- Owner-only chat; not the dealer portal
- Prices, payment and policy stay in v2.0
- Everything on screen is made up and says so
**Source in the repo:** `docs/PRD.md` (section 1 and 2)

## Slide 2
**Title:** What we heard
**Speaker line:** "I will read your points back before I show anything." (Fill from the founder's email; see `vp-reply-skeleton.md`.)
**Bullets:**
- TBD from the founder's email
- Where the demo answers each point
- What we do not do
**Source in the repo:** `docs/sales/vp-reply-skeleton.md`

## Slide 3
**Title:** The owner's journey
**Speaker line:** "Reminder, price card by a printed rule, choose, confirm, pay link, receipt."
**Bullets:**
- Current insurer plus the three lowest premiums, rule printed on the card
- Choice and confirmation are taps, recorded
- Typed "I have paid" changes nothing
**Source in the repo:** `docs/demo-script.md`

## Slide 4
**Title:** Rules decide, the AI explains
**Speaker line:** "The model answers questions; code does everything that matters."
**Bullets:**
- Every figure comes from a tool result and is checked in code
- The model cannot choose an insurer, confirm, pay or issue
- If the model is down, fixed messages continue
**Source in the repo:** `docs/demo-script.md`

## Slide 5
**Title:** Turnaround, measured
**Speaker line:** "Our demo number is a stopwatch on simulated steps; the pilot measures yours against a hold-out."
**Bullets:**
- Engaged TAT as headline; Renewal TAT in days
- Your baseline sits beside ours
- Demo timing is not pilot evidence
**Source in the repo:** `docs/KNOWN_ISSUES.md`

## Slide 6
**Title:** What we replace: nothing
**Speaker line:** "Three calls in and out of v2.0; two proposed for quotes and issuance."
**Bullets:**
- Renewals due in, status and policy out
- Quotes and issuance from v2.0, or a deep link
- We never connect to insurers or hold money
**Source in the repo:** `docs/v2-adapter-contract.md`

## Slide 7
**Title:** Safety and compliance
**Speaker line:** "Opt-out in code, audit on every action, your compliance team reviews wording."
**Bullets:**
- STOP and handoff handled in code before the assistant
- Full audit trail; no card details held
- Customer data to the AI provider: stated openly
**Source in the repo:** `docs/security/data-flow.md`

## Slide 8
**Title:** The 90-day pilot
**Speaker line:** "One region, 90 days, four measures, a hold-out group."
**Bullets:**
- Weeks 0 to 13 plan; soft launch with about 50 owners
- Four measures against hold-out and baseline
- Exit criteria and stop conditions agreed in week 0
**Source in the repo:** `docs/PRD.md` (section 15)

## Slide 9
**Title:** Commercial model
**Speaker line:** "Structure is open; the number is not for this slide."
**Bullets:**
- Pilot fee: {{PILOT_FEE}}
- Structure (fixed, per renewal, both): TBD (founder)
- Messaging: on the broker's own WhatsApp account and Meta bill (PRD section 15)
**Source in the repo:** `docs/sales/commercial-model.md`

## Slide 10
**Title:** What is simulated, and the next step
**Speaker line:** "Here is what is real and what is not. Can we book the technical session and get your baseline data?"
**Bullets:**
- Simulated: channel, rate card, payment, issuance, data
- Not yet run: live-model gate on final code; real WhatsApp
- Ask: technical session, baseline data, region or dealer group
**Source in the repo:** `docs/KNOWN_ISSUES.md`
