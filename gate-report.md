GATE FAILED

# Cloud gate: RR-80 premium segment (`rr-80-premium-segment`), round 1

Judged at `origin/rr-80-premium-segment` = `3cda7aa` (the merge of origin/main). `origin/main` (`2682059`, which already holds rr-68-posp) is an ancestor, so the diff is `git diff origin/main...HEAD`: 9 files, +591/-2.

## Results

| # | Check | Result |
|---|-------|--------|
| 1 | Files changed vs the writer's list | 8 of 9 files are in the list. `app/engine/reminders.py` is outside it: a 5-line additive hook. I judge it justified (see Notes). No edits to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/**, scripts/*smoke*, scripts/demo_check.py, app/ai/*, app/quotes/*, app/payments/*, web/js/console.js. |
| 2a | Full no-key pytest (`env -u ANTHROPIC_API_KEY`) | **4439 passed**, 0 failed, 0 skipped, 172.8 s. This includes tests/test_ui_smoke.py and tests/test_ui_smoke_tool.py. They passed, so Chrome rendered here. |
| 2b | tests/test_hygiene.py alone | 35 passed |
| 3 | Simulated demo_check on 127.0.0.1:4651, temp DB, throwaway code | **15/15 passed**. Server stopped and temp DB removed. |
| 4a | New tests vs base | On a `git archive origin/main` copy the new file fails at collection (`ImportError: rm_route`). I also grafted the new modules (rm_route.py, segment.py, v2/mock.py, models.py) onto base without the hooks. Then 7 integration tests fail: console remind, default path, import notifies, bulk bypass, send path holds, book/detail report the hold, import notifies only where the hold applies. The other 34 are unit tests of the new modules. All 41 pass on the branch. |
| 4b | Adversarial checks (engine and HTTP) | 26 probes. **One defect found** (finding 1). Others are minor. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean (tree `17a4f91`), no conflicts. Also clean against origin/rr-96-fewer-messages, rr-75-grievances, rr-74-hindi, rr-85-owner-self-service, rr-12-tata-fit, rr-bug-engine-optout, rr-bug-console-js and rr-bug-pay-tokens. |
| - | Claude-mode demo_check and llm_smoke | **Not run here.** There is no Anthropic key in this VM. A separate local step runs them. |

## Findings

1. **A premium record crashes the console book and the whole v2.0 import when the adapter implements only the `PlatformAdapter` protocol** (blocking, small fix).
   - `app/engine/rm_route.py:69` calls `get_adapter().relationship_manager_for(...)` directly. That method is not part of `PlatformAdapter` (`app/interfaces.py:79`), which defines only `fetch_renewals_due`, `push_status` and `push_renewed_policy`. Only `MockAdapter` has it.
   - The sibling RR-68 lookup guards the same case with `getattr(get_adapter(), "qualified_person_for", None)` (`app/policy/posp.py:150`).
   - Reproduced: I patched `app.v2.get_adapter` to a protocol-only adapter and added a Jaguar case with no `relationship_manager` block. `GET /api/console/renewals` raised `AttributeError: 'Bare' object has no attribute 'relationship_manager_for'`.
   - The same call runs in `import_due -> notify_first -> manager_for` inside the import transaction. One premium record without a block would roll back the import of every renewal.
   - Fix: use the same `getattr(..., None)` guard and return None (no manager named). Or add the method to the protocol and to every adapter. Add a test with a protocol-only adapter.

2. **The make rule misses common spellings** (minor). `_norm` drops spaces and invisible characters but keeps punctuation.
   - `"Land-Rover"` and `"Jaguar-Land Rover"` are not premium.
   - `"Range Rover"` used as the make is not premium either. Some dealer systems store it that way.
   - Folding hyphens, dots and underscores into the same normal form would cover these. Adding the JLR sub-brands to the configured list is the orchestrator's call.

3. **Nothing about the feature shows in the demo** (minor or follow-up).
   - After `/api/demo/reset`, all 8 premium (Land Rover, dealer DLR-L03) cases already have seeded reminder history. So none is held, and `GET /api/console/rm-notifications` returns `{"items": []}`.
   - `app/data/v2_renewals_due.json` and `scripts/gen_demo_feed.py` were not changed. No record carries `customer.vip`, so the VIP part of "segment rule from v2.0 data" is covered only by unit tests and a fake adapter.
   - web/js/console.js was out of scope, so the console UI does not render `relationship_manager` or the notifications. They exist only in the JSON API.

4. **The manager block is barely validated** (nit).
   - `{"name": 5}` is accepted as a manager called `"5"`.
   - `phone_e164: "call me"` is passed through as `"callme"`. It is masked on the detail API, but it is not checked to be E.164.

## Notes (not findings)

- **`app/engine/reminders.py` (outside the file list), judged justified.** There is no background scheduler. The console's remind button, bulk remind and the book's `contactable` all go through `reminders.can_send`. So `can_send` is the one place where a hold covers every send path. The hook is 4 lines, placed after the consent and opt-out checks. The opt-out and no-consent reasons stay first, and tests check that. The file is not on any wave-3 writer's list, and merge-tree is clean against rr-bug-engine-optout. The orchestrator should still acknowledge it.
- **Behaviour checked and correct:**
  - VIP flag and listed makes; mixed case, NBSP, zero-width and space variants; `RENEWALS_PREMIUM_MAKES` with empty items.
  - `vip: "false"` is not VIP. `"true"`, `1` and `"yes"` become True through the pydantic model, which is what import stores. That is consistent.
  - The default (Tata) path still sends, with no entries.
  - The notification is made once (remind twice, then bulk) and the endpoint needs the access cookie (401 without it).
  - A premium owner who writes first gets an assistant reply. The state goes to `engaged`, after which the normal "owner has replied" rule applies.
  - The seed under a running event loop builds 60 renewals.
- **Product gap for the orchestrator:** a held premium case that the owner never answers is never messaged by the system, even past expiry. The only trace is the single console entry, and there is no "manager released this case to the automated flow" action. This matches the ticket text, but it should be stated in the docs.

## Doc lines the orchestrator should add

- RR-80: premium = `customer.vip is True` in v2.0, or a make in `app/policy/segment.PREMIUM_MAKES` (Land Rover, Jaguar, Jaguar Land Rover, JLR; extend with `RENEWALS_PREMIUM_MAKES`, comma separated), or a (make, model) pair in `PREMIUM_MODELS`.
- RR-80: a premium case that is due with no reminder sent is not sent the reminder (reason "Premium owner: the relationship manager makes the first contact, not the automated reminder"). One console entry, audit action `rm_notified`, listed at `GET /api/console/rm-notifications`, is made at import or on the first refused remind. The named manager is in the case detail as `relationship_manager`. The assistant still answers if the owner writes first. There is no release action yet.
- RR-80 (known gap until a console.js change): the console UI does not show the manager or the notifications yet. They are API-only. The demo seed leaves no premium case held.
- RR-80: Claude-mode demo_check and llm_smoke were not run in the cloud gate (no key). They need the local step.
