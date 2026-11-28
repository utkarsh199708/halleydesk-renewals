GATE PASSED

# Gate report: RR-23 hosting config (`rr-23-hosting-config`), round 3 (re-gate)

Gated head: `38264c2` (detached at `origin/rr-23-hosting-config`). Diff judged: `git diff origin/rr-98-hosting-spec...HEAD`.
`origin/rr-98-hosting-spec` (`d221dd8`) is fully merged into the branch.

**What the fix round did.** The previous gate ran on `519eeb0`. Since then the branch has only two commits, `05706dd` and
`38264c2`. Both are plain merges of `origin/rr-98-hosting-spec`, and `git show --remerge-diff` is empty for each, so the
writer made no edits while merging. `git diff 519eeb0 HEAD` over the writer's own files (`app/logsetup.py`,
`deploy/logging`, `deploy/monitoring`, `deploy/retention`, `docs/hosting`, `tests/test_rr23_*`) is empty. **None of the six
previous findings was addressed.** All six still reproduce exactly as before (see below). The previous gate marked
all six as non-blocking, and they are still non-blocking, so they carry over as open items.

Claude-mode demo_check and llm_smoke were **not run here**, because this VM has no Anthropic key. A separate local step
runs them. Every run below used `env -u ANTHROPIC_API_KEY`.

## Results

| Step | Check | Result |
|---|---|---|
| 1 | Scope of `git diff origin/rr-98-hosting-spec...HEAD --stat` (23 files, +1820) | Pass. Every file is in the allowed list: `app/logsetup.py`, `deploy/logging/*`, `deploy/monitoring/*`, `deploy/retention/*`, `docs/hosting/*`, `tests/test_rr23_*.py`. There are no edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `app/ai/*`, `docs/KNOWN_ISSUES.md` or `.claude/**`. |
| 1a | Scope of the fix commits (`519eeb0..38264c2`) | Pass. These are two clean merges of the base. The writer changed no file, so nothing was added outside scope. |
| 2 | Full no-key suite. Run because the merges pulled in 47 changed base files, including `app/config.py`, `app/api/*` and `app/ai/*`. | Pass. 6976 passed, 2 skipped in 330 s. The skips are in `tests/test_rr98_deploy_files.py:25`, a base-branch file: no `yaml` module. No ui_smoke failures. |
| 2a | `tests/test_hygiene.py` on its own | Pass. 35 passed. |
| 2b | `tests/test_rr23_hosting_{config,retention,logsetup}.py` | Pass. 94 passed. |
| 3 | Simulated demo_check (`RENEWALS_LLM=simulated`, 127.0.0.1:4651, temp DB under /tmp, throwaway access code) | Pass. 15/15 steps in 0.6 s. The server was stopped and port 4651 is closed. `run.py` starts a `python -m app` child that outlives a kill of the parent, so the child was stopped separately. |
| 4a | New tests against `git archive origin/rr-98-hosting-spec` | They fail on the base, as they should. Config: 16 failed, 4 passed. Retention: 11 failed. Logsetup: collection error, because `app.logsetup` does not exist on the base. |
| 4b | Adversarial probes of findings 1 to 6, through the logger (`logsetup.configure`) and `redact()` | All six reproduce unchanged (see below). The masked forms are still masked: `+919876543210`, `9876543210` and `98765-43210`. |
| 4c | Real HTTP path: uvicorn and `create_app()` on 127.0.0.1:4652 with `logsetup.configure()` and `log_config=None`, temp DB, throwaway code | Partial. Every line is JSON. The access code, a name in the path, `9876543210` (logged as `/api/x/[phone]`) and `/api/x/98765:43210` (withheld) do not appear. `/api/x/98-76-54-32-10` is logged in clear (finding 1). The method reads `[withheld]` (finding 4). The server was stopped and port 4652 is closed. |
| 4d | Prices, compliance claims, real hosts and secret values in the owned files | Pass. There is no price, and only `example.invalid` and `example.com` hosts appear. The only key shapes are test fixtures. The checklist says it is "not a compliance statement". |
| 5 | `git merge-tree --write-tree origin/main HEAD` (main `a49633d`) | Clean (exit 0, tree `900587a`), no conflicting files. |

## Previous findings re-probed (all still open, non-blocking as before)

