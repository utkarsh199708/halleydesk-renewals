GATE PASSED

# Gate report: RR-81 ops docs (`rr-81-ops-docs`), round 2

Head checked: `c25e289` (detached `origin/rr-81-ops-docs`). Diff base: `origin/main`.
Fix commits this round: `ec1365d` (failing cases), `c25e289` (fix). The commit messages say "gate round 3", but this is the round-2 re-gate.

Claude-mode demo_check and llm_smoke were **not** run here, because there is no Anthropic key in this VM. A separate local step runs them.

## Results

| # | Check | Result |
|---|-------|--------|
| 1 | `git diff origin/main...HEAD --stat`: scope | PASS. 14 files: 13 under `docs/ops/**` and `tests/test_rr81_ops_docs.py`. No product code. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `docs/KNOWN_ISSUES.md` or `docs/PRD.md`. The fix round touched only `docs/ops/alerting.md`, `docs/ops/slos.md`, `docs/ops/runbooks/opt-out-incident.md` and the test file. |
| 2a | `tests/test_rr81_ops_docs.py` and `tests/test_hygiene.py` (no key) | PASS. 132 passed. |
| 2b | Full no-key suite `env -u ANTHROPIC_API_KEY nice -n 10 .venv/bin/python -m pytest -q -p no:cacheprovider` | PASS. 4495 passed, 0 failed, 0 skipped, in 113 s. I ran it although the fix stayed in scope, as a safety net. No ui_smoke or Chrome failures were seen. |
| 3 | Simulated demo_check on 127.0.0.1:4651, temp DB under /tmp, throwaway access code | PASS. 15/15. Server stopped afterwards. |
| 4a | New test file against a `git archive origin/main` copy | Fails as it should: 20 failed, 77 passed (the doc-content tests fail because the pack is absent). |
| 4b | Branch tests at `ec1365d` (cases added, fix not yet in) | Fails as it should: all 19 new cases from this round fail. At `c25e289` they pass. |
| 4c | Previous finding 1: original probes | FIXED. `/healthz/no_such_thing`, `/console/no_such_page` and `/login/no_such` are all rejected. The prefix rule now applies only to `.mount(...)` paths other than `/`; `app/main.py` mounts only `/`. |
| 4d | Previous finding 2: original probes | FIXED. All of these are rejected: `-m app.no_such_module`, `curl -s 10.1.2.3:8080/x`, a four-backtick fence, a `~~~` fence, `config/no_such.yaml`, `requirements-no-such.txt`. |
| 4e | Previous finding 3: opt-out exceptions | FIXED. Runbook step 3, AL-9 and SLO-9 now name all three exceptions, including the templates `payment_received` and `policy_issued` for a confirmed payment. This matches `app/engine/send.py:36` and `:116-120`. The `template_name` the runbook tells the reader to check is recorded in the `message_out` detail (`_describe`, `send.py:148-155`). A new test, `test_every_opt_out_breach_rule_names_all_three_allowed_exceptions`, holds this in place. |
| 4f | Previous finding 4 (not blocking): original probes | FIXED. All five `text_problems` probes are now caught. A `## Symptom` inside a fence and a section whose only body is `---` are now rejected. |
| 4g | Adversarial probes, more than 3 per rule (30+ in total) | Route rule: `/phone/x`, `/pay/x/no_such/deeper`, `/api/console/summary/no_such`, `/js/no_such.js` and a curl to `/console/no_such` are all rejected. Module rule: inline `-m`, and `-m` after `cd scripts`, are rejected. IP rule: an inline bare IP, an IP with no path, and an IP behind `http://` are rejected. Fence rule: a 5-tilde fence, a `~~~console` fence, a fence with an info string, and `shell-session` are checked. Path rule: `no_such.toml`, `setup.cfg`, `config/`, `~/no_such.yaml` and `/etc/no_such.conf` are rejected. Headings: a tilde-fenced heading, a heading inside an HTML comment, `***` and `___` breaks, an empty fence and an nbsp-only body are all rejected. Controls (`requirements-dev.txt`, `/healthz`, `-m pytest`) pass. The remaining misses are listed under "Not blocking" below; none is used in the pack. |
| 4h | Live check | On an unauthenticated request, `/healthz` answers 200 and the planted sub-paths answer 303 to the login page. The checker rejects them either way. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | PASS. Clean, no conflicting files. |

## Findings

None blocking.

### Not blocking (heuristic gaps, none used in the pack today; fix only if cheap)

1. **Command checks.** These shapes are not caught:
   - `python3 -mapp.no_such`: `-m` with no space after it.
   - A bracketed IPv6 host: `curl [2001:db8::1]:8080/x`.
   - A command inside a ```` ```text ```` fence. This is by design, because only command fences are read.
   - An unclosed fence: its body is not checked. The pack has no unclosed or odd-count fences today.
2. **Path checks.** These backticked names are not treated as paths: `Makefile`, `.env.example` (no `/` and no known extension).
3. **Heading checks.**
   - A line `    ## Symptom` (indented 4 spaces) is accepted as the heading, although Markdown renders it as a code block.
   - A section whose only body is `>` or `-` is accepted as having text.
4. **Text checks.** `text_problems` misses:
   - `(0)22 2345 6789`
   - `USD99` (no word boundary)
   - `99 dollars`
   - `1,999 a month`
   - `we assure 99.9% uptime`
   - `we pledge 99.9%`

I searched the pack for all of these and none appears (`grep` over `docs/ops`). The pack's only text fence is the incident template in `docs/ops/oncall.md`, which holds no commands.

## Doc lines for the orchestrator

- None required.
- If wanted, add to the RR-81 follow-ups: "test_rr81_ops_docs heuristics: also catch `-mMODULE` with no space, bracketed IPv6 hosts, unclosed fences, 4-space-indented headings, and the remaining currency and promise phrasings (see gate report r2, Not blocking 1-4)."
