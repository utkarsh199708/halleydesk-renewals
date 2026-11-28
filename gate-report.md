GATE FAILED

# Cloud gate: RR-18 WhatsApp Cloud API channel adapter (`rr-18-whatsapp-cloud`), round 2

Head checked: `7e434b2` (detached at origin/rr-18-whatsapp-cloud). Diff judged: `git diff origin/main...HEAD`.
No Anthropic key was present, and every suite ran under `env -u ANTHROPIC_API_KEY`. The Claude-mode demo_check and llm_smoke were **not** run here. A separate local step runs them.

The gate fails on one minor item: finding 1 below, a partial fix of round-1 finding 3. Everything else passes.

## Results

| Step | Result |
|---|---|
| 1. Scope (`--stat`) | 26 files. One file is outside the writer's list: `app/seed.py`, 3 lines. It is a hook the round-1 gate asked for, and it is described in go-live note section 12. Justified, not a finding (see notes). Nothing touches `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py` or `docs/KNOWN_ISSUES.md`. |
| R1-1 Demo reset after Cloud sends | **PASS.** Over real HTTP: app on 127.0.0.1:4653 with `RENEWALS_CHANNEL=whatsapp_cloud`, mock on 4652. Three console reminders went through the mock and left 3 `wa_cloud_outbound` rows. `POST /api/demo/reset` answered 200 and the rows cascaded to 0. A second reset also answered 200. Two Cloud sends after the reset (ids reused) succeeded. No `IntegrityError` and no traceback in the log. |
| R1-2 Seeding through the Cloud API | **PASS.** Startup seed on an empty DB sent **0** POSTs to the mock (round 1: 31). A demo reset sent 0 POSTs. The new `simulator_only()` pin is released on exception, works when nested, and is released when `seed.reset()` raises. The synthetic-number refusal off loopback held for 3 number spellings × 5 bases (`localhost.evil.invalid`, `127.0.0.1.nip.invalid`, `evil.invalid#@127.0.0.1`, `127.0.0.1@evil.invalid`, `graph.invalid`): every case was refused and no message row was stored. Every seed mobile matches the synthetic range. A real-looking number (`919812345678`) and a 13-digit number are not flagged. |
| R1-3 Malformed signed shapes | **PARTIAL.** All 5 round-1 shapes and the writer's 14 parametrised shapes now pass. 11 of 15 new adversarial shapes pass. **4 still raise** (finding 1). |
| R1-4 `billable` | **PASS.** `"false"`, `"1"`, `0`, `None` and `{}` are stored as NULL. `False` is stored as False and `True` as True. |
| R1-5 At-most-once inbound | **PASS (doc).** Stated in section 3 and as an open item in section 12. |
| R1-6 Mock `"hang"` BrokenPipe noise | **PASS.** Three hang/timeout cycles left nothing on stderr. |
| 2. Full no-key pytest | **4814 passed**, exit 0, in 248 s. None failed or skipped, including the ui_smoke tests. Required because `app/seed.py` is outside the original file list. |
| 2b. `tests/test_hygiene.py` alone | 35 passed |
| 3. Simulated demo_check (127.0.0.1:4651, `RENEWALS_CHANNEL` unset) | **15/15 passed.** Server stopped, 0 tracebacks. |
| 4. New tests vs base | On an `origin/main` copy, all 3 `test_rr18_*` files fail at collection (the module does not exist). On the round-1 code (`fdcc432`), 21 of 25 tests in `tests/test_rr18_gate_fixes.py` fail, and the 4 that pass are allowed. On the branch, all pass. |
| 5. `git merge-tree --write-tree origin/main HEAD` | Clean (`7850a594…`), no conflicts |

## Findings

1. **`process_webhook` still raises (a 500 at the future route) on some validly signed but malformed bodies. The fix's own doc says this never happens** (minor; only Meta can sign).
   - Go-live note section 3 now says such a body "is counted as ignored, never a 500".
   - These four bodies still raise, through the engine path (`process_webhook` with a correct `X-Hub-Signature-256`):
     - `statuses[].pricing.category` set to an object: `sqlite3.ProgrammingError: Error binding parameter 1: type 'dict' is not supported` at `app/channel/whatsapp_cloud.py:927`.
     - `statuses[].pricing.pricing_model` set to a list: the same error at `:927`.
     - `statuses[].pricing.type` set to an object: the same error at `:927`.
     - `statuses[].biz_opaque_callback_data` set to `"msg:²"`: `ValueError: invalid literal for int()` at `:909`. The cause is that `str.isdigit()` accepts non-ASCII digits that `int()` rejects.
   - The transaction rolls back, so nothing is stored. But the route would answer 500 and Meta would keep redelivering. That is the exact effect round-1 finding 3 was about.
   - **Fix (writer's own file):**
     - Pass the three pricing fields through `_text()`, as the template and quality fields already are.
     - Check the callback with `callback[4:].isascii() and callback[4:].isdigit()`.
     - Add these four shapes to `test_a_signed_but_malformed_shape_is_ignored_not_a_crash`.

## Notes (not findings)

- **`app/seed.py` hook.** The change is an import plus `simulator_only()` on `reset()` and `seed_if_empty()`. It is additive, a few lines, and reported in go-live note section 12, so it meets the "additive hook lines" rule. The owner of `app/seed.py` should know about it, in case another wave branch rewrites the seed file (for example rr-82-multi-tenant, which adds synthetic tenants to the seed data).
- **`app/channel/__init__.py`.** It grew to about 35 lines with the pin (a lock, a counter and a context manager). That is more than "a few lines", but it is all part of the channel factory, which the task allows.
- **The pin is process-wide.** While a demo reset runs, any other thread's `get_channel()` gets the simulator even if the Cloud channel is set. This only matters for a concurrent send during a demo reset, which also wipes the database. Startup seeding finishes before the app serves. Acceptable, and consistent with the section 11 warning.
- **Artifact of my own probing, not a product defect.** I restarted the mock while a stale app server was still running. The mock's wamid counter (`wamid.MOCK-000001`…) then repeated, which hit `wa_cloud_outbound.wamid UNIQUE` after the HTTP send. The engine reported "The channel failed (IntegrityError)" even though the mock had received the message. Real Meta wamids are unique, so this cannot happen against the real service. A mock that keeps its counter across restarts would make manual dry runs more robust.
- **Existing databases.** `CREATE TABLE IF NOT EXISTS` will not add `ON DELETE CASCADE`, or the new `wa_cloud_status_events` key, to a database created by the round-1 code. Nothing was deployed, so this has no impact today. A real migration belongs to rr-21-postgres, as section 12 already says.

## Doc lines for the orchestrator

- RR-18 round 2: the demo reset with the Cloud channel on, seeding pinned to the simulator, the `billable` check, the mock hang noise and the at-most-once open item are all fixed and verified.
- One minor item remains: four signed but malformed status shapes (pricing sub-fields that are not strings, and a callback id with non-ASCII digits) still raise instead of being ignored.
- Claude-mode demo_check and llm_smoke are still to run in the local key step.
