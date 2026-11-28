# Runbook: AI model outage

The assistant that writes owners' replies is failing, slow, or every reply falls back. Rules decide, the AI explains: an
outage of the model never lets an unchecked figure through. When the model fails, the engine uses a fixed reply and the
figure check still applies, so this is an S2 (degraded), not an S1, unless something else is also wrong.

## Symptom

- Alert AL-3 or AL-4 ([../alerting.md](../alerting.md)).
- The console header reads "Claude, falling back: [reason] (n of m replies)" instead of "Claude, last reply OK".
- The broker says owners get the same fixed answer, or the handoff rate jumps.
- `audit:assistant_fallback` rows rise; `audit:handoff_raised` may rise with them.

## How to confirm

1. Read `/healthz` and look at `assistant.mode`, `assistant.last`, `assistant.reason`, `assistant.replies` and
   `assistant.fallbacks`. `last` other than `ok` with a rising `fallbacks` count confirms it. These counters are held in
   the running process and reset to zero on every restart (and on a demo reset), so compare two reads a few minutes
   apart, not one read against yesterday.

   ```bash
   curl -s http://127.0.0.1:4601/healthz
   ```

2. Read the last audit rows (`GET /api/console/audit`) and count `audit:assistant_fallback` against `audit:message_out`
   over the last 15 minutes. The `reason` in the detail (for example a timeout) says what kind of failure it is.
3. Rule out our side: `/healthz` has no `problems`, and no release went out in the last hour (if one did, use the
   rollback in [../release.md](../release.md) first).
4. Check the model provider's status page ("[PROVIDER STATUS PAGE]", placeholder). A key that was rotated or revoked
   shows as every reply failing at once.

## Immediate action

1. If fallbacks are over the AL-3 threshold for 15 minutes and the provider confirms an outage, switch the assistant off:
   set `RENEWALS_LLM` to `simulated` on the service and restart it (the setting is read at start). Owners then get the
   simulated assistant's fixed, checked replies, and the header says "Simulated (RENEWALS_LLM=simulated)".
2. Check `/healthz` shows `assistant.mode` as `simulated`.
3. Tell the broker through the support channel ([../support-desk.md](../support-desk.md)): the assistant is on fixed
   replies; more conversations may come to their operators as handoffs.
4. Do not change prompts, the figure check or any rule to "get replies flowing". If replies are being blocked
   (`audit:reply_blocked`) rather than failing, that is the check working; treat it as a product bug, not an outage.

## Who decides

The on-call Primary may switch the assistant to simulated without asking, and tells the broker. Switching back, or
staying on simulated for more than one business day, is agreed with the broker operations contact.

## How to resume

1. Wait for the provider to report recovery, then 15 more minutes.
2. Set `RENEWALS_LLM` back to `auto` (or `claude`) and restart.
3. Watch `/healthz`: `assistant.last` should be `ok` after the next owner reply, and `fallbacks` should stop rising.
   The restart set both counters back to zero, so a low count straight after it proves nothing by itself; the audit
   rows (`audit:assistant_fallback`) give the true count for the whole outage.
4. If the first 10 replies include a fallback, go back to step 1 of "Immediate action".
5. Conversations that were handed off during the outage stay with the broker's operators until they release them
   (`POST /api/console/conversations/{renewal_id}/release`).

## What to record

- Start, detection and end times; the `assistant.reason` values seen.
- How many replies fell back (from `audit:assistant_fallback`) and how many handoffs it caused (`audit:handoff_raised`).
- When the assistant was switched to simulated and back, and who decided.
- The provider's incident reference, if any.
- Follow-up: whether the AL-3 threshold was right; assistant latency is not measured yet (see "Instrumentation to add"
  in [../slos.md](../slos.md)).
