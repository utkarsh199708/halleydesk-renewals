GATE PASSED

# Cloud gate: RR-80 premium segment (`rr-80-premium-segment`), round 3

Judged at `origin/rr-80-premium-segment` = `6b0a06a` (fix commits `cc63f00` tests, `98991aa` fix; then a merge of origin/main `19882b2`). Diff base: `origin/main...HEAD`. RR-68 has landed on main, so the branch is no longer stacked; origin/main is an ancestor of HEAD.

Claude-mode demo_check and llm_smoke were **not** run here: this VM has no Anthropic key. A separate local step runs them.

## Results

| Check | Result |
|---|---|
| Previous finding 1 (bad `relationship_manager` / `customer.vip` stops the import) | **Fixed.** Re-probed as before: the real 60-item sample feed plus malformed copies, through `import_due` inside `db.transaction`. The branch imports **62 of 62**; origin/main also imports 62 of 62. Before the fix, the branch imported 0 of 61. |
| Same probe, per value, through `RenewalDue.model_validate` | All accepted: `"Asha Rao"`, `{"name":5}`, `["x"]`, `7`, `True`, `{"name":{…},"phone_e164":5}`, vip `"maybe"`, `2`, `"yes"`, `"on"`, `1`. A non-object block is stored as `{"unreadable": …}`. None of them is premium or names a manager. Only `vip: true` is premium. |
| Related nit (lax `vip` coercion) | **Resolved.** `"yes"`, `"on"` and `1` are no longer premium, so they match the engine rule on a raw record. |
| Previous finding 2 (demo shows nothing of the feature) | **Unchanged.** Carried as a non-blocking follow-up (see below). |
| Scope of the fix commits | The fix touched only `app/models.py` and `tests/test_rr80_premium_segment.py`, both in the allowed list. Nothing was added outside scope. |
| Step 1: diff stat | 9 files. Only `app/engine/reminders.py` (5 lines) is outside the list; the previous gate already accepted it. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/**`, `scripts/*`, `.claude/**`, `app/ai`, `app/quotes`, `app/payments` or `web/`. |
| Step 2: full no-key pytest | **5161 passed**, 0 failed, 0 errors, in 172 s. It ran in full because `tests/conftest.py` imports the changed `app.models`, so every test file imports it. The real-Chrome ui_smoke tests ran and passed. |
| `tests/test_hygiene.py` alone | 35 passed |
| Step 3: simulated demo_check (port 4651, temp DB under /tmp, throwaway code) | **15/15 passed**. Server stopped afterwards and the port was checked closed. |
| Step 4: new tests against base | Against a `git archive origin/main` copy, the file fails at collection (`app.engine.rm_route` missing). Against branch HEAD with the pre-fix `app/models.py` (`98991aa^`), all **15 new round-3 tests fail** and the other 56 pass. On the branch, all 71 pass. |
| Step 4: adversarial, engine path (import, then `reminders.send_reminder`) | 6 of 6 correct, detailed below. |
| Step 5: `git merge-tree --write-tree origin/main HEAD` | Clean (tree `65f201c`). No conflicting files. |

Adversarial probes (each item imported through `import_due`, then reminded as the operator):

1. Land Rover owner with `relationship_manager: "Asha Rao"`: premium. The manager comes from the v2.0 dealer list (Tara Example, sample RM). One `rm_notified` entry is made and the reminder is held.
2. Land Rover owner with `{"name": 5, "phone_e164": 9}`: same result as probe 1, via the dealer-list fallback.
3. Tata owner with `vip: "yes"`: not premium. No entry is made and the reminder is sent.
4. Tata owner with `vip: 1`: not premium. The reminder is sent.
5. Tata owner with `vip: true` and `relationship_manager: ["x"]`: premium. The manager comes from the dealer list (Nisha Sample, sample RM). The entry is made and the reminder is held.
6. Tata owner with `vip: "true"` (a string) and a valid named manager: not premium. The reminder is sent.

## Findings

(none blocking)

## Follow-ups for the orchestrator (non-blocking)

- **Previous finding 2, carried over:** the demo still shows nothing of the feature in the UI.
  - On the simulated demo, the API reports `premium: true` for all 8 Land Rover rows (dealer DLR-L03). Case detail shows `relationship_manager: {premium, reason: "Land Rover", manager: Tara Example (sample RM), phone masked}`.
  - `/api/console/rm-notifications` is empty, because every seeded premium case is already past its first message.
  - `web/js/*` reads none of these fields, and it was outside the writer's scope.
  - A follow-up ticket for the console UI and a seeded fresh premium case is suggested.
- **`app/engine/reminders.py`** (5 hook lines, after the consent and opt-out checks) is outside the original file list. It will need merging alongside the rr-bug-engine-optout and rr-96 branches.

## Doc lines to add

- KNOWN_ISSUES (orchestrator to add): "RR-80: the premium segment, relationship manager and first-contact hold are visible through the console API only (`premium`, `relationship_manager`, `/api/console/rm-notifications`). The console UI does not show them yet, and the demo seed has no premium case still waiting for its first contact."
