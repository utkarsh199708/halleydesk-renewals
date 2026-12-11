# Outcome events (X-10, RR-155)

Ria Renewals can tell the Halley Desk collector what happened to each renewal, so the dashboard can
work out how many renewals were saved. This is **off by default**. With it off the product behaves
exactly as before: nothing is built, stored or sent, no table is created and no network call is made.

This page says what is sent, when, and where each field comes from. The last section lists what was
**not** checked.

* Contract: version 1.0 of the Halley Desk outcome events (`schema_version` `"1.0"`).
* Code: `app/hd_events/` (`settings.py`, `contract.py`, `outbox.py`, `sender.py`, the outcome feed in
  `outside_feed.py`, and the hooks in `__init__.py`).
* Tests: `tests/test_x10_outcome_events.py`, with a stand-in collector inside the test process;
  `tests/test_rr155_outside_renewals_feed.py` (the outcome feed) and `tests/test_rr155_pilot_share.py`.

## Settings

All are environment variables. They are read only when `HD_EVENTS` is `on`.

| Setting | Meaning |
|---|---|
| `HD_EVENTS` | `off` (the default, also when unset) or `on`. Any other value stops the start-up. |
| `HD_EVENTS_URL` | The collector's base address. Events go to `{HD_EVENTS_URL}/v1/events`. Must be `https`; plain `http` is accepted only for this machine (`localhost`, `127.0.0.1`). No user name, query or fragment. |
| `HD_EVENTS_KEY` | The credential sent as `Authorization: Bearer ...`. At least 32 characters. |
| `HD_EVENTS_HASH_SECRET_<TENANT>` | The hash secret of one tenant, at least 32 characters. The name is the tenant id in capitals with every other character as `_`: `HD_EVENTS_HASH_SECRET_DEMO_MOTORS` for `demo-motors`. |
| `RENEWALS_HOLDOUT_PERCENT` | Optional, a whole number from 0 to 100, default 0 (20 while `RENEWALS_PILOT` is `on`). The share of newly imported policies placed in the hold-out group (see below). Used only while `HD_EVENTS` is `on`. |
| `RENEWALS_PILOT` | Optional, `off` (the default) or `on`: this deployment runs a customer's pilot. On, the hold-out share is 20% unless `RENEWALS_HOLDOUT_PERCENT` is set (RR-155, see "The hold-out group"). Any other value stops the start-up. Used only while `HD_EVENTS` is `on`. |

With `HD_EVENTS=on` the product refuses to start when a setting is missing or wrong. The message names
the setting and never prints a value. The hash secret is required for every tenant this deployment
reports for (`settings.reporting_tenants`):

* a deployment pinned to one tenant (`RENEWALS_TENANT_ID`) or on one database
  (`RENEWALS_DATABASE_URL`): its own tenant;
* a deployment that serves every tenant of `app/data/tenants.json`: each tenant whose entry names an
  `hd_tenant_id` (the sample tenant `demo` does).

A missing secret for one of those stops the start-up. Any other tenant (a sample tenant with no
`hd_tenant_id` of its own) with no secret does not: it sends nothing, and this is logged once. A
database file that belongs to no configured tenant sends nothing either. A hash secret that is set but
shorter than 32 characters always stops the start-up.

The credential is read through one small function, `app.hd_events.settings.credential()`, so it can
later be a token from the identity service without touching the sender.

No value for any of these belongs in the repository. `.env.example` lists the names only.

### Which tenant

