GATE PASSED

# Cloud gate: RR-136 WhatsApp Cloud API webhook route (`rr-136-whatsapp-webhook`), round 1

Judged commit: `b5c6a92` (origin/rr-136-whatsapp-webhook), diff `git diff origin/main...HEAD`.
No-key run only (`env -u ANTHROPIC_API_KEY`). **Claude-mode demo_check and llm_smoke were NOT run here**; a separate local step runs them.

## Results

| # | Check | Result |
|---|-------|--------|
| 1 | Diff scope (`--stat`) | PASS. 5 files: `app/api/whatsapp.py` (new, +82), `app/audit.py` (+2, one action name and a comment in `OTHER_ACTIONS`), `app/security.py` (1 line, `_OPEN_EXACT`), `docs/whatsapp-go-live.md` (stale "not built" lines only), `tests/test_rr136_whatsapp_route.py` (new, +182). All inside the allowed list. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `docs/KNOWN_ISSUES.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `app/main.py` or `app/channel/whatsapp_cloud.py`. |
| 2a | Full no-key pytest | PASS: **6876 passed** in 314.9 s, 0 failed, 0 skipped, 0 errors (the real-Chrome ui_smoke tests included; all of them ran and passed in this VM). |
| 2b | `tests/test_hygiene.py` on its own | PASS: 35 passed. |
| 3 | Simulated demo_check (127.0.0.1:4651, temp DB, throwaway access code) | PASS: **15/15** in 0.5 s. Server stopped afterwards (confirmed with `/healthz`). |
| 4a | New tests on base code | Expected failures. On a `git archive origin/main` copy the new test file fails at collection (`ImportError: cannot import name 'whatsapp' from 'app.api'`). With only `app/api/whatsapp.py` added (base `security.py`), `test_path_is_open_exactly` and `test_reachable_without_an_access_cookie_when_a_code_is_set` fail. With all the branch files: 18/18 pass. |
| 4b | Mutation checks (base copy + branch files, one change at a time) | PASS. No `_forget` → `test_a_failing_handle_inbound_is_not_a_200` fails. Engine error swallowed (answer 200) → same test fails. No audit call → 3 `..._403_and_audited` cases fail. Handler never called → 3 tests fail. GET always 200 → 5 tests fail. |
| 4c | Adversarial checks over real HTTP (live server on 127.0.0.1:4652, throwaway WA secret and verify token, demo-seeded synthetic data, simulated assistant, `RENEWALS_CHANNEL` unset) | PASS: 55/55 (details below). No traceback in the server log, and the throwaway secret does not appear in the log. Server stopped. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | PASS: clean (tree `1aac057`), no conflicting files. Also clean against `rr-134-security-nits`, `rr-22-console-auth`, `rr-78-transcript-audit`, `rr-75-grievances` and `rr-hooks-guardrails`. `rr-82-multitenant` conflicts in `app/dealer/credit.py` and `app/seed.py`; neither file is in this diff. |

### Adversarial inputs (step 4c), by rule

- **GET verify (≥3):** good token → 200 and `text/plain` with `nosniff`. 403 for: a wrong token; the right token plus a trailing space; a unicode token; `hub.mode=Subscribe` (case); no mode; an empty challenge; repeated `hub.verify_token` with the right one first (Starlette takes the last value). A `<script>` challenge is echoed only with the right token, as `text/plain` with `nosniff`. A 6000-character challenge → 200, no error.
- **POST signature (≥3):** 403 for: no header; a `sha1=` header; `sha256=` alone; a signature over another body; the wrong secret; a truncated signature; non-ASCII signature bytes (sent raw over a socket). Each 403 wrote one `whatsapp_webhook_rejected` row (6 rows for 6 rejections). The row detail is `{"reason": "...does not verify.", "bytes": 274}`, with no body text and no secret. Nothing was stored for a rejected delivery. An uppercase-hex valid signature is accepted (the adapter lowercases it).
- **Signed but odd shape → never 500:** `{"entry":"x"}`, a deeply wrong-typed nest, a 10**30 timestamp and an unknown number all → 200. Signed non-JSON, a signed JSON list and a signed empty body → 403, audited: the adapter raises `WebhookRejected` for "not JSON / not an object" (adapter behaviour, not the route's).
- **handle_inbound before 200 (real engine):** a signed text to renewal 1 → 200, and the inbound message plus the assistant reply were already in `messages` when the 200 came back (0 → 2 rows). Redelivery of the same wamid → 200 and not handled again (still 2 rows). Through the real engine, none of these is a 500: an unknown button id, `insurer:ZZZ` list id, a `../../etc` template payload, `STOP`, a NUL and RTL character followed by 5000 characters, whitespace-only text, an image, a text to an issued renewal.
- **Access gate (≥3):** the open path works with no cookie. Sent as raw request lines, so the client does not normalise them, these are all 303 to login: `/webhooks/whatsapp/`, `/extra`, `/../api/renewals`, `%2F..%2F`, `//`, case change, `%2e%2e`, `/./`, a backslash path. PUT, PATCH, DELETE and OPTIONS → 405, HEAD → 404. A signed 70 KB POST → 413 from `BodyLimitMiddleware` (64 KB cap).

## Findings

(none blocking)

## Non-blocking observations for the orchestrator (no change required for this gate)

1. **Replay of a half-handled message.** The writer went beyond the ticket here, and the extra is sound. On a failing `handle_inbound`, the route removes the not-yet-handled wamids from `wa_cloud_inbound` and answers 500, so Meta's redelivery is handled. But `handle_inbound` commits the owner's inbound row in its first transaction (`_before_the_assistant`). If it then fails later (in `_after_the_assistant` or `outbound_after`), the redelivery stores the owner's message a second time and the engine runs again. `_ask_assistant` never raises, so only a database or send error can get there. It is rare, but it is the opposite trade-off: a duplicate instead of a loss.
2. **Audit rows for anyone.** The path is open, so every unsigned POST from the internet writes one audit row. There is no rate limit (the 64 KB body cap applies). Consider a rate limit or a coalesced counter before go-live.
3. **Unread types get no reply yet.** `unsupported_type` events (image, voice, location) are committed as seen and not handed to the engine. The fixed reply of go-live section 4 is not sent yet; the updated doc says so.
4. **Signed non-JSON is 403.** Signed non-JSON, a JSON list and an empty body get 403 plus an audit row, because the adapter raises `WebhookRejected` for them. Meta never sends these, so this is harmless; noted only because the ticket's "signed unexpected shape → 200" wording covers JSON objects only.
5. **Body cap vs. large batches.** Meta deliveries over 64 KB (large batches) would get 413 and be retried. Confirm the batch size at sandbox time.
6. **Tests stub the engine.** The route tests replace `handle_inbound` with a fake (`_engine_handler` monkeypatched). The real engine path was covered by this gate's live checks, not by a committed test.

## Doc lines the orchestrator may add (KNOWN_ISSUES or go-live section 12; not edited here)

- "RR-136: a `handle_inbound` failure after the inbound row is committed makes Meta's redelivery store the owner's message twice (route forgets the wamid and answers 500)."
- "RR-136: `/webhooks/whatsapp` is open and audits every unsigned POST, with no rate limit yet."
- "RR-136: unsupported inbound types (image, voice, location) do not yet get the fixed reply of section 4."
