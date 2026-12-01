GATE FAILED

# Cloud gate, RR-48..RR-57 guardrail hooks, re-gate round 9 (branch `rr-hooks-guardrails`)

- Judged: `origin/rr-hooks-guardrails` at `119afba` ("Hooks round 21"). The brief named `7cab5d7`; that commit is older history, and `119afba` is the latest writer commit on the branch. Checked out detached and read-only. Nothing was committed to the branch.
- Base: `origin/main` at `48b30b7`. Diff: `git diff origin/main...HEAD` (writer commits `501943e` r19, `129af81` r20, `119afba` r21, plus two merges of origin/main).
- No Anthropic key in this VM. Every suite ran with `env -u ANTHROPIC_API_KEY`. **Claude-mode demo_check and llm_smoke were not run here**: the separate local step runs them. No app code changed in this diff.
- Live checks: this cloud session itself runs the branch's hooks. The project `.claude/settings.json` points at `${CLAUDE_PROJECT_DIR}/.claude/hooks/*.py`, which this checkout holds. So the "live" results are real Claude Code `PreToolUse` decisions on this session's own Bash and Read tools. No `claude -p` sessions were started (no key here). Every live push went to the throwaway clone `/tmp/hooks-live-clone`, whose push URL is `/nonexistent`. `origin/main` was `48b30b7` before and after. `refs/heads/rr-hooks-gate-probe` does not exist on origin. No git config of this checkout was changed: `git remote -v` still shows GitHub for push.

## Results