The tenant of an event comes from the record, never from a browser header. Each tenant's SQLite file
is bound to its tenant when it is created; the event's tenant is read from the file the record is in.
(With `RENEWALS_DATABASE_URL` set there is one book, and the tenant is the deployment's own.)

The Halley Desk tenant id is the product's tenant id unless the tenant's entry in
`app/data/tenants.json` has `hd_tenant_id`. The sample tenant `demo` has `"hd_tenant_id":
"demo-motors"`.

## The envelope

Every event has these fields and no others:

| Field | Where it comes from |
|---|---|
| `event_id` | UUID version 5 over a fixed namespace (`contract.NAMESPACE`) and the text `<tenant_id>|<event_name>|<record id>`. The record id is given for each event below. The same fact always gets the same id. |
| `event_name` | One of the names below. |
| `schema_version` | `"1.0"` |
| `tenant_id` | See "Which tenant". |
| `product` | `"renewals"` |
| `occurred_at` | When the fact became true, in India time with its offset, for example `2026-11-03T10:00:00+05:30`. Given for each event below. |
| `data` | The fields of the event. A field with no value is left out. |

### Keys

No personal data is sent: no names, phone numbers, emails, registrations, raw policy numbers, message
text or comments. A policy and a case are named only by a keyed hash:
`HMAC-SHA256(tenant's hash secret, value)` as 64 lower-case hex characters, where the value is the
identifier as text, trimmed, in capitals, with spaces and hyphens removed.

* `policy_key`: the identifier is the policy number of the policy that is up for renewal
  (`policy.policy_number` in the imported record). Ria Voice makes the same key from the same number.
* `case_key`: the identifier is `renewals:<platform renewal reference>`. This product has one
  follow-up case per renewal.

## The events

### `renewal.assigned`

Sent when a due policy is imported and placed in a group, before any contact
(`app/v2/importer.py`, right after the new row is written).

| Field | Where it comes from |
|---|---|
| `policy_key` | See "Keys". |
| `end_date` | The policy's expiry date from the feed (`renewals.expiry_date`). |
| `group` | `ria` or `holdout`: see "The hold-out group". |
| `assignment_rule_version` | The code of the rule that placed it: `key-mod100.v1:h<percent>`, or `sample-book.v1` for the demo's sample book. |

Record id: the platform renewal reference. `occurred_at`: the time of the import.

### `renewal.contacted`

Sent when the first reminder goes out (`app/engine/reminders.py`, `deliver`), whoever sends it. Later
reminders send no `renewal.contacted`. An owner who writes in before any reminder gets no
`renewal.contacted`. A reminder a person sends from the console is also a `case.person_action` (see
below).

| Field | Where it comes from |
|---|---|
| `policy_key` | See "Keys". |
| `channel` | Always `whatsapp`. |

Record id: the platform renewal reference. `occurred_at`: the time the reminder was sent.

### `renewal.completed`

Sent when the policy is issued (`app/policy/issue.py`, `issue_policy`).

| Field | Where it comes from |
|---|---|
| `policy_key` | See "Keys". The key of the policy that was up for renewal, not of the new policy. |
| `closed_by` | `whatsapp` |
| `completed_at` | The new policy's `issued_at`. |
| `basis` | `issued` |
| `person_involved` | See "Was a person involved". |
| `net_premium_inr`, `total_premium_inr` | The `net` and `total` lines of the issued policy's premium. Left out when zero. |
| `days_after_end_date` | Whole days from the old policy's end date to the issue date. Left out when the policy was issued before the end date, or more than 400 days after it (the contract's range is -400 to 400). |
| `payment_confirmed_by` | `gateway`: a policy is issued only for a payment the payment provider confirmed. |

Record id: the platform renewal reference, so one renewal has one `renewal.completed` id.
`occurred_at`: the new policy's `issued_at`.

**One renewal counts once.** The product keeps, per renewal, who completed it
(`hd_renewal_facts.completed_by`); the first one recorded wins.

* If the renewal is known to have been closed on a call, Ria Voice reports it with `closed_by`
  `voice`. This product stores no `renewal.completed` for it, even if the owner later pays on a link
  that was still open.
* If this product learns of a renewal made by the customer's own process, it relays one
  `renewal.completed` with `closed_by` `customer_process`.

Both arrive through one function, `hd_events.record_outside_renewal`. The customer's outcome feed
calls it with `customer_process` for every renewal its file lists (see "Renewals made outside Ria"
below). Nothing calls it with `voice` yet, so a renewal Ria Voice closed is not known here: if the
feed lists it, it is relayed as `customer_process` (see "Same-day order" below). An owner who taps "I already renewed" still produces
`renewal.closed` with the reason `renewed_elsewhere`, not a completion; if the customer's feed later
lists that renewal, it is relayed as `renewal.completed` too.

### `renewal.closed`

The journey ended, or left the assistant, without a renewal here.

