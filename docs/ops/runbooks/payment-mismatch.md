# Runbook: payment mismatch

A payment event was rejected, or what was paid and what was issued disagree. In the demo payments are simulated
(`/healthz` mode `payments` is `simulated`); in the pilot the payment provider ("[PAYMENT PROVIDER]", placeholder) sends
signed events to `POST /api/payments/callback`. The rules in `app/payments/service.py` decide; nobody overrides them by
hand.

## Symptom

- Alert AL-7 or AL-8 ([../alerting.md](../alerting.md)).
- An `audit:payment_event_rejected` row. Its `reason` is one of: `amount_mismatch` (with `expected_amount` and
  `received_amount`), `unknown_payment`, `already_paid`, `reference_in_use`, or a signature or age failure from the
  callback check in `app/api/pay.py`.
- An `audit:payment_confirmed` with no `audit:policy_issued` for the same renewal after hours.
- The broker or an owner says they paid but have no policy, or were charged a different amount.

## How to confirm

1. Find the renewal's audit rows (`GET /api/console/audit` with its `renewal_id`) and read, in order:
   `audit:insurer_chosen`, `audit:payment_link_created`, any `audit:payment_link_paused` or
   `audit:payment_link_cancelled`, `audit:payment_confirmed` or `audit:payment_failed`, `audit:payment_event_rejected`,
   `audit:policy_issued`.
2. For `amount_mismatch`: compare the stored amount with the provider's record in their dashboard. The stored amount
   is the chosen quote's premium; the provider's amount is what was taken.
3. For a signature failure: check whether the signing secret was rotated on one side only. A burst of signature failures
   from an unknown sender is a security sign; go to [data-incident.md](data-incident.md).
4. For paid but not issued: check the issuance side is up (in the demo it is simulated).

## Immediate action

1. Do not edit the payment row or mark anything paid by hand. The amount check is a rule and stays.
2. For a real amount difference, the owner may have been charged wrongly: tell the broker at once through the support
   channel ([../support-desk.md](../support-desk.md)) with the renewal id, expected and received amounts. Treat it as S1
   if more than one owner is affected.
3. If many events fail at once after a release, roll back ([../release.md](../release.md)).
4. If a person has the conversation (operator takeover), the pay link is held until hand-back
   (`audit:payment_link_paused`); that is expected, not a mismatch.

## Who decides

Refunds, re-charges and what to tell the owner are the broker's decisions with the payment provider. The on-call Primary
decides on rollback. Nobody on our side moves money.

## How to resume

1. Once the provider's record and ours agree (for example the provider sends a corrected event, or the broker voids the
   payment and the owner pays again through a new link), the next event is applied normally and the journey continues to
   `audit:policy_issued`.
2. A duplicate event (same provider reference) changes nothing; that is safe to let the provider resend.
3. Check AL-8 clears for the renewal.

## What to record

- The renewal id, payment id, provider reference, the `reason`, and the expected and received amounts (amounts from the
  audit detail; in this doc and in tickets use placeholders such as [AMOUNT] if shared outside the team).
- What the broker and provider decided, and when.
- Whether the cause was ours (a release, a secret rotation) or the provider's.
- Follow-up: a daily reconciliation report does not exist yet (see "Instrumentation to add" in [../slos.md](../slos.md)).
