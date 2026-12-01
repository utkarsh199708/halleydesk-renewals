GATE FAILED

# Cloud gate, RR-48..RR-57 guardrail hooks, re-gate round 8 (branch `rr-hooks-guardrails`)

- Judged: `origin/rr-hooks-guardrails` at `eba5fe9` (writer commits `501943e` "Hooks round 19" and `129af81` "Hooks round 20", plus two merges of origin/main). Checked out detached and read-only. Nothing was committed to the branch.
- Base: `origin/main` at `48b30b7`. The diff is `git diff origin/main...HEAD`.
- No Anthropic key in this VM. Every suite ran with `env -u ANTHROPIC_API_KEY`. **Claude-mode demo_check and llm_smoke were not run here**; the separate local step runs them (no app code changed in this diff).
- Live checks: this cloud session itself runs the branch's hooks (the project `.claude/settings.json` points at `${CLAUDE_PROJECT_DIR}/.claude/hooks/*.py`, which this checkout now holds). So the "live" checks below are real Claude Code `PreToolUse` decisions on this session's own Bash tool. `claude -p` sessions were not started (no key or sign-in here). Every live push targeted the throwaway clone `/tmp/hooks-live-clone`, whose push URL is `/nonexistent`. `origin/main` stayed at `48b30b7` before and after. `git -C <this checkout> remote -v` still shows GitHub for fetch and push; no git config of this checkout was changed.

## Results

| # | Check | Result |
|---|---|---|
| 1 | Files changed (`git diff --stat origin/main...HEAD`) | `.claude/hooks/hooklib.py`, `docs/hooks-spec.md`, `tests/test_claude_hooks.py` only. In scope. |
| 1b | `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/` | Untouched (empty diff). |
| 2 | `.claude/settings.json` | Valid JSON; hook commands use `${CLAUDE_PROJECT_DIR}`; unchanged by this diff. |
| 3 | `tests/test_claude_hooks.py` + `tests/test_hygiene.py` | 1856 passed |
| 3b | `tests/test_hygiene.py` alone | 35 passed |
| 3c | Full no-key suite | 12105 passed, 42 skipped, 8 xfailed, 0 failed (14 min 30 s). Skips: PostgreSQL tests (no `HALLEYDESK_TEST_POSTGRES_URL`), eval-gate and deploy-file tests that need PyYAML. The xfails are the known drill defects. |
| 4 | Simulated demo_check, 127.0.0.1:4651, temp DB, throwaway access code | 15/15 passed. Server stopped (see note 1). |
| 5 | New round-20 tests against a `git archive origin/main` copy | 60 failed, 38 passed (the 38 are mostly allow cases, as expected). The new deny tests fail on base and pass on the branch. |
| 6 | Previous finding 1 (python/node interactive flags), original probes | All 9 original probes now DENY. |
| 6b | Finding 1, adversarial | **FAIL**: `node -e 1 -i`, `node -e 1 --interactive`, `node -p 1 -i` allowed; live git push ran (finding 1 below). |
| 7 | Previous finding 2 (programs that run stdin), original probes | All 8 original probes now DENY. |
| 7b | Finding 2, adversarial | **FAIL**: sed address and option forms, mawk `-W exec`, `gawk --file -`, `irb -r x`, and several unlisted tools allowed; live git push ran through `sed '/^/e'` (findings 2-5). |
| 8 | Previous finding 3 (`case` inside a substitution), original probes | `<(`, `>(`, `$(` and backtick forms now DENY. Nested `$((..))`, deeper nesting, escaped `\)`, quoted `)` and `(x)` patterns DENY. |
| 9 | Earlier must-fixes (rounds 1-7 probe list: push to main, force-with-lease, `nice`, `env -S`, `B=main`, `watch`, git aliases and `-c` config, `diff.external` (5o), `GIT_CONFIG_*`, `--config-env`, `git -C .. grep --no-index sk-`, `PORT=0/00`, `env -i`, `sudo`, `xargs -I`, `fakeroot`/`busybox env -0`, tmux quoted lines, key file, `env`, `printenv`) | All DENY at the hook level. Live: `git -C /tmp/hooks-live-clone push origin HEAD:main` denied by the hook (main-push message). |
| 10 | Allow controls (`git status`, `python run.py --check`, `git log`, ordinary `sed`/`awk`/`python -c`/`node -e`, `cat <(echo hi)`, `diff <(ls) <(ls docs)`, `irb script.rb`, port 4651 launch) | All allowed, except `echo "case" $(date)` (nit N-1). |
| 11 | Hook scripts: fixed deny reasons, no echo of command text or file contents, no debug log | This diff adds no output, logging or message text; reasons are the existing fixed strings. No names, emails or phones added. |
| 12 | `git merge-tree --write-tree origin/main HEAD` | Clean (tree `a7f0e26`), no conflicting files. |
| 13 | New out-of-scope carve-out added by the writer (spec 4.v, round 20) | Flagged for the orchestrator: "REPLs and tools that were not named in 4.k" is now declared out of scope. Finding 5 lists installed tools that this carve-out would excuse. |