| Reason | When | Record id | `occurred_at` |
|---|---|---|---|
| `opted_out` | The owner opts out (`conversation.opt_out`). | reference, reason and the opt-out time | `opted_out_at` |
| `handed_to_person` | The conversation goes to a person: the assistant or the owner asks for one (`conversation.raise_handoff`), or a person takes it from the console (`takeover`, or a reply that takes over). | reference, reason and the hand-off time | `handoff_at` |
| `wrong_person` | The owner taps "not my car" (`conversation.close_renewal`). | reference and reason | the time of the tap |
| `sold` | The owner says the car is sold. | reference and reason | the time of the tap |
| `renewed_elsewhere` | The owner says it is renewed already. | reference and reason | the time of the tap |

`data` holds `policy_key` and `reason`. The reason `not_interested` is in the contract but nothing in
this product produces it.

An opt-out or a hand-off can happen more than once for one renewal (opt out, opt back in, opt out
again). Each occurrence is its own fact with its own id. No `renewal.closed` is sent for an opt-out
or hand-off that happens after the policy is issued or the renewal is closed, or for a renewal known to
be completed elsewhere. (A complaint after the renewal ended does send `case.reopened`: see below.)

### `case.finished`

Sent when the renewal reaches one of its two final states.

| Field | Where it comes from |
|---|---|
| `case_key` | See "Keys". |
| `case_type` | `renewal_followup` |
| `finished_at` | The policy's `issued_at`, or the time the renewal was closed. |
| `outcome` | `done` when the policy was issued; `closed` when the owner closed the renewal. `rejected` is never sent. |
| `person_involved` | See "Was a person involved". |
| `corrected` | Always `false` when it is sent. A complaint after the case finished is reported later, as `case.reopened`. |
| `started_at` | The time of the first reminder (the stored `renewal.contacted`). Left out when there was none. |

Record id: the platform renewal reference. An opt-out or a hand-off does not finish the case: the
renewal stays open in the product.

### Was a person involved

`person_involved` in `renewal.completed` and `case.finished` is this product's own rule for events
(`hd_events._person_involved`). A case reported with no person counts toward hours saved, so the rule
is strict: it is true when

* any audit row of the renewal was written by a person in the console (actor `operator`): taking the
  conversation over, writing to the owner, handing the conversation back (`operator_release`), a
  reminder sent or queued from the console (single or bulk), a refused attempt, a grievance acted on,
  a pre-issue check cleared; or
* the conversation was ever handed to a person (`handoff_raised`, whoever asked for one).

A conversation held by a person cannot reach a policy until a person hands it back, so every renewal
that went to a person is reported with a person. The renewed-policy write-back to the platform
(`app/v2/builders.py`, `PERSON_ACTIONS`) keeps its own, narrower rule; this change does not touch it.

### `case.person_action`

Sent when a person acts on the case from the console.

| Field | Where it comes from |
|---|---|
| `case_key` | See "Keys". |
| `action` | `takeover` when a person takes the conversation (`conversation.takeover`, or a reply that takes it over); `manual_message` when a person writes to the owner (`conversation.operator_reply`) or sends a reminder from the console (the button or the bulk bar, also when the scheduler releases a reminder a person queued in quiet hours); `approval` when a person hands the conversation back (`conversation.release`): the person lets the journey go on, and a policy paid for while the person held the conversation is issued then. The message text is never sent. |
| `actor_role` | The signed-in console role, mapped: admin to `administrator`, operator to `operations`, reviewer to `compliance`, viewer to `read-only`. With console sign-in off, or for a queued reminder the scheduler releases, `operations`. |

A person who resolves, reopens or writes a note on a grievance ticket on the console
(`POST /api/console/grievances/{id}`, `grievance.update_grievance`) sends `takeover`: the person handles
the complaint by hand. Nothing says whether the outcome of the renewal was changed, so it is not sent
as `correction`. The note is never sent.

Record id: the reference, the action and the time (plus the reminder's number for a reminder, or the
ticket for a grievance), so each action is its own fact. A reminder from the scheduler is no person's
action and sends none.

### `case.reopened`

Sent when a complaint opens a grievance ticket (`grievance.open_grievance`, RR-75) on a renewal that
had finished: the policy was issued, or the renewal was closed. The complaint hands the conversation to
a person and the renewal stays `issued` (or `closed`), so without this event the collector would keep
the hours credited for a case a person now has to handle.

| Field | Where it comes from |
|---|---|
| `case_key` | See "Keys". |
| `reason` | `complaint`. |

