# Going live on WhatsApp: what the pilot needs

This note is for the technology team on both sides. The demo uses a simulated channel. RR-18 adds a direct WhatsApp Business Cloud API adapter and webhook behind the existing channel interface. Cloud mode is opt-in through environment settings; no BSP is used and the demo remains simulated by default.

**How to read this note.** The adapter maps the message and webhook shapes described below. Details marked **to confirm** still need verification against the broker's approved templates and the current Meta configuration before a live pilot.

## 1. Why the swap is small

The engine sends through the channel interface (`app/channel/`, `Channel.send`). `get_channel()` returns the simulator unless `RENEWALS_WHATSAPP_MODE=cloud` is explicitly set. The Cloud adapter stores Meta's message id for delivery/read updates. The webhook verifies the raw body before passing supported text and taps to the existing consent and conversation rules.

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

Meta sends two kinds of request to one address. RR-18 serves both at `/webhooks/whatsapp` when Cloud mode is explicitly configured.

**Access code and delivery.** The route is the one path besides `/healthz`, `/login`, the pay page and signed document links that the access-code gate lets through, because Meta cannot hold a cookie; the route checks the verify token (GET) and the body signature (POST) itself. Replies are queued as `queued` messages inside the engine's transaction and sent after it commits (by the webhook, and by a background dispatcher for reminders and payment messages), so no network call runs inside a write transaction or on the event loop. A send Meta refuses becomes a `failed` message with a `send_refused` audit row. Demo seeding always uses the simulator, and `POST /api/demo/reset` answers 409 in cloud mode.

**Verification (GET).** When the webhook is set up, Meta sends a GET with a mode, a challenge and a verify token. The route checks that the token equals the one we chose and returns the challenge as plain text, otherwise refuses. To confirm: parameter names and the exact reply.

**Messages and status (POST).**

- Check the signature before reading the body. Meta signs the raw body with the app secret and sends the result in a header. The route recomputes it over the raw bytes and compares in constant time (`hmac.compare_digest`), the same way the payment event is checked (R-3). A request that does not verify gets a refusal and is audited. To confirm: header name, algorithm, and prefix.
- Answer quickly with a success status, then do the work. Meta retries when it gets no answer. To confirm: the retry schedule.
- Be safe to repeat. A message can be delivered more than once, so the route keeps the message id Meta gives and ignores one it has seen.
- Status updates (sent, delivered, read, failed) update the `status` column of the stored message; they are not owner messages and never reach the engine as one.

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

## 7. Opt-out and consent

- STOP, and the other words in PRD 4.8, are matched in our code before the assistant. The pilot channel does not rely on any opt-out feature of the service.
- Meta may also let an owner block the number. A block shows up as failed sends. **To confirm:** how it is reported, and that the channel then marks the owner as opted out.
- Opting back in by replying START is matched in our code too (PRD 4.8): it clears the opt-out, writes the consent record anew and is audited. A message that is unclear about stopping gets a confirm card, which is a list message with two rows.

## 8. Data and privacy

- With the real channel, owner phone numbers and message text pass through Meta's servers. The broker's sign-off is needed (PRD section 18).
- Logs carry renewal ids and counts, not message text or phone numbers (PRD 11.8). The pilot channel keeps to that.

## 9. Work list for the pilot

1. Configure `RENEWALS_WHATSAPP_MODE=cloud`, phone number id, access token, app secret, verify token, API version and public base URL in the deployment environment. Keep credential values in a secret manager.
2. Submit and approve templates whose body parameters match `app/channel/templates.py`; configure `RENEWALS_WHATSAPP_TEMPLATE_URL_PREFIX` for any template URL button.
3. Verify the webhook URL and supported template languages against the live business account.
4. Run a sandbox test with a broker-owned test number before any owner is contacted.
5. Walk through every **to confirm** above with the broker and current Meta configuration before a live pilot.

Nothing here uses any chat app's logo, colours or artwork. The demo phone page is a plain, generic chat look.
