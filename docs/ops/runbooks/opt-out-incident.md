# Runbook: opt-out incident

An owner who asked us to stop may have been messaged again, or an owner's stop was not recorded. This is always **S1**:
it harms the owner and the broker's standing, whatever the count. The gate in `app/engine/send.py` refuses every send to
an opted-out owner except the allowed lines (one confirmation of each opt-out, the fixed "messages are stopped" line,
and payment confirmations for a payment already made); the reading of "stop" is in `app/engine/consent.py`.

## Symptom

- Alert AL-9 ([../alerting.md](../alerting.md)): an `audit:message_out` after `audit:opted_out` for the same renewal
  that is not one of the allowed lines.
- The broker or an owner says "I said stop and got another message".
- An owner's message that clearly asks to stop has no `audit:opted_out` after it (the stop was not recognised), or got an
  `audit:opt_out_confirm_offered` card when it should have been a clear stop.

## How to confirm

1. Read the renewal's audit rows (`GET /api/console/audit` with its `renewal_id`) in time order: `audit:message_in`,
   `audit:opted_out`, `audit:opt_out_confirm_offered`, `audit:opt_out_confirm_declined`, `audit:opted_in`,
   `audit:message_out`, `audit:send_refused`.
2. If `audit:opted_in` (the owner typed START) comes between the stop and the later message, messages were allowed again;
   that is not an incident.
3. If the later message is one of the three allowed exceptions, it is allowed and is not an incident: the one opt-out confirmation, the fixed "messages are stopped" line, or the payment receipt and policy messages for a confirmed payment (templates `payment_received` and `policy_issued`, sent only when the renewal has a paid payment; see `app/engine/send.py`).
   Check the template name in the `audit:message_out` detail and, for the payment messages, that an
   `audit:payment_confirmed` row comes before it.
4. Otherwise it is a breach. Note who sent it (`actor`: assistant, operator, system) and how (reminder, reply, bulk).
5. Check whether it is one owner or many: look for the same pattern on other renewals since the last release.

## Immediate action

1. Stop all owner-facing sends that a person starts: no single or bulk reminders from the console until this is
   understood. Tell the broker's operators to stop too.
2. If the cause is a release, roll back now ([../release.md](../release.md)).
3. If the cause is a stop that was not recognised, take over the conversation in the console
   (`POST /api/console/conversations/{renewal_id}/takeover`) so the assistant sends nothing more; the broker's operator
   decides what, if anything, to say.
4. Tell the broker operations contact by phone and in writing ([../support-desk.md](../support-desk.md)).
5. There is no switch today that pauses every send at once (a pause is being added by RR-25); until then, stopping
   manual sends plus takeover plus, if needed, stopping the service are the levers.

## Who decides

The broker operations contact decides any message to the affected owners (an apology, or nothing) and whether the
broker tells anyone else. The Incident lead decides when manual sends may restart. Nobody on our side contacts owners.

## How to resume

1. The fix is in place: either the bad release is rolled back, or a fix has passed the full release checklist with a new
   test that sends to an opted-out owner and sees it refused.
2. Check by sending, on a test server with synthetic data, to an opted-out test owner and seeing `audit:send_refused`
   with the opt-out reason.
3. Restart manual reminders with the broker's agreement. Conversations taken over stay with the operator until they
   release them.

## What to record

- Each affected renewal id, the time of the stop and of each message after it, the sender (`actor`) and the message kind.
- The cause, and whether the stop text was recognised (owner text itself is kept only in the audit trail, not in the
  incident note).
- What the broker decided to tell the owners.
- Follow-up tickets; this incident always gets a review ([../oncall.md](../oncall.md)).