Record id: the reference, `complaint`, the ticket's id and the time it was opened. `occurred_at`: the
time the ticket was opened. Once per ticket: a second complaint while the ticket is open is noted on
that ticket and sends nothing; a complaint after the ticket was resolved opens a new ticket and sends a
new `case.reopened`. A complaint while the renewal is still under way sends no `case.reopened`: the
hand-off is reported as `renewal.closed` (`handed_to_person`), and the renewal can then finish only
after a person hands it back, so it is reported with a person. The complaint text is never sent.

### Not sent by this product

* `renewal.reversed`: the product has no cancellation, refund or "recorded in error" step.
* `case.reopened` with a reason other than `complaint`.
* The action `correction`, the roles `finance` and `dealer`, the basis `paid`.

## The hold-out group

Before this change the product had no real hold-out group (the pilot page shows sample figures only).
`renewal.assigned` needs one, so this change adds it, **active only while `HD_EVENTS` is `on`**:

* When a policy is imported, take the first 8 hex characters of its `policy_key` as a number, modulo
  100. Below `RENEWALS_HOLDOUT_PERCENT`, the policy is in the `holdout` group; otherwise `ria`. The
  default percent is 0, so switching events on stops no reminder.
* **In a pilot the share is 20%** (RR-155). With `RENEWALS_PILOT=on` and no `RENEWALS_HOLDOUT_PERCENT`,
  the percent is 20 (`settings.PILOT_HOLDOUT_PERCENT`): decision 1 of the platform's metrics (accepted
  6 December 2026), a 20% hold-out with one rule for both channels, and the same one in five as the
  synthetic pilot report (`app.pilot.HOLDOUT_SHARE`). The rule is unchanged, so the events say
  `key-mod100.v1:h20`. A percent that is set still wins: `0` keeps no hold-out (the customer has not
  agreed to one yet), another value is the share the customer agreed. Because the rule compares the same
  number with the percent, a larger share only adds policies to the hold-out, never swaps them.
* A policy in the hold-out group gets no reminder. The reminder gate (`reminders.blocked`) says so,
  the console shows the reason, and the send itself (`reminders.deliver`) refuses.
* The group is stored once, at import, in `hd_renewal_facts`, and does not move when the percent
  changes later.
* The demo's sample book is placed with the rule `sample-book.v1`: everyone is in `ria`, because the
  demo script needs its named cast to be contacted.

Limits to know: an owner in the hold-out group who writes in first is still answered. Policies
imported while events were off, or for a tenant with no hash secret, have no group and are treated as
before. Switching `HD_EVENTS` off stops the hold-out being enforced.

## Renewals made outside Ria: the outcome feed (RR-155)

The comparison with the hold-out group needs the outcome of every due policy, including those renewed
by the customer's own process: every renewal in the hold-out group and some in the Ria group. Only the
customer's system knows them. The customer sends a CSV file; the console imports it, and every renewal
it lists is relayed once as `renewal.completed` with `closed_by` `customer_process`.

* **Where:** the console's Pilot report tab, panel "Renewals made outside Ria (outcome feed)": choose
  the file, then Import. Underneath, `POST /api/console/outcome-feed` takes the file itself as the body
  (`Content-Type: text/csv`, at most 5 MB, 50,000 rows) and answers the report. It is the one route
  the app's 64 KB body cap lets past 64 KB (`BodyLimitMiddleware` in `app/security.py`, wired in
  `app/main.py`); its body is counted as it arrives, and the sign-in gate answers before any of it is
  read. It needs an operator while console sign-in is on (`app/auth/roles.py`), and the console's access
  code while it is off, like every console route. `GET /api/console/outcome-feed/sample.csv` downloads the sample.
* **Code:** `app/hd_events/outside_feed.py` (reading, matching and relaying), `app/api/outcome_feed.py`
  (the routes), `web/js/outcome-feed.js` (the panel).
* **Sample:** `app/data/outcome_feed_sample.csv`, synthetic, on the demo book: five renewals that are
  relayed, one the demo book shows as issued on WhatsApp (already completed, not counted again), one
  policy that is not in the book and one row with a date that cannot be read. The file's dates were
  written for 25 November 2026 (18 to 23 November); a download moves them by the days since
  (`outside_feed.sample_for_today`), as the demo book's end dates move with today, so the import keeps
  showing every outcome.

### The columns (provisional)

