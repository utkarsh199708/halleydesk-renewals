GATE PASSED

# Cloud gate: RR-19 v2.0 adapter against a contract stub (`rr-19-v2-adapter`), round 2

Head judged: `88a989d` (origin/rr-19-v2-adapter). Base: origin/main (`78f40b5`). Diff judged: `git diff origin/main...HEAD`.
Fix commit for the round-1 findings: `c0ef61b`. After it come a merge from main (`f059ffe`) and `88a989d` (RR-68 qualified person in the strict check, merged from main).

Claude-mode demo_check and llm_smoke were **not run here**: this VM has no Anthropic key. A separate local step runs them.

## Results

| Check | Result |
|---|---|
| Diff files vs. the writer's list | All 16 files are within the list, except `tests/test_v2_adapter.py` (1 line, justified in round 1, note A). The fix commits touched only listed files. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py` or `docs/KNOWN_ISSUES.md`. |
| Finding 1 (redirects carry the token off loopback): re-probe | **Fixed.** 10/10 probes pass over real loopback HTTP: 301/302/303/307/308 × target off-box (`192.0.2.1:9`) or a second loopback listener. Each one raises `PermanentError` on fetch and gives a refused Ack on push. Each request is sent once (not retried). The redirect target receives 0 requests. No `connect()` to a non-127 address. The token is not in the message. On the pre-fix code (`c0ef61b^`), the same probes fail: a connect to `192.0.2.1:9` was attempted (5/5), and the redirect was followed to the loopback target (5/5). |
| Finding 2 (`Retry-After: nan` crashes): re-probe | **Fixed.** 18/18 probes pass over real HTTP with the real `SystemClock`: status 503 and 429 × `nan`, `NaN`, `inf`, `-inf`, `1e400`, `-1`, `" nan "`, empty, HTTP-date. Each push retries once with the computed backoff and is accepted. Both sends carry the same body (no double-send). `Retry-After: 1e300` is capped at `max_delay`, the budget stops it, and the row stays in `v2_outbox`. On the pre-fix code: `ValueError: Invalid value NaN` (6/6 nan cases), and the `inf` cases slept the full 30 s cap. |
| Finding 3 (repeated cursor loops forever): re-probe | **Fixed.** A real-HTTP feed that always returns `next_cursor: "same"`, cycles `a,b,a`, or cycles `x,y,z,y` stops with `CursorLoopError` after at most (distinct cursors + 1) calls. Endless unique cursors with `MAX_PAGES` patched to 7 stop at exactly 7 calls. An empty-string cursor is refused earlier as a `ContractError` (no loop). On the pre-fix code, `CursorLoopError`/`MAX_PAGES` do not exist. |
| Anything added outside scope | None. `transport_stub.py` can now send a text `Retry-After` as written (test support). `validate.py` now uses `fullmatch` (fixes round-1 note C). The contract doc gains 4 operations bullets (redirects, Retry-After, settled refusals = note B, page cap). `88a989d` adds RR-68 `qualified_person` rules inside the listed files. |
| New tests fail on base, pass on branch | Ran the branch's `tests/test_rr19_{importer,transports,client,validate}.py` against a `git archive c0ef61b^` copy: 18 failed / 111 passed. The failures are exactly the new gate-finding tests (cursor loop ×4, redirect ×2, Retry-After ×5, fullmatch ×1) plus the RR-68 tests (×6). All pass on the branch. Caveat: the HTTP-path Retry-After parametrised test only fails on `-5` before the fix, because the old stub could not send a text header. The unit tests in `test_rr19_client.py` and my own real-HTTP probes cover `nan`/`inf`. |
| Full no-key pytest (`env -u ANTHROPIC_API_KEY`) | **4532 passed**, 0 failed (ui_smoke included; Chrome rendered here) |
| `tests/test_hygiene.py` alone | **35 passed** |
| Simulated demo_check (127.0.0.1:4651, temp DB, throwaway access code) | **15/15 passed**. Server stopped and temp dir removed. |
| Merge-readiness (`git merge-tree --write-tree origin/main HEAD`) | Clean, no conflicts (tree `c265c19`). main has moved past the branch's last merge, but nothing conflicts. |
| Secrets / hosts | No secret values in the diff. The only non-loopback URLs (`10.0.0.5`, `0.0.0.0`) are test inputs that check `check_local_url` refuses them. Every probe used loopback ports 4651 and 4670-4699, never 4300. |

## Findings

(none)

## Notes (not findings)

D. The new `CursorLoopError` text says "nothing from it is kept unless the caller commits". That holds inside `db.transaction(...)`: a probe with 3 items on page 1 and then a repeated cursor kept 0 rows. It does not hold on a plain `db.connect()` connection, which is autocommit: the same probe kept the 3 rows from page 1. This is harmless because re-import skips existing `v2_renewal_id`s and those rows were fully validated. The wording could say "unless the caller holds a transaction", or the future real-adapter caller could wrap the import in `db.transaction`.

E. `RetryPolicy.delay` calls `float(retry_after)` on whatever a custom transport puts in `TransientError.retry_after`. A non-numeric string from a third-party transport would raise there. The shipped transports always pass a parsed float or None, so nothing reaches it today.

## Doc lines for the orchestrator

- docs/v2-adapter-contract.md (operations): "A looping feed stops the import with CursorLoopError; run the import inside `db.transaction` so the partial pages roll back."
