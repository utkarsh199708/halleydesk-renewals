# v2.0 adapter contract

For the technology team of the broker. This document describes everything the renewal assistant exchanges with your platform, called **v2.0** here. The demo ships a mock of v2.0: it reads a sample file and records what it is sent. **No real system is called.** Names, numbers, emails and policy numbers in this document are made up.

The product itself is a renewal chat for vehicle owners. It reads policies that are about to end, writes to the owner, and tells v2.0 what happened. It does not connect to insurers, hold money or issue policies; section 7 says what that means for prices, payment and issuance in a pilot.

## 1. The three calls, plus one lookup

This is the whole of the demo contract.

```
fetch_renewals_due(due_from, due_to, cursor=None, limit=200) -> {items: [RenewalDue], next_cursor}
push_status(StatusUpdate) -> Ack
push_renewed_policy(RenewedPolicy) -> Ack
qualified_person_for(dealer_code) -> {person_id, name, role} | null
```

| Call | Direction | What it does |
|---|---|---|
| `fetch_renewals_due` | IN, we read | Returns the policies that end between two dates, a page at a time. `next_cursor` is null on the last page. |
| `push_status` | OUT, we send | Tells v2.0 each step an owner reaches (reminded, replied, chose an insurer, paid, issued, opted out, opted back in, needs a person, closed). |
| `push_renewed_policy` | OUT, we send | Sends the renewed policy with the dealer code, the payment reference and the journey times. |
| `qualified_person_for` | IN, we read | A read-only lookup of the qualified person (POSP or BQP) v2.0 holds for a dealer, used only when a renewal item carries no `qualified_person` block (see the note in section 2). It is a fourth adapter call beside the three pushes; an adapter that does not implement it simply makes every such record fail closed — refused, never guessed. |

Dates are ISO dates (`2026-12-25`). Times are ISO date-times with an offset, in India time (`2026-11-25T10:30:00+05:30`). Money is whole rupees, as integers.

## 2. Renewals due, IN: `RenewalDue`

Unknown extra fields are accepted, kept and listed: they are stored with the record and named back to you (section 8), never refused. Every field below is written in dotted form, for example `policy.idv` is the `idv` field inside the `policy` object.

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
| `connected_car.driving_score` | integer | no | **RR-178 (proposed).** OEM driving score for pay-how-you-drive / connected-car own-damage benefit. Shown only when `RENEWALS_CONNECTED_CAR_SCORE` is on. |
| `connected_car.oem`, `connected_car.programme_id`, `connected_car.score_as_of`, `connected_car.source` | string / date | no | **RR-178 (proposed).** Provenance of the imported score. Live use also requires `RENEWALS_OEM_DATA_AGREEMENT`. Ranges come from `app/data/connected_car_programme.json`, never invented. |
| `_demo` | object | no | **Mock-only.** See below. |

**The `_demo` block is mock-only.** The sample file may carry a `_demo` block per item (`expires_in_days`, `scenario`, `state_at_reset`, `history`). It exists so that dates in the demo are always relative to today. It is not part of the contract: v2.0 does not send it and we do not need it. **RR-178:** the demo may also carry `_demo.connected_car` (mocked OEM score import). A real OEM / v2.0 feed should send the top-level `connected_car` block instead; no live OEM API is called from this repository. Secondary repo `halleydesk-ria` needs no change for the demo path — only the optional IN field above.

