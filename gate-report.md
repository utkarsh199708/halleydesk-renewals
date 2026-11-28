GATE PASSED

# Gate report: RR-23 hosting config (`rr-23-hosting-config`), round 3 (re-gate)

Gated head: `c573038`, checked out detached and read-only at `origin/rr-23-hosting-config`. Diff judged: `git diff origin/rr-98-hosting-spec...HEAD`.
`origin/rr-98-hosting-spec` (`86d3dfc`) is fully merged into the branch.

**What the fix round did.** The previous gate ran on `38264c2`. Since then the branch has three first-parent commits:

- `f370c83` merges `origin/rr-98-hosting-spec`.
- `6c5fd2e` merges `origin/main` directly.
- `c573038` merges `origin/rr-98-hosting-spec` again.

`git show --remerge-diff` is empty for all three, so the writer made no edits while merging. `git diff 38264c2 HEAD` over the writer's own files (`app/logsetup.py`,
`deploy/logging`, `deploy/monitoring`, `deploy/retention`, `docs/hosting`, `tests/test_rr23_*`) is empty. **None of the six
previous findings was addressed.** All six still reproduce exactly as before. They were non-blocking then and are
non-blocking now, so they carry over as open items.

The merges bring in only base and main changes: `.github/workflows/ci.yml`, `docs/KNOWN_ISSUES.md`, `docs/security/*` (3 files)
and `tests/test_security_pack_docs.py`. The writer authored none of them.

Merging `origin/main` directly (`6c5fd2e`) goes beyond the instruction to merge only the parent branch. The net effect is
nil: the same main commit `c45c29d` is already in `origin/rr-98-hosting-spec`, and the diff against the base still
contains only the writer's 23 files.

Claude-mode demo_check and llm_smoke were **not run here**, because this VM has no Anthropic key. A separate local step
runs them. Every run below used `env -u ANTHROPIC_API_KEY`.

## Results

| Step | Check | Result |
|---|---|---|
| 1 | Scope of `git diff origin/rr-98-hosting-spec...HEAD --stat` (23 files, +1820) | Pass. Every file is in the allowed list: `app/logsetup.py`, `deploy/logging/*`, `deploy/monitoring/*`, `deploy/retention/*`, `docs/hosting/*`, `tests/test_rr23_*.py`. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `app/ai/*`, `docs/KNOWN_ISSUES.md` or `.claude/**`. |
| 1a | Scope of the fix commits (`38264c2..c573038`) | Pass. Three clean merges, with no change to any writer file, so nothing was added outside scope. |
| 2 | Full no-key suite. It is run because the merges pulled in base changes outside the writer's list (CI yaml, security docs and a test). | Pass. 6979 passed, 2 skipped in 320 s. Both skips are in `tests/test_rr98_deploy_files.py:25`, a base-branch file, because the `yaml` module is missing. No ui_smoke failures: the real-Chrome tests ran and passed. |
| 2a | `tests/test_hygiene.py` on its own | Pass. 35 passed. |
| 2b | Touched and importing tests: `test_rr23_hosting_{config,logsetup,retention}`, `test_rr98_deploy_files`, `test_security_pack_docs` | Pass. 163 passed, 2 skipped (the same yaml skip). |
| 3 | Simulated demo_check (`RENEWALS_LLM=simulated`, 127.0.0.1:4651, temp DB under /tmp, throwaway access code) | Pass. 15/15 steps in 0.7 s. The server process group was stopped. No `run.py` or `python -m app` process is left, and port 4651 is closed. |
| 4a | New tests against `git archive origin/rr-98-hosting-spec` | They fail on the base, as they should. Config: 16 failed, 4 passed (the 4 are guard tests that pass vacuously). Retention: 11 failed. Logsetup: collection error, because there is no `app.logsetup` on the base. |
| 4b | Adversarial probes for findings 1 to 6, through the logger (`logsetup.configure`) and `redact()` | All six reproduce unchanged (see below). The masked forms are still masked: `+919876543210`, `9876543210` and `98765-43210`. |
| 4c | Real HTTP path: uvicorn plus `create_app()` on 127.0.0.1:4652, with `logsetup.configure()`, `log_config=None`, a temp DB and a throwaway code | Partial. Every line is valid JSON. The access code is never logged. `/api/x/9876543210` is logged as `/api/x/[phone]` and `/api/x/98765:43210` as `[withheld]`. `/api/x/98-76-54-32-10` is in clear (finding 1). `/api/x/Ananya` is in clear (finding 7, a new observation). The method reads `[withheld]` (finding 4). The server was stopped and port 4652 is closed. |
| 4d | `deploy/retention/prune.py` (code unchanged) | Pass. It refuses (rc 2) `--keep-days 10`, `--root /`, `--root /etc/../etc` and a future `--now`. |
| 4e | Prices, compliance claims, real hosts and secret values in the owned files | Pass. No price or fee pattern matched. Hosts are `example.invalid` and `example.com` only. |
| 5 | `git merge-tree --write-tree origin/main HEAD` (main `c45c29d`) | Clean: exit 0, tree `c3ba6b8`, no conflicting files. |

