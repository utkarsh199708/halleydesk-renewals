GATE PASSED

# Gate: RR-11 independent end-to-end check of Phase A, report only (`rr-11-phase-a-check`), round 1

Checked commit `bf36741` (branch `rr-11-phase-a-check`), base `231bfb8`. `origin/main` is now at `48b30b7`. Opus, high effort, read only. No key in this VM. Claude-mode `demo_check` and `llm_smoke` were **not run here**; the separate local key step runs them.

The gate judges the change, which is a report. It passes: it stays in scope, the suites are green, and every finding I re-ran reproduces as written. **The report's own verdict on the product is FAIL** (one high and one medium finding, both confirmed below). So RR-11's "repeat until there is no high or medium finding" loop is not finished.

## Results

| # | Check | Result |
|---|---|---|
| 1 | `git diff origin/main...HEAD --stat`: scope | 49 files, all new, all under `docs/checks/` (`phase-a-e2e-report.md` and `evidence/**`). Nothing outside the allowed list. No edit to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py` or `docs/KNOWN_ISSUES.md`. No product code or test changed. |
| 2a | Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 … pytest -q -p no:cacheprovider`) | **11904 passed, 42 skipped, 8 xfailed, exit 0** (605 s). This matches the writer's numbers exactly. The skips are PostgreSQL (15), the eval gate / PyYAML (10 + 1) and others; none is a Chrome or UI skip. The xfails are the known drills F-FAIL-1/2, F-RESTART-1, F-SEC-1 and F-SEC-5. |
| 2b | `tests/test_hygiene.py` alone | 35 passed |
| 3 | Simulated `demo_check` (127.0.0.1:4651, temp DB under /tmp, throwaway code) | **15/15**, "Reminder to policy: 0 min 1 s". Server stopped afterwards and the temp DB was removed. |
| 4a | New tests fail on base / pass on branch | Not applicable: the change adds no tests (read-only report). |
| 4b | Re-run of the report's findings on my own server | H-1, M-1, L-1, L-3, L-4 and L-5 all **reproduce** (details below). |
| 4c | Re-run of the report's pass-2 gate probe (`probes/gates.py`, access code adapted) | 45 HELD, plus 1 "BYPASS" line. That line is the same probe mistake the report explains (Rohan had replied, so "The owner has replied" is the correct refusal). This matches the writer's 46 lines. |
| 4d | My own extra bypass tries | `  Stop. ` with padding and punctuation opts the owner out, and a reminder afterwards is refused ("Opted out"). Submitting the paid pay page twice gives exactly 1 policy message. `confirm_pay` and Choose after issue both answer "This renewal is complete". All held. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean (`a86673e…`), no conflicting files. |
| 6 | Evidence hygiene | No key, token or real address in `docs/checks/**`, and no real-looking phone number. The only access code is the throwaway `throwaway-rr11`. The 16 PNGs are 8–97 KB each (988 KB in all). |

### Findings re-run (simulated, port 4651)

- **H-1 (high), latency grows with the chat and blocks the server.** Confirmed on an idle VM with `probes/latency.py`, 25 questions:

  | Measurement | Time |
  |---|---|
  | Question 1 | 0.09 s |
  | Question 10 | 1.12 s |
  | Question 20 | 4.82 s |
  | Question 25 | 16.84 s |
  | `compare` / `help_me_choose` taps after that | 8.70 / 8.30 s |
  | `/healthz` while the turns ran | median 6.48 s, max 23.99 s |
  | Another owner's first tap | 0.01 s |

  In a run under load, `/healthz` sent during question 13 took 1.91 s and the question itself took 1.96 s, so one chat's turn blocks every request. The high severity is justified.
- **M-1 (medium), no POSP line on the main path.** Confirmed. The `payment_received_policy_issued` message has no "Qualified person (POSP)" line, while the summary card has it. `app/engine/send.py` `_combined_receipt` renders without `person_line`; only `conversation.py:899` passes it. `tests/test_rr68_posp.py:384` renders `policy_issued`, which the main path no longer sends. The report's diagnosis is correct.
- **L-1, L-3, L-4 and L-5** reproduce word for word, with today's sample prices (₹11,500 / ₹2,242, field `quotes[0].premium - quotes[0].premium`).

## Findings

None against the change.

## Non-blocking notes (no action needed for this gate)

1. **The base is stale.** `origin/main` moved from `231bfb8` to `48b30b7` (RR-123, RR-124, the UI redesign, #97). The report states its commit, so it is accurate for that commit. One point is now out of date: **observation 3 is fixed on main** (RR-124 removed the second end-date line from `renewal_first` and `renewal_last_week`). The other findings are untouched by those diffs (`app/engine/send.py` and `stopguard` did not change).
2. **The probes are not quite reusable as written.** `evidence/probes/*.py` hardcode the access code `throwaway-rr11` and a stale `sys.path` entry (`/tmp/claude-0/rr11/h`). They still run, because the script's own folder is on the path, but only against a server started with that code. I had to sed both to re-run them. This is a nit.
3. **Claude mode was not run, by the writer or here.** The writer reports that the guardrail hook blocked even the presence check of `HALLEY_ANTHROPIC_API_KEY`. The local key step must still run Claude-mode `demo_check`, `llm_smoke` and the Claude halves of passes 1 and 3.

## Doc lines for the orchestrator to add

- `docs/KNOWN_ISSUES.md`:
  - **H-1:** each turn's server time grows with the length of the chat: about 5 s at 20 questions and 8–17 s at 25. While a turn runs, every other request waits, including `/healthz` and the console's polls (up to 24 s). Item 7's "Taps are instant" holds only early in a chat.
  - **M-1:** the main journey's policy message (`payment_received_policy_issued`) omits the POSP line.
  - **L-2:** Reset demo fails with a quiet-hours window covering 10:30, or with `RENEWALS_REMINDER_CAP` below 5.
- The report's "observation 3" (end date stated twice) can be marked fixed on main by RR-124.
- `docs/demo-script.md` is a contract, so the orchestrator decides. Until H-1 is fixed, press **Reset demo** before handing a prospect free rein for many questions.
