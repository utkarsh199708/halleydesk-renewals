GATE PASSED

# Cloud gate: RR-20 v2.0 prices, payment link and issuance clients, round 2 (report branch r3)

Branch `rr-20-v2-pricing-issuance` at `99c7a7b`, checked out detached and read-only. The diff judged is `git diff origin/rr-19-v2-adapter...HEAD`, and the base `origin/rr-19-v2-adapter` (`75d0f92`) is fully contained in HEAD. No product code or test in the repo was edited. The probes ran from a `git archive HEAD` copy in a scratch folder.

Not run here: the Claude-mode demo_check and llm_smoke. This VM has no Anthropic key, so a separate local step runs them. Every suite below ran with `env -u ANTHROPIC_API_KEY`.

**What changed since the previous gate (r2 at `5d74e89`, GATE PASSED, no blocking findings):**
- Two fix commits from the review of PR #55:
  - `4a1343d` adds 14 tests to `tests/test_rr20_gate_fixes.py`.
  - `13b7300` changes `app/v2/pricing_client.py:host_of` and, in `app/v2/payment_link_client.py`, `_web_address`, `payment_id_from_key` and the `_KEY` bound. It also makes a 1-line test tweak.
- Two merges of `origin/rr-19-v2-adapter`, which brought in `origin/main`.
- RR-20's own lines in `app/v2/transport_stub.py` and `docs/v2-adapter-contract.md` are unchanged since r2. I compared the diffs line by line, ignoring line offsets: the 22-line and 33-line deltas in those files since r2 are rr-19's.

## Results