## Previous findings re-probed (all still open, non-blocking as before)

| # | Original probe | Now |
|---|---|---|
| 1 | `log.info("call %s", v, extra={"ref": v})` for nine values: `98-76-54-32-10`, `98.76.54.32.10`, `98_76_54_32_10`, `9876-54-3210`, `9-8765-43210`, `91-98-76-54-32-10`, `98765----43210`, `98765:43210` and `98765#43210`. Also the uvicorn path `/api/x/98-76-54-32-10`. | **Still leaks.** All 9 values appear in clear. Over real HTTP, the uvicorn access line shows `/api/x/98-76-54-32-10`. |
| 2 | `redact()` on `client_secret=abcd1234`, `access_token=abcd1234`, `secret: abcd1234`, `"password": "abcd1234"`, `password='hunter 22'` and `redis://:pw1234@host/0`, plus a `GATE_REDIS_URL` env var with an empty user | **Unchanged.** The first four and the URL come back unmasked. `password='hunter 22'` becomes `password=[secret] 22'`. The password from the empty-user env var is not masked. |
| 3 | `redact("a-"*20000)`, `redact("a."*20000)`, `redact("ey-"*10000)` | **Unchanged.** They take 4.7 s, 4.5 s and 2.1 s. This still cannot be reached through the logger, because an argument over 64 characters is withheld first. |
| 4 | Method in uvicorn access lines | **Unchanged.** Over real HTTP the lines read `"[withheld] /healthz HTTP/1.1" 200`. |
| 5 | Per-test timeout on the timing tests | **Unchanged.** `test_redact_takes_linear_time_on_long_digit_runs` and `test_a_long_id_through_the_logger_is_fast` use only `perf_counter` and have no timeout. `pytest-timeout` is not installed. |
| 6 | `str` and `int` subclasses with their own `__str__`; NaN and infinite `extra=` values | **Unchanged.** The `str` subclass logs `"msg": "v Ananya Deshpande [phone]"` and the `int` subclass logs `"v Ananya Deshpande"`. NaN and infinity are written as bare `NaN`/`Infinity`, which is not strict JSON. |

## Findings

None block the gate. Findings 1 to 6 carry over unchanged, because the fix round was base merges only. Finding 7 is a
new observation on code that has not changed, and it does not block.

1. **Minor (carried over): phones split into 2-digit or mixed groups, or by `:` or `#`, pass through.** This covers
   arguments, `extra=` fields and uvicorn paths. Suggested fix: treat any chain that adds up to 10 digits (with an
   optional prefix) across runs of 1 to 3 separators as a phone, whatever the group sizes, and add `:` and `#` to the
   separators.
2. **Nit (carried over): some secret forms are unmasked:** `client_secret=`, `access_token=`, `secret:`, JSON
   `"password":`, a quoted password with a space, and a URL with an empty user. An empty-user `*_URL` env value is also
   not added to the secret list.
3. **Nit (carried over): `redact()` is quadratic on long runs of hyphens or dots** when called directly. The logger
   cannot reach it.
4. **Nit (carried over): the HTTP method in uvicorn access lines reads `[withheld]`.**
5. **Nit (carried over): the timing tests have no per-test timeout**, so a regression back to backtracking would hang
   the test instead of failing it.
6. **Nit (carried over): a `str` or `int` subclass with its own `__str__` passes `_safe_arg`** and is rendered through
   that `__str__`. Suggested fix: convert a kept value to its base type first (`str.__str__(v)`, `int(v)`, `float(v)`).
   Also, NaN and infinite `extra=` values are written as bare `NaN`/`Infinity`. Use `allow_nan=False` with a fallback.
7. **Minor (new observation, the code is unchanged since earlier rounds): capitalised words joined by `-`, `_`, `.` or
   `/` pass as identifiers.** `log.info("v %s", x)` logs these in clear: `Ananya-Deshpande`, `Ananya_Deshpande`,
   `Ananya.Deshpande`, `/owner/Ananya` and `Nahi-chahiye`. A bare `Ananya` is withheld. A uvicorn path such as
   `/api/x/Ananya` is also logged in clear. Owner text normally contains spaces and is withheld, so the exposure is
   small. Suggested fix: apply the capitalised-word rule to each `-_./:#`-separated part of an argument, keeping known
   id shapes such as `RN-0001`.

## Doc lines for the orchestrator

- Add to the RR-23 follow-ups (not `docs/KNOWN_ISSUES.md`, which the writer may not touch): "`app/logsetup.py` redaction
  gaps open from the gates: split phones in 2-digit/mixed groups or with `:`/`#`; `client_secret=`, `access_token=`,
  `secret:`, JSON `"password":` and empty-user URL forms; joined capitalised names (`Ananya-Deshpande`, `/owner/Ananya`);
  the uvicorn method shows `[withheld]`; no per-test timeout on the timing tests; `str`/`int` subclasses rendered
  through their own `__str__`; NaN/Infinity in `extra=`."
- Reminder: Claude-mode demo_check and llm_smoke still need the separate local run.
