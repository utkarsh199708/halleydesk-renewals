GATE PASSED

# Cloud gate: RR-136 WhatsApp Cloud API webhook route (`rr-136-whatsapp-webhook`), round 1

Branch head `1f95bcf` (commits `9bf56fd` plus a merge of main). Base `origin/main` = merge-base = `a49633d`.
The diff checked is `git diff origin/main...HEAD`. Checked read-only in a cloud VM with no Anthropic key. The Claude-mode demo_check and llm_smoke were **not run here**; a separate local step runs them.

## Results

| Step | Check | Result |
|---|---|---|
| 1 | Files changed vs the writer's allowed list | 5 files, all allowed: `app/api/whatsapp.py` (new, 82 lines), `app/security.py` (1 line, `_OPEN_EXACT` only), `app/audit.py` (+2 lines, additive `whatsapp_webhook_rejected` in `OTHER_ACTIONS`), `docs/whatsapp-go-live.md` (stale "not built" sentences only), `tests/test_rr136_whatsapp_route.py` (new). No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `docs/KNOWN_ISSUES.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `app/main.py`, `app/channel/*`. |
| 2 | Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 .venv/bin/python -m pytest -q -p no:cacheprovider`) | **6873 passed**, 0 failed, 0 skipped reported (259 s). The real-Chrome UI tests ran and passed in this VM. |
| 2b | `tests/test_hygiene.py` alone | 35 passed |
| 2c | `tests/test_rr136_whatsapp_route.py` + `tests/test_rr18_cloud_webhook.py` | 51 passed |
| 3 | Simulated demo_check (127.0.0.1:4651, temp DB under /tmp, throwaway access code) | **15/15 passed** (0.4 s). Server stopped; no traceback in its log. |
| 4a | New tests against a `git archive origin/main` copy | Module import fails (no `app.api.whatsapp`). With that import stubbed: **11 failed, 7 errors, 0 passed**. Every key test (GET challenge, wrong/missing token 403, signed POST accepted, unsigned POST 403 + audited, open path, cookie-less reach) fails on base and passes on the branch. |
| 4b | Adversarial HTTP probes against a live server (127.0.0.1:4652, temp DB, throwaway access code, throwaway `RENEWALS_WA_APP_SECRET` and `RENEWALS_WA_VERIFY_TOKEN`, `RENEWALS_CHANNEL` unset, no outbound Cloud API traffic) | See below. One unexpected result: a signed, deeply nested body gives 500 (finding-level note 1, non-blocking). |
| 4c | Engine-path retry probes (pytest with the repo conftest, real `handle_inbound`) | Retry after a failed `handle_inbound` works; no message loss. The owner message can be stored twice (note 2). |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean (tree `b6161ae`), no conflicts. |
| 5b | Merge-tree against the open branches | No new conflicts on this change's files, except `codex/rr-18-whatsapp-cloud`: add/add conflict on `app/api/whatsapp.py`. That branch already conflicts with main on `app/channel/whatsapp_cloud.py`, `app/security.py`, `app/main.py` and the go-live doc. The conflicts seen for `rr-133-posp-nits`, `rr-82-multitenant` and `rr-codexfix-57-eval-judge` are in files this change does not touch, so they already exist against main. |

### Adversarial probes (live HTTP, access code set, no cookie)

**GET `/webhooks/whatsapp` (rule: echo the challenge only for the right token)**
- Right token → 200 `text/plain`, body is the challenge. Right token with an HTML challenge → 200 `text/plain` (nosniff is set), echoed as text.
- These all return 403: wrong token, token minus its last character, token plus one extra character, mode `SUBSCRIBE` (uppercase), `hub_mode` with underscores, no params, empty challenge, and no verify token configured.
- Duplicate `hub.verify_token` params (wrong first, right last) → 200. The last value wins. This is harmless because it still needs the real token.
- HEAD → 404.

**Gate (rule: exactly `/webhooks/whatsapp` is open)**
- Tested with `http.client`, sending the raw path with no client-side normalisation. Each of these gave 303 to `/login` (or 401 for API paths): `/webhooks/whatsapp/`, `/webhooks/whatsapp/extra`, `/webhooks/whatsapp/../console`, `/webhooks/whatsapp/%2e%2e/console`, `/webhooks/whatsapp/..%2fconsole`, `//webhooks/whatsapp`, `/Webhooks/WhatsApp`, `/webhooks/whatsapp%2f`, `/webhooks/whatsapp;x`, `/webhooks/./whatsapp`, `/webhooks/whatsapp%00`.
- A signed POST to `/webhooks/whatsapp/extra` → 401.
- `/console` without a cookie → 303. The gate is unchanged elsewhere.

