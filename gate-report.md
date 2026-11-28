GATE FAILED

# Gate report: RR-80 premium segment (`rr-80-premium-segment`), round 2

Checked out read-only at `origin/rr-80-premium-segment` = `dc48e9d`. The diff judged is `git diff origin/main...HEAD`. The branch now contains origin/main, which already includes rr-68-posp.
The fix commits for this round are `e680daa` (tests) and `d5f9927` (fix). `d5f9927` touches only `app/engine/rm_route.py` and `app/policy/segment.py`, both on the writer's list. The rest is merges of origin/main.
Claude-mode demo_check and llm_smoke were NOT run here, because this VM has no Anthropic key. A separate local step runs them.

## Results

| Step | Result |
|---|---|
| 1. Diff stat vs origin/main | 9 files. `app/api/console.py`, `app/engine/rm_route.py` (new), `app/models.py`, `app/policy/segment.py` (new), `app/seed.py`, `app/v2/importer.py`, `app/v2/mock.py` and `tests/test_rr80_premium_segment.py` (new) are on the list. One file is not: `app/engine/reminders.py`, with 5 additive hook lines (an import, plus the hold called from `can_send` after the opt-out check). That came from round-1 commit `2232bd3`, and the previous gate saw it and did not flag it. This round's fix does not touch it. No edits to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/**, scripts/*smoke*, scripts/demo_check.py, app/ai/*, app/quotes/*, app/payments/* or web/js/console.js. |
| 2. Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 .venv/bin/python -m pytest -q -p no:cacheprovider`) | **4860 passed** in 183 s, exit 0. Nothing failed and nothing was skipped. |
| 2b. tests/test_hygiene.py + tests/test_rr80_premium_segment.py | 91 passed |
| 3. Simulated demo_check (127.0.0.1:4651, temp DB, throwaway code) | **15/15 passed**. The server was stopped afterwards and the port no longer answers. |
| 4a. New RR-80 test file against `git archive origin/main` | Fails to collect: `app.engine.rm_route` does not exist on main. This is correct. |
| 4b. The round-2 tests against the pre-fix tree (`e680daa`) | 11 failed and 45 passed: the protocol-only adapter test, 6 punctuation tests, 2 non-text-name tests and 2 phone tests. On the branch all 56 pass. |
| 4c. Re-check of previous finding 1 (protocol-only adapter) | **Fixed.** See below. |
| 4d. Re-check of previous finding 2 (make spellings) | **Fixed.** |
| 4e. Re-check of previous finding 3 (demo visibility) | **Not addressed. Unchanged.** |
| 4f. Re-check of previous finding 4 (manager block validation) | **Fixed in `rm_route`.** But the stricter model behind it causes the new blocking finding 1 below. |
| 4g. Adversarial probes (38 cases, engine + HTTP) | 37 behaved as intended. The one odd case is not reachable through the model. One new defect was found through the import path (finding 1). |
| 5. `git merge-tree --write-tree origin/main HEAD` | Clean, exit 0. origin/main is an ancestor of HEAD. No conflicts. |

### Previous findings, re-probed

1. **Protocol-only adapter (was blocking): fixed.** `manager_for` now uses `getattr(get_adapter(), "relationship_manager_for", None)` and calls it only when it is callable.
   - I re-ran the original probe: `app.v2.get_adapter` patched to an adapter with only `fetch_renewals_due`, `push_status` and `push_renewed_policy`, and a Jaguar case with no manager block.
   - `GET /api/console/renewals` returns 200.
   - The detail returns `relationship_manager == {"premium": true, "reason": "Jaguar", "manager": null}`.
   - `POST .../remind` is refused with the HELD reason, and `/api/console/rm-notifications` lists the case with `manager: null`.
   - `import_due` with that adapter and 3 records (a Jaguar without a block, a default record, and a `customer.vip: true` record) imports all 3 and makes 2 `rm_notified` entries. Nothing is rolled back.
   - An adapter whose `relationship_manager_for` attribute is `None` also gives no manager, without crashing.
   - The writer's own test for this only imports an empty feed. My probe covers the populated case.
2. **Make spellings (was minor): fixed.** `_norm` now keeps letters and digits only, and "Range Rover" was added to `PREMIUM_MAKES`.
   - Premium now: `Land-Rover`, `Jaguar-Land Rover`, `Range Rover`, `RANGE-ROVER`, `Land Rover`, `Land​Rover`, `Jaguar_Land_Rover`, `J L R`, `jaguar.`, `" Land  Rover\t"`.
   - Not premium: `Tata`, `Maruti`, `Rover`, `Land`, `Jag`, `Landrover Tata`, `""`, `-`, `None`, `5`.
   - A raw dict with `make: ["Jaguar"]` counts as premium, because the list is turned into text first. `Vehicle.make` is `str` in the model, so this cannot arrive through the adapter. Not a finding.
   - Through the raw engine path, `customer.vip` must be exactly `True`: "true", 1, "yes" and "True" are not premium.
3. **Demo visibility (was minor or follow-up): unchanged.**
   - After `/api/demo/reset` on the running server, `GET /api/console/rm-notifications` returns `{"items":[]}`.
   - `app/data/v2_renewals_due.json` contains no `vip` key, and neither it nor `scripts/gen_demo_feed.py` changed.
   - The console UI still does not render the manager, which was out of scope. The orchestrator should decide whether this is a follow-up ticket.
4. **Manager block validation (was a nit): fixed in `rm_route.manager_for`.**
   - A non-text name (`5`, `["x"]`, `True`), a blank name or an invisible-only name is treated as no name, and the dealer list is asked instead.
   - `phone_e164` is kept only when it matches `+` and 8 to 15 ASCII digits, with spaces and invisible characters dropped first.
   - Rejected and blanked: "call me", fullwidth digits, 7 digits, 16 digits, and a number with no `+`.
   - `"+91 98765​43210"` is kept as `+919876543210`.

## Findings

1. **One badly shaped `relationship_manager` block or `customer.vip` value in the v2.0 feed now stops the whole import** (blocking, small fix). This is the same kind of failure as last round's finding 1, but in the model layer.
   - `app/models.py` adds `RenewalDue.relationship_manager: RelationshipManager | None`, whose `name` and `phone_e164` are `str | None`, and `Customer.vip: bool | None`.
   - Before this change, `_Open` (`extra="allow"`) kept any such value unread. Now pydantic refuses it.
   - Values that make `RenewalDue.model_validate` raise `ValidationError` on the branch but are accepted on origin/main:
     - `relationship_manager: "Asha Rao"`
     - `relationship_manager: {"name": 5}`
     - `relationship_manager: ["x"]`
     - `customer.vip: "maybe"`
     - `customer.vip: 2`
   - `MockAdapter.fetch_renewals_due` (`app/v2/mock.py:125`) validates every item while building the page, so one such item makes the call raise.
   - Reproduced through `import_due` inside `db.transaction`, with the real sample feed (60 items) plus one copy carrying `relationship_manager: "Asha Rao"`:
     - **branch:** `ValidationError`, **0 of 61** rows imported;
     - **origin/main:** 61 of 61 imported.
   - At startup, `app/main.py:88-95` logs "demo data could not be loaded" and runs with an empty book.
   - The sibling RR-68 field avoids this on purpose: `RenewalDue._person_block_never_stops_the_import` (`app/models.py`, a before-validator on `qualified_person`), and `QualifiedPerson.role: Any`.
   - `rm_route.manager_for` already validates name and phone, and `segment.reason` already reads `vip` with `is True`. The model-level types add nothing except this failure mode.
   - Fix: copy the RR-68 pattern.
     - Add a before-validator on `relationship_manager` that keeps a non-object as `{"unreadable": value}` (or drops it).
     - Type `RelationshipManager.name` and `phone_e164` as `Any = None`.
     - Type `Customer.vip` as `Any = None`.
   - Add a test that imports a feed holding one such malformed item next to good ones, and checks that every good item is imported.
   - A related nit that this fix also resolves: in lax mode the model turns `vip: "yes"`, `"on"` or `1` into `True` (premium), while the engine's own rule on a raw record treats those as not premium.
2. **Demo still shows nothing of the feature** (minor or follow-up; carried over unchanged from previous finding 3). See above. It is the orchestrator's call whether this blocks the change or becomes a follow-up ticket.

Note: `app/engine/reminders.py` (5 additive lines, from round 1) is outside the writer's "Files you may change" list. The previous gate accepted it, and the hook is small and correct: it runs after the consent and opt-out checks. It is listed here so the orchestrator knows that file will need merging alongside the rr-bug-engine-optout and rr-96 branches.

## Doc lines for the orchestrator

- KNOWN_ISSUES (if finding 2 is deferred): "RR-80: the console UI does not show the named relationship manager or the RM notification list yet (JSON API only: `relationship_manager` on the case detail, `GET /api/console/rm-notifications`). In the demo, every premium (Land Rover, DLR-L03) case already has seeded history, so none is held and the notification list is empty after reset. No demo record carries `customer.vip`."
- Config note: "Premium makes are `PREMIUM_MAKES` in `app/policy/segment.py` (Land Rover, Range Rover, Jaguar, Jaguar Land Rover, JLR), plus `RENEWALS_PREMIUM_MAKES` (comma separated). Matching ignores case, spaces, punctuation and invisible characters."
