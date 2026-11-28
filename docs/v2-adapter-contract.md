# v2.0 adapter contract

For the technology team of the broker. This document describes everything the renewal assistant exchanges with your platform, called **v2.0** here. The demo ships a mock of v2.0: it reads a sample file and records what it is sent. **No real system is called.** Names, numbers, emails and policy numbers in this document are made up.

The product itself is a renewal chat for vehicle owners. It reads policies that are about to end, writes to the owner, and tells v2.0 what happened. It does not connect to insurers, hold money or issue policies; section 7 says what that means for prices, payment and issuance in a pilot.

## 1. The three calls

This is the whole of the demo contract.

```
fetch_renewals_due(due_from, due_to, cursor=None, limit=200) -> {items: [RenewalDue], next_cursor}
push_status(StatusUpdate) -> Ack
push_renewed_policy(RenewedPolicy) -> Ack
```

| Call | Direction | What it does |
|---|---|---|
| `fetch_renewals_due` | IN, we read | Returns the policies that end between two dates, a page at a time. `next_cursor` is null on the last page. |
| `push_status` | OUT, we send | Tells v2.0 each step an owner reaches (reminded, replied, chose an insurer, paid, issued, opted out, opted back in, needs a person, closed). |
| `push_renewed_policy` | OUT, we send | Sends the renewed policy with the dealer code, the payment reference and the journey times. |

Dates are ISO dates (`2026-12-25`). Times are ISO date-times with an offset, in India time (`2026-11-25T10:30:00+05:30`). Money is whole rupees, as integers.

## 2. Renewals due, IN: `RenewalDue`

Unknown extra fields are accepted and ignored. Every field below is written in dotted form, for example `policy.idv` is the `idv` field inside the `policy` object.

| Field | Type | Required | Notes |
|---|---|---|---|
| `renewal_id` | string | yes | Stable reference in v2.0, for example `V2-RNW-000123`. |
| `policy.policy_number` | string | yes | The expiring policy. Demo values start `DEMO`. |
| `policy.insurer_code` | string | yes | One of the panel codes. |
| `policy.cover_type` | string | yes | `comprehensive`, `own_damage` or `third_party`. |
| `policy.start_date`, `policy.expiry_date` | date | yes | ISO dates. |
| `policy.idv` | integer | yes | Insured value of the expiring policy, rupees. |
| `policy.premium_total` | integer | no | Last year's premium including GST. |
| `policy.premium_breakdown` | object | no | `own_damage`, `ncb_discount`, `addons`, `third_party`, `gst`. Needed to explain a price change line by line. |
| `policy.ncb_percent` | integer | yes | No-claim bonus on the expiring policy. |
| `policy.addons` | string[] | yes | For example `zero_dep`, `roadside_assistance`, `engine_protect`, `consumables`. |
| `policy.claims_in_term` | integer | yes | Claims made in the expiring term. |
| `policy.last_claim_month` | string | no | `YYYY-MM`, for the explanation only. |
| `policy.financier` | string or null | no | Bank named on the policy, if any. |
| `vehicle.registration_number` | string | yes | |
| `vehicle.make`, `vehicle.model`, `vehicle.variant`, `vehicle.fuel` | string | yes | |
| `vehicle.cubic_capacity` | integer | yes | 0 for electric. |
| `vehicle.manufacture_year` | integer | yes | |
| `vehicle.registration_date` | date | yes | |
| `vehicle.rto_code` | string | yes | |
| `vehicle.ex_showroom_price` | integer | no | Used by the demo rate card only. |
| `customer.customer_id` | string | yes | |
| `customer.full_name` | string | yes | |
| `customer.mobile_e164` | string | yes | International format, for example `+910000000199`. |
| `customer.email` | string | no | |
| `customer.preferred_language` | string | no | `en` or `hi`. A hint only; the reply language follows what the owner writes. |
| `customer.whatsapp_opt_in` | boolean | yes | No message is sent without `true`. |
| `customer.opt_in_at`, `customer.opt_in_source` | datetime, string | yes if opted in | The consent record shown on the console. |
| `dealer.dealer_code`, `dealer.dealer_name`, `dealer.city` | string | yes | |
| `dealer.brand_tier` | string | no | `passenger` or `luxury`. |
| `dealer.workshop_cashless_insurers` | string[] | no | Panel codes of insurers with a cashless tie-up at this dealer's workshop. Absent means "not known" and the fact is not shown. |
| `kyc.status` | string | no | `on_record` or `needed`. |
| `qualified_person.person_id`, `qualified_person.name`, `qualified_person.role` | string | no, but no policy is issued without it | The responsible qualified person for this sale: `role` is `POSP` or `BQP`. See the note below. |
| `_demo` | object | no | **Mock-only.** See below. |

