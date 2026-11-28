GATE PASSED

# Cloud gate: RR-136 WhatsApp Cloud API webhook route, round 1

Branch `rr-136-whatsapp-webhook` at `31efc73`; diff `git diff origin/main...HEAD`. Checked out detached, read-only. No product code or tests edited.

## Results

| Step | Result |
|---|---|
| 1. Diff scope | PASS. 5 files: `app/api/whatsapp.py` (new), `app/audit.py` (+2, one additive action `whatsapp_webhook_rejected`), `app/security.py` (`_OPEN_EXACT` only), `docs/whatsapp-go-live.md`, `tests/test_rr136_whatsapp_route.py` (new). All on the allowed list. No edit to `app/main.py`, `app/channel/*`, `scripts/*`, `docs/demo-script.md`, `docs/KNOWN_ISSUES.md`, `tests/test_hygiene.py`, `tests/hygiene_hashes.json`. |
| 2. Full no-key pytest | PASS. `6876 passed in 341.15s`, 0 failed, 0 errors (real-Chrome ui_smoke tests included, none failed). |
| 2b. `tests/test_hygiene.py` alone (with rr136 and rr18 webhook tests) | PASS. 86 passed. |
| 3. Simulated demo_check (127.0.0.1:4651, temp DB, throwaway access code) | PASS. 15/15 steps. Server stopped (see note 5). |
| 4a. New tests vs `git archive origin/main` | PASS. On base: collection error (`app.api.whatsapp` missing). Base + route + audit, without the `security.py` change: `test_path_is_open_exactly` and `test_reachable_without_an_access_cookie_when_a_code_is_set` fail. All 18 pass on the branch. |
| 4b. Adversarial, in-process (real engine, simulated assistant, throwaway secrets) | PASS. 18/18 checks (below). |
| 4c. Adversarial, raw HTTP against the live server (`curl --path-as-is`, no cookie) | PASS (below). |
| 5. `git merge-tree --write-tree origin/main HEAD` | PASS. Clean (`17742d6`), no conflicting files. |
| Claude-mode demo_check / llm_smoke | NOT RUN here: no Anthropic key in this VM. A separate local step runs them. |

### Adversarial inputs tried

The access-code gate (`_OPEN_EXACT`), GET without a cookie: `/webhooks/whatsapp` reaches the route (403 on a bad token, 200 on a good one). Each of the following is a 303 to `/login`: `/webhooks/whatsapp/`, `/webhooks/whatsapp/extra`, `/webhooks/whatsapp/../api/renewals`, `/webhooks/whatsapp/..%2fapi%2frenewals`, `/webhooks/whatsapp%2f..%2fapi%2frenewals`, `//webhooks/whatsapp`, `/WEBHOOKS/whatsapp`, `/webhooks/whatsapp%00`, `/webhooks/whatsapp;x`, `/webhooks/whatsapp%20` and `/webhooks/./whatsapp`. `/api/renewals` without a cookie is 401. PUT, DELETE, PATCH and OPTIONS are 405; HEAD is 404.

GET verification:
- 403 cases: empty challenge, token with a trailing space, upper-cased token, `hub.mode=SUBSCRIBE`, a non-ASCII token, and `hub_` names instead of `hub.`.
- Good token: the challenge comes back as `text/plain` with `nosniff`, including an HTML challenge.
- Duplicate `hub.verify_token`: the last value wins (wrong,right is 200; right,wrong is 403). Not a weakness, since the caller still needs the real token.

POST delivery:
- 403 and an audit row each (4 rows written, no secret in the row): 1 trailing byte added after signing, 1 byte of the body changed, signature without `sha256=`, signature with `sha1=`.
- Accepted: an upper-case hex signature, and a form Content-Type (the raw bytes are still used).
- Over 64 KB, with Content-Length or chunked: 413.

Real engine through the route:
- A signed text from a seeded owner is 200 in 0.06 s and makes 1 inbound and 1 reply. The redelivery is 200 and handled once.
- Signed STOP sets `opted_out_at`.
- The button, list, template-button, image and unknown-number fixtures are all 200, never 500.
- A signed body of odd shape inside an object (`id` 5, `from` [1]) is 200.

## Findings

(none blocking)

## Notes and doc lines for the orchestrator

1. **A partly handled message can be handled twice (medium, doc and follow-up).** `handle_inbound` commits `_before_the_assistant` (the owner's message is stored, the state changes, a card may be sent) in its own transaction before the assistant step. If it fails after that commit, the route answers 500 and `_forget` deletes the `wa_cloud_inbound` row. Meta's redelivery then runs the whole turn again. Reproduced in-process by making `_after_the_assistant` raise: 500, then a 200 redelivery, leaving **2 inbound `messages` rows** for one WhatsApp message and a second assistant turn. In practice this is rare: `engine/send.send` catches every channel error, so mostly database errors or bugs trigger it. The route tests only mock `handle_inbound`, so nothing covers this with the real engine. The docs (`app/api/whatsapp.py` docstring, go-live section 3) say "Meta's redelivery is handled" and do not mention the duplicate. Suggested doc line for go-live section 12 / KNOWN_ISSUES: "RR-136 route: when `handle_inbound` fails after it stored the owner's message, the route answers 500 and forgets the id; Meta's redelivery stores and answers the message a second time (at-least-once, not exactly-once). Making `handle_inbound` idempotent on the WhatsApp message id is a follow-up for `app/engine/`."
2. **A signed body that is not a JSON object is 403, not 200 (low).** Signed `[]`, `null`, `"x"`, an empty body or non-JSON is 403 and audited as `whatsapp_webhook_rejected`. The ticket says a signed body of unexpected shape is 200. This comes from the RR-18 adapter, which this ticket must not rewrite, and Meta never sends such bodies. Odd shapes inside an object are 200 as required. The `app/audit.py` comment ("failed the signature check") is not accurate for these cases; the row's `reason` text tells them apart.
3. **Rejected deliveries can fill the audit log (low, follow-up).** Every unsigned POST to the open path writes one audit row: 50 POSTs wrote 50 rows. There is no rate limit, unlike the login. Suggested follow-up: rate-limit or collapse `whatsapp_webhook_rejected` rows.
4. **Unsupported types get no reply (known).** An image or voice message is marked as seen and gets no reply. This is already documented in go-live section 3 as a follow-up (the fixed reply of section 4).
5. **Gate tooling: `run.py` leaves a child running.** Killing the `run.py` PID left a re-parented `python -m app` child serving port 4651. It was killed by PID and the port was confirmed closed. Gates should stop servers by port or process group.
6. **Stale-ish open item (nit).** The section 12 line "Owner messages are handled at most once ... the webhook route has to run `handle_inbound` before it answers, or queue the events durably" could now say the route does the former (with note 1's caveat).