| # | Original probe | Now |
|---|---|---|
| 1 | `log.info("call %s", v, extra={"ref": v})` for `98-76-54-32-10`, `98.76.54.32.10`, `98_76_54_32_10`, `9876-54-3210`, `9-8765-43210`, `91-98-76-54-32-10`, `98765----43210`, `98765:43210` and `98765#43210`, plus the uvicorn path `/api/x/98-76-54-32-10` | **Still leaks.** All 9 values appear in clear. The uvicorn access line shows `/api/x/98-76-54-32-10` over real HTTP. |
| 2 | `redact()` on `client_secret=abcd1234`, `access_token=abcd1234`, `secret: abcd1234`, `"password": "abcd1234"`, `password='hunter 22'` and `redis://:pw1234@host/0`, plus a `GATE_REDIS_URL` env var with an empty user | **Unchanged.** The first four and the URL come back unmasked. `password='hunter 22'` becomes `password=[secret] 22'`. The empty-user env password is not masked. |
| 3 | `redact("a-"*20000)`, `redact("a."*20000)`, `redact("ey-"*10000)` | **Unchanged.** They take 3.9 s, 4.2 s and 2.0 s. This is still unreachable through the logger, because arguments over 64 characters are withheld first. |
| 4 | Method in uvicorn access lines | **Unchanged.** Lines read `"[withheld] /healthz HTTP/1.1" 200` over real HTTP. |
| 5 | Per-test timeout on the timing tests | **Unchanged.** `test_redact_takes_linear_time_on_long_digit_runs` and `test_a_long_id_through_the_logger_is_fast` use only `perf_counter` and have no timeout. |
| 6 | `class S(str): __str__ = lambda s: "Ananya Deshpande +910000000118"`, then `log.info("v %s", S("ref1"))`. The same with an `int` subclass. An `extra=` NaN or infinite value. | **Unchanged.** The log shows `"msg": "v Ananya Deshpande [phone]"`, and the `int` subclass with `%s` leaks too. With `%d` it is safe. The NaN and infinite values are written as bare `NaN`/`Infinity`, which is not strict JSON. |

## Findings

None block the gate. All six are carried over unchanged from the previous round. The fix round consisted only of base
merges and did not touch them.

1. **Minor (carried over): phones split into 2-digit or mixed groups, or by `:` or `#`, pass through as arguments,
   `extra=` fields and uvicorn paths.** The suggested fix is the same as before: treat any chain that adds up to 10
   digits (with an optional prefix) across runs of 1 to 3 separators as a phone, whatever the group sizes, and add `:`
   and `#` to the separators.
2. **Nit (carried over): some secret forms in the template are still unmasked.** These are `client_secret=`,
   `access_token=`, `secret:`, JSON `"password":`, a quoted password with a space, and a URL with an empty user. Also, an
   empty-user `*_URL` env value is not added to the secret list.
3. **Nit (carried over): `redact()` takes quadratic time on long hyphen or dot runs** when called directly. It cannot
   be reached through the logger.
4. **Nit (carried over): the HTTP method in uvicorn access lines reads `[withheld]`.**
5. **Nit (carried over): the timing tests have no per-test timeout**, so a regression to backtracking code would hang
   instead of failing.
6. **Nit (carried over): a `str` or `int` subclass with its own `__str__` passes `_safe_arg` and is rendered through
   that `__str__`.** A fix is to convert a kept value to its base type first (`str.__str__(v)`, `int(v)`, `float(v)`).
   Side note: a NaN or infinite `extra=` value is written as bare `NaN`/`Infinity`. Using `allow_nan=False` with a
   fallback would keep every line strict JSON.

## Doc lines for the orchestrator

- RR-23 round 3 re-gate: passed. The fix round was two clean merges of rr-98-hosting-spec, and no open item was
  addressed. Six non-blocking items stay open in `app/logsetup.py`: split-phone shapes (2-digit groups, `:` and `#`
  separators), template secret forms, quadratic `redact()` on long hyphen or dot runs, the withheld HTTP method,
  timing tests without a timeout, and `str`/`int` subclass `__str__` plus non-strict-JSON NaN.
- Claude-mode demo_check and llm_smoke for this branch still need the separate local run, which needs a key.