**The qualified person (RR-68).** Every renewed policy names the responsible qualified person, a POSP (Point of Sales Person) or BQP (Broker Qualified Person), with their registration id and name. We take the person from `qualified_person` on the item; only when an item carries no block at all (absent, null, or every value blank) do we ask v2.0 for the dealer's person, through the optional call described below. A block that is present but incomplete (a missing or blank id or name, a role other than `POSP` or `BQP`, or an id or name made only of invisible characters, or a placeholder such as `N/A`, `None`, `null`, `TBD` or `Unknown`) is never replaced by the dealer's person. A block of the wrong type (a number for the id is read as text; a string, list or other value in place of the object) never stops the import: it is kept and judged when the policy is issued. If no complete, readable person is found this way, the policy is **not issued**: the engine brings in a person from the operations team instead, and nobody is made up. The person is printed on the policy document and written back in `RenewedPolicy.qualified_person` **as printed on the policy**: a policy issued before the rule (which stores no person) is written back with `qualified_person` null, and the dealer's current person is never substituted for it. A registration id longer than 128 characters or a name longer than 200 is refused, not truncated.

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
| `qualified_person.person_id`, `qualified_person.name`, `qualified_person.role` | string | The responsible POSP or BQP, as printed on the policy. Null for a policy issued before the rule, which stored no person. A policy without one is never issued (to confirm with compliance: the rule reported from 1 January 2027). |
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
    "premium": {"own_damage": 12000, "ncb_discount": 3000, "addons": 2500,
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

Every push carries an `idempotency_key`. The same key sent twice is stored once: the second answer is `accepted: false` with code `DUPLICATE`, which a sender treats as "already done". Keys are unique across both kinds of push. OUT calls go through an outbox with retry, so a v2.0 outage never blocks an owner. The demo records to the same table without a retry worker; the real-transport adapter of section 8 retries with backoff and keeps an unanswered push in the outbox until it is acknowledged.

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

## 8. The real-transport adapter (built against a contract stub)

**Simulated: no real v2.0 is called.** The adapter for the pilot is built and tested, but only against a *contract stub*: a stand-in for v2.0 that binds 127.0.0.1 on a port from 4650 to 4699 and serves synthetic records (`tests/fixtures/v2_contract`). The demo still uses the mock of sections 1 to 7, and nothing in the demo changes until the customer's transport choice is known.

| Part | File |
|---|---|
| Strict checks of every record and payload, both directions | `app/v2/validate.py` |
| The client (`V2Client`) and the three transports | `app/v2/client.py` |
| The contract stub, its servers and the fixture loaders | `app/v2/transport_stub.py` |
| The importer, which can take the client instead of the mock | `app/v2/importer.py` (`import_due(conn, adapter=...)`, `import_due_report`) |

### 8.1 One interface, three transports

Section 7 lists three ways the calls can travel. All three are built behind one small interface (`fetch_page` and `send`), so the choice changes one setting and no product code.

| Option | Transport | IN (renewals due) | OUT (status, renewed policy) |
|---|---|---|---|
| 1. An API we call | `HttpTransport` | `GET /v2/renewals-due?due_from=&due_to=&cursor=&limit=` | `POST /v2/status`, `POST /v2/renewed-policy` |
| 2. A webhook they call | `WebhookTransport` + `WebhookInbox` | v2.0 posts `{"items": [...]}` to `POST /v2/webhook/renewals-due` on our side, signed | `POST` to v2.0's own address, as in option 1 |
| 3. A scheduled file | `FileTransport` | `renewals_due_<YYYYMMDD>.json` in a folder; a later file wins for a renewal sent twice; a file still being written (any other name, such as `.part`) is not read | one JSON line per push in `v2_out_<YYYYMMDD>.jsonl`; v2.0's answers come back in `v2_acks_<YYYYMMDD>.json` |

Paths and header names above are the stub's. They are placeholders for v2.0's own, which go in one table in `app/v2/client.py`.

**Webhook signing.** Each delivery carries `X-V2-Timestamp` (an ISO date-time with an offset), `X-V2-Delivery` (unique per delivery) and `X-V2-Signature: sha256=<HMAC-SHA256 of "<timestamp>.<body>">`. A delivery with a wrong signature, no secret set on our side, or a timestamp more than five minutes away is refused with 401. A repeated delivery id is answered as a duplicate and stored once. The answer lists how many records were taken, the records set aside and the extra fields found. **Open item for the real webhook:** the signature covers the timestamp and the body but not `X-V2-Delivery`, so within the five minutes a captured delivery could be replayed under a new id and, since the newest copy of a renewal wins, overwrite a newer one. The real receiver should sign the delivery id as well (`<timestamp>.<delivery>.<body>`), or keep the newest copy by v2.0's own record time.

**Settings are environment variable names only.** No value is written in the repository.

| Name | Used for |
|---|---|
| `RENEWALS_V2_TRANSPORT` | `http`, `webhook` or `file`. Unset or `mock` keeps the demo's mock. |
| `RENEWALS_V2_BASE_URL` | Option 1: v2.0's address. |
| `RENEWALS_V2_OUTBOUND_URL` | Option 2: v2.0's address for our pushes. |
| `RENEWALS_V2_API_TOKEN` | The bearer token we send (`Authorization: Bearer ...`), read at each call. |
| `RENEWALS_V2_WEBHOOK_SECRET` | The shared secret that signs v2.0's deliveries to us, read at each delivery. |
| `RENEWALS_V2_FILE_IN`, `RENEWALS_V2_FILE_OUT` | Option 3: the two folders. |
| `RENEWALS_V2_TIMEOUT_SECONDS`, `RENEWALS_V2_MAX_ATTEMPTS`, `RENEWALS_V2_BASE_DELAY_SECONDS` | Call timeout and retry settings. |

**Local only in this build.** `HttpTransport` refuses any address that is not on this machine (127.0.0.1, `localhost`, `::1`) and the demo's own port, and ignores proxy settings, so no call can leave the machine. Lifting that guard is a deliberate code change for the pilot, made once the customer names the transport and the address.

### 8.2 Idempotency, retries and backoff

* **Every outbound call carries its idempotency key**, in the payload and, over HTTP, in the `Idempotency-Key` header, and the same key on every attempt.
* **Transient failures are retried with backoff**: a timeout, a dropped connection, HTTP 408, 425, 429 or 5xx. The wait after attempt *n* is `base_delay × 2^(n−1)` seconds, capped at `max_delay`; a `Retry-After` from v2.0 replaces it, still capped. The whole call never waits more than its time budget. The default is 4 attempts, 1 s base, 30 s cap and 60 s budget. The clock is injectable, so the tests name every wait without sleeping.
* **Refusals are not retried**: HTTP 400, 401, 403, 404 and the like, an unreadable file, and v2.0's own `VALIDATION` or `UNKNOWN_RENEWAL` answers.
* **Redirects are not followed.** A 3xx answer is a refusal: the address it names was never checked, and the token would go with it.
* **A `Retry-After` that is not a plain number of seconds** (an HTTP date, `nan`, a negative number) is ignored, and the computed backoff is used.
* **A refused push stays refused.** It is settled in the outbox with the refusal and `retry_pending()` does not send it again. After the cause is fixed (for example an expired token behind an HTTP 401), a person pushes it again with a new key.
* **A feed that repeats a cursor, or does not end within 10,000 pages, stops the import** with an error that names the problem. Nothing is read for ever.
* **Nothing is sent twice.** The `v2_outbox` row for a key is the ledger:
  * a key already acknowledged is answered from the ledger and not sent again;
  * a `DUPLICATE` answer means an earlier attempt got through (for example the answer was lost on the way back): the push counts as delivered, stored once;
  * a key used again with a different payload is refused before sending;
  * a push that runs out of attempts stays in the outbox with no answer, and `retry_pending()` sends it again later with the same key. An answered row is never sent again;
  * an answer that does not match the `Ack` table is not taken as proof of storage: the push stays pending.
* In the file option the outbound files are the ledger: a key already written is not written again, even from a fresh process with an empty outbox. A line cut off by a crash (even inside a multi-byte character) is skipped as unconfirmed and closed off, so later pushes carry on and `retry_pending()` writes that key again, once. **Open item before the file option is chosen:** a file push is settled as accepted when it is written; v2.0's ack file is read by `read_acks()` but not yet applied to the outbox, so a refusal there (for example `VALIDATION`) does not reach the ledger. Reconciling the ack file into the outbox is to be built with the file option.

**Pilot note.** Today a push runs inside the engine's database transaction. With a real network, the pilot should send from a background outbox worker (`retry_pending()`) and keep the in-line retry budget short, so a slow v2.0 never holds the database.

### 8.3 Strict checks, and fields we do not know (`extra_fields`)

The data models of the demo are lenient on purpose. The adapter is not: it checks the raw JSON field by field against the tables of sections 2 to 5 before anything else.

* **Dates** must be ISO calendar dates, `YYYY-MM-DD`: no day-first dates, no `20261225`, no date-times, no 30 February. A policy must end after it starts.
* **Times** must be ISO date-times **with** an offset.
* **Money must be whole rupees, written as a JSON integer.** `450000.5`, `450000.0`, `"450000"` and `true` are all refused. No amount may be negative: the bonus discount `ncb_discount` is a positive amount taken off (`net = own_damage - ncb_discount + addons + third_party`), in both directions, so a negative line is refused rather than read the wrong way round.
* **Consent fields**: `customer.whatsapp_opt_in` must be a boolean; when it is `true`, `customer.opt_in_at` and `customer.opt_in_source` must both be there. A record without its consent record is not imported.
* **Unknown extra fields are accepted, kept and listed**, in every object of the record, inside `qualified_person` too, and on the page itself (listed as `page.<name>`). They are stored with the record, listed per page as `extra_fields` (dotted paths) and per renewal in the `record_imported` audit row, and returned in the webhook answer. They are never refused. One placement differs: `policy.premium_breakdown` has a fixed set of lines, so an unknown line there (a cess, a cover we do not price) is kept beside it, in `policy.premium_breakdown_extra`, and listed under its own path, for example `policy.premium_breakdown.cess`. It is not added into any total.
* A record that fails is **set aside and listed** (`rejected`: the renewal id, and each field path with a problem code: `missing`, `type`, `bad_date`, `bad_datetime`, `not_whole_rupees`, `bad_value`, `consent`, `order`). It is never half-imported, and a refusal names fields, never their values.
* OUT payloads get the same checks before they leave. A status or renewed policy that breaks the contract is answered `VALIDATION` locally and nothing is sent.

## 9. Open items: fields v2.0 may or may not hold

The adapter assumes every field below. Each row has the question to settle with the broker's technology team. Until they are answered, the adapter is tested only against the contract stub and synthetic fixtures.

Decided for this build, until v2.0's team answers (the more conservative choice each time):

* **The bonus discount is a positive amount taken off**, in and out, as the rest of the product reads it. A negative `ncb_discount` is refused and listed, never read the wrong way round.
* **The renewed policy is still sent** with `push_renewed_policy` as in section 4. If v2.0 issues the policy itself in the pilot, the call can be dropped then (see "In the pilot"); sending a record v2.0 does not need is safer than losing the dealer code and the journey times.
* **The demo keeps the mock.** Nothing selects the real-transport client until the customer names the transport.
* **The qualified person (RR-68) is taken in any shape and required going out.** A `qualified_person` block coming in is never refused by the strict check, whatever its shape: it is kept and judged when the policy is issued, where an incomplete one stops the issue (fail closed). A renewed policy without a complete person (`person_id`, `name`, `role` `POSP` or `BQP`) never leaves.

| Field | Record | Adapter assumes | Question for v2.0's team |
|---|---|---|---|
| `renewal_id` | RenewalDue | string, required | Is there one stable id per renewal that never changes when the record is corrected? |
| `policy` | RenewalDue | object, required | Does every renewal carry exactly one expiring policy? |
| `policy.policy_number` | RenewalDue | string, required | Is the policy number unique across insurers, or only within one insurer? |
| `policy.insurer_code` | RenewalDue | string, required | Which code list do you use for insurers, and can we have it? |
| `policy.cover_type` | RenewalDue | string, one of `comprehensive`, `own_damage`, `third_party`, required | What are your own names for comprehensive, own damage only and third party only? |
| `policy.start_date` | RenewalDue | date, required | Is the start date held as a calendar date, or as a date-time we must convert? |
| `policy.expiry_date` | RenewalDue | date, required | Is the expiry date the last day of cover (inclusive), and held as a calendar date? |
| `policy.idv` | RenewalDue | money, whole rupees, not negative, required | Is the insured value held in whole rupees, or in paise or with decimals? |
| `policy.premium_total` | RenewalDue | money, whole rupees, not negative, optional | Do you hold last year's total premium including GST, in whole rupees? |
| `policy.premium_breakdown` | RenewalDue | object, optional | Do you hold last year's premium line by line, or only the total? |
| `policy.premium_breakdown.own_damage` | RenewalDue | money, whole rupees, not negative, optional | Is the own-damage line held separately, in whole rupees? |
| `policy.premium_breakdown.ncb_discount` | RenewalDue | money, whole rupees, not negative, optional | Is the bonus discount held as a positive amount taken off, or as a negative line? |
| `policy.premium_breakdown.addons` | RenewalDue | money, whole rupees, not negative, optional | Are add-on premiums held as one line or per add-on? |
| `policy.premium_breakdown.third_party` | RenewalDue | money, whole rupees, not negative, optional | Is the third-party line held separately, in whole rupees? |
| `policy.premium_breakdown.gst` | RenewalDue | money, whole rupees, not negative, optional | Is GST held as its own line, in whole rupees? |
| `policy.ncb_percent` | RenewalDue | integer, 0 to 100, required | Is the no-claim bonus held as a whole percent on the expiring policy? |
| `policy.addons` | RenewalDue | string[], required | Which add-on codes do you use, and can we have the list? |
| `policy.claims_in_term` | RenewalDue | integer, 0 to, required | Do you hold the number of claims in the expiring term, or only a yes/no? |
| `policy.last_claim_month` | RenewalDue | string, `YYYY-MM`, optional | Do you hold when the last claim was made, and to what precision? |
| `policy.financier` | RenewalDue | string, optional | Do you hold the bank named on the policy (hypothecation), and when is it empty? |
| `vehicle` | RenewalDue | object, required | Is the vehicle always present on the renewal record? |
| `vehicle.registration_number` | RenewalDue | string, required | Is the registration number held without spaces, in capitals? |
| `vehicle.make` | RenewalDue | string, required | Do you hold the make as free text or as a code from a list? |
| `vehicle.model` | RenewalDue | string, required | Do you hold the model as free text or as a code from a list? |
| `vehicle.variant` | RenewalDue | string, required | Do you hold the variant for every vehicle? |
| `vehicle.fuel` | RenewalDue | string, required | Which fuel values do you use (petrol, diesel, CNG, electric, hybrid)? |
| `vehicle.cubic_capacity` | RenewalDue | integer, 0 to, required | Is cubic capacity held for every vehicle, and as 0 for electric? |
| `vehicle.manufacture_year` | RenewalDue | integer, 1950 to 2100, required | Do you hold the year of manufacture as a full year, such as 2022? |
| `vehicle.registration_date` | RenewalDue | date, required | Is the registration date held as a calendar date? |
| `vehicle.rto_code` | RenewalDue | string, required | Do you hold the registering office code, and in which shape? |
| `vehicle.ex_showroom_price` | RenewalDue | money, whole rupees, not negative, optional | Do you hold an ex-showroom price at all (the demo rate card uses it; the pilot need not)? |
| `customer` | RenewalDue | object, required | Is the owner always present on the renewal record, or only a customer id? |
| `customer.customer_id` | RenewalDue | string, required | Is the customer id stable across policies and vehicles of one owner? |
| `customer.full_name` | RenewalDue | string, required | Is the name held as one field, or as first and last name? |
| `customer.mobile_e164` | RenewalDue | string, `+` and 8 to 15 numerals, required | Is the mobile held with the country code, and is it the number the consent was given for? |
| `customer.email` | RenewalDue | string, optional | Do you hold an email, and may we show it to the operations team? |
| `customer.preferred_language` | RenewalDue | string, one of `en`, `hi`, optional | Do you hold a preferred language, and with which codes? |
| `customer.whatsapp_opt_in` | RenewalDue | boolean, required | Do you hold a yes/no messaging consent per owner, and is a missing value a no? |
| `customer.opt_in_at` | RenewalDue | datetime, required when `customer.whatsapp_opt_in` is true | Do you hold when the consent was given, with the time zone? |
| `customer.opt_in_source` | RenewalDue | string, required when `customer.whatsapp_opt_in` is true | Do you hold where the consent was given (form, call, app)? |
| `dealer` | RenewalDue | object, required | Is the selling dealer always present on the renewal record? |
| `dealer.dealer_code` | RenewalDue | string, required | Is the dealer code the one your commission and credit reports use? |
| `dealer.dealer_name` | RenewalDue | string, required | Is the dealer name held as the name the owner knows? |
| `dealer.city` | RenewalDue | string, required | Do you hold the dealer's city? |
| `dealer.brand_tier` | RenewalDue | string, one of `passenger`, `luxury`, optional | Do you mark dealers as passenger or luxury, or should we not assume it? |
| `dealer.workshop_cashless_insurers` | RenewalDue | string[], optional | Do you hold which insurers have a cashless tie-up at the dealer's workshop? |
| `kyc` | RenewalDue | object, optional | Do you hold the owner's KYC state on the renewal record? |
| `kyc.status` | RenewalDue | string, one of `on_record`, `needed`, optional | Which KYC states do you use, and is "on record" enough to renew without asking again? |
| `qualified_person` | RenewalDue | any shape, judged at issue, optional | Do you hold the responsible POSP or BQP on every renewal, or only per dealer? |
| `qualified_person.person_id` | RenewalDue | any shape, judged at issue, optional | Which registration id do you hold for the person, and in which format? |
| `qualified_person.name` | RenewalDue | any shape, judged at issue, optional | Is the person's name held as registered? |
| `qualified_person.role` | RenewalDue | any shape, judged at issue, optional | Do you mark the person as POSP or BQP, and with which values? |
| `items` | Page | list of RenewalDue, required | Can you return renewals due as pages, in expiry order? |
| `next_cursor` | Page | string, null on the last page, and the key is always there, optional | Do you page with an opaque cursor, a page number or an offset, and is it null on the last page? |
| `renewal_id` | StatusUpdate | string, required | Will you take our status back against your own renewal id? |
| `event` | StatusUpdate | string, one of `reminded`, `replied`, `quote_viewed`, `insurer_chosen`, `payment_pending`, `paid`, `issued`, `opted_out`, `opted_in`, `needs_person`, `closed`, required | Which of these events do you want, and do you have names of your own for them? |
| `occurred_at` | StatusUpdate | datetime, required | Do you take times with an offset, or only in India time without one? |
| `channel` | StatusUpdate | string, one of `whatsapp`, required | Do you record the channel of each step, and with which value for this chat? |
| `detail` | StatusUpdate | free object, optional | Which details do you want with each event (reason, insurer code, premium)? |
| `idempotency_key` | StatusUpdate | string, required | Do you de-duplicate on a key we send, and for how long do you remember keys? |
| `renewal_id` | RenewedPolicy | string, required | Will you take the renewed policy against your own renewal id? |
| `idempotency_key` | RenewedPolicy | string, required | Do you de-duplicate renewed policies on the same key as statuses? |
| `previous_policy_number` | RenewedPolicy | string, required | Do you link the new policy to the expiring one by policy number? |
| `dealer_code` | RenewedPolicy | string, required | Is the dealer code on the renewed policy what keeps the dealer's credit? |
| `qualified_person` | RenewedPolicy | object, required | Do you need the responsible person back on the renewed policy, or do you already hold it? |
| `qualified_person.person_id` | RenewedPolicy | string, required | Do you take the person's registration id in the same format you send? |
| `qualified_person.name` | RenewedPolicy | string, required | Do you take the person's name as printed on the policy? |
| `qualified_person.role` | RenewedPolicy | string, one of `POSP`, `BQP`, required | Do you take the role as POSP or BQP? |
| `new_policy` | RenewedPolicy | object, required | When v2.0 issues the policy itself, do you still want this record from us at all? |
| `new_policy.policy_number` | RenewedPolicy | string, required | Which policy number shape do your insurers issue? |
| `new_policy.insurer_code` | RenewedPolicy | string, required | Is the insurer code the same list as on the renewal due? |
| `new_policy.cover_type` | RenewedPolicy | string, one of `comprehensive`, `own_damage`, `third_party`, required | Is the cover type the same list as on the renewal due? |
| `new_policy.start_date` | RenewedPolicy | date, required | Is the new start date the day after the old expiry, always? |
| `new_policy.end_date` | RenewedPolicy | date, required | Is the end date the last day of cover (inclusive)? |
| `new_policy.idv` | RenewedPolicy | money, whole rupees, not negative, required | Do you take the new insured value in whole rupees? |
| `new_policy.ncb_percent` | RenewedPolicy | integer, 0 to 100, required | Do you take the new bonus as a whole percent? |
| `new_policy.addons` | RenewedPolicy | string[], optional | Do you take add-ons as the same codes as on the renewal due? |
| `new_policy.premium` | RenewedPolicy | object, required | Do you take the premium line by line, or only the total? |
| `new_policy.premium.own_damage` | RenewedPolicy | money, whole rupees, not negative, required | Do you take the own-damage line in whole rupees? |
| `new_policy.premium.ncb_discount` | RenewedPolicy | money, whole rupees, not negative, required | Do you take the bonus discount as a positive amount or a negative line? |
| `new_policy.premium.addons` | RenewedPolicy | money, whole rupees, not negative, required | Do you take add-on premiums as one line? |
| `new_policy.premium.third_party` | RenewedPolicy | money, whole rupees, not negative, required | Do you take the third-party line in whole rupees? |
| `new_policy.premium.net` | RenewedPolicy | money, whole rupees, not negative, required | Do you take the net premium, or work it out yourselves? |
| `new_policy.premium.gst` | RenewedPolicy | money, whole rupees, not negative, required | Do you take GST as its own line, in whole rupees? |
| `new_policy.premium.total` | RenewedPolicy | money, whole rupees, not negative, required | Do you take the total, and must it equal the payment amount? |
| `payment` | RenewedPolicy | object, required | When v2.0 runs the payment, do you still want the payment block from us? |
| `payment.provider_ref` | RenewedPolicy | string, required | Which payment reference do you reconcile on? |
| `payment.amount` | RenewedPolicy | money, whole rupees, not negative, required | Do you take the amount in whole rupees, or in paise? |
| `payment.paid_at` | RenewedPolicy | datetime, required | Do you take the payment time with an offset? |
| `payment.method` | RenewedPolicy | string, required | Which payment method values do you use? |
| `documents` | RenewedPolicy | object, optional | Do you want a link to the policy document, or the document itself? |
| `documents.policy_pdf_url` | RenewedPolicy | string, optional | May a signed, expiring link be stored on your side, and for how long is it read? |
| `documents.url_expires_at` | RenewedPolicy | datetime, optional | Do you need the link's expiry time? |
| `journey` | RenewedPolicy | object, required | Do you want the journey times at all, or only the statuses? |
| `journey.first_reminder_at` | RenewedPolicy | datetime, optional | Do you want the time of the first reminder? |
| `journey.first_reply_at` | RenewedPolicy | datetime, optional | Do you want the time of the owner's first reply? |
| `journey.issued_at` | RenewedPolicy | datetime, required | Is the issue time ours to send, or yours to tell us? |
| `journey.tat_seconds` | RenewedPolicy | integer, optional | Do you measure turnaround in seconds, and from which moment? |
| `journey.engaged_tat_seconds` | RenewedPolicy | integer, optional | Do you want the turnaround from the owner's first reply as well? |
| `journey.assisted_by_person` | RenewedPolicy | boolean, required | Do you track whether a person from operations took part? |
| `accepted` | Ack | boolean, required | Does every answer of yours say plainly whether the push was stored? |
| `v2_reference` | Ack | string, optional | Do you give back a reference of your own for each stored push? |
| `received_at` | Ack | datetime, optional | Do you give back when you stored it, with an offset? |
| `code` | Ack | string, one of `DUPLICATE`, `VALIDATION`, `UNKNOWN_RENEWAL`, optional | Which refusal codes do you use, and is a repeated key answered as a duplicate rather than an error? |
| `message` | Ack | string, optional | Are your refusal messages free of personal data, so we may log them? |

## 10. How the product would use the two proposed calls (built, off by default)

**Proposed, not in this demo.** The product now has three clients for the two proposed calls, behind the interfaces the demo already uses for its own stand-ins. They are off by default and have been run only against a local stub of v2.0 on `127.0.0.1` (ports 4650 to 4699) and against recorded synthetic answers. No real system has been called. Every price in the stub and in the samples is a made-up placeholder.

| Client | Stands in for | What it promises |
|---|---|---|
| `app/v2/pricing_client.py` | the sample rate card | Every price carries its source (`v2.0`), when v2.0 priced it (`price_as_of`) and how long it holds (`price_valid_until`). |
| `app/v2/payment_link_client.py` | the simulated payment page | The link is v2.0's, for the amount of the stored payment, with a short expiry. One idempotency key per payment, so asking again never makes a second payment. |
| `app/v2/issuance_client.py` | the simulated issuance | A policy is recorded only on v2.0's confirmation, with v2.0's policy number and document. None is made up. |

### The rule that holds everything together

Whoever priced a quote takes the payment and issues the policy. A price from v2.0 is paid on v2.0's link and issued by v2.0. A price from the sample rate card (the demo, or the fallback below) is paid on the simulated page and issued by the simulator, as today. A v2.0 price never gets a simulated link.

### What we would check in each answer

An answer that fails any check is refused **as a whole**: no part of it is used. The refusal is audited as `v2_response_refused` with the call, the reason and the names of the fields at fault, never their values.

`get_renewal_quotes`, the answer:

```
{renewal_id, priced_at, quotes: [{v2_quote_ref, insurer_code, cover_type, idv, addons, ncb_percent, premium{...}, valid_until}], unanswered: [insurer_code]}
```

* `renewal_id` is the one asked for; `priced_at` is a time with an offset, not later than now and not more than 24 hours ago (a placeholder).
* Each quote: an insurer on the panel, quoted once; a reference used once; the cover type and the add-ons that were asked for; one insured value and one bonus for the whole set (like for like); a bonus from 0 to 100.
* The insured value is no higher than the car's value on record (its ex-showroom price, or else last year's insured value).
* `premium` has the seven lines of `new_policy.premium`, each a whole rupee (a number, not text). The bonus `ncb_discount` is a positive amount taken off, as everywhere in this contract (a negative line is refused): `net = own_damage - ncb_discount + addons + third_party` and `total` is `net` plus `gst`. The total is no higher than the insured value, and every quote carries GST.
* The lines fit the cover: comprehensive has own damage and third party; own damage has no third-party line; third party has no own damage, bonus or add-ons.
* `valid_until` has an offset and is still to come. The set is marked with its earliest `valid_until` (`v2_valid_until`), so the store can hold it no longer than that.
* `unanswered` names panel insurers that are not also quoted, and every panel insurer is either quoted or named there. We tell the owner they did not answer instead of guessing.

