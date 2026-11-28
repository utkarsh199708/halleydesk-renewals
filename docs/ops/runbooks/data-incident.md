# Runbook: data incident

Personal data may have been exposed, someone who should not be in the console may be in it, or a secret (the AI key,
the console access code, the signing secret) may have leaked. This is **S1**. The process, the severity table and the
broker notice are in [../../security/incident-response.md](../../security/incident-response.md); this runbook is the
on-call view of the same steps and does not replace it.

## Symptom

- Alert AL-12 ([../alerting.md](../alerting.md)), or a burst of payment callback signature failures
  (`audit:payment_event_rejected`).
- A secret appears somewhere it should not: a ticket, a chat, a log, a commit.
- The broker reports seeing owners who are not theirs, or an owner reports seeing another owner's details.
- Console actions in the audit trail (`audit:export_downloaded`, `audit:operator_takeover`, `audit:operator_reply`,
  `audit:bulk_reminder_requested`) at a time or volume no operator can account for.

## How to confirm

1. Write down what was seen, where and when, before touching anything.
2. For a leaked secret: confirm it is the live value (do not paste it anywhere to check; compare the last characters with
   the secret store in the host's console).
3. For unknown access: read the audit rows (`GET /api/console/audit`) for console actions and CSV downloads
   (`audit:export_downloaded` with `what` and `rows`), and the host's access logs for the same times.
4. For exposure between owners: find the renewal ids involved and the messages (`GET /api/console/messages/{message_id}`)
   that carried the data.

## Immediate action

1. **Contain.** Rotate the leaked secret at once in the host's secret store and restart:
   - console access code `RENEWALS_ACCESS_CODE` (all console sessions end);
   - signing secret `RENEWALS_SECRET` (pay links and signed tokens made before stop working; owners who need to pay get a
     new link);
   - the AI key: revoke it with the provider and set a new one; until then the assistant runs simulated.
2. If someone unknown is in the console, rotate the access code now, then look.
3. If owner data is going to the wrong people because of a release, roll back ([../release.md](../release.md)) or stop
   the service.
4. Do not delete anything: the audit trail is append-only and is the evidence. Keep host logs for the period.
5. Call the Incident lead and follow [../../security/incident-response.md](../../security/incident-response.md),
   including the broker notice within the window it sets.

## Who decides

The Incident lead runs the incident. Our team decides rotations and stopping the service. The broker (data controller)
decides on telling owners and any regulator, with their security contact; we give them the facts.

## How to resume

1. The secret is rotated and the old one is confirmed dead (an old access-code cookie no longer opens the console).
2. The cause is fixed through the release process, with a test.
3. `/healthz` is `ok`; the console opens with the new code; a pay link made after the rotation works on a test renewal.
4. The broker agrees service may resume.

## What to record

Use the incident note in [../oncall.md](../oncall.md) and the record the security process asks for. At least: what data,
how many owners (count and renewal ids, not names), how it was found, every rotation with time, who was told and when.
Never put the secret value, owner names, phone numbers or registration numbers in the note.
