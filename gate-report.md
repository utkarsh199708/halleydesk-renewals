GATE FAILED

# Cloud gate: RR-18 WhatsApp Cloud API channel adapter (branch `rr-18-whatsapp-cloud`), round 3

Branch head checked: `08bc2d5`, compared with `origin/main...HEAD`. The fix commits for this round are `31b608d` (tests) and `08bc2d5` (fix), plus the merge from main `4638451`.

All four probes from round 2 now pass. The fix commits stay inside the writer's file list. Tests, hygiene and the simulated demo_check are green, and the branch merges cleanly.

The gate fails on one new minor finding of the same kind as round 2. A signed body with an integer too large for SQLite still raises out of `process_webhook`. The go-live note says that never happens.

Claude-mode demo_check and llm_smoke were **not** run here. No Anthropic key exists in this VM, so a separate local step runs them.

## Results

| # | Check | Result |
|---|-------|--------|
| R2-1a | `pricing.category` set to an object, signed, through `process_webhook` | PASS: ignored, no raise. `pricing_category` stored as NULL |
| R2-1b | `pricing.pricing_model` set to a list | PASS |
| R2-1c | `pricing.type` set to an object | PASS |
| R2-1d | `biz_opaque_callback_data = "msg:²"` | PASS: ignored, no `ValueError` |
| R2-1 tests | New cases in `test_odd_values_after_a_real_send_are_ignored_not_a_crash` and `test_no_odd_value_anywhere_in_a_recorded_payload_makes_the_webhook_raise` | Run on the pre-fix tree (`31b608d`): 5 FAILED (the 4 original shapes + the sweep). On the branch: pass |
| 1 | `git diff origin/main...HEAD --stat` scope | 26 files. The fix commits touch only `app/channel/whatsapp_cloud.py`, `docs/whatsapp-go-live.md` and `tests/test_rr18_gate_fixes.py`, all in scope. `app/seed.py` (+3/-2, `simulator_only()` around seeding) is still outside the list: it came in with the round-1 fix and was not flagged in round 2. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `docs/KNOWN_ISSUES.md` |
| 2 | Targeted no-key pytest: every `tests/*.py` that imports `app.channel`, `whatsapp_cloud`, `mock_cloud_server` or `app.seed` (24 files) + `tests/test_hygiene.py` | 1928 passed, 0 failed (87.7 s) |
| 2b | `tests/test_hygiene.py` alone | 35 passed |
| 2c | Full no-key suite | Not run. The round-3 rule says to run it only if the fix touched files outside the original list (it did not) or at round 5 or later |
| 3 | Simulated demo_check on 127.0.0.1:4651, temp DB, throwaway access code | 15/15 passed. Server stopped |
| 4 | New tests against `git archive origin/main` | All 3 `test_rr18_*` files fail at collection (`ImportError: cannot import name 'whatsapp_cloud'`), as expected on base |
| 4b | Adversarial probes: 33 signed bodies through `process_webhook` after a real mock send | 31 pass, **2 raise** (finding 1). Passing cases: callback with an Arabic-Indic digit, a fullwidth digit, empty, negative, or an object; error code as a float; error title as a list; `billable` as a string; timestamp huge, negative, an object, or 1e308; inbound `from` as `²²` or 400 digits; inbound type as an object; id as a list; button/interactive payloads of the wrong type; template status fields as objects; template id 10**30; template quality id 10**30; phone quality fields as objects; top level a list or a string; entry a string; changes an object; 50-deep nested lists |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean (tree `1a057f1`), no conflicts. main is 9 commits ahead of the branch's merge base |

## Findings

1. **`process_webhook` still raises (a 500 at the future route) when a signed body holds an integer too large for SQLite. The go-live note section 3 says such a body "is counted as ignored, never a 500"** (minor; only Meta can sign, and neither value would come from Meta in practice).
   - **Callback number.** `statuses[].biz_opaque_callback_data = "msg:" + "9"*30` (anything ≥ `msg:9223372036854775808`) passes the new `isascii() and isdigit()` check.
     - `int(number)` is then bound into `SELECT ... WHERE message_id = ?` at `app/channel/whatsapp_cloud.py:909-910`.
     - Result: `OverflowError: Python int too large to convert to SQLite INTEGER`.
   - **Error code.** `statuses[].status = "failed"` with `errors[0].code = 10**30` (anything ≥ 2**63) passes the `isinstance(..., int)` check.
     - It is then bound into `UPDATE wa_cloud_outbound SET error_code = ?` at `app/channel/whatsapp_cloud.py:940-941`.
     - Result: the same `OverflowError`.
   - The transaction rolls back, so nothing is stored. But the route would answer 500 and Meta would keep redelivering. This is the same effect as round-2 finding 1 and round-1 finding 3.
   - The writer's new sweep test misses this case because `_ODD_VALUES` has no out-of-range integer.
   - **Fix (writer's own file):**
     - Accept a number only when it is between 0 and `2**63 - 1`. Apply this in both places: the callback (`len(number) <= 18`, or compare after `int()`) and `error.code`. Out-of-range values are treated as absent, so the callback is ignored and `error_code` is stored as NULL.
     - Add `2**63` and `"msg:9223372036854775808"` to `_ODD_VALUES`, or to the parametrized test.

### Note (not a gate finding)
- `app/channel/whatsapp_cloud.py:672` (send path, parsing a Cloud API error *response*) uses `str(raw_code).isdigit()`. It has the same flaw round 2 found: a string code such as `"²"` would raise `ValueError` out of `send()` instead of returning a refusal. I could not reach it through the mock server, because the mock always sends an int code. The writer may want the same `isascii()` guard there.

## Doc lines for the orchestrator
- None to add to `docs/KNOWN_ISSUES.md` from this gate. When the fix lands, the go-live note section 3 sentence ("never a 500") becomes true for out-of-range integers too.
- Report that Claude-mode demo_check and llm_smoke still need the separate local run.