| # | Check | Result |
|---|---|---|
| 0 | Previous findings to re-probe | None were blocking. The r2 report lists all 6 round-1 findings as fixed. The new fix commits are re-probed in 4c below. |
| 1 | `git diff origin/rr-19-v2-adapter...HEAD --stat` scope | 19 files, +2960/-1. 17 are in the allowed list. Two are outside it, both unchanged since r2, where they were accepted: `app/payments/__init__.py` (+7/-1, the factory selection hook the brief allows) and `app/config.py` (+6, a start-up guard that refuses `RENEWALS_PRICE_SOURCE` other than `demo`). None of these were touched: `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `docs/KNOWN_ISSUES.md`, `docs/PRD.md`, `app/engine/*`, `app/ai/*`, `app/quotes/*`, `app/policy/*`, `.claude/**`. The fix commits touched only in-scope files (`app/v2/pricing_client.py`, `app/v2/payment_link_client.py`, `tests/test_rr20_gate_fixes.py`). |
| 2 | Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 .venv/bin/python -m pytest -q -p no:cacheprovider`) | **5086 passed**, 0 failed, 0 errors (190 s). No ui_smoke or Chrome failures. The brief required this only if the fix touched files outside the original list, which it did not. I ran it anyway because the base merges brought in many upstream files. |
| 2b | `tests/test_hygiene.py` on its own | **35 passed** |
| 2c | Touched or importing tests: `tests/test_rr20_*.py` plus the 16 test files that import `app.v2.{pricing,payment_link,issuance}_client` or `app.payments` | **803 passed** |
| 3 | Simulated demo_check (127.0.0.1:4651, temp `RENEWALS_DB_PATH` under /tmp, throwaway access code) | **15/15 passed.** Server stopped afterwards, and no listener was left on 4650-4699. |
| 3b | Start with `RENEWALS_PRICE_SOURCE=v2` (port 4652) | Refused at start-up: "Refusing to start: RENEWALS_PRICE_SOURCE is 'v2' … Unset it." It does not quietly run the demo. |
| 4a | New tests against a `git archive origin/rr-19-v2-adapter` copy (with the branch's `tests/test_rr20_*.py` and `pricing_*` fixtures) | All 5 files fail at collection, because the modules are missing. As required. |
| 4b | `tests/test_rr20_gate_fixes.py` on the pre-fix tree `4a1343d` (fix tests present, fix code absent) | **13 failed, 30 passed.** All 13 new bad-port and huge-key tests fail. The 14th new test passes on both trees, as expected: it checks that an 18-digit payment number is still read. On HEAD all 43 pass. |
| 4c | Adversarial probes (54 cases) for the two rules the fix adds. The two calls go over real HTTP to a hostile loopback "v2.0" server on 127.0.0.1:4661 through `ProposedCallsHttpTransport`. Callbacks go through the product's `app/api/pay.process_callback` with the v2 provider selected. | **54/54 hold** (details below) |
| 5 | `git merge-tree --write-tree origin/main HEAD` (main at `ed96fd3`) | Clean (`ff2ac6a`), no conflicts. It also merges cleanly with `origin/rr-19-v2-adapter`. |

### 4c. Adversarial probes

**Rule 1: an address with no host, or a port that cannot be read, is refused and never crashes.** I used 10 bad addresses:
- `:0`
- `:65536`
- `:4661x`
- `:4661:4661`
- Arabic-Indic digits for the port
- `http://[::1:99999/p`, an unclosed IPv6 bracket that `urlsplit` raises on
- `http:///…`, with no host
- `: 4661`, with a space before the port
- `[::1]:70000`
- `https://:4661/p`

Each was tried in 3 places:
- **As `payment_url` in a `request_issuance` answer over HTTP:** all 10 raise `V2ResponseRefused`. Exactly one `v2_response_refused` row is audited, and no `v2_payment_link_received` row is recorded.
- **As `policy_pdf_url` in a signed result through `process_callback`:** all 10 come back `rejected`, and the payment stays `pending`.
- **As `policy_pdf_url` in a `get_issuance_result` poll answer over HTTP:** all 10 raise `PolicyRefused`. The policies table stays at 0 rows, and a `get_issuance_result` refusal is audited.

**Rule 2: the idempotency key is bounded, so a huge or odd key is refused and never crashes.** I used 10 keys:
- 19 digits
- 2^63
- an Arabic-Indic `١`
- a trailing `\n`
- `0001`
- 17 zeros then `1`
- a 200-character renewal part
- an empty payment number
- a trailing space
- a full-width `１`

Each was tried in 2 places:
- **Through `process_callback`:** all 10 are `rejected`, the payment stays `pending`, and `record_confirmation` also returns `rejected`.
- **In a poll answer over HTTP:** all 10 raise `PolicyRefused`, with 0 policies.

The keys that match the loose regex (`\n`, Unicode digits, leading zeros) are still refused, because `check_result` compares the key exactly with the one on record.

**Controls:**
- A valid link over HTTP is recorded once.
- A valid signed result is `applied`, and its replay comes back `duplicate`.
- A valid poll answer issues `DEMO-SBI_GENERAL-2026-000101` exactly once, and a second `issue_policy` call is idempotent.
- `host_of` never raises, even on `""` or `"::::"`.
- `payment_id_from_key(None)` and `payment_id_from_key(12)` both return None.

## Findings

(none)

## Notes for the orchestrator (not findings)

- **N1, wiring gap (known and documented).** The probe confirmed that with `RENEWALS_PRICE_SOURCE=v2` forced in-process, an applied v2.0 callback reaches `app/engine/conversation.py:_on_paid`. That function still calls the demo `app.policy.issue.issue_policy`, not `get_issuer()`. This is the gap `docs/v2-adapter-contract.md` section 10, "Wiring into the product", lists for files RR-20 may not touch. It is safe today because the start-up guard in `app/config.py` refuses `v2`. The guard must stay until those hook lines land.
- **N2, Unicode digits in the key regex.** `_KEY` uses `\d`, which matches Unicode digits in Python. It is harmless, because of the exact-key comparison in `check_result`. An ASCII-only `[0-9]` would be tidier in a later change.

## Doc lines the orchestrator may add

- RR-20 r3 gate: PASSED at `99c7a7b`. 5086 no-key tests passed, hygiene 35/35, simulated demo_check 15/15, and the branch merges cleanly with main and rr-19. Claude-mode demo_check and llm_smoke are still to be run by the local step.