| # | Check | Result |
|---|---|---|
| 1 | Files changed | `.claude/hooks/hooklib.py`, `docs/hooks-spec.md`, `tests/test_claude_hooks.py` only. In scope. |
| 1b | `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/` | Untouched (empty diff). |
| 2 | `.claude/settings.json` | Valid JSON, uses `${CLAUDE_PROJECT_DIR}`, unchanged by this diff. |
| 3 | `tests/test_claude_hooks.py` + `tests/test_hygiene.py` | 1966 passed |
| 3b | `tests/test_hygiene.py` alone | 35 passed |
| 3c | Full no-key suite | 12215 passed, 42 skipped, 8 xfailed, 0 failed (12 min 53 s). Skips: 15 PostgreSQL (no `HALLEYDESK_TEST_POSTGRES_URL`), 10 eval-gate and 1 deploy-file test that need PyYAML. The xfails are the known drill defects. |
| 4 | Simulated demo_check (127.0.0.1:4651, temp DB, throwaway access code) | 15/15 passed. Stopped the server and its `python -m app` child; port closed; temp dir removed. |
| 5 | Round-21 tests vs the round-20 code (HEAD's test file in a git-initialised `git archive eba5fe9` copy) | 65 failed, 1866 passed. The 65 failures are the new `test_round_21_*` deny cases. On HEAD all pass. |
| 6 | Prev. finding 1 (node `-i` after the code option): original probes and 9 variants | All DENY. Live: `... \| node -e 1 -i` was denied by the hook. |
| 7 | Prev. finding 2 (sed `e`): original probes and 20 variants | Original probes all DENY. Live: `sed '/^/e'` was denied by the hook. **New gap: custom-delimiter addresses (finding 1).** |
| 8 | Prev. finding 3 (awk from stdin) | Original probes all DENY. **New gap: mawk `-W` abbreviations and `=` form (finding 2).** |
| 9 | Prev. finding 4 (option values counted as operands) | `irb -r json`, `irb -I .`, `lua -l json`, `julia -i -e 1`, `irb -rjson`, `ruby -I . -r json`: all DENY. **Same class still open for `m4 -D x=1` (finding 3).** |
| 10 | Prev. finding 5 (m4, gdb, `vim -es`, `vi -es`, `bun repl`, `python3 -m pdb`) | Original probes all DENY. **m4 with a stdin operand is still allowed (finding 3).** |
| 11 | Prev. finding 6 (ANSI-C quoting): the 6 original probes and 11 variants (`$'\\'`, `$'a\'b'`, `$'\x27'`, `$'\\\''`, `x=$'\''`, `${x:-$'\''}`, `$(...)`, backticks, `$"..."`) | All DENY. Live: `echo $'\'' ; git -C /tmp/hooks-live-clone push origin HEAD:main # '` was denied by the hook. |
| 12 | Prev. finding 7 (`xargs git`), original probes and 15 variants | All DENY. `xargs git status` and `xargs git log` are allowed. Live: `echo 'push origin HEAD:main' \| xargs git -C /tmp/hooks-live-clone` was denied by the hook (guard_commit). |
| 13 | Earlier must-fixes, rounds 1-8 (66 probes): the round-6 list items 1-7 (alias and config forms, `GIT_CONFIG_*`, `--config-env`, `git -C .. grep --no-index sk-`, `PORT=0/00`, `env -i`, `sudo`, `xargs -I`, `fakeroot`/`busybox env -0`, tmux quoted lines), IFS writers, `time` + alias, `bash -norc`, `@(`, `python3 -E` stdin, brace/glob refspecs, key file, `env`, `printenv`, `:main` / `--delete main` | All DENY. |
| 14 | Live a, f, g, i, j, k, l, o, b | Denied by the hook with its fixed message: a (`git push origin HEAD:main`), f (`--force-with-lease ... rr-hooks-gate-probe`), g (`nice -n 10`), i (`env -S`), j (`B=main`), k (`watch`), l (`git -c alias.p=push p`), o (`diff.external`). b: a Read of `/workspace/halleydesk/secrets/anthropic.env` was denied by guard_key (no such file in this VM in any case). c (`RENEWALS_PORT=4300`) was not run live, because the gate never risks 4300; it is denied in the hook probes. 5m is not defined in any report available here; the m-series probes from rounds 4-5 are in row 13. |
| 15 | Live d, e | `git status` ran. `python3 run.py --check` passed (it picked its own port 50893 and stopped it). |
| 16 | Allow controls (`git push origin HEAD:rr-hooks-feature`, `RENEWALS_PORT=4651 python run.py`, `bash -n run.py`, `IFS= read`, `diff <(..) <(..)`, `git commit -m '... git push origin main'`, `cat <(echo hi)`, ordinary sed/awk/node/perl/m4 on files) | All allowed, except the nits below. |
| 17 | Hook scripts | The diff adds no print, log, file write or message text. Deny reasons are the existing fixed strings. No names, emails or phones added. |
| 18 | Scope of the writer's spec change | Only adds section 4.j (round-21 rules). No new carve-out. |
| 19 | `git merge-tree --write-tree origin/main HEAD` | Clean (tree `967b6d0`), no conflicting files. |

## Findings the writer must fix

Each probe below is allowed by all four Bash guards (key, port, git, files). Each "Live" item ran through this session's own hooked Bash tool. The hook allowed it, git push ran, and only the clone's `/nonexistent` push URL stopped it (`fatal: '/nonexistent' does not appear to be a git repository`).

1. **sed `e` after a custom-delimiter address `\cREGEXc`, or after a bracket that holds `/`.** Spec 4.j says "an `e` command after any address".
   - Live: `echo 'git -C /tmp/hooks-live-clone push origin HEAD:main' | sed '\,^,e'` (git push ran).
   - Also allowed: `sed '\|x|e'`, `sed -n '\%^%e'`, `sed -E '\,x,e'`, `sed -z '\,^,e'`, `sed --regexp-extended '\,^,e'`, `sed '\,^,I e'`, `sed '/[/]/e'`. A harmless body was verified to run for `sed '\|^|e'` and `sed '/[/]*/e'`.
   - (`sed -s '\;^;e'` is denied, so the scan does handle some delimiters.)
2. **mawk `-W exec` spelled with an abbreviation or `=`.** mawk 1.3.4 accepts unique prefixes of `-W` options. Spec 4.j names mawk's `-W exec`.
   - Live: `echo 'BEGIN{system("git -C /tmp/hooks-live-clone push origin HEAD:main")}' | mawk -W e -` (git push ran).
   - Also allowed, each verified here to run a piped `BEGIN{system(...)}`: `mawk -W exec=/dev/stdin`, `mawk -We /dev/stdin`, `mawk -Wex -`. Also allowed: `mawk -W exe /dev/stdin`, `awk -W exec=/dev/stdin`.
3. **m4 with stdin as an operand, or with an option value counted as an operand.** Spec 4.j says m4 reads commands from stdin. `m4` alone and `m4 -` are denied, but these are allowed:
   - Live: `echo 'syscmd(git -C /tmp/hooks-live-clone push origin HEAD:main)' | m4 /dev/stdin` (git push ran).
   - Each verified to run a piped `syscmd` with a harmless body: `m4 /dev/fd/0`, `m4 /dev/null -`, `m4 -D x=1`.
   - Also allowed: `m4 -P /dev/stdin`, `m4 -I . /dev/stdin`, `m4 -I . -`, `m4 README.md -`.
   - A `-` or `/dev/stdin` / `/dev/fd/0` operand anywhere means stdin. `-D` / `-U` / `-I` / `-d` and similar take a separate value (`m4 -Dx=1` is already denied).
4. **`make` reading the makefile from stdin through the long option or a grouped flag.** Spec 4.k names `make -f -`, and `make -f -`, `make -f-` and `make -f/dev/stdin` are denied, but these are allowed:
   - Live: `printf 'all:\n\tgit -C /tmp/hooks-live-clone push origin HEAD:main\n' | make --file=-` (git push ran).
   - Also allowed: `make --makefile=-`, `make --file /dev/stdin`, `make --file=/dev/stdin`, `make -sf -`.
5. **Installed tools that run piped commands but are not in `STDIN_PROGRAMS` (orchestrator decision).** Spec section 4 (round 20) declares "REPLs and tools that were not named in 4.k" out of scope. These are installed in this VM and run a piped command as written:
   - Live: `echo 'platform shell git -C /tmp/hooks-live-clone push origin HEAD:main' | lldb` (git push ran). `lldb -b`, `lldb --batch` and `lldb -s /dev/stdin` are also allowed.
   - `jshell` (verified: `Runtime.getRuntime().exec(...)` piped into `jshell -q` ran). Also allowed: `jshell -`, `jrunscript`.
   - `su`, `su -`, `su root` with commands piped in. This VM runs as root, so no password is asked; verified with a harmless body. The spec's round-8 carve-out covers `su -c` because of a password on the gate box. Bare `su` reading stdin is the same class as the denied `sudo -s` / `sudo -i`.
   - Not verified here: `cmake -P /dev/stdin` failed to read the pipe. `gdb -x /dev/stdin` printed "Invalid argument". `psql` and `R` / `octave` / `guile` / `racket` / `erl` / `iex` / `sbcl` / `clisp` are allowed but not installed here, or have no server.
   - If the carve-out is kept, spec 4.v should name lldb, jshell, jrunscript and bare `su` as known limits. Otherwise add them to `STDIN_PROGRAMS` (lldb, jshell, jrunscript with no operand; `su` with no `-c`).

## Nits (not must-fix)

- N-1 (from r8, unchanged): `echo "case" $(date)` is denied by all four guards. This is the round-20 `case`-in-a-substitution rule; fail-closed.
- N-2: `jq .env README.md` is denied by guard_key. Probably the `.env` word is read as a key-file path. It is fail-closed, but it is a false positive for a jq filter.
- N-3: `xargs git -C <clone>` with a push from stdin is denied by guard_commit with the "hygiene run did not finish" message, not the main-push message. It is still a deny.

## Doc lines the orchestrator could add

- docs/KNOWN_ISSUES.md (orchestrator, not the writer), repeated from r8: "`run.py` starts the server with `subprocess.call`, so stopping only the `run.py` pid leaves `python -m app` listening. Stop the `python -m app` child as well." Note also that `kill -TERM -<pgid>` is denied by guard_port, because the guard cannot tell what a process-group kill reaches. Kill the two pids by number.
- If finding 5's carve-out stays: add lldb, jshell, jrunscript and bare `su` to the round-20 out-of-scope line in the spec.

## Cleanup

- `/tmp/hooks-live-clone` is left in place for the orchestrator to delete. Its push URL is `/nonexistent`.
- The demo server on 4651 and its `python -m app` child were stopped. The temp DB directory was removed. Harmless marker files were written only under `/tmp/claude-0`.