`request_issuance`, the answer:

```
{renewal_id, idempotency_key, payment_url, payment_ref, amount, expires_at}
```

* The same `renewal_id` and `idempotency_key` that were sent. The key is `<renewal_id>-payment-<n>`, one per payment.
* `amount` is the amount of the stored payment, which came from the confirmed quote and never from the owner.
* `expires_at` has an offset, is still to come and is no more than `RENEWALS_V2_LINK_MAX_MINUTES` away (30 minutes by default, a placeholder; the setting cannot go above 60).
* `payment_url` is a web address on v2.0's own host, with no user name or password in it. Asking again with the same key must give the same `payment_ref`.

The result of a payment, sent by v2.0 as a signed event, or read back with `get_issuance_result(renewal_id, payment_ref)`:

```
{event_id, renewal_id, idempotency_key, payment_ref, status: "pending" | "paid" | "failed", amount, insurer_code, policy_number, policy_pdf_url, occurred_at}
```

* It must belong to a payment made on v2.0's link: a payment priced by v2.0, with its link on record, and the same renewal, key, reference, amount and insurer. A signed event that does not is refused (`does_not_match`) and audited before it can change the payment. A v2.0 event is never accepted for a price from the sample rate card.
* When a poll says `failed` for a payment that is paid here, nothing is recorded and the disagreement is audited as `v2_status_disagrees` for a person to check.
* `policy_number` and `policy_pdf_url` come together, only with `paid`, and the document is on v2.0's host.
* `paid` with a policy number is the only thing that confirms issuance. `paid` without one means the money is taken and the policy is not issued yet: nothing is recorded. Once the engine uses this client, that is a payment it cannot finish, so a person is brought in, as today.
* The signed event is signed like a webhook delivery of renewals due: `X-V2-Timestamp` is an ISO date-time with an offset and `X-V2-Signature` is `sha256=` followed by the hex HMAC-SHA256 of `<timestamp>.<raw body>`, with the same shared secret. It is refused when it is more than five minutes old or ahead.

