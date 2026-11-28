# Operations pack (RR-81)

How the renewals service is run day to day during the pilot: what "working" means, what pages a person, who is on call,
what to do when a part fails, how a release goes out and comes back, and how the broker reaches us.

Everything here is a **proposal to agree with the customer** (the broker). Targets, thresholds, hours and names are
placeholders until that agreement is written down. Nothing in this pack is a commercial term, and no number here is a
promise. All names, phone numbers and tools are placeholders; all data is synthetic.

## What is in the pack

| File | What it covers |
| --- | --- |
| [slos.md](slos.md) | Service level objectives, each tied to something the product already measures, and the instrumentation still to add |
| [alerting.md](alerting.md) | What to alert on, proposed thresholds, and whether an alert pages a person or opens a ticket |
| [oncall.md](oncall.md) | The on-call rota template, hand-over, and the severity ladder |
| [release.md](release.md) | Staged release, rollback and the release checklist |
| [support-desk.md](support-desk.md) | The broker's support channel, response times and escalation |

### Runbooks

Every runbook has the same six sections, in this order: **Symptom**, **How to confirm**, **Immediate action**,
**Who decides**, **How to resume**, **What to record**.

| Runbook | When to open it |
| --- | --- |
| [runbooks/model-outage.md](runbooks/model-outage.md) | The AI assistant is failing, slow, or every reply falls back |
| [runbooks/channel-outage.md](runbooks/channel-outage.md) | Messages are not reaching owners, or owners' messages are not arriving |
| [runbooks/v2-outage.md](runbooks/v2-outage.md) | The broker's v2.0 platform is not taking status or policy pushes, or the feed is stale |
| [runbooks/payment-mismatch.md](runbooks/payment-mismatch.md) | A payment event is rejected, or money and policy status disagree |
| [runbooks/opt-out-incident.md](runbooks/opt-out-incident.md) | An owner who asked to stop may have been messaged again |
| [runbooks/data-incident.md](runbooks/data-incident.md) | Personal data may have been exposed, or a secret may have leaked |
| [runbooks/stuck-scheduler.md](runbooks/stuck-scheduler.md) | Reminders that are due are not going out |

## Where the facts come from

The pack only cites things that exist in this repository. `tests/test_rr81_ops_docs.py` checks that every backticked
path, route, audit action (written `audit:reminder_sent`) and environment variable named here is real, that every
command in a code block uses only files that exist and only local addresses, and that every runbook has the six
headings. Something that does not exist yet is written in plain words and listed under "Instrumentation to add" in
[slos.md](slos.md), never backticked.

The main sources:

- `/healthz` (in `app/api/health.py`): up or not, the six modes, the assistant's last reply, its fallback count, and
  any start-up problems.
- The audit trail (`app/audit.py`): append-only rows, one per thing that happened. Funnel and turnaround figures are
  queries over it (`app/metrics.py`), shown on the console by `GET /api/console/summary`.
- The console header: the assistant status line ("Claude, last reply OK", "Claude, falling back: ...",
  "Simulated (...)"), built by `app/api/health.py`.
- The Integration tab: `GET /api/console/integration` (in `app/api/integration.py`) shows what the v2.0 adapter last
  read and was sent.
- The security pack: [../security/incident-response.md](../security/incident-response.md) is the process for any
  security incident; the data-incident runbook here points to it rather than repeating it.

## What the demo is and is not

In the demo the channel, payments, issuance and the v2.0 adapter are **simulated**, and `/healthz` says so. The runbooks
describe the pilot, where those parts become real; each runbook says what the demo can and cannot show.