**POST `/webhooks/whatsapp` (rules: signature before parsing; rejected → 403 + audit; signed odd shape → 200; handle before 200)**
- No signature, a signature under another secret, only the SHA-1 `X-Hub-Signature`, a body changed by one trailing byte, and a signature with trailing junk all → 403. Each wrote one `whatsapp_webhook_rejected` row. The rows hold `{reason, bytes}` only; neither the secret nor the verify token appears in any row.
- Uppercase hex signature → 200 (the adapter compares case-insensitively; fine).
- Signed non-JSON, signed empty body, signed `[]` and signed `null` → 403 + audited. This is the adapter's `WebhookRejected`, mapped as the ticket says.
- Signed `{"entry":5}` → 200 (ignored).
- Signed bodies over 64 KB and an unsigned 2 MB body → 413 from the existing body limit, before the route runs.
- **Signed ~60 KB body nested 30 000 deep → 500** (`RecursionError` in `json.loads` inside `process_webhook`). See note 1.
- Signed status-only, unknown-number, image (unsupported), template-status and opted-out-status deliveries → 200, and `handle_inbound` is not called.
- Signed `inbound_text` for the seeded Rohan (`+910000000101`) → 200. The real engine stored the inbound row and sent the simulated reply before the 200. Redelivering it → 200, with no new rows (repeat dropped).

**Engine path (pytest, real `handle_inbound`)**
- `handle_inbound` failing after its first transaction (the inbound row is committed, then `_after_the_assistant` raises) → 500. Meta's redelivery → 200 and is handled. No loss, but the owner's message is stored twice (note 2).
- Two messages in one delivery where the second fails → 500. The redelivery handles only the second message; the first is not run again.

## Findings

None blocking.

Non-blocking notes for the orchestrator (follow-ups, not fixes on this branch):

1. **A signed, deeply nested body gives 500, not 200.** The ticket says a signed body of an unexpected shape is "never a 500". `process_webhook` catches only `ValueError` from `json.loads`, so a `RecursionError` (about 30 000 nested brackets, under the 64 KB limit) reaches the route uncaught. Only someone holding the app secret (that is, Meta) can send it, and Meta does not send such bodies, so the risk is low. The root cause is in `app/channel/whatsapp_cloud.py`, a do-not-touch file for this ticket. Suggested follow-up: in the adapter, map `RecursionError` to `WebhookRejected`, or catch it in the route.
2. **After a failed `handle_inbound`, delivery is at-least-once, not exactly-once.** If `handle_inbound` fails after committing the inbound row, the route removes the wamid from the seen list and answers 500. The redelivery then stores the owner message a second time and asks the assistant again. This is the trade-off the ticket asked for (no loss), but the go-live doc says only that "Meta's redelivery is handled". It should say the message may be handled twice in that case.
3. **Every rejected POST writes an audit row, with no rate limit.** `/webhooks/whatsapp` is open to the internet. Anyone can write one row per request (each about 100 bytes; bodies are capped at 64 KB). The ticket asked for an audit row per rejection, so this is not a defect. Follow-up: rate-limit or collapse repeated rejections, as `note_failed_login` does for the login page.
4. **Unsupported types (image, voice, location) get no reply yet.** The owner gets no answer for now. The writer documented this in the go-live doc as a follow-up (the fixed reply of section 4).
5. Nit: `_engine_handler()` is called outside the per-event `try`. If importing the engine ever failed, the 500 would go out without `_forget`, and the redelivery would be dropped. This is practically unreachable, because the engine is already imported at start-up.
6. Nit: the `app/audit.py` comment says "failed the signature check", but the action also covers a signed non-JSON or non-object body. The row's `reason` tells the two apart.
7. Nit: in `test_reachable_without_an_access_cookie_when_a_code_is_set`, the `PATH + "/../console"` assertion is weak because httpx normalises `..` before sending. `test_path_is_open_exactly` and the raw-path probes above cover traversal properly.
8. Merge order: `codex/rr-18-whatsapp-cloud` (#59) has its own `app/api/whatsapp.py` and conflicts add/add with this one. That branch already conflicts with main, because the adapter landed on main separately. If it is ever merged, this route must win.

## Doc lines the orchestrator may add (`docs/whatsapp-go-live.md`, open items, section 12)

- "If `handle_inbound` fails after storing the owner's message, the route answers 500 and Meta's redelivery is handled again, so that message can be stored and answered twice (at-least-once, never lost)."
- "The adapter does not yet turn a signed, deeply nested body (`RecursionError` in `json.loads`) into `WebhookRejected`. The route answers 500 for it. Follow-up in `app/channel/whatsapp_cloud.py`."
- "Rejected webhook deliveries are audited one row per request, with no rate limit. Follow-up: rate-limit or collapse them."

## Not run here

- Claude-mode demo_check and `scripts/llm_smoke.py` (no Anthropic key in this VM; a separate local step runs them).
