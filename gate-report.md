GATE PASSED

# Cloud gate: RR-80 premium segment (`rr-80-premium-segment`), round 3 (re-gate), report branch r7

Judged read-only at `origin/rr-80-premium-segment` = `a9d0a1d`. The diff base is `origin/main` = `c45c29d`. origin/main is an ancestor of HEAD, and RR-68 is already on main, so the branch is no longer stacked.

**What changed since the last passing gate.** The last passing gate (branch `gate-rr-80-premium-segment-r6`) judged `41771e0`. Since then the branch has only merged `origin/main` (`9f9d991`, `a9d0a1d`) and has no new writer commit. `diff <(git diff a49633d...41771e0) <(git diff origin/main...HEAD)` is empty, so the writer's diff is byte-identical to the one that passed. The merge from main brought in RR-134 security nits and a CI change. It touched only `.github/workflows/ci.yml`, `docs/**`, `tests/eval/test_providers_guards.py` and `tests/test_security_pack_docs.py`, with no `app/` code.

**Claude-mode demo_check and llm_smoke were NOT run here.** This VM has no Anthropic key. A separate local step runs them.

## Results

| # | Check | Result |
|---|---|---|
| 0 | Previous findings | **None listed.** The prompt's "PREVIOUS FINDINGS" list is empty, and the last gate (r6) passed with no findings, so there was nothing to reproduce. The earlier fixed items were re-probed (row 4b). No writer commit since the last gate, so nothing was added outside scope. |
| 1 | Diff stat `origin/main...HEAD` | 9 files, +755/−4: `app/api/console.py`, `app/engine/reminders.py`, `app/engine/rm_route.py` (new), `app/models.py`, `app/policy/segment.py` (new), `app/seed.py`, `app/v2/importer.py`, `app/v2/mock.py`, `tests/test_rr80_premium_segment.py` (new). Unchanged from the last gate. The only file outside the list is `app/engine/reminders.py`: 1 import and a 3-line hook in `blocked()`, after the consent and opt-out checks. Earlier gates accepted it. Nothing touches tests/test_hygiene.py, tests/hygiene_hashes.json, docs/demo-script.md, scripts/*smoke*, scripts/demo_check.py, app/ai/*, app/quotes/*, app/payments/*, web/js/console.js or .claude/**. |
| 2 | Targeted no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 .venv/bin/python -m pytest -q -p no:cacheprovider …`) | **4630 passed**, 0 failed, 169 s, over 63 test files:<br>• every test file that imports `rm_route`, `segment`, `reminders`, `api.console`, `v2.mock`, `v2.importer`, `seed` or `models`;<br>• `tests/test_rr80_premium_segment.py`;<br>• `tests/test_hygiene.py`;<br>• the two test files the main merge changed (`tests/test_security_pack_docs.py`, `tests/eval/test_providers_guards.py`).<br>The full suite was not run: no fix commit touched a file outside the original list, and this is round 3. |
| 2b | `tests/test_hygiene.py` on its own | 35 passed |
| 2c | `tests/test_rr80_premium_segment.py` on its own | 73 passed |
| 3 | Simulated demo_check (127.0.0.1:4651, temp DB under /tmp, throwaway code) | **15/15 passed** (0.8 s). Server stopped: afterwards `/healthz` gave curl exit 7, and the temp DB was removed. |
| 3b | HTTP checks on the live simulated demo (same server) | **Book:** 60 rows, 8 `premium: true`, all DLR-L03.<br>**Detail of #32:** `{premium: true, reason: "Land Rover", manager: Tara Example (sample RM), phone "+91 •••••••193"}`.<br>**`/api/console/rm-notifications`:** `{"items": []}` with the cookie, 401 without it. |
| 4a | New test file against a `git archive origin/main` copy | Fails at collection: `app.engine.rm_route` is missing on main, as expected. |
| 4b | Adversarial probes (`tests/test_zz_gate_probe.py`, run in a scratch copy of HEAD with the repo's fixtures, not committed) | **28/28 valid probes behave as intended.** Two further probes, `vehicle.make` = `None` and `42`, were rejected by the fixture, because `vehicle.make: str` is required in the base contract on main too. That was my probe's input, not the change. Run directly against `segment.reason`, both give `None` (not premium) and do not crash. Details below. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | **Clean** (tree `2b507cf`), exit 0, no conflicting files. Also clean against origin/rr-96-fewer-messages, rr-75-grievances, rr-74-hindi, rr-85-owner-self-service, rr-12-tata-fit, rr-bug-engine-optout and rr-bug-console-js. |

### Adversarial probes, by rule

**Make list, over HTTP.** Each case had `/remind` called twice, then `/reminders/bulk`.
- Makes tried: `JAGUAR`, `range_rover`, `J.L.R`, `Land Rover` with a no-break space, and `  jaguar land-rover `.
- Every call was refused with HELD, and 0 messages were sent.
- Each case made exactly 1 `/rm-notifications` entry, and the RM phone was masked in it.

**Lookalike makes, default path.**
- Makes tried: `Rover`, `Jaguarx`, `Land`, `Tata`, and an empty string.
- All were sent, with no notification.

**VIP flag.**
- Only a real `true` is held.
- `"true"`, `1`, `"yes"`, `[true]`, `{"v": true}` and `false` are all sent.

**Config list (`RENEWALS_PREMIUM_MAKES`).**
- Set to `" Mercedes-Benz ,, ,"`: make `MERCEDES BENZ` is held.
- Set to `",,,"`: Tata is still sent.
- Unset: Mercedes-Benz is sent.

**Order of checks.** An opted-out Jaguar owner keeps the `Opted out` reason and gets no notification.

**Owner writes first.**
- `Hi` and `What does it cost?`: the assistant answers, and `blocked()` no longer returns HELD.
- `STOP`: the owner is opted out, and `blocked()` returns `Opted out`.

**Manager block shapes (through `RenewalDue` and `case_view`).**
- Shapes tried:
  - `"Asha Rao"`
  - `7`
  - `["x"]`
  - `{"name": 5}`
  - a name made only of zero-width characters, with phone `+91`
  - `{"name": "Ok Name", "phone_e164": "12345"}`
- None crashes, and the case is still premium.
- No invisible name and no non-E.164 phone is shown.

## Findings

(none)

## Non-blocking notes for the orchestrator (carried over)

1. **Scope:** `app/engine/reminders.py` is outside the original file list. It holds 1 import and a 3-line hook in `blocked()`, after the consent and opt-out checks. Earlier gates accepted it. Please acknowledge it.
2. **Contract:** `customer.vip` and `relationship_manager` are not yet named in `app/v2/validate.RENEWAL_DUE` or in docs/v2-adapter-contract.md. The strict check therefore lists them as `extra_fields`.
3. **Console UI:** the premium segment, the manager and the first-contact hold are visible through the console API only. `web/js/*` was out of scope for this writer. On the simulated demo, `/rm-notifications` is empty, because every seeded premium case is already past its first message.
4. **Nit (not reachable through import):** `segment.reason()` on a raw dict whose `vehicle.make` is a list (`["Jaguar"]`) returns the list's text as the reason. `RenewalDue` requires `make: str`, so no imported record can reach this.

## Doc lines to add

- KNOWN_ISSUES (orchestrator to add, if not already there): "RR-80: the premium segment, relationship manager and first-contact hold are visible through the console API only (`premium`, `relationship_manager`, `/api/console/rm-notifications`). The console UI does not show them yet, and the demo seed has no premium case still waiting for its first contact."