**The `_demo` block is mock-only.** The sample file may carry a `_demo` block per item (`expires_in_days`, `scenario`, `state_at_reset`, `history`). It exists so that dates in the demo are always relative to today. It is not part of the contract: v2.0 does not send it and we do not need it.

**The qualified person (RR-68).** Every renewed policy names the responsible qualified person, a POSP (Point of Sales Person) or BQP (Broker Qualified Person), with their registration id and name. We take the person from `qualified_person` on the item; only when an item carries no block at all (absent, null, or every value blank) do we ask v2.0 for the dealer's person, through the optional call described below. A block that is present but incomplete (a missing or blank id or name, a role other than `POSP` or `BQP`, or an id or name made only of invisible characters, or a placeholder such as `N/A`, `None`, `null`, `TBD` or `Unknown`) is never replaced by the dealer's person. A block of the wrong type (a number for the id is read as text; a string, list or other value in place of the object) never stops the import: it is kept and judged when the policy is issued. If no complete, readable person is found this way, the policy is **not issued**: the engine brings in a person from the operations team instead, and nobody is made up. The person is printed on the policy document and written back in `RenewedPolicy.qualified_person`.

**The dealer lookup is an optional fourth call, proposed, not one of the three above.** In the demo the mock adapter answers `qualified_person_for(dealer_code) -> {person_id, name, role} or null`. It is not part of the `PlatformAdapter` interface yet. An adapter without it is safe: every item that comes without a `qualified_person` block is refused at issue. So a real v2.0 should send the block on every item, and offer the call only as a fallback.

**Fixing a refused renewal.** The import adds new renewals and never re-reads one already in the book. When a renewal was refused because its block was incomplete, correcting the person in v2.0 alone does not reach it: a person corrects it in v2.0 and on the renewal's stored record, then issues the policy. A renewal refused because no block came at all picks the fix up through the dealer lookup. Re-reading changed records from v2.0 is an open item.

The rule is reported to apply from 1 January 2027 under the Insurance Intermediaries Amendment Regulations 2026. **To confirm with compliance:** the Gazette text, the exact start date, which role (POSP, BQP or both) must be named, and the id format. The demo applies the rule to every policy now.

In the demo the persons are synthetic (ids such as `POSP-DEMO-0001`, names ending `(sample POSP)` or `(sample BQP)`), one per sample dealer. **Mock-only:** the sample file keeps the shape of the table above without this block, and the mock adapter adds each dealer's person to the items it serves.

Sample item (shortened to the required fields):

```json
{
  "renewal_id": "V2-RNW-000123",
  "policy": {
    "policy_number": "DEMO-INSURER_A-2025-123456",
    "insurer_code": "INSURER_A",
    "cover_type": "comprehensive",
    "start_date": "2025-12-26",
    "expiry_date": "2026-12-25",
    "idv": 800000,
    "premium_total": 21500,
    "ncb_percent": 25,
    "addons": ["zero_dep", "roadside_assistance"],
    "claims_in_term": 0
  },
  "vehicle": {
    "registration_number": "XX00AB0000",
    "make": "Sample Motors",
    "model": "Sample Hatch",
    "variant": "Base",
    "fuel": "Petrol",
    "cubic_capacity": 1199,
    "manufacture_year": 2022,
    "registration_date": "2023-01-10",
    "rto_code": "XX00"
  },
  "customer": {
    "customer_id": "V2-CUS-000123",
    "full_name": "Sample Owner",
    "mobile_e164": "+910000000199",
    "email": "sample.owner@example.com",
    "preferred_language": "en",
    "whatsapp_opt_in": true,
    "opt_in_at": "2023-01-10T11:00:00+05:30",
    "opt_in_source": "dealer sale form (sample)"
  },
  "dealer": {
    "dealer_code": "DLR-001",
    "dealer_name": "Demo Motors North (sample dealer)",
    "city": "Sample City"
  },
  "qualified_person": {
    "person_id": "POSP-DEMO-0001",
    "name": "Sample Person (sample POSP)",
    "role": "POSP"
  }
}
```

A page of the feed looks like `{"items": [ ...RenewalDue... ], "next_cursor": "25"}`. Items come in expiry order. Send the cursor back unchanged to get the next page. In the mock the cursor is a position; yours can be anything opaque.

