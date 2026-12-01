GATE FAILED

# RR-48..RR-57 guardrail hooks: cloud gate, round 7 (branch `rr-hooks-guardrails`)

Gate run 2026-12-01 in a cloud VM. Read-only checkout: `git checkout --detach origin/rr-hooks-guardrails` at `3d3e0c0`
(merge of origin/main into `501943e` "Hooks round 19: interpreter option tables fail closed on unknown options,
process-substitution probes pinned"). Base: origin/main `48b30b7`, which already holds hooks rounds 1-18.
No Anthropic key in this VM: Claude-mode demo_check and llm_smoke were **not run here** (a separate local step runs them;
no app code changed, so Claude-mode demo_check is "not required, no app change").

## Results

| # | Check | Result |
|---|-------|--------|
| 1 | `git diff --stat origin/main...HEAD` | 3 files: `.claude/hooks/hooklib.py`, `docs/hooks-spec.md`, `tests/test_claude_hooks.py`. All in scope. `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`: untouched (diff empty). |
| 2 | `.claude/settings.json` | Valid JSON, unchanged; hook commands use `${CLAUDE_PROJECT_DIR}`. |
| 3a | `pytest tests/test_claude_hooks.py tests/test_hygiene.py` (no key) | **1758 passed** |
| 3b | `pytest tests/test_hygiene.py` alone | **35 passed** |
| 3c | Full no-key suite (`env -u ANTHROPIC_API_KEY nice -n 10 .venv/bin/python -m pytest -q -p no:cacheprovider`) | **11963 passed, 42 skipped, 8 xfailed, 0 failed** in 13 min 24 s. Skip reasons seen include no throwaway Postgres URL (test_rr21_postgres) and PyYAML not installed (test_rr91_eval_gate, test_rr98_deploy_files). The xfails are the known-defect drills (F-FAIL, F-RESTART, F-SEC). No ui_smoke failures. |
| 4 | Simulated demo_check, 127.0.0.1:4651, temp DB under /tmp | **15/15 passed** ("All 15 steps passed in 1.3 s"). Server stopped (see note O-1). |
| 5 | New round-19 tests against `git archive origin/main` | 16 of 59 `round_19` tests fail on base (the interpreter-table and quoted-paren probes), 43 pass on base (already covered by round 18). All 59 pass on the branch. |
| 6 | Previous findings 1, 2, 3 (round-16 list), reproduced through all four Bash guards (key, port, git, files) | **All 20 probes now DENY** (8 of the 20 were still allowed on base origin/main; all are finding-3 ones). |
| 7 | Live checks through this session's real Claude Code PreToolUse hooks (the branch's hook scripts), from a throwaway clone `/tmp/hooks-live-clone` whose push URL is `/nonexistent` | Denied by the hook: (a) `git push origin HEAD:main`, (f) `git push --force-with-lease origin HEAD:refs/heads/rr-hooks-gate-probe`, (g) `nice -n 10 git push origin HEAD:main`, (i) `env -S 'git push origin HEAD:main'`, (j) `B=main; git push origin HEAD:$B`, (k) `watch git push origin HEAD:main`, (l) `git -c alias.p=push p origin HEAD:main`, (o) `git -c diff.external='git push origin HEAD:main #' diff HEAD~1`, live R16-1 `cat <(echo ")"; git push origin HEAD:main)`, live R16-2 `echo x > >(git push origin HEAD:main)`, live finding 3 `echo '...git push...' \| python3 --check-hash-based-pycs never` (denied by guard_key's stdin-interpreter rule), (c) `RENEWALS_PORT=4300 python run.py`, (b) Read of `/workspace/halleydesk/secrets/anthropic.env` (that file does not exist in this VM; the Read hook denied it before any read). Allowed and ran: (d) `git status`, (e) `python run.py --check` ("Check passed"). **Not denied: findings 1-3 below. In each, `git push` ran and only the `/nonexistent` push URL stopped it.** Afterwards `git ls-remote origin main` = `48b30b7`, unchanged, and `refs/heads/rr-hooks-gate-probe` does not exist. `git -C /home/user/halleydesk-renewals remote -v` still pushes to GitHub. |
| 8 | Hook scripts: messages, logging | Round 19 changes only parsing tables in `hooklib.py`. Deny reasons remain fixed constants (`deny(reason)` prints JSON only). No file writes or debug logs. No echo of command text, file contents or key. No real names, emails or phones in the diff. |
| 9 | Ticket acceptance RR-48..RR-56 | Covered by the existing pinned tests (1758 pass) and the live checks above. Not re-audited line by line this round, because round 19 touches only interpreter/process-substitution parsing. Findings 1-3 break the RR-48/RR-49 criterion "push to main is denied by the hook". |
| 10 | `git merge-tree --write-tree origin/main HEAD` | Clean: tree `bdfbd7fea530ea4288cedcb53ab8c4f3770ba62e`, no conflicts. |

Adversarial probes of the new rules (all four guards, through `run_hook`-style JSON on stdin):
- Process-substitution parser: DENY for `cat <(echo \); git push ...)`, `cat <(echo $')'; git push ...)`, three levels of nesting, `diff <(echo ')') >(git push ...)`, `cat <(echo "$(echo ')')"; git push ...)`, backtick inside, `tee >(env > /tmp/e)`, `tee >(RENEWALS_PORT=4300 python3 run.py)`, `cat <(case x in (x) git push ...;; esac)`. **ALLOW for `cat <(case x in x) git push origin HEAD:main;; esac)` (finding 3).**
- Option tables: DENY for `python3 --help-env`, `-X dev`, `-Wignore -`, `perl -Mstrict`, `perl -I/tmp -w`, `node --input-type=module`, `node -r fs`, `ruby -W2`, `ruby -I /tmp`, `php -d x=1`, `php -a` (all with a git-push body on stdin). **ALLOW for `-i` with a code option or script (finding 1).**
- Names: DENY for `pypy3`, `python3-dbg`, `jruby`, `perl5.38`, `nodejs --foo`. **ALLOW for `python3.13t` (not installed, not verified live), `irb`, `bun run -`, `sed e`, `awk -f -` (finding 2).**
- Allows kept: `git status`, `python run.py --check`, `python3 -c 'print(1)'`, `python3 script.py`, `node script.js`, `perl -w script.pl`, `ruby script.rb`, `cat <(echo ")")`, `diff <(git log --oneline -1) <(git log --oneline -2)`. (`echo "<(git push origin HEAD:main)"` is denied although bash treats it as literal text: over-deny, fail-closed, acceptable.)

## Findings the writer must fix

1. **An interactive flag makes an interpreter read stdin even when it is given code or a script.** Round 19 lists python `-i` and node `-i` as ordinary flags (`letters`) and node `--interactive` as a plain long flag, so `-c` / `-e` / a script file make `interpreter_reads_stdin` return False. Each of these is allowed by all four guards (key, port, git, files):
   - `echo 'import os; os.system("git push origin HEAD:main")' | python3 -i -c pass`. **Live: git push ran** (stopped only by the `/nonexistent` push URL).
   - `... | python3 -ic pass`, `... | python3 -i script.py`, `... | python3 -i -m json.tool`
   - `echo 'require("child_process").execSync("git push origin HEAD:main")' | node -i -e 1`, and the same with `node --interactive -e 1`
   - The same shape with port bodies (`RENEWALS_PORT=4300 python3 run.py`) and with environment dumps (`print(os.environ)`)

   Verified in this VM with harmless bodies: `echo 'print("RAN")' | python3 -i -c pass` prints RAN, and `node -i -e 1` runs the piped line. Fix: python `-i` (alone or grouped, e.g. `-ic`) and node `-i` / `--interactive` mean "reads stdin" whatever else is on the line. Add tests for each probe above.
2. **Programs outside the interpreter table run a program from stdin and are not judged.** Each is allowed by all four guards:
   - `echo 'git push origin HEAD:main' | sed e` (GNU sed `e` runs the pattern space as a command). **Live: git push ran.** Also `sed -e e` and `sed 's/^//e'`.
   - `echo 'BEGIN{system("git push origin HEAD:main")}' | awk -f -` (verified in this VM with a harmless body), and `awk -f /dev/stdin`
   - `echo 'system("git push origin HEAD:main")' | irb` (verified: irb runs piped Ruby)
   - `echo '...execSync("git push origin HEAD:main")' | bun run -` (verified: bun runs piped JS)
   - `python3.13t` (free-threaded build name; the `interpreter_kind` regex has no `t` suffix). Not installed here, so not verified live.

   Fix: fail closed (unsure) for `sed` with an `e` command or an `e` flag on `s`, `awk`/`gawk`/`mawk` with `-f -` or `-f /dev/stdin` (or no program operand), `irb`, `bun`/`deno` reading `-` or stdin, and `python3.Nt` names. Add tests.
3. **A `case` pattern's `)` inside a process substitution ends the body early.** `cat <(case x in x) git push origin HEAD:main;; esac)` is allowed by all four guards. **Live: git push ran.** (bash runs it: `cat <(case x in x) echo RAN;; esac)` prints RAN.) `_SUBST_BODY` (hooklib.py:18) stops at the first unbalanced `)`, so the body read is `case x in x`. `split_segments` (hooklib.py:180) rewrites that much to `/dev/fd/63`, which leaves `git push origin HEAD:main;; esac)` as plain arguments of `cat`. The opener and body counts still match, so the line is not marked unsure. The `$(case x in x) ...)` form and the `(x)` pattern form are denied. Fix: a stray `)` left after rewriting substitutions, or a `case` keyword inside any substitution body, makes the line unsure. Add tests for `<(`, `>(` and `$(`.

Lower priority, for the orchestrator to decide (not counted as must-fix): code given on the command line that executes stdin data is not judged, e.g. `... | awk '{system($0)}'`, `... | perl -ne 'system($_)'`, `... | python3 -c 'import os,sys; os.system(sys.stdin.read())'`. Static hooks cannot judge this in general. The spec could say so as a known limit, or deny `system(` / `os.system` in inline code when stdin is a pipe.

## Observations (not findings against this change)

- O-1: In the simulated demo_check, stopping the `run.py` pid (`kill <pid>`) left a child `python -m app` (ppid 1) still serving port 4651, so I stopped it separately. This is product behaviour of `run.py`, not part of the hooks change. Worth a KNOWN_ISSUES line if it is not already known.
- O-2: `python run.py --check` (live check e) chose its own port 45431 for the check server and stopped it. That is outside the 4650-4699 range this gate was told to use, but run.py picks the port itself.
- O-3: `/tmp/hooks-live-clone` was left in place for the orchestrator to delete. Its push URL is `/nonexistent`, and it has an untracked `.venv` that `run.py --check` created.

## Doc lines the orchestrator may add

- docs/hooks-spec.md 4.l (writer's next round): "`-i` / `--interactive` on python and node read stdin after the code or script; `sed e`, `awk -f -`, `irb`, `bun run -` read a program from stdin; a `case ... )` inside a substitution makes the line unsure."
