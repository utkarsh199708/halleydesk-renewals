# Going live on WhatsApp: what the pilot needs

This note is for the technology team on both sides. The demo uses a simulated channel. In the pilot the same engine talks to WhatsApp through the WhatsApp Business Cloud API, called directly with no BSP (ADR `docs/adr/whatsapp-route.md`). The first build mapped nothing to that API (decision D-16). Since RR-18 the adapter exists, `app/channel/whatsapp_cloud.py`, behind the same channel interface. It is used only when `RENEWALS_CHANNEL=whatsapp_cloud` is set; with that unset the demo runs on the simulator exactly as before. **It has been run only against a local mock of the service** (`app/channel/mock_cloud_server.py`) and recorded synthetic webhook payloads: no real account, number, send or spend. Sections 10 to 12 say how it is configured, how to dry-run it and what is still open.

**How to read this note.** Everything below about how Meta's service behaves is written from memory of its documentation and is marked **to confirm**. Nobody has checked it against the current documentation yet. Do that before any date is promised.

## 1. Why the swap is small

The engine sends and receives only through the channel interface (`app/channel/`, `Channel.send`). It does not import the simulator. A real channel is one more class with the same `send` method, returned by `get_channel()`. The engine, the cards, the templates and the tests do not change.

What the simulator already enforces, so the demo promises nothing the real channel cannot do:

| Rule | In the simulator | Real service |
|---|---|---|
| At most 3 reply buttons per message | refused | to confirm |
| Button title up to 20 characters | refused | to confirm |
| List of at most 10 rows | refused | to confirm |
| List row title up to 24 characters | refused | to confirm |
| Body text up to 1,024 characters | refused | to confirm |
| A `session` message only inside the 24-hour window | refused | to confirm |
| Outside the window, only an approved template | refused | to confirm |

Messages that break a limit raise `ChannelLimitError`. A session message outside the window raises `ChannelRefused`. In both cases nothing is stored and nothing is sent.

## 2. What the pilot needs from the broker

1. A WhatsApp Business account for the broker, with a verified business and a display name. To confirm: what Meta asks for, and how long business verification takes.
2. A phone number for Ria that is not already used on another WhatsApp account. To confirm: the rules for moving a number.
3. An access token for the Cloud API, kept in an environment variable on the server and never in a file or a log. To confirm: token type and how it is renewed.
4. A public HTTPS address for the webhook, with a valid certificate. The demo runs on 127.0.0.1 and has none.
5. The eight templates in section 5, submitted for approval in the language or languages the owners use.
6. A record of each owner's consent. The demo already requires the flag, the date and the source before any reminder (PRD 4.2); the pilot must show the same record to Meta if asked. To confirm: Meta's current opt-in requirements for business-started messages.

## 3. The webhook

Meta sends two kinds of request to one address. The route for them is `app/api/whatsapp.py` (RR-136).

**Verification (GET).** When the webhook is set up, Meta sends a GET with a mode, a challenge and a verify token. The route checks that the token equals the one we chose and returns the challenge as plain text, otherwise refuses. To confirm: parameter names and the exact reply.

**Messages and status (POST).**

- Check the signature before reading the body. Meta signs the raw body with the app secret and sends the result in a header. The route recomputes it over the raw bytes and compares in constant time (`hmac.compare_digest`), the same way the payment event is checked (R-3). A request that does not verify gets a refusal and is audited. To confirm: header name, algorithm, and prefix.
- Answer quickly with a success status, then do the work. Meta retries when it gets no answer. To confirm: the retry schedule.
- Be safe to repeat. A message can be delivered more than once, so the route keeps the message id Meta gives and ignores one it has seen.
- Status updates (sent, delivered, read, failed) update the `status` column of the stored message; they are not owner messages and never reach the engine as one.

**What RR-18 built, and what is still missing.** The logic is in `app/channel/whatsapp_cloud.py`; the HTTP route that calls it is `app/api/whatsapp.py` (RR-136; `/webhooks/whatsapp` is open to the access-code gate, nothing else under it is):