## 3. Status, OUT: `StatusUpdate`

| Field | Type | Notes |
|---|---|---|
| `renewal_id` | string | From the IN record. |
| `event` | string | `reminded`, `replied`, `quote_viewed`, `insurer_chosen`, `payment_pending`, `paid`, `issued`, `opted_out`, `opted_in`, `needs_person`, `closed`. |
| `occurred_at` | datetime | India time with offset. |
| `channel` | string | `whatsapp`. |
| `detail` | object | For example `{"reason": "vehicle_sold"}` or `{"insurer_code": "INSURER_B"}`. |
| `idempotency_key` | string | A retry with the same key is acknowledged once. |

Sample:

```json
{
  "renewal_id": "V2-RNW-000123",
  "event": "insurer_chosen",
  "occurred_at": "2026-11-25T10:42:10+05:30",
  "channel": "whatsapp",
  "detail": {"insurer_code": "INSURER_B"},
  "idempotency_key": "V2-RNW-000123-insurer_chosen-1"
}
```

The key is built as `<renewal_id>-<event>-<n>`, where `n` counts how often that event has been sent for that renewal.

## 4. Renewed policy, OUT: `RenewedPolicy`

| Field | Type | Notes |
|---|---|---|
| `renewal_id`, `idempotency_key` | string | |
| `previous_policy_number` | string | The expiring policy from the IN record. |
| `dealer_code` | string | So the dealer keeps the credit. |
| `qualified_person.person_id`, `qualified_person.name`, `qualified_person.role` | string | The responsible POSP or BQP, as printed on the policy. Always sent; a policy without one is never issued (to confirm with compliance: the rule reported from 1 January 2027). |
| `new_policy.policy_number` | string | Demo format `DEMO-<INSURER_CODE>-<YEAR>-<6 digits>`. |
| `new_policy.insurer_code`, `new_policy.cover_type` | string | |
| `new_policy.start_date`, `new_policy.end_date` | date | |
| `new_policy.idv`, `new_policy.ncb_percent` | integer | |
| `new_policy.addons` | string[] | |
| `new_policy.premium` | object | `own_damage`, `ncb_discount`, `addons`, `third_party`, `net`, `gst`, `total`. |
| `payment.provider_ref`, `payment.amount`, `payment.paid_at`, `payment.method` | string, integer, datetime, string | Demo reference format `DEMO-PAY-<6 hex>`. |
| `documents.policy_pdf_url`, `documents.url_expires_at` | string, datetime | A signed, expiring link. |
| `journey.first_reminder_at`, `journey.first_reply_at`, `journey.issued_at` | datetime | The three moments the turnaround is measured between. |
| `journey.tat_seconds` | integer | `issued_at` minus `first_reminder_at`. |
| `journey.engaged_tat_seconds` | integer | `issued_at` minus `first_reply_at`. |
| `journey.assisted_by_person` | boolean | True when a person from the operations team took part. |

Sample:

```json
{
  "renewal_id": "V2-RNW-000123",
  "idempotency_key": "V2-RNW-000123-renewed_policy-1",
  "previous_policy_number": "DEMO-INSURER_A-2025-123456",
  "dealer_code": "DLR-001",
  "qualified_person": {"person_id": "POSP-DEMO-0001", "name": "Sample Person (sample POSP)", "role": "POSP"},
  "new_policy": {
    "policy_number": "DEMO-INSURER_B-2026-654321",
    "insurer_code": "INSURER_B",
    "cover_type": "comprehensive",
    "start_date": "2026-12-26",
    "end_date": "2027-12-25",
    "idv": 780000,
    "ncb_percent": 35,
    "addons": ["zero_dep"],
    "premium": {"own_damage": 12000, "ncb_discount": -3000, "addons": 2500,
                "third_party": 7000, "net": 18500, "gst": 3330, "total": 21830}
  },
  "payment": {
    "provider_ref": "DEMO-PAY-A1B2C3",
    "amount": 21830,
    "paid_at": "2026-11-25T10:51:00+05:30",
    "method": "upi"
  },
  "documents": {
    "policy_pdf_url": "https://demo.example.com/api/policies/12/pdf?token=SIGNED",
    "url_expires_at": "2026-12-02T10:51:03+05:30"
  },
  "journey": {
    "first_reminder_at": "2026-11-25T10:30:00+05:30",
    "first_reply_at": "2026-11-25T10:38:00+05:30",
    "issued_at": "2026-11-25T10:51:03+05:30",
    "tat_seconds": 1263,
    "engaged_tat_seconds": 783,
    "assisted_by_person": false
  }
}
```

