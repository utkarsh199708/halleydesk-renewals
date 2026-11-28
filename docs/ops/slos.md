# Service level objectives (proposal)

Status: **draft, to agree with the customer.** Every target below is a proposal for the pilot. None is a promise or a
commercial term, and none carries any money consequence. The numbers are starting points chosen to be easy to measure
and easy to discuss; the broker and we fix them together after the first two weeks of pilot data.

Measurement window: a rolling 28 days unless a row says otherwise. "Business hours" means the broker's support hours in
[support-desk.md](support-desk.md) (placeholder until agreed).

## The SLOs

Each SLO names the thing in the product it is measured from. Where the product does not yet record what is needed, the
row says "partly measured" and the gap is listed under [Instrumentation to add](#instrumentation-to-add).

| ID | What | Measured from | Target | Notes |
| --- | --- | --- | --- | --- |
| SLO-1 | Service is up: `/healthz` answers `"status": "ok"` within 2 seconds | `/healthz` (`app/api/health.py`), probed every minute from outside the host | Proposed: 99.5% of probes in business hours, 99.0% overall | Partly measured: the product answers the probe but keeps no history; the probe and its history live in the monitoring tool (placeholder) |
| SLO-2 | No start-up problems: `/healthz` has no `problems` list | `/healthz` (`app/main.py` fills `problems` when routes or data fail to load) | Proposed: zero minutes with problems after a release is promoted | A problem on start is a failed release; see [release.md](release.md) |
| SLO-3 | Assistant answers without falling back | `/healthz` fields `assistant.replies` and `assistant.fallbacks`; audit rows `audit:assistant_fallback` and `audit:reply_blocked` | Proposed: fallbacks under 5% of replies per day | The `/healthz` counters reset to zero on every restart; see the note below the table. A fallback is safe (the fixed reply is used and the figure check still applies) but a high rate means the model is down or slow |
| SLO-4 | Messages leave when asked | Audit rows `audit:message_out` against `audit:send_refused` (`app/engine/send.py`) | Proposed: refusals for "The channel failed" under 1% of sends per day | Refusals for opt-out or the 24-hour window are correct behaviour and are not counted against this SLO |
| SLO-5 | Reminders go out when due | Audit rows `audit:reminder_sent` and `audit:reminder_refused`; reminder steps in `app/data/reminder_schedule.json` | Proposed: 99% of due reminder steps sent within 2 hours of their due time (quiet hours excluded) | Partly measured: today a reminder is sent from the console; the background scheduler (RR-16) is not on main yet. See [runbooks/stuck-scheduler.md](runbooks/stuck-scheduler.md) |
| SLO-6 | Payment events are applied correctly | Audit rows `audit:payment_confirmed`, `audit:payment_failed`, `audit:payment_event_rejected` (`app/payments/service.py`) | Proposed: every rejected event is looked at within 1 business hour; zero confirmed payments without an issued policy after 24 hours | The amount check is a rule and stays as it is; this SLO is about how fast a person looks |
| SLO-7 | v2.0 pushes are accepted | Audit rows `audit:v2_status_pushed`, `audit:v2_policy_pushed`, `audit:v2_push_failed` (`app/engine/send.py`); `GET /api/console/integration` | Proposed: 99% of pushes accepted on the first try per day; every renewed policy reaches v2.0 within 4 hours | Partly measured: there is no retry queue yet, so a failed push needs a person |
| SLO-8 | A handoff gets a person | Audit rows `audit:handoff_raised` and `audit:operator_takeover`; the "needs a person" list from `GET /api/console/summary` (`needs_person` in `app/metrics.py`) | Proposed: 90% of handoffs taken within 30 minutes in business hours | Outside business hours the owner is told when a person will reply (wording to agree) |
| SLO-9 | Opt-outs are honoured | Audit rows `audit:opted_out`, `audit:send_refused` with the opt-out reason, and no `audit:message_out` after `audit:opted_out` except the three allowed exceptions: the one opt-out confirmation, the fixed "messages are stopped" line, or the payment receipt and policy messages for a confirmed payment (templates `payment_received` and `policy_issued`, sent only when the renewal has a paid payment; see `app/engine/send.py`) | Proposed: zero messages to an opted-out owner outside the allowed exceptions | This is a rule, not a rate: any breach is an incident. See [runbooks/opt-out-incident.md](runbooks/opt-out-incident.md) |
| SLO-10 | Engaged turnaround | `tat` in `app/metrics.py` (T5 minus T1, from audit marks), shown by `GET /api/console/summary` | Proposed: report the median and 90th percentile weekly; no target until two weeks of pilot data | Reported, not alerted. It is a product outcome, not an uptime figure |

**Reading the assistant counters.** `assistant.replies` and `assistant.fallbacks` on `/healthz` are held in the running
process (`app/ai/__init__.py`). They reset to zero on every restart, including the switch of `RENEWALS_LLM` in
[runbooks/model-outage.md](runbooks/model-outage.md), and on a demo reset. The monitoring tool must take deltas between probes,
and treat a counter that goes down as a restart. For a daily rate the durable source is the audit trail:
`audit:assistant_fallback` rows against `audit:message_out` rows written by the assistant.

### Error budget (proposal)

For SLO-1, a 99.5% target over 28 days in business hours leaves roughly 3 to 4 hours of unavailability per window
(exact figure depends on the agreed hours). While more than half of the budget is left, releases go out as normal. When
less than a quarter is left, only fixes go out until the window rolls on. This is a working rule for us, to agree with the
customer; it is not a contractual term.

## How each SLO is read today

- **From `/healthz`:** `status`, `modes`, `assistant.mode`, `assistant.last`, `assistant.reason`, `assistant.replies`,
  `assistant.fallbacks`, and `problems` when present. It is open without the access code and never carries a key.

  ```bash
  curl -s http://127.0.0.1:4601/healthz
  ```

- **From the audit trail:** `GET /api/console/audit` (newest first, optional `renewal_id`) and the CSV download
  `GET /api/console/audit.csv`. Both need the console access code. The audit table is append-only (`app/audit.py`).
- **From the console summary:** `GET /api/console/summary` gives the funnel, turnaround, the "needs a person" list and
  money timing in one call, all computed fresh from audit rows by `app/metrics.py`.
- **From the console header:** the assistant status line, the same text as `modes.assistant` in `/healthz`.

## Instrumentation to add

These are not in the product today. Each is a proposal; none is built by this ticket.

1. **Probe history.** An outside probe of `/healthz` every minute, keeping its results (monitoring tool to choose;
   placeholder "[MONITORING TOOL]"). Needed for SLO-1 and SLO-2.
2. **A metrics endpoint for counters.** A read-only route that returns counts per audit action per hour (sends,
   refusals by reason, fallbacks, payment rejections, v2.0 push failures), so the monitoring tool can scrape numbers
   instead of reading audit rows. Needed for SLO-3, SLO-4, SLO-6 and SLO-7 alerting.
3. **Assistant latency.** The time each model reply took, kept with the reply. Today only success or fallback is kept.
4. **Scheduler heartbeat.** When the background scheduler (RR-16) lands: the time of its last tick and how many due
   steps it found and sent, shown on `/healthz`. Until then SLO-5 is measured only from audit rows.
5. **Due-step backlog.** A count of reminder steps that are past due and not sent, by reason (quiet hours, cap reached,
   refused), so a stuck scheduler is visible without reading rows.
6. **Channel delivery receipts.** In the pilot, the channel provider's delivered and read receipts, kept against the
   outbound message, so SLO-4 can measure delivery and not only hand-over to the channel.
7. **v2.0 retry queue.** A record of failed pushes waiting to be retried, with their age, for SLO-7.
8. **Payment reconciliation report.** A daily list of confirmed payments without an issued policy, and of rejected
   events, for SLO-6.
9. **Handoff age.** The time from `audit:handoff_raised` to `audit:operator_takeover` as a figure on the console, for
   SLO-8 (today it can be computed from audit rows by hand).
10. **Request error rate and latency.** Per-route counts of 5xx answers and response times. Today only the host's
    logs have these.
11. **Failed-login and rate-limit counts.** How many wrong access codes (401) and how many refusals for too many tries
    (429) at `POST /login`, per hour, and by source address if the broker wants it. Today failed logins are not audited
    or logged: `app/security.py` keeps only an in-process list of times, with no address, for its one-minute limit. Until
    then the only source is the 401 and 429 lines in the host's request logs. Needed for AL-12 in [alerting.md](alerting.md).
12. **Durable assistant counters.** Reply and fallback counts that survive a restart (today the `/healthz` counters reset
    to zero), so SLO-3 does not need deltas between probes.

## Reviewing the SLOs

Weekly in the pilot: the on-call primary brings the week's figures to the broker check-in (see [oncall.md](oncall.md)).
After two weeks of pilot data, the targets above are agreed, changed or dropped with the broker, and this page is updated
with the date and the names (placeholders) of who agreed.
