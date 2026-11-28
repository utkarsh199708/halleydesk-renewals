# Logging (RR-23, T-45)

Config files only. Nothing is provisioned, no account is opened and no log leaves this repository.

| File | What it is |
|---|---|
| `log-fields.json` | Every field a JSON log line can hold, what is dropped and what is masked |
| `shipper.example.conf` | Template for a log shipper: local daily files plus a store in the India region |

## Turning it on

`RENEWALS_JSON_LOGS=1` switches `app/logsetup.py` on: one JSON object per line on stderr. Default is off, and with it
off the app logs exactly as before. The start-up hook that calls it lives in `app/__main__.py`, which another branch
owns; the exact change is in `docs/hosting/README.md` under "Hooks for other owners".

## What never reaches a log line

- **Message text.** Owner messages and replies are never logged. An argument filled into a log template is kept only
  when it is a number, a boolean or a short identifier without spaces or `@` that is not a capitalised single word;
  anything else (free text, `Nahi`, `Rohan`, an email address) reads `[withheld]`, and so does a message that is not a
  string. Content-named extra fields (`dropped_fields`, or a name with a part in `dropped_field_parts` such as
  `owner_message` or `customer_name`) are removed.
- **Owner phone numbers.** `+91` numbers, any run of ten or more digits, and ten digits split into groups of 3 or more
  (or single digits) by up to three separator characters (`00000-00117`, `00000 - 00117`, `00000/00117`,
  `(+91) 00000 00117`) read `[phone]`. The split form is found by a linear scan, so a long logged id cannot stall a thread.
- **Secrets.** The current value of every secret-named environment variable, `user:password@` in any URL,
  `password=` / `pwd=` / `secret=` / `token=` / `api_key=` values, `*_URL` /
  `*_DSN` / `*_URI` values that carry credentials, key-shaped strings, bearer tokens and private-key blocks read
  `[secret]`.
- **Exception messages.** Only the exception type and its frames (file, line, function) are kept.

Known limits: a single lower-case word given as an argument (`haan`) passes as an identifier. A log template written as an f-string with owner words in it would reach the log; phone and secret masking
still apply. Pass owner content as an argument, never in the template. `tests/test_rr23_hosting_logsetup.py` plants owner
text, a phone number and keys and checks none of them appears in the output.

## Caddy access log

The TLS proxy (`deploy/Caddyfile`, RR-98) writes a JSON access log. Its request URI can hold a signed pay or document
token, and its headers and client address are personal data. `shipper.example.conf` drops `uri`, `headers`,
`remote_ip` and `client_ip` before the store; dropping them at source in the Caddyfile is a follow-up for RR-98's owner
(`docs/hosting/README.md`, "Hooks for other owners").

## Where logs go

Logs are kept for 180 days in India (`deploy/retention/retention.json`, class `app-logs`; the store's own retention set
to the same). If shipping stops, the `LogShippingStopped` alert fires (`deploy/monitoring/alert-rules.json`): a gap in
the 180-day record is itself something to note in the incident record. Whether 180 days in India is what the guideline
asks: to confirm with an insurance professional / the customer's compliance team (`docs/hosting/irdai-cyber-checklist.md`).