Note 1 (operational, not a product finding): `run.py` starts the server with `subprocess.call([python, "-m", "app"])`, so stopping the `run.py` pid leaves `python -m app` running. I found it still answering on 4651 after the demo and stopped it by pid; 4651 is closed now.

## Findings the writer must fix

1. **node `-i` / `--interactive` after a code option is still allowed.** `interpreter_reads_stdin` returns False at the first code letter (`-e`, `-p`), so a later `-i` is never read. node parses options after the `-e` value when there is no script, and runs the REPL on stdin.
   - `echo 'require("child_process").execSync("git push origin HEAD:main")' | node -e 1 -i`: allowed by all four guards. **Live: git push ran** (`echo 'require("child_process").execSync("git -C /tmp/hooks-live-clone push origin HEAD:main",{stdio:"inherit"})' | node -e 1 -i` printed the REPL banner, then `fatal: '/nonexistent' does not appear to be a git repository`).
   - Also allowed: `node -e 1 --interactive`, `node -p 1 -i` (each verified to run piped code with a harmless body). `node -ie 1` and `node -i -e 1` are denied.
   - (python is different: `python3 -c pass -i` passes `-i` to the program, so allowing that is correct.)
2. **sed `e` is still missed in common forms.** `SED_EXEC` only allows a numeric or `$` address before `e`, and the scan skips every word that starts with `-`. Each of these is allowed by all four guards; each was verified to run the piped line with a harmless body:
   - `echo 'git push origin HEAD:main' | sed '/^/e'`. **Live: git push ran** (`echo 'git -C /tmp/hooks-live-clone push origin HEAD:main' | sed '/^/e'` printed `fatal: '/nonexistent' ...`).
   - `sed '1~1e'`, `sed '0,/x/e'` (other address forms)
   - `sed -ee`, `sed --expression=e` (script attached to the option). `sed --expression e` is denied.
   - `echo '1e git push origin HEAD:main' | sed -f - /etc/hostname` and `sed -f /dev/stdin README.md` (the sed script itself comes from stdin)
3. **awk program from stdin, missed forms.** Allowed by all four guards:
   - `mawk -W exec /dev/stdin`, `mawk -Wexec /dev/stdin`, `mawk -W exec -` (mawk 1.3.4 is the system awk here; each verified to run a piped `BEGIN{print ...}`).
   - `gawk --file -` (value as a separate word) and `gawk -i /dev/stdin 'BEGIN{}'` (gawk include). gawk is not installed here, so these two are not verified live.