**No customer feed has been seen yet. These columns were chosen here and are provisional.** When a
real feed arrives, map its names in `outside_feed.COLUMN_ALIASES` (or change the reading there). The
first line names the columns, in any order; names are read without regard to case, spaces or hyphens.
Other columns are ignored and named in the report.

| Column | Needed | Meaning |
|---|---|---|
| `policy_number` | one of these two | The number of the policy that was up for renewal (`policy.policy_number` in the imported record), so the same `policy_key` is made. Matched after trimming, in capitals, with spaces and hyphens removed. Also read from `policy_no`. |
| `renewal_ref` | | The platform renewal reference (`V2-RNW-000023`). Needed when one policy number is in the book twice. When both are given they must name the same renewal. Also read from `renewal_id`, `renewal_reference`. |
| `renewed_on` | yes | When the renewal was made: a date (`2026-11-21`, taken as the end of that day, 23:59:59 India time, or now when it is today; see "Same-day order") or a date and time (no offset means India time). Not in the future, and at most 400 days from the policy's end date. Sent as `completed_at`. Also read from `renewed_at`. A `renewal_date` column is not taken: in broker exports it usually means the day a policy falls due, and a due list must not be read as renewals made. |
| `basis` | no | `issued` (the default) or `paid`. |
| `payment_confirmed_by` | no | `gateway`, `insurer` or `staff`. Left out of the event when empty. |
| `person_involved` | no | `yes` or `no` (also `true`/`false`, `1`/`0`). Empty means `yes`: the strict reading, since a renewal by the customer's own process is normally staff work. |

### What happens to each row

| Outcome | When |
|---|---|
| `recorded` | The renewal was relayed: one `renewal.completed` is in the outbox, and `hd_renewal_facts.completed_by` is `customer_process`. |
| `already_completed` | The renewal is already known to be completed: issued here (a stored policy, or the state `issued`), paid through Ria's gateway with the policy not issued yet (the sale is Ria's; `renewal.completed` `whatsapp` is sent when the policy is issued here), relayed by an earlier feed (also one running at the same time), or recorded here as closed on a call (`voice`; nothing records that today, so a Voice close is not caught). Nothing is stored. So importing the same file twice, or a file that repeats a renewal, counts nothing twice. |
| `not_in_book` | No renewal in this tenant's book has that policy number or reference. |
| `invalid` | The row cannot be read. The report names the line, the column and the problem, never the value. The row is skipped and the others go on. |
| `not_recorded` | Events are off, the tenant has no hash secret, or the row could not be written (the log says why; the row can be imported again later). |

A file that cannot be read at all (empty, not UTF-8, an open quote, no `renewed_on` column, too large)
is refused whole with 422 (413 when too large) and nothing is imported.

The report also counts the recorded renewals by group (`ria`, `holdout`, or `none` for a renewal that
was imported while events were off). The hold-out group is not special: its renewals are relayed like
any other, and they still get no reminder. One `outcome_feed_imported` audit row holds the counts,
never a row of the file.

**Nothing waits for the collector.** A row only writes the outbox, in its own transaction; the
background sender sends it later. A collector that is down, slow or refusing changes nothing in the
import. **Off means off:** with `HD_EVENTS` off the file is still read and matched to the book, so a
feed can be tried out, but nothing is written: a good row is `not_recorded` (or `already_completed` when it was issued here).

**Same-day order.** The collector credits a policy to its earliest `renewal.completed`. A feed row
with only a date is therefore taken as the end of that day, so a WhatsApp or Voice close made the same
day comes first. This is a guard, not a full answer: a Voice close is not known here (nothing calls
`record_outside_renewal` with `voice`), so if the feed lists it with a date and time earlier than the
call, or a date before the call's day, the collector credits `customer_process`. Either the collector
should let a Ria channel win when one policy has both, or Ria Voice should tell this product about its
closures (see "Questions for the platform").

**What the import does not do.** It does not close the renewal or stop its reminders: a renewal the
feed lists stays in its state in the console, and the scheduler can still remind an owner in the Ria
group who renewed elsewhere. Closing it would end the case (`case.finished`) as if this product had
handled it. Whether the feed should also stop reminders is a question for the product owner.

## How events are sent

1. **Stored with the fact.** Each event is written to `hd_events_outbox` on the same connection and
   in the same transaction as the business change it describes. If the change is rolled back, so is
   the event. A fact whose `event_id` is already stored is not stored again.
