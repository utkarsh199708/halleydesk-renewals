GATE FAILED

# Cloud gate: RR-18 WhatsApp Cloud API channel adapter (`rr-18-whatsapp-cloud`), round 1

Reviewed commit `bf0bb09` (4 commits on top of `origin/main` `0fc5910`). I ran this read-only and changed no product code or tests. No Anthropic key exists in this VM, so every suite ran with `env -u ANTHROPIC_API_KEY`. **The Claude-mode demo_check and llm_smoke were NOT run here.** A separate local step runs them.

## Results

| # | Check | Result |
|---|---|---|
| 1 | Diff scope (`git diff origin/main...HEAD --stat`, 24 files) | PASS. Every file is on the allowed list: `app/channel/whatsapp_cloud.py` (new), `app/channel/mock_cloud_server.py` (new), `app/channel/__init__.py` (holds the factory, +12 lines selecting on `RENEWALS_CHANNEL`), `docs/whatsapp-go-live.md`, `tests/test_rr18_cloud_send.py`, `tests/test_rr18_cloud_webhook.py`, and 19 files under `tests/fixtures/whatsapp_cloud/`. Nothing touched `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `docs/KNOWN_ISSUES.md`, `app/ai`, `app/engine` or `app/payments`. |
| 2a | Full no-key pytest | PASS: 4236 passed in 147 s, 0 failed, 0 skipped. The ui_smoke tests ran and passed too. |
| 2b | `tests/test_hygiene.py` on its own | PASS: 35 passed |
| 3 | Simulated demo_check (127.0.0.1:4651, temp DB, throwaway access code) | PASS: 15/15. Server stopped. |
| 4a | New tests against `git archive origin/main` | PASS. Both new files fail at collection on the base code (`ImportError: whatsapp_cloud`). With only the two new adapter modules copied onto the base, the 4 factory and engine tests still fail (`get_channel` ignores the env var) and the other 78 pass. So the factory tests really exercise the factory change. |
| 4b | Adversarial probes, 37 cases, scratch file only (not committed) | 32 pass, 5 fail: all 5 are signed-but-malformed webhook bodies (finding 3). Detail below. |
| 4c | Real HTTP path with the Cloud channel on: app on 127.0.0.1:4652 with `RENEWALS_CHANNEL=whatsapp_cloud`, mock on 127.0.0.1:4660, placeholder token, demo_check run against it | **FAIL**: findings 1 and 2. Both servers stopped. The placeholder token appeared 0 times in the server and mock logs. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | PASS: clean, tree `733ccd3`, no conflicting files |
| - | Secrets, prices, external hosts in the diff | PASS. No secret values, and no hosts other than `example.com` and `127.0.0.1`. The only money figure is the placeholder example `₹12,345` in a template-submission sample. |

### What the probes covered (all through `app.engine.send.send` or `process_webhook`, with the mock on 4650-4699)

- **Signature:**
  - Rejected: a leading space, a body with one extra newline, a non-ASCII header, a blank secret, and duplicate header names with a bad first value.
  - Accepted: an upper-case hex digest, which is fine.
  - A validly signed JSON list is rejected.
- **Idempotency:**
  - The same wamid twice in one delivery counts once.
  - The same wamid with changed text in a later delivery is dropped.
  - An empty wamid is ignored.
  - A status repeated in one payload counts once.
  - A status carrying a new wamid plus the `msg:<id>` of an already-settled message is ignored, so it cannot hijack that message.
- **24-hour window:**
  - With `window_expires_at` NULL, a session message is refused and audited `send_refused`.
  - A closed window lets a template through but refuses a buttons message.
  - A garbage inbound timestamp does not close the window.
- **Opt-out:**
  - A reminder to an opted-out owner is refused through the engine.
  - A buttons message carrying the confirmation text is refused.
  - A payment template with no paid payment is refused.
  - A number Meta suppressed stays suppressed after the mobile is rewritten with spaces.
  - The confirmation goes exactly once through the engine.
- **No blind retry:**
  - 200 with no id leads to `unknown` and one POST, and the next send does not resend it.
  - The sequence hang, drop, 400 gives exactly 3 POSTs and 2 rows stored.
  - A wrong token is refused, the row is removed and the token is not named.
- **Pricing:**
  - Missing pricing, non-dict pricing, and a missing `billable` (recorded as None) are all handled.
  - A failed status after delivered stays delivered.
- **API base:** `http://127.0.0.1.example.com`, `http://localhost@example.com`, `ftp://127.0.0.1` and `http://[::2]` are all refused, with nothing stored.

## Findings

