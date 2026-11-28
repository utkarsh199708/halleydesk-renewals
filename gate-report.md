GATE PASSED

# Gate report: RR-23 hosting config (`rr-23-hosting-config`), round 3

Gated head: `519eeb0` (detached at `origin/rr-23-hosting-config`). Diff judged: `git diff origin/rr-98-hosting-spec...HEAD`.
`origin/rr-98-hosting-spec` (`10d5f1e`) is fully merged into the branch (`56dc1d9`).

The fix round since round 2 has three commits (`cb714a9`, `d6f5d7a`, `519eeb0`). They touch only `app/logsetup.py` and
`tests/test_rr23_hosting_logsetup.py`, and they add fail-closed logging: a formatting error gives a `[withheld]` line
with `log_error`, and `SafeStreamHandler.handleError` never prints the raw record. **They do not address any of the
five round-2 findings.** All five still reproduce exactly as before (see below). Round 2 marked all five as
non-blocking, and they are still non-blocking, so they carry forward as open items.

Claude-mode demo_check and llm_smoke were **not** run here, because this VM has no Anthropic key. A separate local step
runs them.

## Results

| Step | Check | Result |
|---|---|---|
| 1 | Scope of `git diff origin/rr-98-hosting-spec...HEAD --stat` (23 files) | Pass. Every file is in the allowed list: `app/logsetup.py`, `deploy/logging/*`, `deploy/monitoring/*`, `deploy/retention/*`, `docs/hosting/*`, `tests/test_rr23_*.py`. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `app/ai/*` or `docs/KNOWN_ISSUES.md`. |
| 1a | Scope of the fix commits (`56dc1d9..519eeb0`) | Pass. Only `app/logsetup.py` (+42/-3) and `tests/test_rr23_hosting_logsetup.py` (+59). Nothing outside the original list. |
| 2 | Tests touched by the fix, or importing `app.logsetup`: `tests/test_rr23_hosting_logsetup.py`, `tests/test_rr23_hosting_config.py`, plus `tests/test_rr23_hosting_retention.py` | Pass. 94 passed in 3.7 s. |
| 2a | `tests/test_hygiene.py` on its own | Pass. 35 passed. |
| 2b | Full no-key suite | Not run. This is round 3 and the fix touched no file outside the original list, so the round rules do not call for it. |
| 3 | Simulated demo_check (`RENEWALS_LLM=simulated`, 127.0.0.1:4651, temp DB, throwaway access code) | Pass. 15/15 steps in 0.7 s. Server stopped and port 4651 closed afterwards. |
| 4a | New fail-closed tests against the pre-fix tree (`56dc1d9` with the branch's test files copied in) | They fail as they should: 4 failed (`inf-d`, `big-c`, `huge-int-extra`, `write_error`), 59 passed. `nan-dict` passes on the pre-fix tree too, because `"%d" % nan` raised `ValueError`, which was already caught. It is a regression guard, not a failing test. |
| 4b | Branch tests against `git archive origin/rr-98-hosting-spec` | They fail as they should: collection error, because `app.logsetup` does not exist on the base. |
| 4c | Adversarial probes of the fail-closed rule (formatting errors), 10 inputs | 8 of 10 safe: `%x` with a float, `%.*f` with a str, too few args, a missing dict key, an `object()` extra, a NaN extra, `created=inf` (gives a withheld line with `OverflowError`), an exception carrying owner text, and a call near the recursion limit. The other 2 leak owner text, through a str or int subclass with its own `__str__` (finding 6). |
| 4d | Adversarial probes of the never-print-on-write-error rule, 5 inputs | 5 of 5 safe: a write raising `OSError`, a flush raising `OSError`, a `UnicodeEncodeError` whose message carries owner text, a closed stream (`ValueError`), and a broken stream that is itself `sys.stderr` (swallowed, no raise). Owner text never reached stderr. |
| 4e | Real HTTP path: uvicorn and `create_app()` on 127.0.0.1:4652 with `logsetup.configure()`, temp DB, throwaway code | Partial. `/api/x/9876543210` logs as `[phone]`. Paths with spaces, `?code=<access code>` and `?token=` are withheld. The access code appears in neither log. `/api/x/98-76-54-32-10` is logged in clear (finding 1). Server stopped and port 4652 closed afterwards. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean (exit 0, tree `02cc63c`), no conflicting files. Merging with `origin/rr-98-hosting-spec` is also clean. |

## Round-2 findings re-probed (all still open, non-blocking as before)

| # | Original probe | Now |
|---|---|---|
| 1 | `log.info("call %s", v)` and `extra={"ref": v}` for `98-76-54-32-10`, `98.76.54.32.10`, `98_76_54_32_10`, `9876-54-3210`, `9-8765-43210`, `91-98-76-54-32-10`, `98765----43210`, `98765:43210`, `98765#43210`, and the uvicorn path `/api/x/98-76-54-32-10` | **Still leaks.** All 9 values appear in clear in both `msg` and `ref`, and the uvicorn access line shows the path in clear over real HTTP. `+919876543210`, `9876543210` and `98765-43210` are still masked. |
| 2 | `redact()` on `client_secret=abcd1234`, `access_token=abcd1234`, `secret: abcd1234`, `"password": "abcd1234"`, `password='hunter 22'`, `redis://:pw1234@host/0`, plus a `GATE_REDIS_URL` env var with an empty user | **Unchanged.** The first four and the URL are returned unmasked. `password='hunter 22'` becomes `password=[secret] 22'`. The empty-user env value and its password are not added to the secret list. |
| 3 | `redact("a-"*20000)`, `redact("a."*20000)`, `redact("ey-"*10000)` | **Unchanged.** They take 5.3 s, 4.9 s and 2.5 s. This still cannot be reached through the logger, because arguments over 64 characters are withheld first. |
| 4 | uvicorn access line method | **Unchanged.** Lines read `"[withheld] /healthz HTTP/1.1" 200`, seen over real HTTP too. |
| 5 | Per-test timeout on the timing tests | **Unchanged.** `test_redact_takes_linear_time_on_long_digit_runs` and `test_a_long_id_through_the_logger_is_fast` still use only `perf_counter` and have no timeout. |

## Findings

None block the gate. Items 1 to 5 are carried over from round 2 unchanged. Item 6 is new in this round, but the code
behind it predates the fix round.

1. **Minor (carried over): phones split into 2-digit or mixed groups, or by `:` or `#`, pass through as arguments,
   `extra=` fields and uvicorn paths.** Reproduced as in the table above. The suggested fix is the same as in round 2:
   treat any chain that adds up to 10 digits (with an optional prefix) across runs of 1 to 3 separators as a phone,
   whatever the group sizes, and add `:` and `#` to the separators.
2. **Nit (carried over): template-only secret forms are still unmasked.** These are `client_secret=`, `access_token=`,
   `secret:`, JSON `"password":`, a quoted password with a space, and a URL with an empty user. In addition, an
   empty-user `*_URL` env value is not added to the secret list.
3. **Nit (carried over): `redact()` takes quadratic time on long hyphen or dot runs** when called directly. It cannot
   be reached through the logger.
4. **Nit (carried over): the HTTP method in uvicorn access lines reads `[withheld]`.**
5. **Nit (carried over): the timing tests have no per-test timeout**, so a regression to backtracking code would hang
   instead of failing.
6. **Nit (new, pre-existing code): a `str` or `int` subclass with its own `__str__` passes `_safe_arg` and is rendered
   through that `__str__`.** For example, `class S(str): __str__ = lambda s: "Ananya Deshpande +910000000118"`, then
   `log.info("v %s", S("ref1"))` logs `v Ananya Deshpande [phone]`. The same happens with an `int` subclass. `_safe_arg`
   checks the underlying value, but `%s` calls `__str__`. `extra=` is safe, because `redact()` and `json` use the base
   value. This needs a custom type defined in developer code, so it is unlikely in practice. A fix is to convert a
   kept value to its base type first (`str.__str__(v)`, `int(v)`, `float(v)`).
   Also a minor side note: a NaN or infinite `extra=` value is written as bare `NaN`/`Infinity`. That is not strict
   JSON, and a log shipper may reject the line. It is safe, but `allow_nan=False` with a fallback would keep every line
   parseable.

## Doc lines for the orchestrator

- RR-23: the fail-closed logger (round-3 fix) is verified. The round-2 phone-shape and secret-form nits (1 to 5) are
  still open and non-blocking. Track them as one follow-up ticket for `app/logsetup.py`, together with the
  `__str__`-subclass nit (6).
- RR-23 hook still pending for the owner of `app/__main__.py`: call `app.logsetup.configure_from_env()` after
  `logging.basicConfig`. `logsetup` is not wired into the running app yet, so JSON logs stay off in the demo.
- Claude-mode demo_check and llm_smoke for this branch must be run by the separate local step (no key in the gate VM).
