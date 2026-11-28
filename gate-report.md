GATE FAILED

# Gate report: rr-23-hosting-config, round 2

Checked out `origin/rr-23-hosting-config` at `a2829b2`, detached and read-only. Diff judged: `git diff origin/rr-98-hosting-spec...HEAD`.
Fix commits: `5505442` (tests first), then `a2829b2` (fix). This run used only no-key suites: `ANTHROPIC_API_KEY` was
unset and there is no key in this VM. **Claude-mode demo_check and llm_smoke were NOT run here.** A separate local
step runs them.

## Results

| Step | Result |
|---|---|
| 1. Scope (`--stat`, 23 files) | Pass. Every file is in the writer's list: `app/logsetup.py`, `deploy/logging/*`, `deploy/monitoring/*`, `deploy/retention/*`, `docs/hosting/*`, `tests/test_rr23_*.py`. The fix commits touched only `app/logsetup.py`, `deploy/logging/README.md`, `deploy/logging/log-fields.json`, `deploy/monitoring/probe.py`, `deploy/retention/README.md`, `deploy/retention/prune.py` and `tests/test_rr23_hosting_{config,logsetup,retention}.py`. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `app/ai/*` or `docs/KNOWN_ISSUES.md`. |
| R1 finding 1 (split phones) | Fixed. All five original probes are now masked (details below). |
| R1 finding 2 (`--now`) | Fixed. A future `--now` is refused. |
| R1 finding 3 (one-word replies, emails, non-string msg) | Fixed. A lower-case single word is now a documented limit. |
| R1 finding 4 (DSN credentials) | Fixed. A `user:pass@` in a URL is masked. A credential-bearing `*_URL`/`*_DSN`/`*_URI` value is masked by value. |
| R1 finding 5 (probe redirects, proxy) | Fixed. No redirect is followed and proxy variables are ignored. |
| 2. Tests touched by the fix plus importers (`test_rr23_hosting_config/logsetup/retention`, `test_rr98_deploy_files`, `test_hygiene`) | 117 passed, 2 skipped. The 2 skips are in `test_rr98_deploy_files.py:24` (`yaml` is not installed in the venv; this is in the base and not part of this change). |
| 2b. `tests/test_hygiene.py` on its own | 35 passed. |
| 2c. Full no-key suite | Not run. This is round 2 and the fix touched no file outside the original list, so the round-2 rule skips it. |
| 3. Simulated demo_check (127.0.0.1:4651, temp DB, throwaway code) | **15/15 passed.** The server was stopped and no listener is left on 4650-4699. |
| 4a. New tests vs the base (`git archive origin/rr-98-hosting-spec`) | They fail as expected. `test_rr23_hosting_logsetup.py` cannot import `app.logsetup`. `config` and `retention`: 27 failed, 4 passed. |
| 4b. Fix-round tests vs the round-1 code (`5f962a3`) | 18 failed, 48 passed. Each fix test fails on the old code: split phones, one-word args and emails, non-string msg, DSN credentials, owner-named field, future `--now`, probe redirect. |
| 4c. Adversarial probes (about 45 logging inputs, 5 redirect codes plus proxy env, 8 `--now` values) | **One new blocking defect: catastrophic regex backtracking in `_SPLIT_PHONE` (finding 1).** The other gaps are minor (findings 2-4). |
| 5. `git merge-tree --write-tree origin/main HEAD` | Clean (tree `f956d97`), no conflicts. `origin/rr-98-hosting-spec` (`5510921`) is fully merged into the branch. |

### Re-run of the round-1 probes (through `JsonFormatter`, synthetic number)

- `log.info("sent to %s", "98765-43210")` gives `"sent to [phone]"`.
- `log.info("sent to %s", "98765.43210")` gives `"sent to [phone]"`.
- `extra={"owner": "98765-43210"}`: the field is dropped because the name contains `owner`.
- The template `"owner 98765 43210 replied"` gives `"owner [phone] replied"`. The template `"owner (+91) 98765 43210"` gives `"owner [phone]"`.
- More inputs that are now masked or withheld: `9876-543-210`, `98 76 54 32 10`, `+91-98765-43210`, `091 98765 43210`, `+91 98765-43210` and a double space.
- `Nahi`, `Haan`, `NAHI`, `owner@mail.example.com` and Devanagari `नहीं` as arguments give `[withheld]`. `owner_message` is dropped. `log.info({...})` gives `"msg": "[withheld]"`.
- A DSN given as an argument gives `[withheld]`. In a template it reads `postgres://[secret]@db.example.com/r`.
- Identifiers still pass: `RN-0001`, `reminded`, `2026-11-28`, ISO timestamps, `1.2.3`, numbers.
- `prune.py --now` set to `99999999999`, `now+1 day`, `now+120 s` or `inf` is refused. `now+30 s` (inside the 60 s tolerance) and past values still work. `nan` gives 0 candidates (safe). `--keep-days 1` is refused.
- Probe against a 301/302/303/307/308 that points at another loopback server: `up=0` and the target was hit 0 times. With `HTTP_PROXY` pointing at a live server, the proxy was not used. Remote and `127.0.0.1.nip.io` hosts are refused (rc 2).