1. **Demo reset returns 500 once any message has gone through the Cloud channel.**
   - **Reproduce:** start the app with `RENEWALS_CHANNEL=whatsapp_cloud` against the mock, then call `POST /api/demo/reset`. It answers 500 "The demo could not be reset", and the log shows `sqlite3.IntegrityError: FOREIGN KEY constraint failed` at `app/seed.py:111` (`_empty`).
   - **Cause:** `app/channel/whatsapp_cloud.py` creates `wa_cloud_outbound` with `REFERENCES messages (id)` and `REFERENCES renewals (id)`, and `wa_cloud_inbound` with `REFERENCES renewals (id)`. These tables are not in `db.TABLES`, so `_empty` deletes `messages` and `renewals` while child rows still point at them.
   - **Impact:** this breaks the dry run the change's own go-live note describes (section 11) as soon as anyone resets. It also breaks any future path that deletes renewals or messages, such as retention.
   - **Fix:** it can be fixed inside the writer's own file, for example by dropping the FK clauses or adding `ON DELETE CASCADE`, or by reporting a hook for `app/seed.py`. Add a test for whichever fix is chosen.
   - The default simulator path is not affected: step 3 reset passed.

2. **Startup seeding sends through the Cloud API when the Cloud channel is on, and nothing reports it.**
   - **What I saw:** with `RENEWALS_CHANNEL=whatsapp_cloud` and an empty database, `run.py` seeds on start. The seeder drives the real engine (`app/seed.py`, cast members), which sends through `get_channel()`. The mock received **31 `POST /messages`** (templates, interactive and text) before any operator action.
   - **Risk:** with a real token and base address, starting the app on a fresh database would make real API calls (and possible spend) to the synthetic seed numbers. The seeder already refuses to reach Claude ("seeding must not reach Claude"), but nothing equivalent pins it to the simulator.
   - **Gaps:** this is not among the writer's open items or "hooks needed elsewhere" (go-live note section 12). The section 11 dry run does not warn about it either.
   - **Fix:** at minimum, report a hook so `app/seed.py` always uses `SimulatorChannel`, or the app refuses to seed when the channel is not the simulator. Also add a doc warning. Ideally the adapter also refuses the reserved synthetic number range.

3. **`process_webhook` raises `AttributeError` instead of `WebhookRejected` on validly signed but malformed shapes** (minor; only Meta can sign).
   - **Shapes that fail:** `entry` as an object, an `entry` item that is a string, `value` as a list, a `messages` item that is a string, and `interactive` as a string. They fail at `whatsapp_cloud.py:843`, `:858`, `:945` and `:949`.
   - **Impact:** the transaction rolls back, so nothing is stored. But the future route would answer 500 and Meta would keep redelivering. Type-check each level, or catch and turn the error into `WebhookRejected` or ignored.

4. **Nit: `billable` is stored as `int(bool(value))`**, so a string `"false"` is recorded as billable (True). Meta sends a boolean (to confirm), but storing only real booleans is safer, since this column feeds cost reporting.

5. **Note for the route owner: inbound delivery is at most once.**
   - `process_webhook` commits the wamid as seen before `handle_inbound` runs, and the note recommends answering 200 first and then running `handle_inbound`.
   - If `handle_inbound` then fails, Meta's redelivery is dropped as a duplicate and the owner's message is lost.
   - This should be stated as an open item in section 12. Not a code defect in this diff, because the route is not built.

6. **Nit:** the mock's `"hang"` behaviour leaves a `BrokenPipeError` traceback on stderr, because the client has already timed out. This is noise in test output only.

These items were checked and are **not** findings:
- The HTTP call runs inside the engine transaction. The writer reported this as an engine hook.
- `payment_received` and `policy_issued` are refused on the Cloud channel because of the demo lines. Seen in the dry run as 4 `send_refused`. It is documented in section 10 and is the intended fail-closed behaviour.
- An unknown `RENEWALS_CHANNEL` raises `ValueError`. The engine turns it into `send_refused`, which is tested.

## Doc lines for the orchestrator

- KNOWN_ISSUES (when the fix lands, or if it is accepted as-is): "With `RENEWALS_CHANNEL=whatsapp_cloud`, `POST /api/demo/reset` fails (FK from `wa_cloud_*` to `messages`/`renewals`); the simulator default is unaffected."
- KNOWN_ISSUES: "With `RENEWALS_CHANNEL=whatsapp_cloud`, start-up seeding on an empty database sends the demo cast's messages through the Cloud API; never start with a real token on a fresh database until the seeder is pinned to the simulator."
- go-live note section 12, hooks needed: add "`app/seed.py`: always seed through the simulator channel" and "the webhook route: inbound is at-most-once if `handle_inbound` fails after `process_webhook` commits".
- Gate: Claude-mode demo_check and llm_smoke were not run in this VM (no key); the local step must run them.
