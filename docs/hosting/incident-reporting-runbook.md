# Incident reporting runbook: the 6-hour rule (RR-23, T-45)

**Skeleton.** Contacts, channels and some times are placeholders in square brackets. This runbook adds the external
reporting clock to the broker-facing process in `docs/security/incident-response.md`; it does not replace it. Who must
report to CERT-In (the broker, us, or both), what counts as reportable and the exact clock start are to confirm with an
insurance professional / the customer's compliance team. Nothing here is a legal opinion.

## The clocks

| Clock | Starts | Ends | Owner |
|---|---|---|---|
| Broker notice | Incident confirmed (`docs/security/incident-response.md`) | 1-2 hours later | [INCIDENT LEAD] |
| CERT-In report | Incident noticed (our reading, to confirm) | **6 hours** later | [REPORTING OWNER: BROKER OR PROCESSOR] |
| Follow-up | First report sent | [FOLLOW-UP INTERVAL] | [REPORTING OWNER: BROKER OR PROCESSOR] |

Write every time in IST. If in doubt whether something is reportable, treat it as reportable and start the 6-hour clock;
standing down later is cheaper than a late report.

## Contacts

| Role | Name | Phone | Email |
|---|---|---|---|
| Incident lead | [INCIDENT LEAD] | [PHONE] | [EMAIL] |
| Deputy | [DEPUTY] | [PHONE] | [EMAIL] |
| Broker security contact | [BROKER CONTACT] | [PHONE] | [EMAIL] |
| CERT-In reporting channel | [CERT-IN CHANNEL, from the current CERT-In directions] | | |
| Cloud provider support | [CLOUD SUPPORT CHANNEL] | | |

## Triage

The monitoring alerts in `deploy/monitoring/alert-rules.json` link here.

1. **T+0 Notice.** Alert, staff report, broker, owner, provider notice or tester. Write the time noticed in the incident
   record: [INCIDENT RECORD LOCATION].
2. **T+0 to T+30 min Look.** `/healthz`, recent JSON logs (`deploy/logging/`), the audit trail. Logs hold no message text,
   phone numbers or secrets (`app/logsetup.py`), so they can be shared with responders.
3. **T+30 min Decide.** Is it a security incident? Is it on the reportable list ([REPORTABLE LIST REFERENCE])? Grade S1, S2
   or S3 as in `docs/security/incident-response.md`.
4. **T+1 h to T+2 h Tell the broker.** Template in `docs/security/incident-response.md`. Include the time noticed so the
   broker can see how much of the 6 hours is left.
5. **Before T+6 h Report.** The reporting owner sends the CERT-In report with what is known; unknowns are written as
   unknown. Template below.
6. **Contain** in parallel (`docs/hosting/key-rotation.md` for secrets). Preserve logs first: do not run
   `deploy/retention/prune.py` during an incident.
7. **Follow up** at [FOLLOW-UP INTERVAL] until closed, then a written review within [REVIEW DAYS] days.

## Report template (placeholders)

```
Reporting entity:        [ENTITY NAME]
Point of contact:        [NAME, PHONE, EMAIL]
Time noticed (IST):      [YYYY-MM-DD HH:MM]
Time of this report:     [YYYY-MM-DD HH:MM]
Incident type:           [TYPE FROM THE CERT-IN LIST]
Systems affected:        Ria Renewals pilot, region [INDIA_REGION]
Data possibly affected:  [WHAT, ROUGH COUNT, OR UNKNOWN]
What has been done:      [CONTAINMENT STEPS]
Next update by:          [TIME]
```

## Practice

Run a table-top with the broker before the pilot using a synthetic scenario (for example an access code leaked in a
screenshot), timing both clocks. Record the result in [DRILL RECORD LOCATION].