- `verify_subscription(query)` answers the GET: the challenge when `hub.verify_token` equals `RENEWALS_WA_VERIFY_TOKEN` (constant-time compare), otherwise None, which the route turns into a 403.
- `process_webhook(conn, headers, raw_body)` handles the POST. It checks `X-Hub-Signature-256` (`sha256=` and the hex HMAC-SHA256 of the raw bytes under `RENEWALS_WA_APP_SECRET`) with `hmac.compare_digest` before it parses anything. A body that does not verify raises `WebhookRejected` and stores nothing; with no app secret set, every delivery is rejected. Then, in one transaction:
  - an owner message whose id was seen before is counted as a repeat and dropped;
  - a new one is mapped to `InboundMessage` (text, button tap, list tap, or a quick-reply tap on a template) and returned for the route to hand to `handle_inbound`; any other type (image, voice, location) comes back as `unsupported_type`, for the one fixed reply of section 4;
  - a status updates the stored message without ever going backwards (read is never overwritten by a late delivered), and records `pricing.category`, `pricing.pricing_model`, `pricing.type` and `billable`;
  - template status (APPROVED, PAUSED, ...), template quality (GREEN, YELLOW, RED) and the number's quality and messaging limit are recorded; `quality_status(conn)` returns them with plain warnings for the console.
