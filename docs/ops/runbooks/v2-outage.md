# Runbook: v2.0 platform outage

The broker's v2.0 platform is not taking status updates or renewed policies from us, or the feed of renewals due is
stale or failing. In the demo the adapter is a mock reading a file (`/healthz` mode `adapter` is `mock (file)`); the
contract is in [../../v2-adapter-contract.md](../../v2-adapter-contract.md) and the code in `app/v2`.

## Symptom

- Alert AL-6 ([../alerting.md](../alerting.md)).
- `audit:v2_push_failed` rows (from `app/engine/send.py`) with `kind` `status` or `renewed_policy` and a `reason`
  (an error name, or the code v2.0 sent back).
- The Integration tab (`GET /api/console/integration`) shows calls failing, or the last feed read is old.
- The broker says renewals bought through us are missing in v2.0.

## How to confirm

1. Open the Integration tab and read the last calls in and out.
2. Count `audit:v2_push_failed` against `audit:v2_status_pushed` and `audit:v2_policy_pushed` in the audit rows
   (`GET /api/console/audit`).
3. Check whether the failure is ours: `/healthz` is `ok`, and no release in the last hour. If a release just went out,
   roll back first ([../release.md](../release.md)).
4. Ask the broker's v2.0 team ("[BROKER V2 TEAM]", placeholder) whether v2.0 is up.

## Immediate action

1. The renewal journey goes on: a failed push never undoes the owner's step (the push is audited and returns false; it
   does not raise). Owners can keep choosing, paying and getting their policy.
2. List every renewal with a failed `renewed_policy` push since the start: those are policies v2.0 does not know of.
   Send the list (renewal ids and policy numbers, which are DEMO-shaped in the demo) to the broker by the support channel
   ([../support-desk.md](../support-desk.md)), so their team can enter them by hand if v2.0 stays down past the day.
3. If the feed of renewals due is failing, do not import by hand from another source. New renewals simply wait; nothing
   already in the book is affected.

## Who decides

The on-call Primary handles our side and the list. Whether the broker enters policies by hand in v2.0, and when, is the
broker operations contact's decision.

## How to resume

1. When the broker confirms v2.0 is up, check the next push succeeds (`audit:v2_status_pushed` or
   `audit:v2_policy_pushed` with no failure after it).
2. There is no automatic retry of failed pushes today. For each renewal on the list, agree with the broker whether we
   re-push or they have already entered it; never both. The re-push mechanism is a follow-up (see "Instrumentation to
   add" in [../slos.md](../slos.md), item 7).
3. Import the feed again; the importer (`app/v2/importer.py`) skips items already in the book, so a second run changes
   nothing for them.

## What to record

- Start, detection, end; the broker's incident reference.
- Count of failed pushes by kind, and the list of renewals with a failed `renewed_policy` push and how each was settled
  (re-pushed by us, or entered by the broker, with time).
- Any feed gap: the dates of renewals due that were read late.
