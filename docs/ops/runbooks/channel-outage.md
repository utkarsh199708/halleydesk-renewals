# Runbook: message channel outage

Messages are not reaching owners, or owners' messages are not reaching us. In the demo the channel is simulated
(`/healthz` mode `channel` is `simulated`), so this runbook is for the pilot, where the channel is the broker's business
messaging account with the provider ("[CHANNEL PROVIDER]", placeholder). See [../../whatsapp-go-live.md](../../whatsapp-go-live.md)
for how the channel is wired in the pilot.

## Symptom

- Alert AL-5 ([../alerting.md](../alerting.md)).
- `audit:send_refused` rows with the reason "The channel failed (...)" rise, from `app/engine/send.py`.
- No `audit:message_in` for hours in business hours while reminders are going out.
- The broker says owners report not getting messages, or replies get no answer.

## How to confirm

1. Read the recent audit rows (`GET /api/console/audit`). Separate the refusals: "The channel failed (...)" is an outage;
   the opt-out reason, the 24-hour window and size limits are correct behaviour and are not.
2. Check `/healthz` is `ok` with no `problems`, so the service itself is up.
3. Check the channel provider's status page ("[CHANNEL STATUS PAGE]", placeholder) and the business account's health in
   the provider's console (template status, quality rating, any block).
4. For inbound: check the provider's webhook delivery log for failures against our webhook address (placeholder
   "[WEBHOOK URL]").

## Immediate action

1. Stop sending new reminders by hand from the console (single or bulk, `POST /api/console/reminders/bulk`) until the
   channel is back: each one would only be refused.
2. Tell the broker through the support channel ([../support-desk.md](../support-desk.md)) so their operators can call
   owners whose policy ends in the next 2 days (the broker decides who to call).
3. If the provider says a template was paused or rejected, do not swap in unapproved wording. Approved templates only.
4. If our webhook is failing (inbound), check the last release; roll back if it is the cause ([../release.md](../release.md)).

## Who decides

The on-call Primary decides to stop sending and to roll back. Contacting owners by other means is the broker operations
contact's decision. Any change of template wording is the broker's, through the provider's approval.

## How to resume

1. When the provider reports recovery, send one message to a test number on the broker's test list (synthetic, for
   example +910000000101) and see `audit:message_out` without a refusal.
2. Resume reminders from the console. A scheduled reminder the channel failed to take ("The channel failed (...)", the
   Cloud API not reached, its rate limit) waits for a retry (RR-334): the console shows it, and the scheduler tries it
   again up to RENEWALS_SEND_RETRY_MAX_TRIES times (the first retry RENEWALS_SEND_RETRY_MINUTES later), through the
   same gate. One dropped past that cap, and every other refused message, is not sent again by itself: re-send due
   reminders deliberately, checking each renewal is not opted out and is still due. The reminder cap and quiet hours
   still apply.
3. Inbound messages lost during an outage are not replayed by us. If the provider can redeliver, they arrive as normal
   `audit:message_in` rows.
4. Watch AL-5 for an hour.

## What to record

- Start, detection, end; the provider's incident reference.
- Count of channel refusals (from `audit:send_refused`) and the renewal ids affected (ids only, not owner details).
- Which reminders were re-sent after recovery, by whom.
- What the broker told owners, if anything (the broker's record).
- Follow-up: delivery receipts are not stored yet (see "Instrumentation to add" in [../slos.md](../slos.md)).
