# Broker support desk

Status: **proposal, to agree with the customer.** How the broker (the partner, in the demo "Demo Motors Insurance
Broking") reaches us, how fast we answer, and how a question becomes an incident. Channel names, hours and people are
placeholders. This desk is for the broker's staff; owners never contact us directly, they talk to the broker's
renewals assistant or to the broker's own people.

## Who uses it

- The broker's renewals operators, who use the console (`/console`) every day.
- The broker's operations lead, who decides on owner-facing matters.
- The broker's security contact, for anything in [../security/incident-response.md](../security/incident-response.md).
- Dealer staff do not use this desk; they go through the broker.

## Channels (placeholders)

| Channel | For | Hours |
| --- | --- | --- |
| Shared chat channel "[SUPPORT CHANNEL]" | Questions, how-to, non-urgent issues | Business hours, [HOURS] |
| Email support@example.com | Anything that needs a written record; attachments (never owner data in clear) | Business hours |
| Phone [PHONE] (routes to the on-call Primary) | S1 and S2 only: owners harmed, service down, data exposed | Any time |
| Weekly check-in [DAY, TIME] | SLO review, open tickets, release plans, wording changes | Weekly |

Every request gets a ticket in "[TICKET TOOL]", even one answered in chat, so nothing is lost.

## What to send us

- What you saw and when (time and time zone).
- The renewal id from the console, not the owner's name, phone number or registration number.
- A screenshot of the console with owner details covered, if it helps.
- What you expected.

Never send API keys, access codes or the signing secret. If one is sent by mistake, we treat it as leaked: see
[runbooks/data-incident.md](runbooks/data-incident.md).

## Severity and response (proposal)

Severity is as in [oncall.md](oncall.md). Times are proposals to agree with the customer.

| Severity | First answer | Updates | Example from the broker |
| --- | --- | --- | --- |
| S1 | 15 minutes, any time (phone) | Every 30 minutes until stable | "An owner who said stop got another reminder"; "the console shows another dealer's owners to us" |
| S2 | 30 minutes in business hours | Every 2 hours | "No replies are coming in"; "the assistant gives the same fixed answer to everyone" |
| S3 | 4 business hours | Daily | "One payment shows paid but no policy" |
| S4 | 2 business days | When planned | "Can the reminder say 'renewal' instead of 'renew'?" |

## Escalation

1. **Desk to on-call.** A desk request that is S1 or S2 is passed to the on-call Primary at once by phone, and the
   ticket is linked to the incident note.
2. **On-call to Incident lead.** Any S1, or an S2 not stable in 2 hours.
3. **Incident lead to the broker.** For S1 and S2 the Incident lead tells the broker operations contact (and the security
   contact for a security incident) and agrees owner-facing actions with them: pausing messages, wording to owners,
   whether to contact an owner.
4. **Broker to us, above the desk.** If the broker is not happy with the handling, they contact [NAME C], who owns the
   relationship; we answer within 1 business day (proposed).

Who decides what:

| Decision | Who |
| --- | --- |
| Roll back a release | Our on-call Primary |
| Switch the assistant to simulated (fixed replies) | Our on-call Primary, telling the broker |
| Stop messages to owners, or send any message to owners about an incident | The broker operations contact |
| Contact a specific owner | The broker; we never contact owners |
| Tell a regulator or the owners about a data incident | The broker, as set out in [../security/incident-response.md](../security/incident-response.md) |

## Things the desk can answer from the console

- Why a reminder was not sent: the audit rows for the renewal (`GET /api/console/audit` with its `renewal_id`) show
  `audit:reminder_refused` or `audit:send_refused` with the reason (opt-out, quiet hours, the cap, the 24-hour window).
- Why the assistant handed over: `audit:handoff_raised` with its reason.
- What v2.0 was told: the Integration tab (`GET /api/console/integration`).
- The assistant status: the console header, same as `/healthz`.

## Wording changes

Owner-facing wording (reminders, cards, fixed replies) is changed only through a release. Requests come through the desk
as S4, are agreed at the weekly check-in, and follow [release.md](release.md).
