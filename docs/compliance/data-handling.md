# Data handling (summary)

Summary only. The detail is in `docs/security/` (`data-flow.md`, `sub-processors.md`, `open-decisions.md`,
`dpa-template.md`). Nothing here states that any data law is met.

## What is held (PRD section 11 and the `renewals` table)

Owner name and mobile number; vehicle make, model and registration number; policy details and premium; consent
record (flag, date, source) and opt-out time and text; the conversation; quotes shown; payment status and reference;
the policy record; an append-only audit trail (`app/audit.py`, no update or delete function).

## Where it goes

- The owner's WhatsApp messages travel through the messaging channel (simulated in the demo).
- Text sent to the AI model provider for a reply includes the owner's message and facts of the renewal. The
  registration number is masked in reminder templates but not in what the AI sees (`docs/security/vendor-questionnaire.md`, Q20).
- Hosting provider and region: not decided (`docs/security/sub-processors.md`).

## What the code does today

- Registration masked in reminders (`mask_registration`).
- Console behind an access code; secrets kept out of logs and source control.
- Synthetic data only in this repository, checked by `tests/test_hygiene.py`.

## What it does not do

- No automatic deletion. No retention period. The audit trail cannot be edited.
- No access, correction or erasure request process.
- No decision on which country the data may be processed in.

These are open: items 7 to 10 in `open-items.md`.
