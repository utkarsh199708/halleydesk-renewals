GATE PASSED

# Cloud gate: RR-82 fix branch `rr-fix-82-multitenant` (stacked on PR #63), round 2

Checked commit: `f5641cd` (origin/rr-fix-82-multitenant). Base: `origin/rr-82-multitenant` (`dae91cd`). Current `origin/main`: `a49633d`.

Round-2 writer commits: `b1862c1` (keeps `mock.FEED_PATH` as the demo feed, plus `tests/test_rr82_feed_path.py`), `0ec71c0` (plain merge of origin/main at `97daf13`), `f5641cd` (strips spaces and tabs around `X-Tenant-ID`, plus `tests/test_rr82_scope.py` cases). Round-1 commits `27abdb4`, `a9a56d9` and `32a83bd` were already gated.

## Results

| Check | Result |
|---|---|
| Finding 1 re-probe: merge current main, then run `tests/test_rr73_gate_fixes.py` | PASS. `git merge-tree` of origin/main and HEAD is clean (tree `73d05ca`). On that tree, test_rr73_gate_fixes, test_rr82_*, test_tenancy and test_hygiene pass: 76 passed. No `AttributeError` on `FEED_PATH`. |
| Merge-conflict resolution in `0ec71c0` (`--remerge-diff`) | PASS. `app/seed.py` keeps both imports, and the synthetic-tenant branch is inside `with _lock, simulator_only():`. `app/dealer/credit.py` drops `DEALERS_PATH` and keeps main's `WEEK_COLUMNS` with `renewed_elsewhere`. This is the resolution prescribed in round 1. |
| `FEED_PATH` not used by `load_feed` | PASS. The only reader in app code is `get_settings().renewals_feed_path`. With `mock.FEED_PATH` set to a path that does not exist, `load_feed` still returns demo 60, orchid 2 and cedar 2 items. Main's test only reads the file. |
| Step 1: scope of the diff | PASS. The 3-dot diff vs base lists 261 files because main was merged in. Without main (`git diff 97daf13 HEAD`), the branch touches only the allowed files. The writer's own commits touch `.env.example`, `app/config.py`, `app/main.py`, `app/seed.py`, `app/tenancy.py`, `app/v2/mock.py`, `docs/multi-tenancy.md`, new `tests/test_rr82_*.py`, and the merge resolution in `app/dealer/credit.py` and `app/seed.py`. Not edited relative to main: tests/test_hygiene.py, tests/hygiene_hashes.json, docs/demo-script.md, docs/KNOWN_ISSUES.md, scripts/*, .claude/**. |
| Step 2: full no-key suite on HEAD | PASS: 6492 passed in 440 s, 0 failed or errored. Every ui_smoke test ran and passed; Chrome rendered in this VM. |
| Step 2: full no-key suite on HEAD merged with current main (`73d05ca`) | PASS: 6880 passed in 472 s, 0 failed. |
| `tests/test_hygiene.py` on its own | PASS: 35 passed |
| Step 3: simulated demo_check (127.0.0.1:4651, temp DB, throwaway code) | PASS: 15/15 in 1.2 s. Partner is "Demo Motors Insurance Broking", so the demo tenant is unchanged. Server stopped. |
| Step 4: new tests fail on base (`git archive origin/rr-82-multitenant` copy) | PASS. 9 fail on base: `test_rr82_feed_path::test_feed_path_names_the_demo_feed`, the 3 `test_surrounding_whitespace_is_ignored...` cases, and 5 `test_rr82_isolation` tests. The rest pass on base by design (refusal cases and tenant-scoped `load_feed`). All pass on the branch. |
| Step 4: adversarial probes, real uvicorn HTTP (see below) | PASS |
| Step 5: `git merge-tree --write-tree origin/main HEAD` | CLEAN, no conflicting files |
| Claude-mode demo_check and llm_smoke | NOT RUN here. This VM has no Anthropic key; the orchestrator's separate local key step runs them. |

### Adversarial probes (real server, raw socket, no TestClient)

The rule added this round: strip surrounding whitespace from `X-Tenant-ID`.

Unpinned server on :4651:
- These select the named tenant (200, correct `partner`): `" demo"`, `"cedar-auto\t"`, `"\t orchid-mobility \t"`.
- These are refused with 404: `"   "`, `""`, `"\tCedar-Auto"`, `"cedar-auto\xa0"`, `"orchid-mobility,demo"`, `"demo cedar-auto"`, `"cedar-auto%20"`, `"..%2fdemo"`.
- uvicorn rejects `"cedar-auto\x0b"` and `"cedar\x00-auto"` with 400 before the app sees them.
- Two `X-Tenant-ID` headers are refused with 404, whether the values match or differ in case or spacing.

Pinned server on :4652 (`RENEWALS_TENANT_ID=cedar-auto`, partner override set; stopped afterwards):
- No header, `cedar-auto` and `" cedar-auto"` return 200, with the override name.
- `demo`, `" demo "` and `orchid-mobility` are refused with 404.

Cross-tenant checks on :4651:
- Each tenant's access cookie gets 401 when used for another tenant, including whitespace-padded headers (`" cedar-auto"`, `"orchid-mobility\t"`, `"demo "`) and requests with no header.
- The v2 renewal-id sets are disjoint: demo 60, orchid 2 (`ORC-*`, dealers `ORC-00x`), cedar 2 (`CED-*`, dealers `CED-10x`).
- `/api/console/renewals/1` under `"\tcedar-auto "` returns cedar's own `CED-RNW-000112`.
- `/renewals/999` under orchid returns 404.

## Findings

(none)

## Observations (not blocking, no change required)

- The writer merged origin/main into the stacked fix branch, which the orchestrator's defaults allow. As a result, the PR's diff into `rr-82-multitenant` shows all of main's commits (261 files). Review the writer's own changes as `git diff 97daf13 HEAD`, or review at the PR #63 level once this merges. Main has moved since (`97daf13` to `a49633d`), but it still merges cleanly and the full suite passes on the merged tree.
- The round-1 observation about one shared access-cookie name across tenants still applies. It only affects an unpinned demo instance.

## Doc lines for the orchestrator

- RR-82 round 2 gate: `FEED_PATH` is kept as the demo tenant's feed constant only, and `load_feed` stays tenant-scoped. `X-Tenant-ID` is matched after stripping spaces and tabs, the same on uvicorn and TestClient.