2. **Sent in the background.** While `HD_EVENTS` is `on`, the web app runs a loop
   (`app/hd_events/sender.py`) that makes a pass every 15 seconds in a worker thread, over each
   tenant's outbox. Nothing is sent from a request or a conversation, and an event that cannot be
   built or stored never fails the step it describes: the failure is logged and the step goes on.
3. **One event per call**, `POST {HD_EVENTS_URL}/v1/events`, JSON, a few seconds' time-out (3 to
   connect, 5 for each other part), redirects not followed.

| Collector's answer | Outbox row |
|---|---|
| 201 accepted, 200 duplicate | `delivered` |
| 409, 422, 403 | `failed`, kept, never tried again. From a 422 the row keeps the names of the contract fields the answer mentions and nothing else of it. |
| 401, any 5xx, any other answer, a time-out, no connection | stays `pending`; tried again after 30 seconds, then 60, doubling up to one hour. Seven days after the first try the row is kept and marked `failed`. |

A pass stops at the first event that got no usable answer (no connection, a time-out, a 5xx), so a
collector that is down is asked once per pass. Events are sent in the order they were stored; after a
retry a later event can arrive before an earlier one.

**A slow collector holds nothing else up.** The demo seeder holds the product clock at past moments
while it builds the book, under a lock that the scheduler's tick and a demo reset also take. The sender
takes that lock only for its own short database work (taking the next row, recording an answer), so the
times it writes are real ones, and never while it waits for the collector. While a reset runs, the pass
stops taking rows; an answer that arrives during a reset is recorded when the reset is over (it waits up
to 10 seconds; after that the row keeps its two-minute lease and is sent again, and the collector
answers 200, duplicate).

The log names the event, its id and the answer code. It never holds an event body, a key or the
credential.

### Tables

`hd_events_outbox` (one row per event, with its status, attempts and last answer code) and
`hd_renewal_facts` (per renewal: its group and who completed it). The SQL is in
`app/hd_events/outbox.py` and, identically, in `migrations/0155_hd_outcome_events.sql`; a test keeps
the two the same. On SQLite the tables are created the first time an event is written, so a database
that never had events on has neither. The migration is numbered after the ticket so that it cannot
meet a migration from another branch.

## What was not checked

* **It has not been run against the real collector.** Every test uses a stand-in collector written
  for the tests from the contract text. The real collector's answers, limits and field checks may
  differ in ways the contract text did not show.
* The event-id namespace and the text it is computed over (`<tenant_id>|<event_name>|<record id>`)
  were chosen here. The contract fixes only "UUID v5 over a fixed namespace, the event name and the
  record's own id". If the platform expects a particular namespace, it is one constant
  (`contract.NAMESPACE`).
* That `policy_key` matches Ria Voice's for the same policy was checked only against the rule as
  written, not against Ria Voice's code or data.
* Not run on PostgreSQL. The SQL avoids SQLite-only forms, but only SQLite was exercised.
* The background sender runs in the web process only, not in `python -m app.runtime worker`. On a
  host that stops the process between requests (Cloud Run without always-on CPU) sending waits until
  the process runs again. This was not tried on a hosted deployment; no hosted setting was changed.
* The outcome feed was tested with the synthetic sample and test files only. No customer feed has been
  seen: its columns, date formats, size and how often it comes are unknown, so the columns above are
  provisional.
* The hold-out rule was checked for the split it makes and for refusing reminders; whether its groups
  are balanced enough for the dashboard's comparison was not studied.
* Add-on campaign rows (the Section II campaign writes its own renewal rows) get no
  `renewal.assigned`.

## Questions for the platform

1. Is the hold-out rule (and keeping the percent in this product's own setting) what the dashboard
   expects, or should the group come from the platform?
2. Should `handed_to_person` and `opted_out` be sent once per renewal instead of once per occurrence?
3. Should a renewal the owner says is "renewed already" be relayed as `renewal.completed` with
   `customer_process`? Today it is `renewal.closed` with `renewed_elsewhere`, because the product has
   no confirmation of that renewal.
4. When one policy has `renewal.completed` from a Ria channel (`whatsapp` or `voice`) and from
   `customer_process`, should the Ria channel win whatever the order? The customer's feed can list
   renewals Ria made (it is the customer's record of every renewal), and this product cannot see Ria
   Voice's closures.