## Findings

1. **Blocking (new in this fix round): `_SPLIT_PHONE` backtracks exponentially, so one log call can hang a thread
   for minutes** (`app/logsetup.py:75-76`, called from `redact()` at `:113`).
   - **Cause:** the pattern is `(?:\(...\)|\d{1,10})(?:[ .\-]{0,2}(?:\(...\)|\d{1,10}))+(?![\w])`. The separator
     `{0,2}` can match nothing, so a long unbroken run of digits can be split into groups in exponentially many ways.
     When the run is followed by a letter, the lookahead `(?![\w])` fails and the engine tries every split.
   - **Timings for `redact()` on digits followed by one letter:** 20 digits 0.05 s, 22 digits 0.22 s, 24 digits
     1.0 s, 26 digits 3.5 s. Each extra 2 digits costs about 4x more time.
   - **Realistic inputs:** `"20261128103000123456789Z"` (24 characters, timestamp-plus-sequence shape) took 0.5 s.
     Through the real logger, `log.info("job %s", "27182818284590452353602874713527abcdef")` (synthetic: 32 digits,
     then hex, as in a hash or a provider message id) took **234 s for that one call**. The `extra=` path and the
     template path go through the same `redact()`.
   - **Not a regression of round 1, but new:** the round-1 code (`5f962a3`) handles 40 digits plus a letter in
     0.0002 s.
   - **Impact once `RENEWALS_JSON_LOGS=1` is on:** any logged hash, idempotency key or long numeric id that starts
     with digits stalls the request or scheduler thread. In effect, anyone who can make a long value get logged can
     stall the app (denial of service). The logger is not enabled in the running app yet (the `app/__main__.py` hook
     is pending), so this is not live today. It is still a defect in the module this change adds, and it must be
     fixed before the hook lands.
   - **Fix direction for the writer:** stop the separator from being empty between digit groups (require 1-2
     separator characters, e.g. `[ .\-]{1,2}`, and match an unbroken run only through the existing `\d{10,}`
     pattern), or bound the number of groups. Then add a timing test, e.g. `redact("1"*64 + "a")` and
     `redact(("1"*30 + "a ")*20)` each finishing in under 0.1 s.

2. **Minor: a few split-phone shapes in the template are still not masked.** These are `98765 - 43210` (space,
   hyphen, space: three separator characters), `98765–43210` (en dash), `98765/43210`, `98765_43210` and
   single-digit groups (`9 8 7 6 5 4 3 2 1 0`). As arguments they are `[withheld]` or masked, so the leak exists only
   through the template, which the docstring documents as trusted prose. Even so, the docstring says phone masking
   applies to the template. Suggest adding `–`, `/`, `_` and up to 3 separator characters when finding 1 is fixed,
   or narrowing the docstring claim.

3. **Minor: a URL password containing an unencoded `@` is only partly masked.** In a template,
   `postgresql://user:p@ss@db.example.invalid/r` reads `postgresql://[secret]@ss@db...`, so the tail of the password
   (`ss`) leaks. RFC 3986 requires `%40` here, so this is an edge case. A greedy match up to the last `@` before the
   host would close it.

4. **Nit: key=value secrets in a template are not masked.** `"host=db password=hunter22"` (libpq keyword form) and
   a bare password from a `*_URL` variable that appears without its URL (`"gatepw123"`) pass through. Only
   template-embedded cases are affected, and that is the documented trusted-template limit. Suggest masking
   `(?i)\b(password|pwd|secret|token)=\S+`.

5. **Note (carried over, not a defect):** `RENEWALS_JSON_LOGS=1` and `RENEWALS_MODEL_BASE_URL` stay inert until the
   `app/__main__.py` and `app/ai/agent.py` hooks land. Both hooks are documented in `docs/hosting/README.md` and
   `docs/hosting/model-endpoint.md`. Still no compliance claim, no price, no real host and no secret value in the
   owned files. The writer added nothing outside scope in this round.

## Doc lines for the orchestrator

- KNOWN_ISSUES, for the orchestrator to add (the gate did not edit it): "RR-23 `app/logsetup.py`: do not enable
  `RENEWALS_JSON_LOGS` until the split-phone regex backtracking fix lands. A long digit run followed by a letter
  makes a single log call take seconds to minutes."
- Hook owners (unchanged from round 1): `app/__main__.py` should call `logsetup.configure_from_env()` only after
  finding 1 is fixed. `app/ai/agent.py:263` should read `RENEWALS_MODEL_BASE_URL` as documented in
  `docs/hosting/model-endpoint.md`.
