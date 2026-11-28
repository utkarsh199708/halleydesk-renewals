GATE FAILED

# Gate report: RR-81 operations docs (`rr-81-ops-docs`), round 1 (pushed as r3)

Checked out read-only at `origin/rr-81-ops-docs` = `0fd6bb6`. Diff judged: `git diff origin/main...HEAD`.
No Anthropic key in this VM. The Claude-mode demo_check and llm_smoke were **not run here**; a separate local step runs them.

## Results

| Step | Result |
| --- | --- |
| 1. Scope (`--stat`) | PASS. 14 files: 13 new under `docs/ops/**` plus new `tests/test_rr81_ops_docs.py`. Nothing outside the allowed list. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `docs/KNOWN_ISSUES.md`, `scripts/*smoke*`, `scripts/demo_check.py` or product code |
| 2a. Full no-key pytest | PASS. `4231 passed in 98.31s`, 0 failed, 0 skipped. The real-Chrome ui_smoke tests ran and passed |
| 2b. `tests/test_hygiene.py` alone | PASS. 35 passed |
| 2c. `tests/test_rr81_ops_docs.py` alone | PASS. 77 passed |
| 3. Simulated demo_check (port 4651, temp DB, throwaway code) | PASS. 15/15, "All 15 steps passed". Server stopped, port closed afterwards |
| 4a. New tests against base (`git archive origin/main` plus the new test file) | PASS. 19 pack tests fail on base (missing `docs/ops/*`), and the 58 checker self-tests pass there. That is right: they test the checker functions, not the pack |
| 4b. Live route check | PASS. All 13 routes the pack cites answer on the live server (200, or 400/401/422 for an empty body): none 404 |
| 4c. Adversarial inputs against the checkers | FAIL. Holes found in the route and command checks, see findings 1 and 2 |
| 4d. Doc accuracy vs code (spot checks) | FAIL on one point (finding 3). Checked and correct: `/healthz` fields and header strings (`app/api/health.py`), `problems` (`app/main.py`), counter reset on restart and on seeding (`app/ai/__init__.py`, `app/seed.py:441`), "The channel failed (...)" (`app/engine/send.py:197`), payment reject reasons and duplicate handling (`app/payments/service.py`), `v2_push_failed` kinds and no-raise (`app/engine/send.py`), importer skip (`app/v2/importer.py`), failed-login deque with no address (`app/security.py:178`), access-code rotation ends sessions (`_code_mark`), bulk `sent`/`refused`, `export_downloaded` `what`/`rows`, env vars and their values (`app/config.py`) |
| 4e. Pricing, real contacts, the 4300 port, promises | PASS for the pack itself. Every number is a proposal "to agree with the customer". Contacts are placeholders and `@example.com`. The synthetic number `+910000000101` is used. No prices or fees appear. The only port is 4601 |
| 5. `git merge-tree --write-tree origin/main HEAD` | PASS. Clean (`2f76414`), no conflicting files |

## Findings

1. **The route check accepts routes that do not exist, under any route outside `/api`.** In `tests/test_rr81_ops_docs.py:154`, `route_exists` has a branch meant for a static mount. It applies to every declared route that is not under `/api` and does not end in `/`, so any sub-path of `/healthz`, `/console`, `/login` or `/phone` passes.
   - Planted cases the checker accepts: `` See `/healthz/no_such_thing`. ``, `` See `/console/no_such_page`. ``, `` See `/login/no_such`. ``
   - All three answer **404** on the live server.
   - This breaks the ticket's rule that "every command or path it mentions exists". No doc in the pack relies on the hole today.
   - Fix: apply the prefix rule only to paths from `.mount(...)` other than `/`, and add these three as planted cases.
2. **The command and path checks miss some shapes.** Each planted case below was not caught. None is used in the pack today, but each lets a doc name something that does not exist, or reach a non-local host:
   - `.venv/bin/python -m app.no_such_module`: the module form is not checked.
   - `curl -s 10.1.2.3:8080/x`: a bare IP with no scheme is not seen as a host. `BARE_HOST` needs a letter TLD.
   - A fence of four backticks (`` ````bash ``) or tildes (`~~~bash`) holding `scripts/no_such.py`: neither is read as a fence. URLs inside them are still caught by the whole-file URL scan.
   - `` `config/no_such.yaml` `` and `` `requirements-no-such.txt` ``: paths outside `app|scripts|tests|docs|web|migrations` and top-level files outside `TOP_FILES` are not checked.
   - Fix: check `-m` module names against `app/`. Treat a bare dotted-quad as a host. Accept ```` ```` ```` and `~~~` fences, or fail any doc that uses them. Treat any backticked token containing `/`, or ending in a known file extension, as a path.
3. **The opt-out runbook leaves out an allowed exception, so it would raise a false S1.**
   - `app/engine/send.py:5-7` and `_allowed_after_opt_out` allow three kinds of message after an opt-out: the one confirmation, the fixed "messages are stopped" line, and the receipt and policy templates for a confirmed payment.
   - The runbook's own intro, `docs/ops/runbooks/opt-out-incident.md:4-6`, lists all three.
   - But "How to confirm" step 3 (line 23) lists only the confirmation and the stopped line, and step 4 then says "Otherwise it is a breach".
   - AL-9 in `docs/ops/alerting.md:26` and SLO-9 in `docs/ops/slos.md:25` say "other than the allowed confirmation lines".
   - Result: an allowed payment receipt or policy message after an opt-out would page someone and be treated as an S1 breach.
   - Fix: name the payment receipt and policy templates for a confirmed payment in step 3, in AL-9 and in SLO-9.
4. **Not blocking: the heuristic checks miss some cases.** None of these appears in the pack; fix them if cheap.
   - `text_problems` misses: `98765.43210` (dot separators), `(022) 2345 6789` (area code in brackets), `999/- monthly`, `We promise 99.9% availability`, `Uptime is guaranteed at 99.9%`.
   - `heading_problems` counts a `## Symptom` line inside a code fence as the heading, and accepts a section whose only body is `---`.

## Doc lines for the orchestrator

- RR-81 gate r1 (report branch `gate-rr-81-ops-docs-r3`): docs accurate apart from the opt-out allowed-message list (finding 3). The checker has a route-prefix hole that lets non-existent sub-paths of `/healthz`, `/console` and `/login` pass (finding 1).
- The Claude-mode demo_check and llm_smoke were not run in the cloud gate (no key). They are still owed by the local step.