- The route answers 403 on `WebhookRejected` and writes a `whatsapp_webhook_rejected` audit row (reason and body size, never the body). A body that is signed but of an unexpected shape (a list where an object belongs, a string where a list belongs, an object where text belongs) is counted as ignored, never a 500, so Meta does not keep redelivering it. Only JSON text is ever written for an id, a status, a price field or an error title, and a `msg:<id>` callback must be plain ASCII digits. A number from outside (the callback id, an error code) is used only when it is a whole number from 0 to 2**63 - 1; anything else is treated as absent, so it can never overflow the database. `tests/test_rr18_gate_fixes.py` replaces every field of every recorded payload in turn with an object, a list, odd text and other types, and checks that nothing raises.
- **Owner messages are handled at most once.** `process_webhook` commits the message id as seen before the route runs `handle_inbound`. If the route answers 200 first and `handle_inbound` then fails, Meta's redelivery is dropped as a repeat and the owner's message is lost. The route runs `handle_inbound` before answering (inside Meta's timeout, to confirm). If it fails, the route removes the unhandled ids from the seen list and answers 500, so Meta's redelivery is handled. A type we do not read (`unsupported_type`) is not yet answered with the fixed reply of section 4.

## 4. How each message kind maps to the Cloud API

All fields and limits in this table are **to confirm**.

| Our kind | What the owner sees | Cloud API message type |
|---|---|---|
| `text` | Plain text | `text` |
| `buttons` | Text with up to 3 reply buttons; each has our button id and title | `interactive` of type `button` |
| `list` | Text, a button that opens a list, up to 10 rows with our row ids | `interactive` of type `list` |
| `link_button` | Text with one button that opens an address (the pay link) | `interactive` of type `cta_url`, or a template with a URL button |
| `document` | The policy PDF with a file name | `document`, by a link to the signed address or an uploaded media id |
| `template` | One of the eight templates, filled in | `template`, with the template name, language and parameters |

Inbound mapping:

| What arrives | Our `InboundMessage` |
|---|---|
| Typed text | `kind` `text`, `text` is what was typed, no id |
| A reply-button tap | `kind` `button`, `id` is the button id we sent, `text` is its title |
| A list-row tap | `kind` `list`, `id` is the row id we sent, `text` is its title |

Typed words are never turned into a tap, here or anywhere else (FR-35). Any other type of message (image, voice note, location) gets one fixed reply saying only text and taps are understood. To confirm: how those types arrive.

The signed pay and document links are ordinary addresses on our host; they need `RENEWALS_PUBLIC_BASE_URL` set to the public address.

## 5. The eight templates to submit

Each is stored in `app/channel/templates.py`. The wording there is the demo wording. For approval the variable parts become numbered parameters, and the category is chosen at submission. **To confirm for every template:** the category Meta will assign (utility or marketing), the price, whether buttons and a document header are allowed together, the character limits of each part, and the review time.

| Template | Sent when | Parameters | Buttons |
|---|---|---|---|
| `renewal_first` | 30 days before the end date | first name, vehicle with masked registration, end date, days left, dealer name | View policy details, Remind me later, Not my car |
| `renewal_followup` | 15 days before | first name, vehicle, end date, days left | the same three |
| `renewal_last_week` | 7 days and 1 day before | first name, vehicle, end date, days left, days to keep the No Claim Bonus | the same three |
| `renewal_lapsed` | 3 days after the end date | first name, vehicle, end date, No Claim Bonus percent, days | the same three |
| `payment_received` | the payment provider confirms payment | amount, provider reference | none |
| `policy_issued` | the policy is issued | insurer, policy number, start and end date, dealer name, policy document | Report a claim |
| `payment_failed` | the payment provider reports a failure | none | a link button to the same pay link |
| `person_followup` | a person replies from the console and the window is closed | first name, partner name, vehicle | none |

Points to settle with the broker:

- The four reminders are business-started messages and the first contact after a long silence. Whether Meta treats them as marketing, and what that costs per message, decides the cost per renewal. Since RR-94 the default wording is a plain notice about the owner's own policy, written to qualify as **utility** (list rate about ₹0.115 against ₹0.8631 for marketing, India, from 1 Oct 2026, before BSP mark-up). The intended category and rate of every template are data in `TEMPLATE_META` in `app/channel/templates.py`; the promotional wording stays behind `RENEWALS_REMINDER_STYLE=marketing`. Submit the utility wording first; Meta decides the category. **To confirm.**
- The demo wording says "(Demo: simulated payment.)" and "standing in for the v2.0 platform". Those lines are for the demo and come out of the pilot templates.
- The `person_followup` template deliberately does not carry the person's own words. When the window is closed the person's text is not sent; the console says so (PRD 4.3).
- Hindi and Hinglish: whether a template is approved per language and how the language is chosen per owner. **To confirm.**

## 6. The 24-hour window

In the demo, `renewals.window_expires_at` is set to 24 hours after the owner's last message, and a `session` message is refused when it is unset or in the past. A `template` message is always accepted.

To confirm against Meta's current documentation before the pilot:

- that the window is 24 hours from the owner's last message and what restarts it;
- whether a tap counts as a message that restarts it;
- what happens to a session message sent a moment after the window closes (the real service answers with an error; the pilot channel turns that error into `ChannelRefused`);
- whether the receipt and policy messages, which go out as templates, are priced differently from a session message.

The rule that a confirmed payment is never undone by a refused message (R-13) holds for the real channel too: the payment and the policy are saved first, each message is sent afterwards, and a refusal is audited and shown.

How the RR-18 adapter keeps the window: it uses the simulator's rule on `renewals.window_expires_at` unchanged, and also closes the window 24 hours after the owner's last message as Meta timed it (the `timestamp` of the inbound webhook), whichever comes first. A webhook that arrives late therefore never makes the window look longer than Meta's. Outside the window only a template goes out; error 131047 from the service (to confirm) is turned into the same `ChannelRefused` and stores nothing.

## 7. Opt-out and consent

- STOP, and the other words in PRD 4.8, are matched in our code before the assistant. The pilot channel does not rely on any opt-out feature of the service.
- Meta may also let an owner block the number. A block shows up as failed sends. **To confirm:** how it is reported, and that the channel then marks the owner as opted out. In the RR-18 adapter a failed status with error 131050 (to confirm) puts the number on its own stop list (`wa_cloud_suppressed`), and from then on nothing at all is sent to it, not even the fixed opt-out lines. Owners who opt out through us are refused by the adapter too, apart from the exceptions in PRD 4.8 (the fixed opt-out lines and the receipt and policy of a confirmed payment), which the engine already checks for count and timing. Pushing a Meta-reported opt-out into `renewals.opted_out_at` needs an engine hook (see section 12).
- Opting back in by replying START is matched in our code too (PRD 4.8): it clears the opt-out, writes the consent record anew and is audited. A message that is unclear about stopping gets a confirm card, which is a list message with two rows.

## 8. Data and privacy

- With the real channel, owner phone numbers and message text pass through Meta's servers. The broker's sign-off is needed (PRD section 18).
- Logs carry renewal ids and counts, not message text or phone numbers (PRD 11.8). The pilot channel keeps to that.

## 9. Work list for the pilot

1. A channel class with `send`, using the mapping in section 4. **Done in RR-18** (`WhatsAppCloudChannel`), against the mock only.
2. The webhook logic (verification, signature check, repeat protection, mapping to `InboundMessage`). **Done in RR-18** (`verify_subscription`, `process_webhook`). The HTTP route that calls it is **built** (RR-136).
3. Template submission and a table of approved names, languages and parameter order. **Done in RR-18** (`TEMPLATE_SPECS`, `build_template_submission`, `submit_template`), English only.
4. A switch that chooses the simulator or the real channel in `get_channel()`. **Done in RR-18** (`RENEWALS_CHANNEL`; unset means the simulator).
5. A sandbox run with a test number before any owner is contacted. **Not done**: it needs the customer's account.
6. Walk through every **to confirm** above, and the open items in section 12, with the current documentation, and update this note.

## 10. Settings for the Cloud API channel

Every setting is an environment variable, read when a call needs it (never at import). The adapter never logs, stores or prints a value; an error names the variable only. Nothing here is set in the repository.

| Variable | What it holds |
|---|---|
| `RENEWALS_CHANNEL` | `whatsapp_cloud` to use the adapter. Unset or `simulator` means the simulator (the demo default). Anything else is refused. |
| `RENEWALS_WA_ACCESS_TOKEN` | The Cloud API access token (secret). |
| `RENEWALS_WA_APP_SECRET` | The app secret that signs webhooks (secret). With it unset every webhook is rejected. |
| `RENEWALS_WA_VERIFY_TOKEN` | The verify token we choose for the GET subscription check (secret). |
| `RENEWALS_WA_PHONE_NUMBER_ID` | The id of the business phone number that sends. |
| `RENEWALS_WA_BUSINESS_ACCOUNT_ID` | The business account id; needed only to submit templates. |
| `RENEWALS_WA_API_BASE` | The service's base address. No default: it must be set, and must be https (plain http only on 127.0.0.1, for the mock). |
| `RENEWALS_WA_API_VERSION` | The API version in the path, for example `vNN.0`. No default: version-dependent, to confirm. |
| `RENEWALS_WA_TIMEOUT_SECONDS` | How long one call may take; default 10. |
| `RENEWALS_WA_TEMPLATE_LANGUAGE` | The template language code; default `en`. |
| `RENEWALS_PUBLIC_BASE_URL` | Already in use. The public https address; the pay-link button of `payment_failed` is approved with it, so a pay link on any other address is refused. |

How a send goes:

1. The size limits (section 1), the owner's number (international form), the stop list and the opt-out, and then the window. A synthetic demo number (country code 91 followed by a 0, which no real Indian mobile has; the seed range is +9100000001NN) is refused unless `RENEWALS_WA_API_BASE` is on 127.0.0.1, so demo owners can only ever reach the local mock. A session message is mapped as in section 4; a template must match its approved wording word for word (`TEMPLATE_SPECS`), and its variable parts become the parameters, so the owner gets exactly what the console shows. A template recorded as PENDING, REJECTED, PAUSED or DISABLED is not sent.
2. The message is stored with status `sending`, and its id goes with the request as `biz_opaque_callback_data` (`msg:<id>`).
3. **One request, never repeated.** A clear answer with a message id: stored as `sent`. A refusal (4xx: window closed, rate limit, token refused, template refused): the stored row is removed and `ChannelRefused` is raised, so the engine audits `send_refused`. Nothing reached the service (connection refused): the same. **The outcome is unknown** (a timeout after the request went, a 5xx, a dropped connection, an answer with no id): the message is kept with status `unknown` and is not sent again. A later status webhook carrying `msg:<id>` settles it. Sending again by hand is a person's decision.

Templates found to differ: `payment_received` and `policy_issued` still carry the demo lines "(Demo: simulated payment.)" and "(Demo: issued by the simulator ...)". Those do not match the pilot wording, so on the Cloud channel these two are **refused rather than sent**, until `app/channel/templates.py` drops the demo lines outside the demo (section 12). The marketing wording (`RENEWALS_REMINDER_STYLE=marketing`) is not mapped either and is refused the same way.

## 11. A dry run against the local mock

Nothing leaves the machine. The mock binds 127.0.0.1 on a port in 4650-4699 and accepts any token.

1. `python -m app.channel.mock_cloud_server --port 4650` prints each request's path and message type (never a token).
2. In another shell, start the app on a test port (never 4300) with a temporary database and `RENEWALS_CHANNEL=whatsapp_cloud`, `RENEWALS_WA_API_BASE=http://127.0.0.1:4650`, `RENEWALS_WA_API_VERSION=vTEST`, `RENEWALS_WA_PHONE_NUMBER_ID=000000000000001`, and `RENEWALS_WA_ACCESS_TOKEN` set to any placeholder.
3. Send a reminder from the console: the mock shows `type=template`. Messages inside the window show `type=interactive` or `type=text`.
4. Reset the demo whenever you like: rows that point at a message or a renewal are removed with it.

**Seeding never uses the Cloud channel.** On an empty database `run.py` builds the demo, and the seeder drives the real engine for the cast. While it runs, `get_channel()` is pinned to the simulator (`app.channel.simulator_only()`, used by `app/seed.py` in `reset()` and `seed_if_empty()`), so the mock sees no request from seeding or from a demo reset, whatever `RENEWALS_CHANNEL` says. On top of that, the adapter refuses synthetic numbers unless the base address is on 127.0.0.1. **Never start the app with a real token and base address on a database holding the demo data.** The seed owners are synthetic, and the pilot must import real renewals into its own database.

The automated version of this is `tests/test_rr18_cloud_send.py` and `tests/test_rr18_cloud_webhook.py`, with the recorded synthetic payloads in `tests/fixtures/whatsapp_cloud/`.

## 12. Open items

Everything below depends on the API version or on the customer's account, and must be checked against Meta's current documentation before the pilot.

- **Version and address**: the version in the path and the base address (both deliberately without a default).
- **Send body**: `recipient_type`, `preview_url`, the `cta_url` interactive shape, whether one list section needs a title, the list button limit (taken as 20), and `biz_opaque_callback_data` (its name, its length limit, and that it comes back on every status).
- **Template send**: the component shapes (`header` document parameter, `body` text parameters, `button` with `sub_type` `quick_reply` or `url`, `index` as text), and the rules on parameters (no new lines, no two side by side, not at the start or end of the body).
- **Template submission**: the field names, the category values (`UTILITY`, `MARKETING`), the sample handle a DOCUMENT header needs (an upload first), and the URL button's example. One language (`en`) only: Hindi and Hinglish need their own submissions and a rule for choosing per owner.
- **Error codes**: 131047 (window closed), 131050 (owner stopped messages), 130429, 131048, 131056, 80007 and 4 (rate limits), 190 (token), 132xxx (template); and which 4xx answers really mean nothing was sent.
- **Status webhook**: `pricing.billable`, `pricing.pricing_model` (`PMP`), `pricing.category`, `pricing.type`; older versions carried `conversation` instead, which the adapter does not read.
- **Quality webhooks**: the field names `message_template_status_update` (`event`, `reason`), `message_template_quality_update` (`new_quality_score`) and `phone_number_quality_update` (`event`, `current_limit`), and their values.
- **Inbound**: the `button` type for a quick-reply tap on a template (`payload`, `text`), and the `timestamp` being Unix seconds.
- **Owner messages are handled at most once** (section 3): the webhook route has to run `handle_inbound` before it answers, or queue the events durably.
- **Hooks made here outside the adapter's own files** (RR-18 gate): `app/seed.py` wraps `reset()` and `seed_if_empty()` in `simulator_only()` (an import and two lines).
- **Hooks needed elsewhere** (not built here, the files belong to other branches):
  - `app/engine/`: send outside the database transaction (today the channel's one request runs while the transaction holds the write lock, for at most the timeout), and turn a Meta-reported opt-out into `renewals.opted_out_at` through `conversation.opt_out`;
  - `app/channel/templates.py`: leave out the demo lines when the channel is not the simulator;
  - `app/storage/` (Postgres): the `wa_cloud_*` tables, created today on first use in SQLite, with their `ON DELETE CASCADE` to `messages` and `renewals` (any retention job that deletes those takes the adapter's rows with them);
  - the console: show `status = unknown` messages and `quality_status()` warnings.

Nothing here uses any chat app's logo, colours or artwork. The demo phone page is a plain, generic chat look.