## 5. The answer: `Ack`

Every push is answered with an `Ack`.

Accepted:

```json
{"accepted": true, "v2_reference": "V2-ACK-000017", "received_at": "2026-11-25T10:42:11+05:30"}
```

Refused:

```json
{"accepted": false, "code": "DUPLICATE", "message": "This idempotency key was already received. Nothing was stored again."}
```

| `code` | Meaning |
|---|---|
| `DUPLICATE` | The idempotency key was already received. Nothing new is stored. Treat it as success for a retry. |
| `VALIDATION` | The payload does not match the tables above. The message names the fields, never repeats their values. |
| `UNKNOWN_RENEWAL` | `renewal_id` is not one v2.0 sent us. |

## 6. Idempotency and retries

Every push carries an `idempotency_key`. The same key sent twice is stored once: the second answer is `accepted: false` with code `DUPLICATE`, which a sender treats as "already done". Keys are unique across both kinds of push. OUT calls go through an outbox with retry, so a v2.0 outage never blocks an owner. The demo records to the same table without a retry worker.

## 7. How the calls travel

The real transport is the first question for your technology team. Three options work with the same payloads:

1. **An API we call.** v2.0 exposes the three calls. We pull renewals due on a schedule and send each push as it happens.
2. **A webhook they call.** v2.0 pushes new renewals due to an address of ours, and we send statuses and policies to an address of yours.
3. **A scheduled file.** A nightly file in the `RenewalDue` shape in, and a nightly file of statuses and policies out. This is the slowest option and the one that needs the least from you.

## In the pilot: prices, payment and issuance stay in v2.0

This section is also shown on the Integration tab of the console, as the **In the pilot** panel. It answers the first question your team will ask: where do your premiums come from?

| Capability | In this demo | In the pilot | Status |
|---|---|---|---|
| Renewals due | Mock file | `fetch_renewals_due` against v2.0 | In the demo contract |
| Status back | Mock outbox | `push_status` to v2.0 | In the demo contract |
| Prices | Sample rate card inside the demo | **v2.0**, which already has the insurer tie-ups: `get_renewal_quotes` | Proposed, not in this demo |
| Payment link | Simulated payment page | **v2.0**: the link your process uses today, returned by `request_issuance` | Proposed, not in this demo |
| Issuance and policy document | Simulator | **v2.0**: issued there; v2.0 tells us the result | Proposed, not in this demo |
| Renewed policy record | `push_renewed_policy` to the mock | Not needed when v2.0 issues: the policy is already there. We send only the journey times with the `issued` status. | Changes in the pilot |

### Two proposed calls

**Proposed, not in this demo.**

```
get_renewal_quotes(renewal_id, cover_type, addons) ->
    {quotes: [{v2_quote_ref, insurer_code, idv, addons, premium{...}, valid_until}], unanswered: [insurer_code]}
```

| Field | Notes |
|---|---|
| `renewal_id`, `cover_type`, `addons` | What the owner asked to price. |
| `quotes[].v2_quote_ref` | v2.0's own reference for the quote. |
| `quotes[].insurer_code`, `idv`, `addons` | Who quoted, for which insured value and cover. |
| `quotes[].premium` | The same seven lines as `new_policy.premium`. |
| `quotes[].valid_until` | When the price expires. |
| `unanswered` | Panel codes that did not answer. We say so to the owner instead of guessing. |

**Proposed, not in this demo.**

```
request_issuance(renewal_id, v2_quote_ref, idempotency_key) ->
    {payment_url, payment_ref, expires_at}
    then v2.0 reports the result (callback or poll):
    {renewal_id, payment_ref, status: "paid" | "failed", policy_number, policy_pdf_url}
```

| Field | Notes |
|---|---|
| `renewal_id`, `v2_quote_ref` | The renewal and the quote the owner confirmed. |
| `idempotency_key` | A retry never creates a second payment. |
| `payment_url`, `payment_ref`, `expires_at` | The payment link your process uses today, its reference and its expiry. |
| result: `status` | `paid` or `failed`. |
| result: `policy_number`, `policy_pdf_url` | Present when the policy is issued. |

### The deep-link option

**Proposed, not in this demo.** If v2.0 has no such calls, the pilot starts with a deep link: after the owner taps Confirm, we hand them into v2.0's existing renewal journey at the payment step with the chosen insurer, and listen for the status.

### What we never do

In every option we never connect to insurers, never hold money and never issue a policy. Prices, the payment page and the issued policy all come from v2.0.