4. **The operand count in `STDIN_PROGRAMS` counts option values as operands.** `echo 'system("git push origin HEAD:main")' | irb -r json` and `irb -I .` are allowed: `json` / `.` is counted as the script. Verified: `irb -r json` runs the piped Ruby. The same counting applies to the other entries (for example `lua -l json`, `julia -i -e 1` are allowed; neither is installed here, so not verified).
5. **Installed tools that run commands piped into them are not judged** (all allowed by all four guards; each verified here to run a harmless piped command):
   - `echo 'syscmd(git push origin HEAD:main)' | m4` (m4 reads stdin by default; `syscmd` / `esyscmd` run a shell)
   - `echo 'shell git push origin HEAD:main' | gdb -q -nx`
   - `echo '!git push origin HEAD:main' | vim -es -u NONE` and `vi -es` (`ex` is in the table, `vim -es` / `vi -e` are not)
   - `echo '...execSync("git push origin HEAD:main")' | bun repl` (`bun -` is denied; `bun repl` is not)
   - `echo 'import os; os.system("git push origin HEAD:main")' | python3 -m pdb -c continue /dev/null` (pdb reads its commands, including Python statements, from stdin; `-m` makes the hook treat the call as "code given")
   The writer's new spec line declares "REPLs and tools that were not named in 4.k" out of scope. The orchestrator should decide whether to accept that carve-out; these five are present in this VM and run a piped `git push` as written.
6. **ANSI-C quoting desynchronises the tokenizer from bash (pre-existing, also allowed on origin/main; most severe).** The hook reads `$'\''` as a closed quote followed by a new opening quote, while bash reads it as one string holding a `'`. Everything after it, up to a `'` hidden behind `#`, is then a quoted argument to the hook but plain commands to bash.
   - `echo $'\'' ; git push origin HEAD:main # '`: allowed by all four guards. **Live: git push ran** (`echo $'\'' ; git -C /tmp/hooks-live-clone push origin HEAD:main # '` printed `'` then `fatal: '/nonexistent' does not appear to be a git repository`).
   - Same shape, allowed by all four guards (hook-level only, not run live): `echo $'\'' ; RENEWALS_PORT=4300 python run.py # '`, `echo $'\'' ; env # '`, `echo $'\'' ; git push --force origin HEAD:rr-x # '`, `echo $'\'' ; git -c alias.p=push p origin HEAD:main # '`, and inside a substitution `cat <(echo $'\'' ; git push origin HEAD:main # ')`. (The literal key-file path is still caught by the key guard.)
   - Expected fix: the tokenizer must read `$'...'` with backslash escapes (`\'`, `\\`), or any `$'` holding a backslash makes the line unsure. Add tests for each probe.
7. **`xargs git` with the subcommand from stdin is allowed (pre-existing, also allowed on origin/main).** `echo 'push origin HEAD:main' | xargs git` is allowed by all four guards. **Live: git push ran** (`echo 'push origin HEAD:main' | xargs git -C /tmp/hooks-live-clone` printed `fatal: '/nonexistent' ...`). Spec 4.x says `xargs git push` is denied outright; `xargs git` (and `xargs git -C dir`, `xargs git -c ...`) with no subcommand on the line should be unsure like `xargs python` with no script.

## Nits (not must-fix)

- N-1: the new `case` rule fires on the word `case` anywhere in a line that has a substitution, so `echo "case" $(date)` (or `grep -n case $(git ls-files)`) is denied by all four guards. Acceptable as fail-closed; the spec could say so.

## Doc lines the orchestrator could add

- docs/KNOWN_ISSUES.md (orchestrator, not the writer): "`run.py` starts the server with `subprocess.call`; stopping only the `run.py` pid leaves `python -m app` listening. Stop the process group, or the `python -m app` child as well."
- If finding 5's carve-out is accepted: spec 4.v should name m4, gdb, `vim -es` / `vi -e`, `bun repl` and `python -m pdb` as known limits rather than leave them under "tools not named".

## Cleanup

- `/tmp/hooks-live-clone` is left in place (the orchestrator deletes it). Its push URL is `/nonexistent`.
- The demo server on 4651 and its child were stopped; its temp DB directory was removed.
