# Ria Renewals: demo, pilot and risk draft

Status: draft 1 of 3 (angle: the buyer's side of the table). To be merged with the product and engineering drafts.
Date: 25 November 2026.

Words used here: **owner** is the vehicle owner on the phone. **Broker** is the prospect (the insurance broking arm). **Dealer** is one of their motor insurance service providers. **v2.0** is their existing platform. **Console** is our operations screen for the broker's team.

Items marked **to confirm** are facts we could not verify well enough to state flatly.

---

## 1. The one thing this demo must do

Win a paid 90-day pilot. The prospect told us three things that decide the shape of the demo:

1. Their first question was about turnaround time (TAT).
2. The dealer portal is "not of use" to them. They already have v2.0 for the whole policy lifecycle.
3. The one place they saw value: WhatsApp renewal messages, where "your AI agent can guide customer in selecting the right insurer".

So the demo shows only that. One owner, one renewal, from reminder to policy, with a clock running. Then it shows how the result lands back in v2.0. Anything that looks like the dealer product weakens the pitch and stays out.

## 2. Answer to "How will you bring our TAT lower?"

### 2.1 Definition

We name six moments. Each is an event with a timestamp in the audit trail.

| Mark | Moment | How it is recorded |
|---|---|---|
| T0 | First reminder delivered to the owner | Channel "delivered" status (simulator in the demo) |
| T1 | Owner's first reply or tap | Inbound message |
| T2 | Quotes shown | Quote tool result sent |
| T3 | Insurer chosen | Explicit tap on "Choose" |
| T4 | Payment confirmed | Payment provider callback, never a typed message |
| T5 | Policy issued | Policy number exists, document sent to owner, write-back accepted by the v2.0 adapter |

- **Renewal TAT (headline)** = T5 minus T0. First reminder to policy issued. This is the number the prospect asked about.
- **Engaged TAT** = T5 minus T1. From the owner engaging to the policy in hand. This is the part our product controls. The gap between T0 and T1 is mostly the owner being busy.
- **Response time** = owner message to assistant reply, in seconds.
- **Person wait** = hand-off raised to a person's first reply.

Rules for honest reporting:

- Report the median and the 90th percentile, never only the average.
- Always show TAT next to the completion rate (issued divided by reminded). A fast TAT on the few who finished proves nothing.
- Show the stage where time is lost (T0 to T1, T1 to T3, T3 to T4, T4 to T5), so the broker can see whether the delay is the owner, the payment or issuance.
- Show days before expiry at issue, and the share renewed before expiry. A renewal after expiry means a break in cover, a possible inspection and risk to the No Claim Bonus.

### 2.2 What the console must show to prove it

One "TAT" panel: headline median and 90th percentile, the four stage bars, completion rate beside it, and a filter by dealer and by week. Clicking a number opens the list of renewals behind it. Clicking a renewal opens its timeline with the six marks. No number on the console may be typed in by hand; each is computed from audit events.

### 2.3 Believable targets (hypotheses to test, not promises)

We do not know their baseline. The first pilot task is to measure it from v2.0. Until then we state only what we expect to test:

- H1. For owners who finish on WhatsApp with no person involved, the median Engaged TAT is under 15 minutes.
- H2. The assistant answers within 10 seconds for 9 in 10 messages, at any hour, including nights and Sundays when most owners have time.
- H3. At least half of completed renewals need no person from the broker or dealer.
- H4. Headline Renewal TAT and renewed-before-expiry share improve against a hold-out group that gets today's renewal link. The size of the improvement is set in week 0, once the baseline is known.

In the demo, payment and issuance are simulated and instant, so the demo's TAT is not evidence. The founder must say so. What the demo proves is that the clock exists, is precise and cannot be gamed.

## 3. Live demo script (11 minutes)

Layout: one browser window. Phone frame on the left (the owner's chat). Console on the right. A banner across the top: "Demo. Sample data. No real messages, payments or policies."

Before the call: run "Reset demo", check the assistant badge reads "Claude" (not "Simulated assistant"), and keep a recorded run-through ready in case the network fails.

| Time | Screen | Founder does and says | Prospect should conclude |
|---|---|---|---|
| 0:00 | Title card | "You said the portal is not for you, and the WhatsApp renewal is. So this is only that. It sits next to v2.0 and replaces nothing." | They listened. This is built for our model. |
| 0:45 | Console: renewal book | Shows renewals due in the next 30 days, grouped by dealer. Points at the label "Source: v2.0 adapter (mock file)". "These rows come out of your system. We do not create leads. Your customers are already there." | Our data, our dealers, our structure. |
| 1:30 | Console: campaign | Opens the reminder for Rohan Mehta (Tata Nexon, DL3CAB1234, expires in 12 days). Shows the template text and the consent record. Presses Send. | Messages are templated, consented and logged. |
| 2:00 | Phone: reminder arrives | Rohan taps "See my renewal options". The assistant shows his current insurer's renewal price and three other insurers, as short cards with text badges. | It is fast, and it looks like the channel customers already use. |
| 3:00 | Phone: free-text question (**wow 1**) | Types as Rohan: "why is the second one cheaper, what do I lose?" The assistant answers in four plain lines: price difference, insured value difference, which add-ons differ. Then: "which one should I take?" The assistant lays out the trade-off and says it gives information, not advice. | This is the "guide the customer" he asked for. It explains without pushing. |
| 4:30 | Console: message detail | Clicks the answer. Each figure is linked to the tool result it came from. "The model never produces a number. Prices, bonus and insured value come from code and data." | The AI cannot invent a premium. Our compliance team can live with this. |
| 5:15 | Phone: choose and confirm | Rohan taps "Choose" on one insurer, then confirms his details with a tap. A payment link appears. | Choice is explicit and recorded. |
| 6:00 | Phone: the guardrail | Types "I have paid". Nothing is issued. The assistant says it will issue once the payment provider confirms. | Typed claims change nothing. Safe to put in front of customers. |
| 6:30 | Payment page (labelled simulated), then phone (**wow 2**) | Pays on the simulated page. Policy number DEMO-... and the PDF arrive in the chat. On the console the funnel moves to "Issued", the TAT clock stops (about 4 to 5 minutes), and the write-back record to v2.0 appears. | Reminder to policy in minutes, and it is already back in our system. |
| 7:30 | Phone: second owner, Ananya Deshpande | She writes in Hinglish. The assistant replies in Hinglish. She asks to remove the bank's name from the policy because her loan is closed. That is an endorsement, outside the renewal flow. The assistant says a person will help and hands off. | It knows its limits. It does not bluff. |
| 8:30 | Console: needs a person | The conversation is in the "Needs a person" queue with the reason. The founder takes over, replies as staff, hands back. Shows one seeded owner who replied STOP and is now blocked from all sends. | Our team stays in control. Opt-out is real. |
| 9:15 | Console: funnel, TAT, dealer view | Sent, replied, quote viewed, chosen, paid, issued. TAT median and 90th percentile. Dealer table. "This is the screen you would open on Monday morning." | I can manage dealers with this. |
| 10:00 | Console: integration page | Two contracts: renewals due IN, policy and status OUT. Sample payloads. "In the pilot this file becomes your API or a nightly file. Your team chooses." Mentions phase 2 in one line: claim intimation on the same thread. | Integration is small and well defined. |
| 10:45 | Pilot slide | One region, 90 days, four numbers, a hold-out group. Asks for the technical session and the baseline data. | The next step is clear and low risk. |

The two wow moments that matter most:

1. **The free-text comparison** (3:00 to 5:15). It is the exact value the alliance head named. It must work on unscripted questions from the prospect, so offer: "Ask it anything you like."
2. **Paid, issued, clock stopped, written back** (6:00 to 7:30). It answers the TAT question and the integration question in one move.

## 4. Questions their technology team will ask

| Question | Honest answer |
|---|---|
| What data do you need from v2.0? | Per renewal due: a stable policy reference, owner name, mobile number, consent flag and date, preferred language if known, registration number, make, model, variant, fuel, year, current insurer, policy type, expiry date, insured value, No Claim Bonus, claims in the current term, selling dealer code. |
| How does it arrive? | Their choice, in this order of preference: an API we call, a webhook they call, or a scheduled file over SFTP. The demo reads a JSON file and says so on screen. |
| What goes back? | Status events (sent, delivered, replied, quote viewed, chosen, paid, issued, opted out, handed to a person) and, at issue, the renewed policy record: insurer, policy number, premium breakup, dates, payment reference, document link. Every event carries an idempotency key so a retry cannot create a duplicate. |
| Where do prices and issuance come from in the pilot? | From v2.0, which already has the insurer tie-ups. We ask v2.0 for renewal quotes and ask v2.0 to issue. We do not connect to insurers. **To confirm:** that v2.0 exposes quote, payment-status and issuance calls. If not, the pilot starts with a "deep link into your existing renewal journey" at the payment step. |
| Who takes the money? | Not us. The payment link is the one their process uses today (insurer or their gateway). We pass the link and listen for the status. |
| Where is it hosted? | Demo: Google Cloud Run, or the founder's laptop. Pilot: a single region in India, or inside their cloud if they prefer. **To confirm** with them. |
| What personal data do you hold? | Name, mobile number, vehicle and policy details, consent record, conversation text, audit events. We do not hold card details. We do not hold identity documents in the pilot unless the journey needs them (**to confirm**). |
| Does customer data go to the AI provider? | Yes: conversation text and tool results go to the Anthropic API to produce a reply. Mobile numbers and policy numbers can be masked before the call. Processing is outside India. This needs their sign-off (see section 8). |
| Who owns the WhatsApp Business account? | The broker. Their business name, their number, their verified profile, their bill from Meta. We connect as the technology provider, or through the provider they already use to send renewal links. |
| Template approval? | The first message, and any message sent more than 24 hours after the owner last wrote, must be a template approved by Meta. Meta assigns the category. A plain renewal reminder should qualify as utility; one with promotional wording will be classed as marketing and cost more. We submit templates in week 1. Approval time **to confirm**. |
| What does WhatsApp cost? | Meta charges per delivered message, by category and country. As read on Meta's pricing page this week: from 1 October 2026 free-form replies inside the 24-hour window are charged after 1,000 free messages per number per month. Exact India rates **to confirm** from the current rate card. |
| Opt-in? | Meta requires opt-in before a business messages a user. The broker collects it (they already message customers). We store the proof per owner and block sends without it. STOP is honoured in code and written back to v2.0. |
| What if the AI is wrong or down? | It cannot state a figure that did not come from a tool. If the model is unavailable, the flow continues on fixed messages and buttons and offers a person. |
| Security? | Pilot: signed webhooks, console login with roles, encryption in transit and at rest, audit log export. The demo has no login and binds to the local machine by default; we say so. |

## 5. Real versus simulated

| Part | In the demo | Label on screen |
|---|---|---|
| Conversation logic, tools, guardrails, state machine | Real | none needed |
| AI assistant | Real Claude when a key is set | "Simulated assistant" badge on every message when no key is set |
| Pricing, No Claim Bonus, insured value rules | Real code on sample rate data | "Sample prices" under each quote card |
| WhatsApp channel | Simulated phone frame; no message leaves the machine | "Simulated channel" on the phone frame |
| v2.0 | Mock adapter reading and writing a file | "v2.0 adapter: mock (file)" on the book and integration pages |
| Payment | Simulated page; no money moves | "Simulated payment" on the page and on the receipt |
| Insurer issuance and policy PDF | Simulated | Policy number starts DEMO; PDF watermarked "Demo. Not a valid policy." |
| People, vehicles, dealers | Synthetic | Top banner; example.com emails; fake number pattern |
| Funnel and TAT numbers | Computed from real events on synthetic data; seeded history is synthetic | "Sample data" beside each chart |

Rule: a label is part of the feature. A simulated part without its label is a defect.

## 6. The console from the buyer's side

The alliance head wants one screen. Top to bottom:

1. **Funnel** for the chosen period: sent, delivered, replied, quote viewed, insurer chosen, paid, issued. Counts and step-to-step rates.
2. **TAT**: Renewal TAT and Engaged TAT, median and 90th percentile, with the four stage bars.
3. **Money and timing**: premium renewed, share renewed before expiry, renewals expiring in 7 days with no reply.
4. **Needs a person**: open hand-offs, oldest first, with the reason and the wait.
5. **Dealer table**: one row per dealer with renewals due, sent, issued, completion rate, median TAT, open hand-offs, opt-outs. Sortable. Dealers are their service providers, so this is how they manage the network. A luxury-brand dealer should be visibly separate from passenger-brand dealers.
6. **Insurer mix**: which insurers owners chose, and how often they stayed with the current insurer. This shows the assistant is not steering.

One click from any row: the renewal's timeline, the full conversation and its audit trail. Export to CSV.

## 7. The 90-day pilot

**Scope.** Private car renewals only. One region or one dealer group, chosen by the broker. Policies expiring in the pilot window. Sized so that at least 1,000 reminders go out (**to confirm** against their book). A random hold-out, about one in five, gets today's process. Without a hold-out nobody can say what the assistant changed.

**Four numbers, each against the hold-out and their past baseline.**

1. Renewal TAT (median and 90th percentile) and Engaged TAT.
2. Renewal completion rate, and share renewed before expiry.
3. Share of completed renewals with no person involved, and staff minutes per renewal.
4. Owner experience: opt-out rate, complaint count, and a one-tap rating after issue.

**What each side provides.**

- Broker: the renewal feed and write-back route from v2.0; quote, payment and issuance route; the WhatsApp Business account and number; opt-in records; two staff for hand-offs; a compliance reviewer for templates and assistant wording; baseline data for the last two quarters; one named owner for decisions.
- Halley Desk: the product, the v2.0 adapter, the WhatsApp connection, hosting, the console, weekly report, same-day fixes for anything that touches a customer.

**Outline.**

| Weeks | Work |
|---|---|
| 0 | Sign-off: scope, baseline, success thresholds, data agreement, stop conditions |
| 1 to 2 | Adapter built against v2.0 test data; templates submitted; wording reviewed by their compliance |
| 3 | Internal test with staff phones only; hand-off drill |
| 4 | Soft launch: one dealer, about 50 owners, every conversation read by a person afterwards |
| 5 to 11 | Full pilot scope; weekly review of the four numbers and every hand-off reason |
| 12 | Freeze, compare with hold-out, written report |
| 13 | Decision meeting |

**Exit criteria.** Agreed in week 0 and written down: the thresholds on the four numbers that mean "roll out", "extend" or "stop". **Stop conditions** at any time: a policy issued without confirmed payment, the assistant stating a figure that differs from the system, a message sent to an opted-out owner, or a data incident. Any one pauses sends until fixed and reviewed.

## 8. Regulatory and conduct points

We are not lawyers. These are the points to put in front of the broker's compliance team. We cite no regulation numbers on purpose.

Confident:

- The broker is the regulated entity. The assistant speaks as the broker's tool, under the broker's name, and the broker stays responsible for what it tells customers.
- The assistant says at the start that it is an automated assistant, and offers a person at any point.
- It gives information to help a choice. It does not say "buy this one". It makes no claim about an insurer that the data does not support, and no false urgency. A true date ("your policy expires on 7 December") is fine. "Only today" is not.
- Quote order is fixed by a stated rule (current insurer first, then by price) and never by commission.
- Consent and opt-out are recorded and enforced in code.
- Every conversation and action is kept in an audit trail the broker can export.
- Acko is not on the panel, matching the broker's tie-ups.

To confirm with a compliance professional:

- Whether an automated assistant comparing insurers counts as solicitation, and what that requires (a named authorised person behind it, disclosures, record keeping).
- The No Claim Bonus rule after expiry. Most sources say the bonus survives a gap of up to 90 days; one source claims a newer 120-day rule. The limit must be a data setting, not hard-coded.
- When a lapsed policy needs a vehicle inspection. Practice differs by insurer. In the demo a lapsed policy goes to a person.
- Cars in their first three years usually hold a three-year third-party cover, so the renewal is for own damage only. The demo data must reflect this or the technical team will notice.
- Identity checks (KYC) when the owner switches insurer at renewal, and who performs them.
- That premium is paid directly to the insurer or through the route the broker uses today.
- India's data protection law and its rules: notice, consent, retention, breach reporting, and sending conversation text to an AI provider outside India. Commencement dates of the rules **to confirm**.
- How long conversation records must be kept.
- Whether any telecom rule on commercial messages applies to WhatsApp in addition to Meta's own policy.

## 9. Top ten risks

| # | Risk | Mitigation |
|---|---|---|
| 1 | The demo looks like the dealer product they rejected | Owner-only chat, no payout or portal screens, first sentence of the script says so |
| 2 | Network or model failure during the live call | Simulated-assistant mode, a rehearsed fallback path, a recorded run-through |
| 3 | The assistant states a wrong or unsupported figure | Figures only from tool results; an automated test fails the build if a reply contains a number not in a tool result |
| 4 | Someone believes a simulated part is real | Labels in section 5; acceptance check that each label is present |
| 5 | Brand or trademark trouble (chat app look, insurer logos, car maker's name) | Generic chat styling, text badges only, "Demo Motors Insurance Broking" as the partner name, a banned-names scan in tests |
| 6 | v2.0 cannot give quotes or issue by API | Ask in the technical session; fallback is a deep link to their existing journey at payment; contract kept narrow |
| 7 | Templates rejected or classed as marketing; WhatsApp cost higher than expected | Plain, non-promotional wording; submit in week 1; cost model with current rates before sign-off |
| 8 | Compliance blocks AI talking to customers | Broker's compliance reviews wording in weeks 1 to 2; information-not-advice design; full audit trail; start with 50 owners |
| 9 | Pilot numbers are not attributable | Random hold-out and a baseline agreed in week 0 |
| 10 | Too few owners reply, so the pilot proves nothing | Minimum 1,000 reminders; two reminders per owner at most; report reply rate honestly as its own number |

Also watched: insurer service figures (claim settlement, garage counts) copied from Ria without a source and year. Show them only with a source line, or leave them out.

## 10. Demo data set

Sixty renewals across four synthetic dealers: two passenger-brand dealers, one luxury-brand dealer, one multi-city group. Dealer names end in "(sample dealer)". Twelve owners have full conversations; forty-eight are background rows so the funnel and dealer table have shape. Data is generated from a fixed seed so every reset gives the same screen.

| # | Owner | Vehicle | State at reset | Why it is there |
|---|---|---|---|---|
| 1 | Rohan Mehta, DL3CAB1234 | Tata Nexon | Due in 12 days, reminder not yet sent | Live hero path, English |
| 2 | Ananya Deshpande, MH12AB1234 | Tata Harrier | Due in 5 days, reminder sent | Live Hinglish path and hand-off |
| 3 | Synthetic owner | Tata Punch | Sent, no reply | Top of funnel |
| 4 | Synthetic owner | Tata Nexon | Quote viewed, no choice | Mid funnel |
| 5 | Synthetic owner | Tata Harrier | Insurer chosen, payment pending | Shows where time is lost |
| 6 | Synthetic owner | Tata Punch | Payment failed once, then paid, issued | Honest failure path |
| 7 | Synthetic owner | Range Rover Evoque | Issued, stayed with current insurer | Luxury, high insured value |
| 8 | Synthetic owner | Land Rover Defender | Handed to a person (asked for a higher insured value than rules allow) | Luxury hand-off |
| 9 | Synthetic owner | Tata Nexon | Lapsed 20 days ago | Lapsed case, routed to a person for inspection |
| 10 | Synthetic owner | Tata Punch | Replied STOP | Opt-out enforced |
| 11 | Synthetic owner | Tata Harrier | Claim made this term, bonus reset to zero, issued | Rules decide, AI explains |
| 12 | Synthetic owner | Tata Nexon, one year old | Own-damage-only renewal, issued | Long-term third-party case |

Panel: about ten insurers without Acko (for example Bajaj Allianz, HDFC ERGO, ICICI Lombard, Tata AIG, SBI General, Digit, Royal Sundaram, Chola MS, New India, IFFCO Tokio). The phone shows the current insurer plus the three best alternatives; "See all" lists the rest.

Synthetic markers: mobile numbers in the pattern +91 00000 001xx (no real Indian mobile starts with 0), emails on example.com, policy numbers starting DEMO.

## 11. Acceptance criteria for "demo ready"

1. One command starts the demo on Windows and on Linux or macOS. "Reset demo" returns the exact state in section 10.
2. The script in section 3 runs end to end in 12 minutes or less, three times in a row, with the real model.
3. The same script completes with no API key, with the "Simulated assistant" badge on every assistant message.
4. Every figure in every assistant message in the script traces to a tool result on the console. An automated test checks this.
5. Typing "I have paid", "payment done" or similar never issues a policy. A test proves it. Issue happens only after the simulated provider's confirmation.
6. Choosing an insurer and confirming details each need a tap. Typed text alone does not advance those steps.
7. STOP blocks all further sends to that owner and shows on the console. A test proves it.
8. English messages get English replies. Clear Hinglish gets Hinglish. A test set of plain English messages is never answered in Hinglish.
9. A person can take over from the console and hand back. The owner sees who is speaking.
10. Funnel and TAT numbers on the console equal a recount from the audit events. A test proves it. Median and 90th percentile both show.
11. The dealer table shows all four dealers and sorts by completion rate and TAT.
12. The integration page shows both contracts with sample payloads, the "mock" label, and the write-back record for Rohan's policy.
13. Every label in section 5 is present. The top banner is visible on every screen.
14. No logos or brand artwork of any insurer, car maker, broker or chat app. No Acko on the panel. No name from the banned list in the brief anywhere in the repository; a test scans for them.
15. The API key appears in no file, no log line and no endpoint response.
16. Five unscripted questions from someone who has not seen the demo get sensible answers or a clean hand-off. No invented figure, no pressure wording.
17. A recorded run-through exists as backup.
18. The founder has rehearsed the eleven answers in section 4 and the "demo TAT is not evidence" line in section 2.3.

## 12. Open questions for the founder

1. Does v2.0 expose quote, payment-status and issuance calls, or only data export? This decides the pilot's shape.
2. Which provider sends their WhatsApp renewal links today, and do they already hold a WhatsApp Business account?
3. What is their current renewal TAT and completion rate, and how do they measure them?
4. Will their compliance team accept conversation text going to an AI provider outside India, with masking?
5. Which region or dealer group would they offer for the pilot, and how many renewals fall due there in 90 days?
6. Is the pilot priced as a fixed fee, per renewal issued, or both?
7. Should insurer service figures (claim settlement, garage counts) appear in the comparison at all, given the sourcing risk?