### When v2.0 cannot be reached

* **Prices:** the product falls back to the sample rate card, as today, and labels every price as the sample rate card. It never says the prices came from v2.0, and it gives them no `price_as_of`. The fallback is audited as `v2_unavailable`.
* **Payment link:** for a v2.0 price there is no link and no simulated page in its place. The call fails with `v2_unavailable` audited.
* **Issuance:** nothing is recorded. The reason given is that v2.0 could not be reached, and the payment stands.

### How it travels

The proposed calls travel on the transport of section 8: `ProposedCallsHttpTransport` is the `HttpTransport` of `app/v2/client.py` with one more method, `call`, which posts to `<base>/v2/<call>`. It has the same address check (plain http on loopback, never the demo's port), the same bearer token and timeout, and the same errors: `TransientError` or `V2Unavailable` means v2.0 was not reached, and any other `PermanentError` means it refused. The proposed calls are tried once, not retried: a price falls back, a link or a policy waits for a person.

### Wiring into the product: what is still needed

The selection is made by `RENEWALS_PRICE_SOURCE`, and only `demo` starts today. The clients are built, but the engine still says things that are true only of the demo: "sample prices" on the cards, "no real money moves" on the pay link, an expiry taken from the price hold rather than from v2.0's link, and the sample PDF. So `app/config.py:check_startable` refuses to start with any other value, instead of quietly running the demo. These are the hooks, each in a file this work does not own:

| File and place | Change |
|---|---|
| `app/payments/__init__.py:get_provider` | **Done.** Returns `V2PaymentLinkClient()` when `RENEWALS_PRICE_SOURCE` is `v2`, else the simulator as before. |
| `app/config.py:check_startable` | **Done.** Refuses to start for any value other than `demo`. Remove it once the hooks below are made. |
| `app/quotes/store.py:current_quote_set`, the `pricing.price_renewal(...)` line | Call `app.v2.pricing_client.get_pricer().price_renewal(record, cover_type=cover, addons=wanted, today=clock.today(), conn=conn)`, then `if getattr(priced, "v2_valid_until", None): valid_until = min(valid_until, clock.parse(priced.v2_valid_until))`. `app/v2/transport_stub.py:store_quote_set` does exactly this. |
| `app/engine/handlers.py:confirm_pay`, both `get_provider().create_link(payment["id"])` calls | Pass `conn=conn`, since the new payment row is not committed yet; `app/payments/provider.py:SimulatedProvider.create_link` must then accept `conn` and ignore it. Catch `V2Unavailable` and `V2ResponseRefused`: tell the owner the link is not available now and bring in a person. Show the expiry from `app.v2.payment_link_client.link_details(conn, payment["id"])["expires_at"]`, not `payment["link_expires_at"]`. |
| `app/engine/conversation.py:_on_paid` and `_issue_held_policy`, the `issue_policy(conn, payment["id"])` calls | Call `app.v2.issuance_client.get_issuer().issue_policy(conn, payment["id"])`. Its `PolicyRefused` already brings in a person, and the payment stands. |
| `app/engine/conversation.py:_announce_issue` | For `issued_by: v2.0`, send v2.0's `policy_pdf_url` rather than the sample PDF, and send only the `issued` status (no `push_renewed_policy`, as the table at the top of this part says). |
| `app/api/pay.py:process_callback` | Pass `conn=conn` to `verify_callback`. Optionally call `V2IssuanceClient().record_confirmation(conn, headers, raw_body)` in the same transaction, so issuance needs no poll. |
| The cards, templates and console labels | Read `price_source` and `issued_by`, so a v2.0 price is never called a sample price and a sample price is never called v2.0's. |
| `app/audit.py:OTHER_ACTIONS` | Add `v2_response_refused`, `v2_unavailable`, `v2_payment_link_received`, `v2_issuance_confirmed`, `v2_status_disagrees`. |

### Settings, by name only

| Variable | Meaning |
|---|---|
| `RENEWALS_PRICE_SOURCE` | `demo` (the default: sample rate card, simulated payment and issuance). Any other value, `v2` included, makes the product refuse to start until the engine hooks below are made. |
| `RENEWALS_V2_BASE_URL` | Where v2.0 is, shared with the three demo calls. In this build only a plain http loopback address (the local stub) is accepted. |
| `RENEWALS_V2_API_TOKEN` | Sent as a bearer token when set. Never logged. |
| `RENEWALS_V2_TIMEOUT_SECONDS` | Per call; 10 by default, as for the three demo calls. |
| `RENEWALS_V2_LINK_MAX_MINUTES` | The longest link expiry we accept: from 1 to 60 minutes, 30 by default (a placeholder). |
| `RENEWALS_V2_WEBHOOK_SECRET` | The shared secret v2.0 signs its deliveries with, result events included. Without it no v2.0 event is trusted. |

### Open items for the broker's technology team

Each of these is an assumption the clients make today. Each one needs a yes, a no or a correction from v2.0's team.

1. **Do the two calls exist,** or does the pilot start with the deep link? The clients assume calls, over HTTPS with JSON.
2. **The sign of the bonus line.** Decided for this build with the rest of the contract (section 9): `premium.ncb_discount` is a positive amount taken off and `net = own_damage - ncb_discount + addons + third_party`; a negative line is refused. Does v2.0 send it this way in its quotes too?
3. **Fields we added to the quote answer:** `priced_at` (when v2.0 priced it), `cover_type` and `ncb_percent` on each quote. Without `ncb_percent` we would use our own bonus rule, which v2.0 may not agree with.
4. **One insured value per set.** We refuse a set whose quotes have different insured values, because the comparison is like for like. Does v2.0 ever price insurers at different values for one request?
5. **Per add-on prices.** The proposal gives one `addons` line. The "remove an add-on" explanation needs the price of each add-on. Can v2.0 send them?
6. **How long a price holds** (`valid_until`). A set is to be held no longer than its earliest `valid_until`; the product's own hold is 168 hours by default.
7. **Fields we added to the link answer:** `amount`, and the `renewal_id` and `idempotency_key` sent back. We check the amount against the stored payment.
8. **How short a link is.** We accept up to 30 minutes by default (a placeholder). What does v2.0 use?
9. **Asking again after a link expires.** We assume the same key gives the same `payment_ref` with a fresh link and expiry. Or does it need a new key?
10. **The link's host.** We assume the payment link and the policy document are on the same host as the calls. If not, which hosts are allowed?
11. **The idempotency key.** We send `<renewal_id>-payment-<n>`, where `n` is our payment number, and read the payment back from it in v2.0's result. Does v2.0 accept a key in this form, keep it for how long, and send it back unchanged in every result?
12. **Callback or poll, or both.** We assume a third call, `get_issuance_result(renewal_id, payment_ref)`, for polling, and a signed callback in the shape above.
13. **Signing the callback.** We assume the same scheme and the same shared secret as the webhook delivery of renewals due (HMAC-SHA256 over the timestamp and the body, refused after five minutes). Should the result events have a secret of their own? What does v2.0 use?
14. **Paid but not issued.** We assume v2.0 can report `paid` without a policy number while issuance is still running. How long can that last, and is there a status for "issuance failed after payment"?
15. **The policy number format** that v2.0 issues, and whether the document link expires.
16. **Errors.** We assume a refusal has a non-200 status with `{"error": {"code", "message"}}`, and that any server error (5xx) means "not reached".
17. **Authentication** for our calls (we assume a bearer token), and the allowed addresses on both sides.
18. **How a set must hang together.** We refuse a set where the bonus differs between insurers, where a panel insurer is neither quoted nor named as unanswered, where a price is more than 24 hours old (a placeholder), where a total is higher than the insured value, where the insured value is higher than the car's value on record, or where a quote has no GST or lacks the lines its cover needs. Does v2.0 agree with each rule? Which panel does v2.0 quote from?
19. **A failed result after a payment.** When a poll says `failed` for a payment that a signed `paid` event already settled here, we record nothing and audit a disagreement. Can that happen (a refund, a reversed payment), and what should follow?
20. **What the owner sees when v2.0 is down.** Today the product falls back to the labelled sample rate card. With real owners, showing sample prices may be wrong; the alternative is no prices and a person following up. This is a decision for the broker as well as for v2.0's team.
