# IRDAI cyber guideline: hosting checklist (RR-23, T-45)

**This is a working checklist, not a compliance statement.** Nothing in this repository says Ria Renewals is compliant with
any guideline. The ticket names three points from the IRDAI cyber guidelines (2026): an empanelled cloud, 6-hour
reporting to CERT-In, and 180 days of logs kept in India. Each line below is our reading of what that could mean for a
hosted pilot. Every reading must be checked by someone qualified before anyone relies on it, and the broker (the
regulated entity) decides what applies to them.

Status words: **Planned** (config or docs exist here, nothing provisioned), **Open** (nothing done yet).

## Hosting in India

- [ ] Host the app, the database and backups only in a cloud region in India (`${INDIA_REGION}`); our reading of "data in India". Status: Planned (`deploy/retention/retention.json`, hosting ADR in `docs/adr/hosting.md`). To confirm with an insurance professional / the customer's compliance team.
- [ ] Use a cloud service provider that is empanelled by MeitY (the list the guideline points to); our reading of "empanelled cloud". Check the current list on the day of choosing, not from memory. Status: Open. To confirm with an insurance professional / the customer's compliance team.
- [ ] Keep the AI model call inside India by pointing `RENEWALS_MODEL_BASE_URL` at an India-region endpoint (`docs/hosting/model-endpoint.md`); our reading is that message text sent to the model counts as data processed. Status: Planned, needs a code hook in `app/ai/`. To confirm with an insurance professional / the customer's compliance team.
- [ ] Keep the log store, the monitoring store and the backup store in the same India region; our reading of "logs in India". Status: Planned (`deploy/logging/`). To confirm with an insurance professional / the customer's compliance team.
- [ ] List every sub-processor and the country it processes in (`docs/security/sub-processors.md`); our reading that a non-India processor needs to be named or removed. Status: Open. To confirm with an insurance professional / the customer's compliance team.

## Logs: 180 days, in India

- [ ] Keep application logs for at least 180 days in India; our reading of "180-day logs". Status: Planned (`deploy/retention/retention.json`, class `app-logs`). To confirm with an insurance professional / the customer's compliance team.
- [ ] Keep the audit trail export for the same 180 days; our reading that the audit trail is a log in the guideline's sense. Status: Planned (class `audit-export`). To confirm with an insurance professional / the customer's compliance team.
- [ ] Keep backups for 180 days too; our reading only, the guideline may not ask this of backups. Status: Planned (class `backups`). To confirm with an insurance professional / the customer's compliance team.
- [ ] Alert when log shipping stops, so a gap in the 180 days is seen the same day; our reading that an unseen gap would fail the point. Status: Planned (`LogShippingStopped` in `deploy/monitoring/alert-rules.json`). To confirm with an insurance professional / the customer's compliance team.
- [ ] Keep logs free of owner message text, phone numbers and secrets (`app/logsetup.py`); our reading that a 180-day log full of personal data creates its own risk under the DPDP Act. Status: Planned, tested. To confirm with an insurance professional / the customer's compliance team.
- [ ] Keep log clocks in sync and times in IST in the record; our reading of what CERT-In asks for log time. Status: Planned (log `ts` is +05:30). To confirm with an insurance professional / the customer's compliance team.

## Reporting within 6 hours

- [ ] Report a reportable cyber incident to CERT-In within 6 hours of noticing it; our reading of the 6-hour rule and who must report (the broker, us, or both). Status: Planned (`docs/hosting/incident-reporting-runbook.md`, placeholders). To confirm with an insurance professional / the customer's compliance team.
- [ ] Tell the broker first, inside 1-2 hours, so they can meet their own clock (`docs/security/incident-response.md`); our reading that the broker's 6 hours start when we notice. Status: Planned. To confirm with an insurance professional / the customer's compliance team.
- [ ] Agree which incident types count as reportable; our reading only, the CERT-In list must be read on the day. Status: Open. To confirm with an insurance professional / the customer's compliance team.
- [ ] Name a point of contact and a deputy, with phone and email placeholders filled before the pilot; our reading that a named contact is required. Status: Open. To confirm with an insurance professional / the customer's compliance team.

## Secrets and access

- [ ] Keep every secret in the cloud secret manager and only names in the repository (`docs/hosting/secrets.md`); our reading of good practice, not a quoted rule. Status: Planned. To confirm with an insurance professional / the customer's compliance team.
- [ ] Rotate keys on a schedule and at once after any suspected leak (`docs/hosting/key-rotation.md`); our reading only. Status: Planned. To confirm with an insurance professional / the customer's compliance team.

## Sign-off

| Item | Who checks | Date | Result |
|---|---|---|---|
| Readings above | [INSURANCE PROFESSIONAL OR CUSTOMER COMPLIANCE CONTACT] | [DATE] | [OUTCOME] |
| Cloud provider on the empanelled list | [NAME] | [DATE] | [OUTCOME] |
