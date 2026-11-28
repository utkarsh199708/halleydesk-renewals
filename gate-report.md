GATE PASSED

# Cloud gate: RR-80 premium segment (`rr-80-premium-segment`), round 3 (re-gate after a fix round)

Judged read-only at `origin/rr-80-premium-segment` = `e376d59`. The diff base is `origin/main` = `97daf13`. origin/main is an ancestor of HEAD, so the branch is no longer stacked.

Since the last passing gate (`6b0a06a`), the branch has:
- merged origin/main twice (`9bb2486`, `e376d59`), which brought in RR-16 (scheduler, the `can_send` -> `blocked()` split) and RR-19 (strict v2.0 check, `import_due_report`);
- received three fix commits:
  - `178f37b`: `blocked()` returns the hold reason as a string. Adds tests for the gate and the scheduler.
  - `c34aa6d`: adds `customer.vip` / `relationship_manager` to the strict-check table in `app/v2/validate.py`.
  - `7447972`: reverts `c34aa6d` and moves the mock's manager injection from `rebase_item` to page-serving time (`with_manager`).

**Claude-mode demo_check and llm_smoke were NOT run here.** This VM has no Anthropic key. A separate local step runs them.

## Results

| # | Check | Result |
|---|---|---|
| 0 | Previous findings list for this round | **Empty** (the gate prompt listed none). The last gate report (round 3 on branch `gate-rr-80-premium-segment-r4`, at `6b0a06a`) passed with no blocking findings. I re-checked its fixed items after the merges (rows 7–9). |
| 1 | Diff stat `origin/main...HEAD` | 9 files, +755/-4: `app/api/console.py`, `app/engine/reminders.py`, `app/engine/rm_route.py` (new), `app/models.py`, `app/policy/segment.py` (new), `app/seed.py`, `app/v2/importer.py`, `app/v2/mock.py`, `tests/test_rr80_premium_segment.py` (new). Out of list: only `app/engine/reminders.py`, accepted at earlier gates. Fix `178f37b` changes it again (`return False, held_reason` -> `return held_reason`, plus 2 docstring lines) to fit the RR-16 split. `app/v2/validate.py` was edited in `c34aa6d` and reverted in `7447972`, so its net diff is zero. Nothing touches tests/test_hygiene.py, tests/hygiene_hashes.json, docs/**, scripts/*smoke*, scripts/demo_check.py, app/ai/*, app/quotes/*, app/payments/*, web/js/console.js or .claude/**. |
| 2 | Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 .venv/bin/python -m pytest -q -p no:cacheprovider`) | **6540 passed**, 0 failed, 0 skipped, 299 s. Run in full because the fix touched `app/engine/reminders.py`, which is outside the original list. The real-Chrome ui_smoke tests ran and passed. |
| 2b | `tests/test_hygiene.py` + `tests/test_rr80_premium_segment.py` | 108 passed |
| 3 | Simulated demo_check (127.0.0.1:4651, temp DB under /tmp, throwaway code) | **15/15 passed**. Server stopped: run.py re-execs as `python -m app`, so I stopped it by PID, and the port no longer answers (curl exit 7). The temp DB was removed. |
| 4a | New test file against a `git archive origin/main` copy | Fails at collection (`app.engine.rm_route` missing), as expected. |
| 4b | HEAD's tests against the pre-fix tree `9bb2486` (the merge, before `178f37b`/`7447972`) | **6 failed**: 5 RR-80 tests and main's `test_rr19_validate::test_the_live_mock_feed_passes_the_strict_check_too`. The RR-80 tests: console shows the manager, bulk does not bypass, the send path holds, book/detail report the hold, and `blocked()` returns a string. The two console tests failed with HTTP 500 (an unhandled error on remind/bulk). Cause: after the merge, `blocked()` returned the tuple `(False, HELD)` as a "reason". All of these pass on HEAD. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | **Clean** (tree `945a99c`), exit 0, no conflicting files. Also clean against origin/rr-96-fewer-messages, rr-75-grievances, rr-74-hindi, rr-85-owner-self-service, rr-12-tata-fit, rr-bug-engine-optout and rr-bug-console-js. |
| 6 | Adversarial probes (17 cases; engine, scheduler and HTTP paths) | 17/17 behave as intended. Details below. |
| 7 | Earlier fixes still hold after the merges | Malformed `relationship_manager` (`"Asha Rao"`) is kept as `{"unreadable": …}`, the record is not premium, and the import is not stopped. A protocol-only adapter imports 3/3 with 2 notifications. `vip: "true"` (string) is not premium. Opt-out and no-consent still come before the hold. |
| 8 | HTTP on the live simulated demo | Book: 60 rows, 8 `premium: true` (all DLR-L03, all past the first message, `contactable: false` for their normal reasons). Detail of #32 shows `relationship_manager = {premium, reason: "Land Rover", manager: Tara Example (sample RM), phone masked}`. `/api/console/rm-notifications` returns `{"items": []}` with the cookie and 401 without it. |
| 9 | Default path unchanged | Tata / `Rover` / `vip: "true"` cases are sent by the scheduler tick (1 message, `reminder_sent`). The demo_check hero path is 15/15. |

### Adversarial probes, by rule this round touched

**Scheduler (`tick()` -> `reminders.blocked`)**
- Land Rover, `customer.vip: true` (Tata) and `Range-Rover`: none is sent, no `reminder_queue` row is made, and the tick writes no audit row. `blocked()` gives the HELD string.
- Control cases `vip: "true"` and `Rover 75` are sent.

**Quiet hours, with the scheduler on (21:00–09:00, send time 22:30)**
- The tick queues the plain case and not the premium one.
- An operator `POST /remind` on the premium case in quiet hours is refused with HELD. It is not queued, and it makes exactly 1 RM notification.
- The 09:01 tick sends only the plain case. The premium case still has 0 messages.

**`blocked()` / `can_send()` return types**
- Premium due gives HELD (str).
- Premium + opted out gives `Opted out`.
- Premium + no consent gives `No consent, not contacted`.
- VIP gives HELD.
- Default gives `None` / `(True, None)`.
- `ok` is always a bool and the reason is always a str or None.
- A premium case that is `engaged` (the owner wrote first) gives "The owner has replied…". A premium case that is `reminded` with 1 sent gives `None`, so it is in the normal flow.

**Strict check / mock**
- The served mock page has 60 items. 8 of them carry `relationship_manager`, all DLR-L03.
- Every served item passes `check_renewal_due`.
- Neither the raw sample file nor `rebase_item` output contains `relationship_manager`.
- `parse_renewal_due` accepts `customer.vip: true`, `relationship_manager: "Asha Rao"` and a full block with make `JLR`. It keeps them and lists them as `extra_fields`.
- `import_due_report` through a strict-parsing adapter: 3 added, 2 notified (VIP and Jaguar), and a tick then sends only the default case.

## Findings

(none blocking)

## Non-blocking notes and follow-ups for the orchestrator

1. **Scope:** `app/engine/reminders.py` stays outside the original list. Earlier gates accepted it. This round's change to it is only the 1-line return-type fix that the RR-16 `blocked()` split required, plus docstring lines. It merges cleanly with rr-bug-engine-optout and rr-96. Please acknowledge it.
2. **Contract table:** with the RR-19 strict check, `customer.vip` and `relationship_manager` are not named in `app/v2/validate.RENEWAL_DUE`. A real v2.0 feed's premium records are therefore accepted and kept, but listed as `extra_fields` in their `record_imported` audit row. The writer added them in `c34aa6d` and reverted that in `7447972`, which keeps the contract table and docs/v2-adapter-contract.md in step: docs/ is out of the writer's scope. A follow-up should add both fields to the contract doc and the table together.
3. **Test quality (minor):** the new `test_the_scheduler_does_not_send_the_first_reminder_to_a_due_premium_case` also passes on the pre-fix tree `9bb2486`, because a truthy tuple still read as "blocked". The bug is caught by the companion test `test_blocked_returns_a_plain_reason_string_for_a_held_premium_case` and by the console tests, so coverage is fine.
4. **Carried over from earlier rounds:**
   - The UI still shows nothing of the feature. It is visible through the API only, and no seeded premium case is still waiting for its first contact.
   - The hold is checked before "a person has this conversation".

## Doc lines to add

- KNOWN_ISSUES: "RR-80: the premium segment, relationship manager and first-contact hold are visible through the console API only (`premium`, `relationship_manager`, `/api/console/rm-notifications`). The console UI does not show them yet, and the demo seed has no premium case still waiting for its first contact."
- KNOWN_ISSUES: "RR-80: the RR-16 scheduler skips a held premium case silently (no queue row, no audit row). The RM entry is made at import, or on the first refused operator remind."
- Contract follow-up: "docs/v2-adapter-contract.md and `app/v2/validate.RENEWAL_DUE` should name `customer.vip` (boolean, optional) and `relationship_manager` {name, phone_e164} (optional, any shape kept). Until then the strict check lists them as extra fields."
- Not run here (no key): Claude-mode demo_check and llm_smoke. The local step runs them.
