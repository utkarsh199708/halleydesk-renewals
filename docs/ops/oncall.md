# On-call rota (template)

Status: **template.** Every name, phone number and tool here is a placeholder to fill in before the pilot. Hours and
response times are proposals to agree with the customer.

## Roles

| Role | Who | What they do |
| --- | --- | --- |
| Primary | [NAME A] | Takes every page first. Works the runbook, decides on rollback, opens the incident note |
| Secondary | [NAME B] | Takes a page Primary has not acknowledged in 15 minutes. Helps on any S1 |
| Incident lead | Primary by default; [NAME C] for any S1 | Runs the incident: one voice, keeps the timeline, decides when it is over |
| Broker operations contact | [BROKER NAME OPS] | The broker's person for decisions on owners, messages and renewals (who decides on owner-facing actions) |
| Broker security contact | [BROKER NAME SEC] | Told of any security incident; see [../security/incident-response.md](../security/incident-response.md) |

Contact details are kept in the paging tool ("[PAGING TOOL]"), not in this repository. In this file they are always
placeholders: [PHONE], oncall-a@example.com, oncall-b@example.com.

## Weekly rota (placeholder)

| Week starting | Primary | Secondary |
| --- | --- | --- |
| [DATE 1] | [NAME A] | [NAME B] |
| [DATE 2] | [NAME B] | [NAME C] |
| [DATE 3] | [NAME C] | [NAME A] |

Hand-over is on the first business day of the week at [TIME], 15 minutes: open incidents, alerts that fired, any
release planned for the week, and anything the broker raised.

## Hours (proposal)

- **Business hours** ([HOURS], broker's time zone, business days): Primary acknowledges a page within 15 minutes.
- **Outside business hours:** Primary acknowledges a page within 30 minutes. Ticket alerts wait for business hours.
- Reminders are not sent in quiet hours when `RENEWALS_QUIET_HOURS` is set, so the busiest hours for owners' replies are
  the hours to staff best.

## Severity

| Severity | Meaning | Examples | Response |
| --- | --- | --- | --- |
| S1 | Owners or the broker are harmed now, or data may be exposed | Message to an opted-out owner; personal data exposed; payments applied wrongly; service down in business hours | Page now; Secondary and Incident lead join; broker told within the window in [../security/incident-response.md](../security/incident-response.md) for a security incident, else within 1 hour (proposed) |
| S2 | A main part is down but owners are not harmed | Assistant falling back on every reply; channel failing; v2.0 not taking pushes | Page; broker told within 2 business hours (proposed) |
| S3 | Degraded or slow, with a workaround | High fallback rate; reminders late; one rejected payment event | Ticket; looked at in business hours |
| S4 | Question or cosmetic issue | Wording, a console label | Ticket; next release |

## During an incident

1. Acknowledge the page. Open the runbook named in the alert.
2. Open an incident note (template below) in the ticket tool. Write times in the broker's time zone.
3. Do the "Immediate action" of the runbook. If an owner-facing decision is needed, call the broker operations contact.
4. Tell the broker through the support channel in [support-desk.md](support-desk.md) for S1 and S2.
5. When stable, do "How to resume", then close with "What to record".

## Incident note template

```text
Incident: [short title]
Severity: S1 / S2 / S3 / S4
Started (first sign): [time]   Detected: [time]   Resolved: [time]
Detected by: alert [AL-n] / broker / owner / us
Runbook used: [file]
What happened (facts only):
What we did, with times:
Owners affected: [count only, no names]   Renewal ids: [ids, from the console]
Broker told: [time, by whom, how]
Follow-ups: [ticket ids]
```

## After the incident

A short review within 5 business days for S1 and S2: timeline, what went well, what to change, follow-up tickets. Blame
free. The review names roles, not people, if it is shared with the broker.
