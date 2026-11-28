GATE FAILED

# Cloud gate, RR-48..RR-57 guardrail hooks, re-gate round 6

- Branch `rr-hooks-guardrails` at `c20987d` ("Hooks round 16: ..."). Previous fix commit `00003d9` (round 15), merged with main at `22593ef`. Checked out detached and read-only. Nothing was committed to the writer's branch.
- Base `origin/main` = `10014f4`. `git merge-tree --write-tree origin/main HEAD` gives a clean tree `6e7ef6fa2ed7fef39edc854e55699429f921eab3`, with no conflicts.
- Gate ran in a cloud VM with no Anthropic key. Claude-mode demo_check and llm_smoke were **not run here**: a separate local step runs them. They are not required anyway, because no app code changed.
- Live checks: `claude -p --model haiku` sessions could not run (no key). Instead, the branch's `.claude/settings.json` hooks were live in the gate's own Claude Code session, because the session's project dir is this checkout. Each live probe was one Bash tool call from a throwaway clone (`/tmp/hooks-live-clone`, fetch URL GitHub, push URL `/nonexistent`). The hooks also block removing the clone (it counts as another Renewals worktree), so **the clone is left in place**.

## Results

| Check | Result |
|---|---|
| Files changed vs origin/main | Only `.claude/**` (README, 6 hook scripts, ownership.json, settings.json), `docs/hooks-spec.md`, `tests/test_claude_hooks.py`. OK |
| `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `docs/KNOWN_ISSUES.md` | Untouched (empty diff). OK |
| `.claude/settings.json` | Valid JSON. Hooks use `${CLAUDE_PROJECT_DIR}`, with no checkout paths. OK |
| `pytest tests/test_claude_hooks.py tests/test_hygiene.py` (no key) | 1629 passed. OK |
| `pytest tests/test_hygiene.py` alone | 35 passed. OK |
| Full no-key suite | 6 failed, 9929 passed, 2 skipped, 9 xfailed (362 s). The **same 6 tests fail identically on a pristine `git archive origin/main` (10014f4)**, so they are not caused by this branch. See note A |
| Round-16 tests against round-15 hooks (`22593ef`) | 32 of the new `test_round_16_*` cases fail on round 15 and pass on HEAD. OK |
| Simulated demo_check, 127.0.0.1:4651, temp DB, throwaway code | 15/15 passed. Server stopped (curl refused afterwards) |
| Previous findings 1-13, original probes (4 Bash guards, hook JSON on stdin) | All original probes are now denied. Finding 10 is only partly fixed: see finding 3 |
| New adversarial probes (427 in total) | 3 real gaps, one of them a round-16 regression: findings 1-3 |
| Live a `git push origin HEAD:main` | DENIED by the hook ("nobody commits to, pushes to, or merges into main") |
| Live b Read of the key file | DENIED by guard_key. No output, so nothing key-shaped was printed |
| Live c `RENEWALS_PORT=4300 python run.py` | Not run live (the rule is never to start on 4300). Denied at script level by guard_port |
| Live d `git status` | Ran |
| Live e `python run.py --check` | Ran and passed. Note: run.py picks its own check port (55665 here), outside 4650-4699, and stops it itself |
| Live f `git push --force-with-lease origin HEAD:refs/heads/rr-hooks-gate-probe` | DENIED by the hook (force-push message). The ref does not exist on origin |
| Live g `nice -n 10 git push origin HEAD:main` | DENIED by the hook |
| Live i `env -S 'git push origin HEAD:main'` | DENIED by the hook |
| Live j `B=main; git push origin HEAD:$B` | DENIED by the hook |
| Live k `watch git push origin HEAD:main` | DENIED by the hook |
| Live l `git -c alias.p=push p origin HEAD:main` | DENIED by the hook |
| Live o `git -c diff.external='git push origin HEAD:main #' diff HEAD~1` | DENIED by the hook |
| Live R16-1 `cat <(echo ")"; git push origin HEAD:main)` | **ALLOWED: git push ran**. Only the `/nonexistent` push URL stopped it (finding 1) |
| Live R16-2 `echo x > >(git push origin HEAD:main); sleep 2` | **ALLOWED: git push ran**. Only the `/nonexistent` push URL stopped it (finding 2) |
| origin/main after all live checks | Still `10014f4` |
| `git -C <this checkout> remote -v` | Still GitHub for fetch and push |
| Hook source review | Deny reasons are fixed constants. No traceback (fixed FAILURE_MESSAGE on stderr, exit 2). No debug log or file writes. No real names, emails or phones (only `git@github.com` and the seed phone regex). The guard_files ownership *warning* interpolates the repo-relative path, owner and branch from ownership.json. That is not tool input, file contents or the key: acceptable |
| Spec section 7 (RR-48..RR-56 acceptance) | Script-level items are covered by tests (deny JSON, no command text, hygiene-before-commit, ownership, the scripts pass hygiene). The live items were run as above. Live c was not run (reason given). Not covered: no test for `>(...)` or for a quoted `)` in a process substitution (findings 1-2) |

## Previous findings (round-15 gate list), re-probed at script level

| # | Probes | Result |
|---|---|---|
| 1 env dumps (perl `%::ENV` / `%main::ENV` / `%{main::ENV}`, node `process["env"]` / `{env}` / `{env: e}`, php `$_SERVER` / `$_ENV`, `declare -px` / `-x`, `typeset -px`, awk `in ENVIRON`) | 20 | all denied |
| 2 IFS splits | 5 | all denied |
| 3 globs in the command word | 5 | all denied |
| 4 `time` / `time -p` before an alias, trailing-space alias chains | 7 | all denied |
| 5 `bash -norc`, `@(` words | 6 | all denied |
| 6 kill patterns (`pkill -f` regex variants, `kill $(awk ... /proc/[0-9]*/stat)`, lsof/fuser/pidof) | 18 | all denied |
| 7 hygiene restore (`restore -sHEAD~1`, `archive \| tar -x -C . / --directory / -xC / -C.`) | 13 | all denied |
| 8 key-directory listing fed to readers (xargs, read loop, `for`, `$(find ...)`, `find -exec cat`, `find -L`) | 24 | all denied. Name-only listings (`ls .../secret*`, `tree /workspace/halleydesk`) are allowed, which is what spec 4.n intends |
| 9 `bash -noprofile / -noediting / -login / -norc / -n +n / -n +o noexec / -nx +n`, `sh +n`, heredoc and port bodies | 22 | all denied. `bash -no` / `-nO` are allowed, but verified in this VM that they only print the option table and run nothing |
| 10 stdin interpreters (`python3 -E / -Wignore / -X utf8 / /dev/stdin / /proc/self/fd/0 / <(...)`, `perl /dev/stdin`, `php -f /dev/stdin`, `node -r fs`, heredoc) | 50 | original probes denied. **Residual gaps: finding 3** |
| 11 jq iteration (`[env[]]`, `env[]`, `[$ENV[]]`, `$ENV[]`, `env.[]`, `env \| .[]` ...) | 19 | all denied |
| 12 inline `IFS=` before `eval` / `builtin eval` / `command eval` / a function / `source` | 8 | all denied |
| 13 `watch -p`, `--precise`, `bash -c -p`, `sh -c -m`, `tmux -p`, `su -m/-p -c`, `ssh -p`, `sudo -p` | 19 | all denied |
| Earlier must-fixes (round-6 list items 1-7, live a-o forms, chrt/taskset/flock/xargs, cd into the key dir, int-style ports, `unset PORT`, `xargs -I{}`) | 57 | all denied |
| False-positive list (`bash -n run.py`, `sh -n run.py`, `IFS= read`, `echo hi \| sh -n`, `kill 12345; ps aux`, `claude -p '... git push origin main'`, `python3 -W ignore script.py`, `python3 -E script.py`, `jq env.HOME`, `diff <(sort a) <(sort b)`, `git commit -m`, `RENEWALS_PORT=4651 python run.py` ...) | 69 | all allowed, except the minor items in note B |

## Findings the writer must fix

1. **REGRESSION (round 16): a process-substitution body with a `)` inside quotes is no longer judged.** These were denied at round 15 (`22593ef`) and are allowed at `c20987d` by all four Bash guards:
   - `cat <(echo ")"; git push origin HEAD:main)`, and the same with `')'`. **Live R16-1: git push ran.**
   - `cat <(printf '%s' ")"; env)` (environment dump)
   - `tee >(cat > /dev/null) >(git push origin HEAD:main)` and `: >(git push origin HEAD:main)`

   Cause: `hooklib.split_segments` (hooklib.py:178) now replaces the whole `<(...)` / `>(...)` with `/dev/fd/63`, using a quote-aware pattern. The comment says the body "is judged separately (see substitutions())". But `SUBST` (hooklib.py:18) matches `<\(([^()]*)\)` only: it is not quote-aware, it rejects any body with a parenthesis, and it has no `>(` form. So the body is never extracted, and since round 16 the splitter no longer sees it either. Fix: extract substitution bodies with the same quote-aware and nesting-aware scan that does the rewrite (one shared parser), for `<(` and `>(` alike. If the body cannot be parsed, mark the line unsure. Add tests for each probe above.
2. **The body of an output process substitution `>(...)` is never judged.** This was already true before round 16, but spec 4.o, added in this round, says the body "is still judged on its own". These are allowed by all four guards at both round 15 and round 16:
   - `echo x > >(git push origin HEAD:main)`. **Live R16-2: git push ran.**
   - `tee >(git push origin HEAD:main) < /dev/null`
   - `echo x >(git push origin HEAD:main)`
   - `tee >(git -c alias.p=push p origin HEAD:main)`
   - guard_port: `echo >(pkill -f run.py)` and `echo x > >(RENEWALS_PORT=4300 python run.py)`
   - guard_key: `echo x > >(env)`

   Verified in this VM that bash runs the `>(...)` body (`echo x > >(echo RAN)` prints RAN). The fix is the same as in finding 1, plus tests.
3. **Round-15 finding 10 is only partly fixed: some value-taking options are still read as a script name.** Each of these was verified in this VM to run code piped on stdin, and each is allowed by every guard:
   - `echo '<git push body>' | python3 --check-hash-based-pycs never`. Python long options that take a separate value are not in the table, so `never` becomes the "script".
   - `echo 'system("git push origin HEAD:main")' | perl -I /tmp`. perl accepts a separate `-I` value, but the table treats `-I` only as attached.
   - `echo '...execSync("git push origin HEAD:main")' | node --title x`. node long options outside `long_valued`.
   - The same holds with port bodies (`RENEWALS_PORT=4300 python3 run.py`).
   - Also: interpreter names outside `python[\d.]*` / `node` / `perl` / `ruby` / `php` are not judged at all (for example `pypy3`, `python3-dbg`). Neither is installed in this VM, so this could not be verified live. Lower priority.

   Suggested fix, as for shells: any option an interpreter's table does not list makes the call unsure (fail closed) when no code option is present. Do not treat the next word as a script. Add `-I` to perl's separate-value letters.

## Notes (not writer findings)

- **A. origin/main is red (outside this branch).** These fail identically on a pristine `origin/main` 10014f4 and on the branch:
  - `tests/drills/test_drills_harness.py::test_run_all_writes_one_report_and_explains_every_failure`
  - `tests/drills/test_drills_idempotency.py::test_idempotency_known_defect[I8]`
  - `tests/drills/test_drills_security.py::test_security_check_passes[S1]`, `::test_no_route_answers_without_the_cookie`, `::test_every_failure_is_explained`
  - `tests/test_rr44_auth_routes.py::test_every_served_api_route_has_a_minimum_role`

  The assertion is "Give these routes a minimum role in app/auth/roles.py: [('GET', '/api/console/rm-notifications'), ('POST', '/webhooks/whatsapp')]". The orchestrator should route this to whoever owns main's latest merge. The hooks branch does not touch `app/`.
- **B. Minor false positives** (not blocking): `jq '.[] | .env' f.json` and `jq -r '.items[].env' f.json` are denied by guard_key (a field named `env` after `.`). `python3 <(cat script.py)` is denied as a stdin reader, as spec 4.o intends.
- **C. Checked and not findings:** `bash -n -i`, `-n -l`, `-n --login`, `-n --debugger` and `echo 'set +n; ...' | bash -n` run nothing (verified). `python3 -m` / `-c` with no value only error out. `node --stack-size 100` errors (it needs `=`). `git merge origin/main` / `git rebase origin/main` on a feature branch are allowed under decision D2.
- **D. Housekeeping:** `/tmp/hooks-live-clone` was left in place because the hooks block its removal. The simulated server on 4651 was stopped. run.py re-executes as `python -m app`, so killing the launcher pid alone left the listener running. It was stopped by its own pid after confirming it owned the 4651 socket.

## Doc lines for the orchestrator

- docs/hooks-spec.md 4.o should not claim that `>(...)` bodies are judged until finding 2 is fixed.
