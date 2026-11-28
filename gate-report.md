GATE PASSED

# Gate report: RR-23 hosting config (`rr-23-hosting-config`), round 3

Commit checked: `f041f51` (detached at `origin/rr-23-hosting-config`). Diff checked: `git diff origin/rr-98-hosting-spec...HEAD`.
Fix commits this round: `9ea9901` (tests only) and `28c4169` (`app/logsetup.py`, `deploy/logging/README.md`,
`deploy/logging/log-fields.json`). `f041f51` is a plain merge of `origin/rr-98-hosting-spec` with no edits by the writer.

Claude-mode demo_check and llm_smoke were **not run here**. There is no Anthropic key in this VM, and a separate local
step runs them. Every run below used `env -u ANTHROPIC_API_KEY`.

## Results

| # | Check | Result |
|---|-------|--------|
| 1 | Scope (`--stat`, 23 files, +1725) | PASS: every file is in the allowed list (`app/logsetup.py`, `deploy/logging/*`, `deploy/monitoring/*`, `deploy/retention/*`, `docs/hosting/*`, `tests/test_rr23_*.py`). No edit to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `docs/KNOWN_ISSUES.md`, `app/ai/*` or `.claude/**`. The fix round added nothing outside scope. |
| 2a | Full no-key pytest (run because the merge pulled in base changes) | PASS: 5427 passed, 2 skipped (`tests/test_rr98_deploy_files.py:23`: no `yaml` module; this is a base-branch file, not this writer's). No ui_smoke failures. |
| 2b | `tests/test_hygiene.py` with the rr23 and rr98 test files | PASS: 147 passed, 2 skipped (the same yaml skip) |
| 3 | Simulated demo_check (port 4651, temp DB, throwaway code) | PASS: 15/15. Server stopped. |
| 4a | New tests against the base (`git archive origin/rr-98-hosting-spec`) | FAIL on the base, as they should: config 16 failed / 4 passed, retention 11 failed, logsetup fails at collection (the module is missing) |
| 4b | Round-2 tests against the round-2 code (`a2829b2`) | FAIL on that code, as they should: 11 of 12 shape/secret tests failed. The timing test hangs on `a2829b2` (it was killed at 600 s), so it does catch the old backtracking. |
| 4c | Adversarial probes (regex timing, phone shapes, URL and key=value secrets, real HTTP path with JSON logs on) | PASS for every rule from the previous round. See the findings for leftovers that were already there before this round. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | PASS: clean (tree `20d02e5`), no conflicting files |
| - | No price, compliance claim, real host or secret value in the owned files | PASS (`example.invalid` / `example.com` hosts only; the price-guard test is present) |

### Re-check of the previous findings

| Prev | Original probe now | Status |
|------|--------------------|--------|
| 1 (blocking): exponential `_SPLIT_PHONE` | `redact()` on digits plus a letter: 20, 22, 24, 26, 40, 64, 200 and 2000 digits each take 0.0004 to 0.0008 s (before: 3.5 s at 26 digits). `"20261128103000123456789Z"` takes 0.0005 s. `log.info("job %s", "2718...3527abcdef")` takes 0.0005 s (before: 234 s). The `extra=` path takes 0.0006 s. `"1"*64+"a"` and `("1"*30+"a ")*20` take under 0.001 s. 200k-character runs of digits and separators take 0.13 to 0.33 s (linear). The split-phone code is now a linear scan over digit groups (`_mask_split_phones`, at most 14 groups per start). | **FIXED** |
| 2: template shapes unmasked | `98765 - 43210`, `98765–43210`, `98765/43210`, `98765_43210`, `9 8 7 6 5 4 3 2 1 0`, `98765−43210`, `98765 . 43210`, `091-98765-43210`, `0 98765 43210` and `9876 543 210` are all masked as `[phone]` | **FIXED** |
| 3: `@` inside a URL password | `postgresql://user:p@ss@db...` and `user:p@ss@w@rd@db...` now read `postgresql://[secret]@db.example.invalid/r` | **FIXED** |
| 4: key=value and bare URL password | `host=db password=hunter22`, `PASSWORD = x`, `pwd=x;`, `token=x&`, `passwd=`, `api_key=` are masked. The bare password of a credential `*_URL` env var is masked in the template, in arguments and in `extra=`. | **FIXED** |
| 5: inert hooks | Unchanged and documented. Checked with the documented hook (`configure_from_env()` plus `log_config=None`) on a real uvicorn server at 127.0.0.1:4652 with `RENEWALS_JSON_LOGS=1`. Every line was JSON (uvicorn.error, uvicorn.access, app). Planted owner text, `+91` phone, 10-digit phone, `sk-` key, secret-env token and DB password never appeared, including in access-log paths, query strings and exception text. Without `log_config=None`, uvicorn's own lines bypass the JSON handler, which is exactly what the README hook text warns about. | Note |

## Findings

None of these block the gate. All of them were already in the code before this round (they reproduce on `5f962a3` and `a2829b2`).

1. **Minor: phones split into 2-digit or mixed groups without spaces pass through as arguments and `extra=` fields.**
   The new linear scanner accepts only groups of 3 or more, or all single digits. A space-free argument matches the
   identifier rule, so it is kept and not withheld. Leaks:
   - `log.info("call %s", "98-76-54-32-10")`. The same holds for `98.76.54.32.10`, `98_76_54_32_10`, `9876-54-3210`,
     `9-8765-43210`, `91-98-76-54-32-10` and `98765----43210` (four separators).
   - `98765:43210` and `98765#43210`: `:` and `#` are allowed in identifiers but are not phone separators.
   - The same values in `extra={"ref": ...}` and in a uvicorn access-log path (`/api/x/98-76-54-32-10`).

   These are unusual shapes for an Indian mobile number, and the `+91`, 10-digit, `98765-43210` and `9876 543 210` forms
   are all masked. Even so, the ticket says a planted phone must never appear. Suggested fix: in the scanner, treat any
   chain of 10 digits (optionally with a prefix) across 1 to 3 separator characters as a phone whatever the group sizes,
   and add `:` and `#` to the separators. Dates and times stay safe because they do not add up to 10 digits.
2. **Nit: template-only secret forms that are still unmasked.** `client_secret=x` and `access_token=x` are not masked
   (no `\b` before `secret`/`token` after `_`). Neither are `secret: x` or `"password": "x"`. In
   `password='hunter 22'` only the first word is masked. In `redis://:pw@host` (empty user) the URL is not masked, and
   the same value in a `*_URL` env var is not added to the secret list. All of these are template text, which is
   documented as trusted, except the empty-user env var. No `*_URL` in the env templates uses that form today.
3. **Nit: quadratic time on long hyphen or dot runs in `redact()` called directly.** `"a-"*20000` takes 5.0 s,
   `"a."*20000` takes 5.6 s and `"ey-"*10000` takes 1.9 s (URL-scheme and JWT patterns starting at every `\b`). This
   cannot be reached through the logger: arguments and `extra=` values over 64 characters are withheld before
   `redact()`, and the template is developer text. It matters only if `redact()` is ever reused on untrusted long text.
4. **Nit: the HTTP method in uvicorn access lines reads `[withheld]`.** `GET` and `POST` match the capitalised-word
   rule, so access lines read `"[withheld] /healthz HTTP/1.1" 200`. This is safe but loses information. Suggest
   allowing an all-caps word up to 7 letters, or the HTTP method names.
5. **Nit: no per-test timeout on the timing tests.** Against backtracking code they hang (600 s and more) instead of
   failing fast. Running each probe in a subprocess or thread with a timeout would make a regression fail fast.

## Doc lines for the orchestrator

- RR-23 r3: the round-2 blocking ReDoS is fixed (linear scan). JSON logs, once hooked with `log_config=None`, kept
  every planted owner text, phone and key out of a real uvicorn run.
- Hooks still pending for other owners: `app/__main__.py` (`configure_from_env()` plus
  `log_config=None if json_logs else uvicorn.config.LOGGING_CONFIG`), and `app/ai/agent.py` (`RENEWALS_MODEL_BASE_URL`
  to the client's `base_url`). Both are described in `docs/hosting/README.md`.
- Follow-up (minor): mask 10-digit phones in any grouping in `app/logsetup.py` (finding 1).
- Claude-mode demo_check and llm_smoke are still to be run by the local keyed step.
