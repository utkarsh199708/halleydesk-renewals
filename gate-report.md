GATE FAILED

# Cloud gate: RR-18 Add direct WhatsApp Cloud channel (`codex/rr-18-whatsapp-cloud`, PR #59), round 1

Judged commit: `ff2ebdc` (diff `origin/main...HEAD`, base `acd0163`). Read-only checkout. No product code or tests were edited.
All runs were no-key (`env -u ANTHROPIC_API_KEY`). **Claude-mode demo_check and llm_smoke were NOT run here**; the separate local step runs them.
Every probe used synthetic data, a local mock Graph API on 127.0.0.1, throwaway random credentials generated per run, and temporary DBs under /tmp. No request went to Meta.

## Results

| # | Step | Result |
|---|------|--------|
| 1 | Diff scope (`--stat`) | 12 files. Outside the "Owns" list: `.env.example`, `app/api/whatsapp.py`, `app/channel/__init__.py`, `app/channel/templates.py`, `app/config.py`, `app/db.py`, `app/engine/conversation.py`, `app/models.py`, `tests/test_foundation.py`, `tests/test_whatsapp_cloud.py`. All are integration wiring the ticket needs (webhook route, mode switch, settings, provider-id column, template params). I accept them as justified. Protected files (`tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`) are untouched. The `tests/test_foundation.py` edit only adds the 8 new `.env.example` names to the expected-name set the test compares. Justified. |
| 2 | Full no-key pytest | **4070 passed**, 0 failed, 0 skipped (130 s). The real-Chrome ui_smoke tests ran and passed. |
| 2b | `tests/test_hygiene.py` alone | 35 passed (with conftest), and 35 passed with `--noconftest`. |
| 3 | Simulated demo_check (port 4651, access code set) | **15/15 passed**. Server stopped. |
| 4a | New tests vs base (`git archive origin/main`) | `tests/test_whatsapp_cloud.py`: collection error on base (`No module named app.channel.whatsapp_cloud`); passes on branch. `test_env_example_has_names_and_no_values` (branch version): fails on base, passes on branch. |
| 4b | Adversarial probes through a real server process (cloud mode, mock Graph API, access code set) | 21/26 passed. The 5 failures are findings 1, 4, 5 and 6. |
| 4c | Extra probes: seeding and a slow Graph API | Findings 2 and 3. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean (tree `34929a95`). No conflicting files. |

Adversarial probes that passed: wrong mode, empty token, missing signature, wrong-key signature, body altered after signing, `sha1=` signature, signed non-JSON body (400), other `phone_number_id` (ignored), unknown sender (ignored), image message (ignored), typed text `stop_reminders` (stored as text, not a tap), duplicate id (no second reply), same id with a different body (still a duplicate), 4 concurrent copies (1 stored, 1 processed), 600-char id (ignored), read → delivered/sent/failed (stays read), unknown status value (ignored), status callback carrying an inbound id (inbound row unchanged), STOP via webhook (opts out; afterwards only the fixed "messages are stopped" line is sent).

## Findings

1. **Blocker: the access-code gate blocks Meta's webhook, so the channel cannot receive anything in a secured deployment.** `/webhooks/whatsapp` is not in `app/security.py` `is_open_path` (`_OPEN_EXACT` / `/pay/` / PDF regex), and the diff does not touch it. With `RENEWALS_ACCESS_CODE` set, a live server returned **303 → /login** for Meta's GET verification challenge (correct verify token) and **401 "An access code is needed"** for a correctly signed POST. `app/config.py` *requires* an access code whenever the server binds a non-loopback address, which is the only way Meta can reach it directly. So subscription verification and all inbound/status callbacks fail. The route's tests pass only because the test `client` runs without an access code. The fix needs the webhook path exempted from the gate (it carries its own HMAC / verify-token auth). It also needs a test that runs with an access code set.
2. **High: in cloud mode, startup seeding and demo reset send real Graph API messages.** On an empty DB, startup in `RENEWALS_WHATSAPP_MODE=cloud` made **35 POSTs to the configured Graph API** before the first request: seeded reminders, replies and receipts to the synthetic `+91 00000 00xxx` numbers, sent from the business number. `POST /api/demo/reset` reseeds the same way. `app/seed.py` makes sure seeding never reaches Claude, but nothing stops it reaching Meta: `get_channel()` returns the Cloud channel for every caller. Against a live account this means charged template sends and quality-rating damage from undeliverable numbers. With a mock that takes 4 s per call, startup did not reach `/healthz` within 120 s. Seeding and demo reset need the simulator (or need refusing) when cloud mode is on.
3. **Medium: blocking network I/O on the event loop and inside an open SQLite write transaction.** `_post_message` uses synchronous `httpx.post` (10 s timeout). `WhatsAppCloudChannel.send` is called from `handle_inbound` (async) inside `db.transaction`. With a mock Graph API that takes 4 s, `GET /healthz` issued during a webhook took **3.55 s**: the whole server stalls for every outbound message, and `send_all` can send several per turn. The write lock is also held for the whole call. Because the external send happens inside a transaction that can still roll back, a later failure in the same step leaves a message delivered to the owner with no `messages` row and no `provider_message_id`. On a webhook, that later failure also returns 500, so Meta retries and the owner gets the reply twice.
4. **Low: a non-ASCII `hub.verify_token` returns 500** (`TypeError: comparing strings with non-ASCII characters is not supported` from `hmac.compare_digest` at `app/api/whatsapp.py:79`). It should be 403. Comparing bytes fixes it.
5. **Low: a non-ASCII `X-Hub-Signature-256` header returns 500.** It is the same `compare_digest` str issue at `app/api/whatsapp.py:69`, reached without any valid signature. It should be 401.
6. **Low: a signed payload whose `entry`, `changes`, `messages` or `statuses` is not a list (for example an int) returns 500** (`TypeError: 'int' object is not iterable`). The `or []` guards only handle falsy values. Only a holder of the app secret can reach this, but a 500 makes Meta retry the delivery. Malformed shapes should be ignored and answered with 200.
7. **Nit: an inbound text that fails `InboundMessage` validation is dropped silently.** A 20,000-char body was counted `ignored`, with no reply to the owner and no audit row. Consider auditing it, or sending the standard "could not read that" line.

## Doc lines for the orchestrator

- docs/whatsapp-go-live.md (section 3 or 9): "The webhook path `/webhooks/whatsapp` must be reachable without the access cookie; it is authenticated by the verify token (GET) and the `X-Hub-Signature-256` HMAC (POST)." (true only once finding 1 is fixed)
- docs/whatsapp-go-live.md (section 9): "Never run the demo seeder or `/api/demo/reset` with `RENEWALS_WHATSAPP_MODE=cloud`; use a fresh DB filled by the feed import." (until finding 2 is fixed in code)
- KNOWN_ISSUES candidate (orchestrator to decide; not edited here): "Cloud channel sends synchronously inside the engine transaction; slow Graph API calls stall the server (RR-18 gate r1, finding 3)."
