GATE PASSED

# Gate report: RR-81 operations docs (`rr-81-ops-docs`), round 2

Head checked: `284e1ee` (detached, read-only). Base: `origin/main`. Fix commits this round: `b7f82f4` (failing cases first), then `284e1ee` (fix).

## Results

| Check | Result |
| --- | --- |
| Scope (`git diff origin/main...HEAD --stat`) | 14 files, all inside the allowed list: 13 new files under `docs/ops/**` plus new `tests/test_rr81_ops_docs.py`. The fix commits touched only `docs/ops/alerting.md`, `docs/ops/slos.md`, `docs/ops/runbooks/model-outage.md` and `tests/test_rr81_ops_docs.py`. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `docs/KNOWN_ISSUES.md`, `scripts/*smoke*`, `scripts/demo_check.py`, product code or `.claude/**`. |
| Finding 1 (indented fences) | Fixed. Original repro now reports 2 problems. Tab-indented and 4-space nested fences are caught too. The planted cases are in `test_citation_check_catches`. |
| Finding 2 (external targets) | Fixed. All 6 planted shapes are caught: reference link, autolink, bare URL in prose, scheme-less `curl`, ```` ```text ```` fence, untagged fence. Also caught: an uppercase scheme, a private IP in a URL, `127.0.0.1.evil.test`, an HTML `<a href>`, a link title after a ref definition, `nc host`, and a URL inside `python -c`. `link_problems` catches `mailto:` and `//host` links, and `text_problems` catches `ssh user@host` as an email. The pack's own files contain no host other than 127.0.0.1 and example.com (checked by grep). |
| Finding 3 (AL-12) | Fixed. AL-12 now says "Not measured today" and explains why. The cited code is real: `note_failed_login()` stores only `time.monotonic()`, and `/login` answers 401/429. Item 11 "Failed-login and rate-limit counts" is in `slos.md` under "Instrumentation to add". A new test enforces both. |
| Note 4 (other checker gaps) | All listed cases are now caught: trailing-slash path, `:12` line ref, `PATCH`, `/metrics`, `./scripts/x.sh`, `cd scripts && python fake.py`, `RENEWALS_MADE_UP=1`, a US/UK/Indian landline, €, GBP, rupees, `/month`, "we commit to", and a section holding only a sub-heading or an HTML comment. A wrong method (`DELETE /healthz`) is also caught. |
| Note 5 (in-process counters) | Addressed in `slos.md`, `alerting.md` and `runbooks/model-outage.md`: take deltas, a restart zeroes the counters, and audit rows are the durable source. Item 12 was added. The claim matches `app/ai/__init__.py`: the `_status` dict is zeroed by the reset. A new test enforces it. |
| Out-of-scope additions by the writer | None. |
| False positives on valid text (6 probes: real paths, indented local curl, example.com email, version numbers, prose filename, "e.g.") | None. |
| `tests/test_rr81_ops_docs.py` on the branch | 77 passed |
| `tests/test_hygiene.py` | 35 passed |
| Tests first: branch test file on a `git archive origin/main` copy | 19 failed, 58 passed. The doc tests fail with no pack. The 58 that pass are the checker's own planted-case tests, which need no pack. |
| Tests first: fix-round test (`b7f82f4`) against the round-1 checker | 29 failed, 48 passed. The new cases fail before the fix. |
| Tests first: current test file against the round-1 docs (`6293d6f`) | 2 failed: the AL-12 test and the counters test. Both pass on head. |
| Other tests touched or importing a changed module | None. Only docs and this test file changed, and nothing imports the test. |
| Full no-key suite | Not run, per the round-2 rule: the fix touched no file outside the original list, and this is round 2. |
| Simulated demo_check (127.0.0.1:4651, temp DB, throwaway code) | 15/15 passed in 0.2 s. Server stopped and temp DB removed. |
| Claude-mode demo_check and llm_smoke | Not run here: there is no key in this VM. A separate local step runs them. |
| Merge-readiness (`git merge-tree --write-tree origin/main HEAD`) | Clean: tree `f534294`, exit 0, no conflicts. |

## Findings

None blocking.

### Notes (not blocking; the pack hits none of these today)

1. Fences opened with `~~~` or with four backticks are not recognised as code. Their commands are not checked, but the whole-file URL scan still covers them. `docs/ops/README.md` says every command in a code block is checked. The pack has no such fence (checked by grep).
2. Hosts that the external-target scan still misses:
   - a bare IP with no scheme in a command (`wget 10.1.2.3/dump`), because `BARE_HOST` needs a letter TLD;
   - a scheme-less domain in prose (`status.vendor.test/page`, `www.x.test`);
   - `ssh host` with no `user@`.
3. Paths the citation check still misses:
   - unbackticked paths in prose;
   - backticked paths outside the listed top-level folders (`config/x.yaml`, `renewals/app.py`, `../../app/x.py`), which are skipped rather than checked;
   - `$RENEWALS_X` (read, not set) in a command.
4. `text_problems` still misses:
   - US-format numbers with no country code (`(415) 555-0100`, `415-555-0100`);
   - toll-free `1800 123 4567`;
   - CHF, AUD, "dollars" and "crore";
   - "price: 40", "annual fee", "billed monthly";
   - "we promise" and "guaranteed" after a figure.
5. `heading_problems` accepts a section whose only body is `---` or `TODO`.

## Doc lines for the orchestrator

- RR-81 r2: the ops pack's checker (`tests/test_rr81_ops_docs.py`) now covers indented fences, every URL in the file, reference links, and scheme-less hosts in commands. Remaining gaps: `~~~` fences, bare IPs without a scheme, and scheme-less domains in prose. None is present in the pack.
- AL-12 (failed console logins) is not measured: failed logins are not recorded by the product. Instrumentation items 11 and 12 are in `docs/ops/slos.md`.
