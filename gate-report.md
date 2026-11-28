GATE PASSED

# Gate report: rr-codexfix-59-whatsapp (RR-18 fix of founder PR #59 gate findings), round 1

Head judged: `c003d7e` (detached `origin/rr-codexfix-59-whatsapp`). Diff: `git diff origin/codex/rr-18-whatsapp-cloud...HEAD` (12 files, +698/-36).
No Anthropic key in this VM: Claude-mode demo_check and llm_smoke were **not** run here; the separate local step must run them.

## Results

| Step | Result |
|---|---|
| 1. Diff scope | 12 files. Outside the founder PR's own file list: `app/api/demo.py`, `app/engine/send.py`, `app/main.py`, `app/security.py`, `app/seed.py`, plus the new `tests/test_whatsapp_cloud_gate_fixes.py`. Each one follows from findings 1-3 (security.py gate exemption; seed.py/demo.py for no-Meta seeding and reset; main.py dispatcher, send.py opt-out mark for queued sending). All justified. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `.claude/**` or `docs/KNOWN_ISSUES.md`. |
| 2a. Full no-key pytest (`env -u ANTHROPIC_API_KEY`) | **4099 passed**, 0 failed, 0 skipped (112.5 s). The real-Chrome ui_smoke tests passed too. |
| 2b. `tests/test_hygiene.py` alone | **35 passed** |
| 3. Simulated demo_check (port 4651, access code set) | **15/15 passed**. Server stopped. |
| 4a. New tests against base (`git archive origin/codex/rr-18-whatsapp-cloud` + the branch's new test file) | **21 failed, 8 passed** on base. Every key test fails on base: gate (verify and signed POST under the access code), seeding/startup seeding with no Graph calls, reset 409, no network inside the transaction, rollback sends nothing, slow Graph does not stall the loop, non-ASCII token 403 and signature 401, non-list shapes 200, long text audited, queued reminder not sent after opt-out, window closed while queued. The 8 that pass on base are regression guards (the gate still protects other paths, falsy/dict shapes the old `or []` already handled, the opt-out confirmation still goes out). All pass on the branch. |
| 4b. Live adversarial probe (app on 127.0.0.1:4653 in cloud mode with an access code; mock Graph on 127.0.0.1:4652; throwaway temp DB and secrets) | All 7 findings fixed. Details below. |
| 5. `git merge-tree --write-tree origin/main HEAD` | **Conflicts: `app/config.py`, `app/main.py`, `app/security.py`.** `app/config.py` already conflicts at the base (`origin/codex/rr-18-whatsapp-cloud` vs main). `app/main.py` and `app/security.py` are new conflicts from this fix, because main has moved (rr-16 scheduler lifespan block; `/api/healthz` added to `_OPEN_EXACT`). This PR targets the codex branch, not main, so it does not block. See note 3. |

### Live probe detail (cloud mode, `RENEWALS_ACCESS_CODE` set)
- **F1 (blocker): fixed.** GET verify with the correct token gives 200 and the challenge echoed. Wrong token, no params and `hub.mode=unsubscribe` give 403. A signed POST gives 200. Unsigned, all-zero and other-body signatures give 401. The gate still protects everything else: `/webhooks/whatsapp/`, `/webhooks/whatsapp/x`, `/webhooks//whatsapp`, `/webhooks/whatsapp/../api/renewals`, `/WEBHOOKS/whatsapp`, `%2F`-encoded traversal and `;/api/...` all give 303 to /login. `/api/renewals?x=/webhooks/whatsapp` gives 401.
- **F2 (high): fixed.** Startup seeding on an empty DB made **0** Graph calls (startup 1.1 s). `POST /api/demo/reset` with a valid cookie gives **409**, with 0 Graph calls. The seeded rows are simulator `sent` rows with no provider ids, and no rows are left `queued`.
- **F3 (medium): fixed.** Graph mock took 4 s per call. During a webhook, `GET /healthz` answered in **0.01 s** (was 3.55 s). Messages are queued inside the transaction and sent after commit by `deliver_pending` on a worker thread, with a claim from `queued` to `sending`, so nothing is sent twice. A rolled-back step sends nothing. A delivery failure becomes `failed` plus a `send_refused` audit row with no credentials and no text. A message left `sending` by a crash is failed at startup, not resent. Sequential and 4-way concurrent duplicate webhooks: one processed, the rest duplicates, and no double reply.
- **F4: fixed.** Verify tokens `é€`, an emoji and invalid UTF-8 `%FF%FE` each give 403.
- **F5: fixed.** Signature headers in latin-1 non-ASCII, raw `\xff\xfe` and non-ASCII without the `sha256=` prefix each give 401.
- **F6: fixed.** Signed `entry`, `changes`, `messages` or `statuses` given as int or str, a list `value`, an int `text`, a dict `id`, a list `from`, an int button id and 200-deep nesting each give 200 with ignored counts. A non-object body stays 400.
- **F7 (nit): fixed.** A 20,000-char text gives 200 with `ignored:1`, plus a `message_in` audit row `{rejected, reason: unreadable}` that holds no text, and no Graph call.
- **Consent on queued messages:** after STOP, only the fixed opt-out confirmation went out. A later text drew only the engine's PRD 4.8 "messages are stopped" line, marked `after_opt_out`. A reminder queued before the opt-out is failed with the opted-out reason (covered by tests).
- **Secrets:** none of the app secret, verify token or access token appeared in the server log, and there were 0 tracebacks. All servers stopped, and nothing was left listening on 4650-4699 or 4300.

## Findings

None blocking.

Non-blocking notes for the orchestrator:
1. **Nit (latency):** the webhook awaits `deliver_pending()` for the **whole** queue before it answers. That includes backlog from the dispatcher, up to 200 messages at a 10 s timeout each, behind one process lock. With a 4 s Graph, one reply made the webhook take 4.03 s. The event loop is not blocked and Meta's retries are deduplicated by provider id, so there is no harm today. A very slow Graph API could still push the response past Meta's webhook timeout and trigger needless retries. Consider capping or handing off to the dispatcher.
2. **Nit (residual risk of F2, design choice):** in cloud mode, startup still seeds the 60 synthetic `+91 00000 00xxx` renewals into the live DB, through the simulator. One operator "Send reminder" on a seeded row would send a real template to an undeliverable number. The finding allowed "simulator (or refusing)" and the writer chose the simulator. Consider skipping seeding entirely in cloud mode in a follow-up.
3. **Merge to main (later):** resolving the `app/main.py` conflict must keep **both** main's rr-16 scheduler `Runner` and this branch's `Dispatcher` in the lifespan. The `app/security.py` conflict must keep `/api/healthz` and `WHATSAPP_WEBHOOK_PATH`. Once merged, check cloud mode with `RENEWALS_SCHEDULER` on: scheduler reminders on seeded synthetic renewals would go to Meta. This is note 2, made automatic.
4. **Nit (tests):** the new test file's mock Graph binds `127.0.0.1:0`, an ephemeral port, not 4650-4699. This matches the founder's existing `tests/test_whatsapp_cloud.py` and is localhost only. There is also a stray double blank line in `test_a_session_message_whose_window_closed_while_queued_is_not_sent`.

## Doc lines the orchestrator may add
- RR-18 / whatsapp-go-live: "In cloud mode, outbound messages are stored `queued` inside the engine transaction and sent after commit (webhook plus a 1 s background dispatcher). A message interrupted mid-send is marked `failed` at startup and never resent."
- Claude-mode demo_check and llm_smoke for this branch are still to be run by the local step (no key in the gate VM).
