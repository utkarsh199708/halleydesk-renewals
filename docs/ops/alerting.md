# Alerting (proposal)

Status: **draft, to agree with the customer.** Every threshold here is a proposal for the pilot, chosen to catch real
trouble without waking someone for noise. They are tuned after the first two weeks of pilot data.

Two kinds of alert:

- **Page**: a person is called now, at any hour, by the paging tool ("[PAGING TOOL]", placeholder). Only for things that
  hurt owners or the broker within the hour.
- **Ticket**: a ticket is opened in the support queue ("[TICKET TOOL]", placeholder) and looked at in business hours.

Every alert links to its runbook. An alert with no runbook is not added.

## What to alert on

| ID | Condition | Source | Threshold | Kind | Runbook |
| --- | --- | --- | --- | --- | --- |
| AL-1 | `/healthz` does not answer, or `status` is not `ok` | Outside probe of `/healthz` | Proposed: 3 failed probes in a row (one a minute) | Page | [release.md](release.md) (rollback) if just after a release, else the host's own checks |
| AL-2 | `/healthz` has a `problems` list | `/healthz` | Proposed: any problem for 5 minutes | Page in the first hour after a release, else Ticket | [release.md](release.md) |
| AL-3 | Assistant falling back | `/healthz` `assistant.fallbacks` against `assistant.replies`; `audit:assistant_fallback` | Proposed: over 20% of replies in 15 minutes with at least 10 replies, or `assistant.last` not `ok` for 30 minutes | Page | [runbooks/model-outage.md](runbooks/model-outage.md) |
| AL-4 | Assistant fallback rate high for the day | Same as AL-3 | Proposed: over 5% of replies in a day | Ticket | [runbooks/model-outage.md](runbooks/model-outage.md) |
| AL-5 | Channel failing | `audit:send_refused` with reason "The channel failed (...)" against `audit:message_out` | Proposed: 5 channel failures in 10 minutes, or no `audit:message_in` for 2 hours in business hours while sends are going out | Page | [runbooks/channel-outage.md](runbooks/channel-outage.md) |
| AL-6 | v2.0 push failing | `audit:v2_push_failed` | Proposed: 3 in 15 minutes, or any failed `renewed_policy` push | Page for a renewed policy, Ticket for status | [runbooks/v2-outage.md](runbooks/v2-outage.md) |
| AL-7 | Payment event rejected | `audit:payment_event_rejected` (detail `reason`, for example `amount_mismatch`) | Proposed: any one | Page in business hours, Ticket outside | [runbooks/payment-mismatch.md](runbooks/payment-mismatch.md) |
| AL-8 | Paid but not issued | `audit:payment_confirmed` with no `audit:policy_issued` for the same renewal | Proposed: 4 hours after payment | Ticket; Page at 24 hours | [runbooks/payment-mismatch.md](runbooks/payment-mismatch.md) |
| AL-9 | Message after opt-out | `audit:message_out` for a renewal after its `audit:opted_out`, other than the three allowed exceptions: the one opt-out confirmation, the fixed "messages are stopped" line, or the payment receipt and policy messages for a confirmed payment (templates `payment_received` and `policy_issued`, sent only when the renewal has a paid payment; see `app/engine/send.py`) | Proposed: any one | Page | [runbooks/opt-out-incident.md](runbooks/opt-out-incident.md) |
| AL-10 | Reminders not going out | No `audit:reminder_sent` in a business day while renewals are due; or (after RR-16) no scheduler tick | Proposed: none by 12:00 broker time on a business day with due renewals | Ticket; Page if it continues to the next day | [runbooks/stuck-scheduler.md](runbooks/stuck-scheduler.md) |
| AL-11 | Handoff waiting | `audit:handoff_raised` with no `audit:operator_takeover` | Proposed: 30 minutes in business hours | Ticket to the broker desk (not our pager) | [support-desk.md](support-desk.md) |
| AL-12 | Failed console logins | Not measured today. The product does not record failed logins: `app/security.py` keeps an in-process list of times (no address) only for its one-minute limit, and `app/api/auth.py` answers 401 or 429. Until the counts are added (item 11 under "Instrumentation to add" in [slos.md](slos.md)), the only source is the 401 and 429 answers to `POST /login` in the host's request logs | Proposed: a sustained burst of 401 or any 429, once measurable | Ticket; Page if paired with any other security sign | [runbooks/data-incident.md](runbooks/data-incident.md) |

**The assistant counters on `/healthz` are in-process.** `assistant.replies` and `assistant.fallbacks` live in the
running process: they reset to zero on every restart (including the `RENEWALS_LLM` switch in
[runbooks/model-outage.md](runbooks/model-outage.md)) and on a demo reset. AL-3 and AL-4 therefore use the difference
between two probes, treat a drop in `assistant.replies` as a restart (not as a recovery), and fall back to counting
`audit:assistant_fallback` rows, which are the durable source.

Refusals that are correct behaviour (opt-out, the 24-hour window, a size limit, the reminder cap, quiet hours) are not
alerted on. They are shown on the console and counted in the weekly review.

## How alerts are fed today

Most conditions above are read from audit rows. Until a counters endpoint exists (see "Instrumentation to add" in
[slos.md](slos.md)), the monitoring tool reads them by a scheduled, read-only query of the audit table on the host, or a
person reads them from `GET /api/console/audit`. AL-1 and AL-2 need only `/healthz`, which is open without the access
code:

```bash
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:4601/healthz
```

## Rules for alerts

1. Every page has a runbook and an owner. A page that needed no action twice in a row is turned into a ticket or tuned.
2. Alert text names the condition and the runbook, never owner data (no names, phone numbers or registration numbers).
3. Thresholds live in the monitoring tool's settings, not in the product. A change is noted in the weekly review.
4. Alerts never change product behaviour. A rule in the product (the figure check, the opt-out gate, the payment amount
   check) is never loosened to quiet an alert.
