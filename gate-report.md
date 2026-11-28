GATE PASSED

# Cloud gate: RR-80 premium segment (`rr-80-premium-segment`), round 3 (re-gate after a fix round)

Judged read-only at `origin/rr-80-premium-segment` = `41771e0`. The diff base is `origin/main` = `a49633d`. origin/main is an ancestor of HEAD, and `origin/rr-68-posp` is already in main, so the branch is no longer stacked.

**What changed since the last passing gate.** The last passing gate was branch `gate-rr-80-premium-segment-r5`, which judged `e376d59` and passed. Since then the branch has only merged `origin/main`: `9b7f02a` brought in RR-78 (transcript audit) and RR-20 (v2 pricing and issuance clients), and `41771e0` is a branch sync. There is no new writer commit. `diff <(git diff 97daf13...e376d59) <(git diff origin/main...HEAD)` is empty, so the writer's own diff is byte-identical to the one the last gate passed. This round therefore checks how the writer's change interacts with what the merge brought in.

**Claude-mode demo_check and llm_smoke were NOT run here.** This VM has no Anthropic key. A separate local step runs them.

## Results

| # | Check | Result |
|---|---|---|
| 0 | Previous findings for this round | **None listed.** The gate prompt's "PREVIOUS FINDINGS" list is empty. The last gate report (`gate-rr-80-premium-segment-r5`) passed with no blocking findings, so there is no finding to reproduce. Its fixed items were re-probed (row 6). |
| 1 | Diff stat `origin/main...HEAD` | 9 files, +755/−4: `app/api/console.py`, `app/engine/reminders.py`, `app/engine/rm_route.py` (new), `app/models.py`, `app/policy/segment.py` (new), `app/seed.py`, `app/v2/importer.py`, `app/v2/mock.py`, `tests/test_rr80_premium_segment.py` (new). This is unchanged from the last gate. Out of list: only `app/engine/reminders.py` (a 5-line hook), which earlier gates accepted. Nothing touches tests/test_hygiene.py, tests/hygiene_hashes.json, docs/**, scripts/*smoke*, scripts/demo_check.py, app/ai/*, app/quotes/*, app/payments/*, web/js/console.js or .claude/**. |
| 2 | Targeted no-key pytest | **4888 passed**, 0 failed, 174 s, over 74 test files:<br>• every test file that imports `rm_route`, `segment`, `reminders`, `api.console`, `v2.mock`, `v2.importer`, `seed` or `models`;<br>• every `test_rr20_*` and `test_rr78_*` file (the merged-in modules);<br>• `tests/test_hygiene.py`;<br>• `tests/test_rr80_premium_segment.py`.<br>The full suite was not run: no writer commit touched a file outside the original list this round, and this is round 3. |
| 2b | `tests/test_hygiene.py` on its own | 35 passed |
| 3 | Simulated demo_check (127.0.0.1:4651, temp DB under /tmp, throwaway code) | **15/15 passed.** The server was stopped (run.py plus its `python -m app` child). The port then refused connections (curl exit 7), and the temp DB was removed. |
| 4a | New test file against a `git archive origin/main` copy | Fails at collection (`app.engine.rm_route` is missing), as expected. |
| 4b | Adversarial probes (14 cases through the real HTTP and engine paths, using the repo's test fixtures, run from scratch outside the repo) | **14/14 behave as intended.** Details below. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | **Clean** (tree `68d2ed0`), exit 0, no conflicting files. Also clean against origin/rr-96-fewer-messages, rr-75-grievances, rr-74-hindi, rr-85-owner-self-service, rr-12-tata-fit, rr-bug-engine-optout and rr-bug-console-js. |
| 6 | Live simulated demo, over HTTP | **Book:** 60 rows, 8 `premium: true`, all dealer DLR-L03 (ids 32, 34, 2, 13, 27, 29, 55, 57).<br>**Detail of #32:** `relationship_manager = {premium: true, reason: "Land Rover", manager: Tara Example (sample RM), phone "+91 •••••••193"}`.<br>**`/api/console/rm-notifications`:** `{"items": []}` with the cookie, 401 without it.<br>**RR-78 `/api/review/transcripts/32` and `/33`:** 200, and neither contains the manager's phone, the manager's name or a `relationship_manager` key. |

### Adversarial probes (`probe_rr80.py`, kept outside the repo)

**Hold rule over HTTP**
- Five premium cases: make `JAGUAR`, `Range-Rover` or `j.l.r`, a Tata with `customer.vip: true`, and `Land Rover` (with a no-break space).
- For each one, `/remind` twice and then `/reminders/bulk`: every call is refused with HELD, 0 messages are sent, and exactly 1 RM notification is made.

**Default path over HTTP**
- Five cases: make `Rover`, `Jaguarx` or `Land`, and a Tata with `vip` set to the string `"true"` or to `1`.
- Each one is sent, with no RM notification.

**Owner writes first**
- A Jaguar owner with a manager block writes first. The assistant answers, the state leaves `due`, and `blocked()` no longer returns HELD.

**Configuration**
- With `RENEWALS_PREMIUM_MAKES=" Mercedes-Benz , ,"`, make `MERCEDES BENZ` is held.
- With the variable unset, it is not held.

**Masking, including the merged RR-78 endpoints**
- A held case's synthetic RM phone never appears in clear in any of: case detail, `/rm-notifications`, `/api/review/transcripts/{id}`, `/api/review/transcripts`.

**Malformed v2.0 data through the importer**
- Four records:
  - a block with `{"name": ["x"], "phone_e164": 9}`
  - `relationship_manager: "RM"` with `vip: "yes"`
  - `relationship_manager: 42`
  - a VIP Tata
- All 4 are imported and 4 notifications are made, with no manager named where the block is unreadable. Nothing crashes.

## Findings

(none)

## Non-blocking notes for the orchestrator (carried over, unchanged)

1. **Scope:** `app/engine/reminders.py` is outside the original file list. It holds 1 import and a 3-line hook in `blocked()`, after the consent and opt-out checks. Earlier gates accepted it. Please acknowledge it.
2. **Contract:** `customer.vip` and `relationship_manager` are not yet named in `app/v2/validate.RENEWAL_DUE` or in docs/v2-adapter-contract.md, so the strict check lists them as `extra_fields`. The RR-20 merge edited that doc but did not add them.
3. **Visibility:**
   - The console UI shows nothing of the feature; it is visible through the API only.
   - No seeded premium case is still waiting for its first contact, so `/rm-notifications` is empty after a reset.
   - The hold is checked before "a person has this conversation".

## Doc lines to add

- KNOWN_ISSUES: "RR-80: the premium segment, relationship manager and first-contact hold are visible through the console API only (`premium`, `relationship_manager`, `/api/console/rm-notifications`). The console UI does not show them yet, and the demo seed has no premium case still waiting for its first contact."
- KNOWN_ISSUES: "RR-80: the RR-16 scheduler skips a held premium case silently (no queue row, no audit row). The RM entry is made at import, or on the first refused operator remind."
- Contract follow-up: "docs/v2-adapter-contract.md and `app/v2/validate.RENEWAL_DUE` should name `customer.vip` (boolean, optional) and `relationship_manager` {name, phone_e164} (optional, any shape kept). Until then the strict check lists them as extra fields."
- Not run here (no key): Claude-mode demo_check and llm_smoke. The local step runs them.
