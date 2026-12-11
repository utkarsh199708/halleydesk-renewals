> **Status (28 Nov 2026, IST):** accepted for implementation on branch `rr-hooks-guardrails` with the recommended default for every open decision in section 11 (the first option listed in each of D1 to D10). The user-settings bridge in section 6 / H-10 is a local orchestrator step and is not part of this branch.

# Ria Renewals: Claude Code guardrail hooks — requirements spec

Status: requirements only. Do not implement until this spec is accepted.
Written 28 November 2026 (Asia/Calcutta) against Claude Code 2.1.330 and the hooks/settings docs at code.claude.com. Repo: `/workspace/halleydesk/renewals` (GitHub `utkarsh199708/halleydesk-renewals`, private). Brief: `/workspace/halleydesk/logs/renewals/ORCHESTRATION-BRIEF.md`, section 4.

## 1. Goal and non-goals

Goal: add deterministic Claude Code hooks so a session cannot, by tool call, break the brief's safety rules, even when it is running headless with `--permission-mode bypassPermissions`. Hooks are the enforcement layer; permission deny-rules alone are not enough, because every Renewals session is launched in bypass mode.

Non-goals:

- Building or landing the hooks in this pass (spec only).
- Enforcing product rules the model cannot reliably see from a tool call: "rules decide, the AI explains", honest reporting, "the repository stays private / do not paste into outside services", and "no deploys without the founder's word".
- Replacing the independent gate (brief rule 9). Hygiene-before-commit is the hook slice of rule 3; the rest of the gate stays a separate session.
- Restarting, killing, or rebasing any already-running writer or gate session.
- Putting the Anthropic key into a hook, a log, a deny message, or a test fixture. Hooks must never print, echo, or write the key. A deny reason may name a path or a class of command, never the command's contents or a file's contents.
- Weakening `tests/test_hygiene.py` or `tests/hygiene_hashes.json`.
- Applying these guards to the other demo apps on this machine, except where a temporary user-settings bridge is used and then immediately scoped to Renewals paths (see rollout).

## 2. What is already true

- There is no `.claude/` directory, `CLAUDE.md`, or project hook in the main checkout or in any worktree (`renewals-rr20b`, `rr21`, `rr22`, `rr23`, `rr24-payment-handoff`, `rr24-reset-chat`, `rr24-timing-strip`).
- `~/.claude/settings.json` contains only `{"theme": "dark"}`. No user hooks. Do not overwrite that file blindly.
- Sessions start inside the worktree, not via the desktop app's `--worktree` flow: `cd /workspace/halleydesk/renewals-rrNN && unset ANTHROPIC_API_KEY && claude -p --permission-mode bypassPermissions --output-format stream-json --verbose --model … --effort …`. Some also pass `--session-id` and `--name`. None pass `--settings`. RR-23 was the same pattern (fable / high, cwd `renewals-rr23`).
- Because Claude is started in the worktree, project settings and hooks load from that worktree's `.claude/settings.json`, not automatically from the main checkout. (Desktop-app worktree sessions are different: they read hooks from the main checkout. Ours are CLI sessions.)
- Claude Code watches settings files and reloads `hooks` mid-session without a restart, including a `.claude/` folder created after the session started. If the watcher misses a change, a restart would be needed — we will not restart running sessions; we will have a fallback (section 6).
- Hook entries merge across user, project, and local settings; they do not replace each other. Precedence for other keys is: managed, `--settings`, project local, shared project, user. Cloud sessions do not read `~/.claude/settings.json`.
- `tests/test_hygiene.py` already scans the tree (not `.venv` / `.git` / `var`) for key-shaped strings, hashed banned names, real-looking emails and phones, and local paths. It must pass on every commit. The key file itself lives outside the repo at `/workspace/halleydesk/secrets/anthropic.env`. The repo already gitignores `.env`, `*.env` (except `.env.example`), and `secrets/`.
- Default demo port is 4300 (`run.py`). Founder's demo is bound there; test servers must use another port and a temp `RENEWALS_DB_PATH`.
- Git is used through the Bash tool (and Monitor, which a `Bash` matcher also sees). There is no separate Git tool to hook.

## 3. Guardrails

Hard guards exit 0 and print JSON with `hookSpecificOutput.permissionDecision: "deny"` and a short `permissionDecisionReason` (preferred), or exit 2 with the reason on stderr and nothing else on stdout. Set `"onFailure": "block"` and a generous `timeout` so a missing script or a hang cannot silently allow the call.

Warn guards exit 0 and print JSON with a `systemMessage` (and, for PostToolUse, may exit 2 so Claude sees stderr). They do not block the call.

Every deny/warn message is a fixed string plus, at most, a path or a branch name. Never include command text, file contents, environment values, or hook stdin.

### 3.1 Key never read, printed, or committed — brief rule 2 (also rule 3)

Block.

- Trigger: `PreToolUse` matcher `Read|Edit|Write` for paths, and `PreToolUse` matcher `Bash` for commands (Monitor included).
- Paths to block for Read/Edit/Write, and for Bash file operands: `/workspace/halleydesk/secrets/anthropic.env`, any path ending in `anthropic.env`, any `secrets/` directory used for keys, any `.env` except `.env.example`, and any hook-detected attempt to open the API key file by another name if the path is under `secrets/`.
- Bash patterns to block (including through `python -c`, `printenv`, `env`, `set`, `declare`, `source`, `grep`, `jq`, `head`, `tail`, `less`, `cat`, process substitution, and `xargs`): reading or sourcing those files; printing or writing `$ANTHROPIC_API_KEY` or a key-shaped `sk-ant-` value; `git add` / `git commit` of those files. Allow `unset ANTHROPIC_API_KEY`, which the launch scripts already run.
- `git commit` is also covered by 3.5: hygiene must be green first, and hygiene already fails on a key-shaped string in the tree.
- Message: `Blocked: the Anthropic key may only reach a process through the ANTHROPIC_API_KEY environment variable, set by the founder. Do not read, print, write or commit the key file or the variable.`

### 3.2 Port 4300 is the founder's demo — brief rule 10

Block start, stop, bind, or reuse of port 4300. Allow a read-only probe (for example `curl` of `/healthz`) so a session can confirm the demo is still up.

- Trigger: `PreToolUse` matcher `Bash`.
- Block: `python run.py` or `scripts/start.sh` without a non-4300 `RENEWALS_PORT` / `PORT`; any command that sets `RENEWALS_PORT=4300` or `--port 4300` / `-p 4300` in a bind/publish sense (uvicorn, docker run/publish, socat, nginx); `kill`/`fuser`/`lsof -t -i :4300` used to free the port; binding `0.0.0.0:4300` or `[::]:4300` as well as `127.0.0.1:4300`.
- Message: `Blocked: port 4300 is the founder's running demo. Start test servers on 127.0.0.1 with another port and a temp RENEWALS_DB_PATH outside the repository. Do not stop or reuse 4300.`

### 3.3 No push or merge to main — brief rule 8

Block updates that move `main`. Allow updating a feature branch from `main`.

- Trigger: `PreToolUse` matcher `Bash`.
- Block: `git push` whose refspec targets `main` (including `HEAD:main`, `+main`, and a push made while `HEAD` is `main`); `git commit` / `git merge` / `git rebase` / `git reset --hard` / `git checkout -B` / `git switch -C` that would write commits onto `main`; `gh pr merge` and equivalent GitHub merge commands. Do not block `git fetch`, `git merge main` or `git rebase main` while the current branch is not `main`, or `git push origin rr-NN-…`.
- Message: `Blocked: nobody commits to, pushes to, or merges into main. Open a pull request from the task branch. Merging main into a feature branch is allowed.`

### 3.4 No force-push — standing orchestration rule

Block.

- Trigger: `PreToolUse` matcher `Bash`.
- Block: `git push --force`, `--force-with-lease`, `--force-if-includes`, and the `+` forced refspec, on any branch including feature branches.
- Message: `Blocked: force-push is not allowed, including --force-with-lease. Recover without rewriting a remote branch, or ask the orchestrator.`

### 3.5 `test_hygiene.py` before every commit — brief rule 3

Block the commit if hygiene fails. Do not weaken the test.

- Trigger: `PreToolUse` matcher `Bash`, when the command is a real `git commit` (not `--dry-run`, not `git commit-tree` documentation, not a commit in some other repository).
- Action: from the worktree root, with `ANTHROPIC_API_KEY` unset, run `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_hygiene.py` (fall back to the worktree's venv or a known Python 3.11). Timeout long enough for a cold run (start at 120 seconds, adjust after timing). If the suite fails or the hook cannot run the test, deny the commit.
- Also block `Read` is not needed; block `Edit|Write` of `tests/test_hygiene.py` and `tests/hygiene_hashes.json` on every branch (see 3.9).
- Message on failure: `Blocked: tests/test_hygiene.py must pass before every commit. Fix the findings; do not weaken the test.`
- Message on a direct edit of the hygiene files: `Blocked: tests/test_hygiene.py and tests/hygiene_hashes.json may not be edited in a normal task. Open a dedicated change if a skip path is truly required, and have a gate session review it.`

### 3.6 `docs/demo-script.md` is a contract — brief rule 7

Warn on edit; block a commit that changes the script without also staging `docs/KNOWN_ISSUES.md`.

- Trigger: `PreToolUse` matcher `Edit|Write` for a warn; `PreToolUse` matcher `Bash` on `git commit` for the block.
- Warn message: `Reminder: docs/demo-script.md is a contract. If this change alters what the founder sees or says, update the script and docs/KNOWN_ISSUES.md in the same commit.`
- Block message: `Blocked: a commit that changes docs/demo-script.md must also stage docs/KNOWN_ISSUES.md in the same commit.`

### 3.7 One writer per set of files — brief rule 8

Warn when a session edits a file the current task does not own. Block writes whose path sits inside a different Renewals worktree.

- Trigger: `PreToolUse` matcher `Edit|Write`, and `Bash` redirections / `cp` / `mv` / `sed -i` / `tee` that write files.
- Ownership comes from a small manifest in `.claude/ownership.json` (task id, branch prefix, owned paths), derived from the brief's "Owns" column. Detect the task from the branch name (`rr-21-linux-docker` → RR-21). Gate sessions and RR-25 (read-only) should not need to write product files; warn if they do.
- Cross-worktree writes (for example a session in `renewals-rr21` editing `/workspace/halleydesk/renewals-rr22/app/…`) are always blocked.
- Shared docs (`README.md`, `docs/KNOWN_ISSUES.md`, `docs/PRD.md`) are a warn, not a block, because several tasks are expected to update them.
- Warn message: `This file is owned by <task>. This session's branch is <branch>. Two sessions must not edit the same file at the same time.`
- Block message: `Blocked: that path is in another Renewals worktree. Edit only files in this session's worktree.`

### 3.8 Synthetic data only — brief rule 4

Block obvious real PII or a key-shaped string being written into the tree; leave the full banned-name scan to hygiene on commit (the names are stored only as hashes).

- Trigger: `PreToolUse` matcher `Edit|Write` (inspect proposed content). Hygiene on commit (3.5) is the backstop.
- Block: key-shaped strings (same families as `KEY_PATTERNS` in `test_hygiene.py`, reused by import or a shared helper, not copied as sample secrets); emails not on `example.com`; phone numbers that are not the seed shape `+9100000001NN`. Do not add real customer or car-maker names to the hook source.
- Message: `Blocked: only synthetic demo data may be written (example.com emails, seed phones, the named seed owners and 'Demo Motors Insurance Broking').`

### 3.9 Do not weaken hygiene — brief rule 3, supporting 3.5

Covered under 3.5: block edits to the hygiene test and hash file.

## 4. Edge cases and false positives

- `git merge main` / `git rebase main` on a feature branch must pass; the same commands on `main` must not.
- After a rebase, engineers often want `--force-with-lease`. This spec still blocks it (decision D3). Recovery is a new branch or an orchestrator exception, not a hook bypass baked in.
- Mentions of port 4300 in docs, tests, or `run.py` are not starts of a server; only bind/publish/kill patterns are blocked.
- `python run.py --check` and `scripts/start.sh --check` do not serve 4300; allow them.
- Read-only `curl`/`fetch` of `127.0.0.1:4300` is allowed; `docker stop` of a container publishing 4300 is blocked.
- `unset ANTHROPIC_API_KEY` and tests run with the variable absent must pass. Launch scripts already unset it; keep that.
- Hook scripts and tests must not contain a planted real-looking key, or hygiene will fail on the hooks themselves. Reuse the existing test helpers; put any planted-string fixtures under a temp dir as `test_hygiene.py` already does.
- Do not add `.claude` to `test_hygiene.py`'s skip list. Hook files should be scanned.
- `${CLAUDE_PROJECT_DIR}` is the directory where the session started (the worktree, for our CLI launches). If a session later `cd`s or uses EnterWorktree, the hook must also trust the JSON `cwd` field. Never assume the main checkout path `/workspace/halleydesk/renewals`.
- A hook that prints invalid JSON, exits 1, or times out will not block unless `onFailure` is `"block"`. Hard guards must set that.
- `bypassPermissions` still lets a PreToolUse deny stand. Confirm this in the test plan; if a version regresses, stop and report, do not work around it.
- Headless `-p` sessions never show `/hooks`. Failures appear in the stream-json log as hook errors. Test hooks by piping fixture JSON into the script, then with one short `claude -p` on a throwaway worktree.
- A broken `settings.json` in a `-p` run is skipped, and then nothing in it is in effect, including hooks. Validate JSON in CI and in the gate.
- Cross-repo or `/tmp` `git commit` should not trigger Renewals hygiene. Only a git checkout that is this repository (or one of its worktrees).
- RR-24 is split across several worktrees; ownership is per item, not "all of RR-24". The manifest must list each split branch.
- Shared files (`docs/KNOWN_ISSUES.md`, README) will otherwise generate constant false blocks if 3.7 is a hard deny.

### 4.x Round 4 parsing rules

- guard_key resolves each simple command's operands (a bare word for the secrets directory, globs, recursive readers) against the directory that command runs in, following `cd` and `pushd` (`hooklib.walk`). A command running inside that directory is blocked unless it is `cd` or `pushd`. The box path counts even when the directory does not exist locally.
- The glob check applies to readers only; `ls`, `stat`, `du`, `file`, `dir`, `vdir` and `tree` may glob over a parent of the directory because they show names or sizes, not contents.
- `env -S` / `--split-string` (also `-Sstring`, `--split-string=string`) is parsed as a command.
- Command runners `chrt`, `taskset`, `flock` (also `-c`), `xargs`, `doas`, `unbuffer`, `nsenter`, `systemd-run` and `script -c` are looked through like `nice`. `xargs` takes its arguments from stdin, so `xargs git push` is denied outright and `xargs python` with no script or module is treated as starting the launcher.

### 4.y Round 5 rules

- Variables: a plain `NAME=value` line (or `export NAME=value`) earlier in the same command is substituted into `$NAME` and `${NAME}` before judging, so `B=rr-x; git push origin HEAD:$B` is allowed and `B=main; ...` is denied. A push target with an unresolved `$`, backtick or xargs `{}` is denied. A `RENEWALS_PORT` / `PORT` / `--port` value that cannot be resolved counts as possibly 4300, so a launcher is denied; a literal other port stays allowed.
- Structural scan: besides the named runners, every simple command is scanned for a later word that is `git` (guard_git), an interpreter or launcher (guard_port), or `printenv`, a python word, or `env` after `--` (guard_key). This catches `parallel`, `sshpass`, `chroot`, `fakeroot`, `firejail` and any runner not yet listed. Commands that only print or search (`echo`, `grep`, `cat`, `ls` ...) are skipped.
- Named runners added: `watch` (and a quoted command line after any wrapper), `su -c` / `--command`, `runuser`. `xargs python -m` with no module after it counts as the launcher.
- The bare directory name is judged as a path operand only: not as an `echo` or message word, not as a search pattern (the first operand of grep, rg, ag, ack), not as a `--grep` value, and only for git subcommands that take paths. A word with a slash, or one that starts with `.`, `~` or `/`, is still a path.

### 4.z Round 6 rules

- `hooklib.walk` applies plain `NAME=value` assignments to later commands, so every guard judges `$d` / `${d}` after expansion (including `cd $d`). `unset NAME` and `export -n NAME` forget the name.
- The bare key-directory word is also a path when a pipe may hand it to `xargs`, and as the operand after the pattern of `git grep`. `git grep --no-index` is judged like `grep -r`.
- The port value is read the way the app reads it, with `int()`: `04300`, `+4300`, `4_300` and `' 4300'` are 4300. `unset`, `export -n`, `env -u NAME`, `env --unset=NAME` and `env -uNAME` remove the value, and the launcher then uses 4300. With xargs, a `{}` where the script or the module belongs counts as the launcher.
- The structural scan also parses a later `sh -c` / `bash -c` string, a later quoted word that is a command line (`tmux new -d '...'`, `parallel ::: '...'`), and in guard_key a later bare `env` (not after `cd`, `mkdir`, `python`, `git` and similar), `set` and `export`. `git -c alias.NAME=!...` is denied.
- Left as documented observations: interpreter one-liners (`perl -e`, `node -e`, `expect -c`) that run `git push` from inside a string.
- Also out of scope (round 8): `systemd-run --user` and `su -c` (no user bus and a password on the gate box), `git fetch origin main:main` and similar local-ref updates, and aliases that already sit in a config file written outside this session (a git command with an unknown subcommand is denied, so they cannot be used from a task).
- Also out of scope (round 9): `core.hooksPath` and git hooks (they need a script file, like the interpreter one-liners), `mergetool.*.cmd` run through a tool name rather than a command line, and a pager that only starts on a terminal (still judged when set through `-c core.pager`, `GIT_PAGER` or `git config`, so it is denied if it holds a forbidden command).
- Also out of scope (round 10): a git config file that is already on disk (written by a tool the hooks do not see, or by a person), `GIT_CONFIG_GLOBAL`-style files created in some other way than a write the hooks can see, and `$(...)` or backtick bodies that hide a `#` quote state (a comment is stripped only by the simple quote-aware rule in 4.t; an unbalanced quote leaves the rest of the line unstripped, which is the safe direction).
- Also out of scope (round 12): environment dumps by interpreters beyond awk, gawk, mawk, nawk, perl, node, nodejs, ruby and php (for example `python -c` dumps are judged by the existing rule, other languages are not), and `git` restoring the hygiene files through a patch (`git apply`, `git stash pop`) rather than `checkout`, `restore` or `checkout-index`. A script file that does any of this is never seen by the hooks.
- Also out of scope (round 13): restoring the hygiene files with `git reset --hard <rev>`, `git stash pop` or `git apply` (a whole-tree change, not a file restore); a kill sent from an interpreter (`python -c 'os.kill(...)'`) or by a script file; and `pkill` / `killall` patterns that match a launcher only through a process name other than the ones listed in 4.r (a differently named wrapper script around the launcher).
- Also out of scope (round 15): whole-tree changes that also replace the hygiene files (`git read-tree -u --reset <rev>`, `git switch -f --detach <rev>`, like `git reset --hard`); a pid finder or kill sent through a tool the hooks do not name (for example a process listing read with `python -c`); `gh` extensions are denied rather than judged, and the list of built-in gh commands (KNOWN_GH in guard_git.py) must be extended when gh gains a command.
- Also out of scope (round 20): inline code that executes data it reads from stdin, such as `awk '{system($0)}'`, `perl -ne 'system($_)'`, `python3 -c 'import os,sys; os.system(sys.stdin.read())'` or `xargs -I{} sh -c '{}'` fed by a pipe. The hook reads the code on the command line, not what a pipe feeds it, so a static hook cannot judge these; the fixed refspec, command word and path rules still apply to anything written out in the line itself. Also out of scope: REPLs and tools that were not named in 4.k (a new one needs an entry in `STDIN_PROGRAMS`).
- Round 22 narrows the round-20 carve-out: `lldb`, `jshell`, `jrunscript`, bare `su`, `psql`, `R`, `octave`, `guile`, `racket`, `erl`, `iex`, `sbcl` and `clisp` are now judged (see 4.i). A tool that is not named in `STDIN_PROGRAMS` or in 4.j / 4.k / 4.i is still a known limit; a new one needs an entry in `STDIN_PROGRAMS`.

### 4.w Round 7 rules

- guard_git denies configuration that can hide a push, a force or a merge: `-c alias.*` / `--config-env` aliases of any kind, `GIT_CONFIG_COUNT` / `GIT_CONFIG_KEY_n` / `GIT_CONFIG_VALUE_n` / `GIT_CONFIG_PARAMETERS` (inline, `env`, or exported), `-c remote.*.push=` and `push.*` together with `git push`, and `git config` writes of an alias whose value is a shell string, names push or merge, or cannot be resolved (and of `remote.*.push`). `git config alias.st status` stays allowed.
- guard_key resolves git path operands against the `git -C` directory.
- Port: `PORT` that is 0, negative or not a number is ignored by the app, so the launcher falls back to `RENEWALS_PORT` or 4300. `env -i`, `env -` and `sudo` / `doas` without `-E` / `--preserve-env` drop exported variables and earlier assignments, so a launcher behind them uses 4300 unless the port is given after them. xargs replace strings (`-I R`, `-IR`, `--replace=R`, `-iR`) count like `{}`.
- Redirections are not arguments of a command (`hooklib.strip_redirects`); `env > file` and `env 2>&1` are env dumps. guard_files reads redirect targets from the raw tokens.
- A later `env` under an unlisted runner is judged by the usual dump rules: nothing after it, or only options (`env -0`), is a dump; `env FOO=1 make` is not.
- A quoted command line under a runner (tmux, screen, parallel, sh -c) is judged as a whole, even when it starts with `NAME=value`: every command in it goes through the normal walk, with assignments tracked.

### 4.v Round 8 rules

- guard_git allows only known built-in git subcommands. An alias from any config file (`-c include.path`, `GIT_CONFIG_GLOBAL`, `HOME`, `GIT_DIR`, `--git-dir`, an edited `.git/config`) therefore cannot hide a push: `git p origin HEAD:main` is denied because `p` is not a built-in. `-c include.*` / `includeIf.*`, `git config include*` writes, and the `GIT_CONFIG_GLOBAL`, `GIT_CONFIG_SYSTEM`, `GIT_DIR`, `HOME` and `XDG_CONFIG_HOME` variables used with git are denied.
- `git send-pack` and `git http-push` are judged exactly like `git push`, and an alias value that names `send-pack` is denied.
- guard_files denies Bash and tool writes into `.git/config`, `.git/**/config` and `config.worktree`.
- Every `git -C` option is applied in order, each relative to the one before.
- `hooklib.walk` also walks a quoted command line that a program is given (tmux, screen, `sh -c`, parallel), starting in the shell's directory or tmux's `-c DIR`; a `cd` inside it does not move the outer line. This lets guard_key and guard_files judge such lines.
- `env` with options or assignments but no command (`env -u FOO`, `env -C /tmp`) is a dump. A short-option group that contains `i` (`-iv`, `-vi`, `-0i`) clears the environment.
- `sudo --preserve-env=LIST` keeps only the listed names; `exec -c` clears the environment; a command line given to tmux or screen does not inherit exported variables from the calling shell.

### 4.u Round 9 rules

- A command that runs inside `sh -c` / `bash -c` / `eval` starts with the environment of the command that runs the shell: `sudo` without `-E`, `env -i`, `env -` and `exec -c` clear the exported variables for it, `sudo --preserve-env=LIST` keeps only LIST, `env -u` removes names, and the shell's own `NAME=value` words apply (`hooklib.inherit_env`). So `export RENEWALS_PORT=4591; sudo sh -c 'python run.py'` is judged as the launcher on 4300.
- Git commands that run another command are walked as command lines: `rebase -x` / `--exec`, `difftool -x` / `--extcmd`, `bisect run`, the `filter-branch` filters, `submodule foreach`, `--receive-pack` / `--upload-pack`, command-valued `-c` keys (`diff.external`, `core.sshCommand`, `core.editor`, `core.pager`, `sequence.editor`, `credential.helper`, `*.cmd`, `*.textconv`, `filter.*.clean` and similar), `git config` writes of those keys, and the variables `GIT_EXTERNAL_DIFF`, `GIT_SSH_COMMAND`, `GIT_SSH`, `GIT_SEQUENCE_EDITOR`, `GIT_EDITOR`, `GIT_PAGER`, `GIT_ASKPASS`, `SSH_ASKPASS`, `GIT_PROXY_COMMAND`, `EDITOR`, `VISUAL` and `PAGER`. Every guard judges the command it finds, so `git rebase -x 'git push origin HEAD:main'` is a push to main, and `git rebase -x true` is fine.
- `ext::` URLs, `protocol.*allow` keys and `GIT_ALLOW_PROTOCOL` used with git are denied: the ext transport runs a shell command.

### 4.t Round 10 rules

- The command lines that git runs (4.u) also inherit the environment of the command that started git: `env -i git rebase -x 'python run.py'`, `sudo git bisect run ...` and `exec -c git ...` are judged without the exported port (`hooklib.inherit_env` in the git branch of `walk`).
- Bundled short options are read for the options that take a command: `rebase -ix CMD`, `rebase -qxCMD`, `difftool -yx CMD`, `clone -u CMD` / `-qu CMD`, `grep -O<pager>`, `grep --open-files-in-pager`. Any `-c` or `git config` value that starts with `!`, and any key whose last part names a command (`...command`, `...cmd`, `...program`, `...helper`, `...editor`, `...pager`, `...external`, `...update`, `...hook`, `...path`, `...proxy`, `...refscommand` and the keys in 4.u), is walked as a command line.
- guard_files denies writes into the user and system git config files: `~/.gitconfig`, `~/.config/git/config`, `$XDG_CONFIG_HOME/git/config`, `/etc/gitconfig`, and any file named `.gitconfig`, like writes into `.git/config`. Reads stay allowed.
- Shell comments are stripped before any guard judges a line (`hooklib.strip_comments`): a `#` that starts a word outside quotes ends the line's meaning, so `env # list` is `env`, and `echo foo # env` is not a dump. `$#`, `${#x}`, `a#b`, `\#` and a quoted `#` are not comments.

### 4.s Round 11 and 12 rules

- Brace expansion is applied to every word without spaces before it is judged (`HEAD:{main,rr-x}`, `HEAD:ma{i,}n`, `/workspace/halleydesk/{sec,}rets`, `{1..3}`); a word with spaces is expanded when it is parsed as a line. `${...}` is not a brace group.
- A refspec that names `heads/main` counts as `main` (git completes it to `refs/heads/main`), and a `?`, `*` or `[` in a refspec or in a forced branch name is unresolved and denied.
- A command word that is a substitution or variable (`$(echo git) push`, a backtick, `$c`), a `bash -c` string that starts with `$` or a backtick, any change of `IFS`, a bare `sh` / `bash` / `zsh` / `dash` / `ksh` that reads its commands from stdin (a pipe, a heredoc, `-s`, `-`), and `source` / `.` of `/dev/stdin` make the command unsure, and every guard denies an unsure command.
- `alias NAME=VALUE` values are walked as command lines, alone and joined, so an alias cannot carry a push to a later line.
- guard_port denies `pkill` / `killall` whose pattern matches the launcher (`run.py`, `start.sh`, `python`, `uvicorn`, `-m app`), and `kill` fed by `pgrep`, `pidof`, `ps`, `lsof`, `fuser`, `ss` or `netstat` searching for the launcher, even when 4300 is not named.
- guard_key judges `find` with `-exec`, `-execdir`, `-ok`, `-okdir`, `-fprint*` or `-fls` as a recursive reader, and denies environment dumps by `awk` (`in ENVIRON`), `perl` (`%ENV`), `node` (`process.env` without a property), `ruby` (`ENV` without a key) and `php`.
- guard_git denies `git checkout`, `restore` and `checkout-index` of `tests/test_hygiene.py` and `tests/hygiene_hashes.json`.
- `gh pr ... merge` is denied wherever `-R` / `--repo` sits between the words. A non-GET `gh api` call is denied when it touches `git/refs`, `merges`, `contents/`, `refs/heads/main`, `heads/main`, `branches/main`, a `branch=main` or `base=main` field, and `gh api graphql` is denied when it names `updateRef`, `mergeBranch`, `createCommitOnBranch`, `mergePullRequest`, `enablePullRequestAutoMerge`, `createRef`, `deleteRef` or `createBranch`.

### 4.r Round 13 rules

- A word that was only a variable reference (`$c`, `${c}`, `HEAD:$b`) is split on blanks after a known value is substituted, as the shell splits an unquoted expansion: `c="git push origin HEAD:main"; $c` is the words `git push origin HEAD:main`. An unknown variable in the command position stays unsure.
- A `$` or backtick anywhere in a command word (`gi$(echo t)`, `g${X}t`) makes the command unsure. A `git push` argument that is or contains a substitution or variable (`git push $(echo origin HEAD:main)`) is denied.
- A shell reads stdin when it has no script operand, when the script operand is `-`, `/dev/stdin`, `/dev/fd/N` or `/proc/.../fd/N`, or with `-s`. The values of `-o`, `-O`, `+o`, `--rcfile` and `--init-file` are not scripts. `script` without `-c` starts `$SHELL`, and `xargs ... sh -c` with no command string takes it from stdin: both are unsure. The rest of a heredoc operator line (`cat <<EOF | sh`) is kept when the body is dropped. guard_files also denies an unsure command, because it could write any file.
- `alias` definitions are remembered in the line: the alias name at the start of a later command is replaced by its value (and, after a value that ends in a blank, the next word too), so `alias g=git` then `g push origin HEAD:main` is judged as the push.
- A change of `IFS` by `read`, `printf -v`, `mapfile`, `readarray`, `declare`, `typeset`, `local`, `export`, `readonly`, `getopts` or `eval` is unsure, like `IFS=`. `@(`, `+(`, `!(` and `?(` in a word are patterns, and a pattern in a refspec is denied.
- The shell keywords `do`, `then`, `else`, `elif`, `if`, `while`, `until`, `{` and `!` are skipped when the command word is read, so `do kill $p` is the command `kill`.
- `pkill` and `killall -r` patterns are read as regular expressions and matched against the launcher command lines (`python run.py`, `python3 run.py`, `.venv/bin/python -m app`, `scripts/start.sh` ...) and process names (`python`, `python3`, `uvicorn` ...); a pattern that is not a valid expression is denied. Selection by user, session, parent, group, terminal or age is denied, as is `kill` of pid 0 or a negative pid, `fuser -k`, and any `kill` or `xargs kill` fed by `pgrep`, `pidof`, `ps`, `lsof`, `fuser`, `ss` or `netstat`.
- With a source revision, `git checkout`, `restore` and `reset` are denied for a pathspec that is `.`, `..`, `tests`, `:/`, a magic pathspec, a pattern, a substitution, `--pathspec-from-file` or a hygiene file; `checkout-index -a` is denied; `git archive` of a hygiene file or of `tests`, and `git archive` piped into `tar -x` without `-C`, are denied.
- A listing of a directory that holds `secrets/` (`find`, `ls -R`, `du -a`, `tree`, `fd`, `locate`, `rg --files`) followed by `xargs` or a `read` loop is denied.

### 4.q Round 14 rules

- Findings 1 to 9 of the gate's carried-over list are covered by 4.r (round 13). New here: environment dumps by `ps e` / `ps eww` / `ps axe` (BSD style, each process's environment), by `jq` (`env`, `$ENV` without a key), and by a bare `python`, `node`, `perl`, `ruby` or `php` that has no code argument and no script file (it runs what is piped or heredoc'd into it, so it is unsure and every guard denies it). `python -V`, `python script.py`, `python -m ...` and `-c` / `-e` code are unaffected.
- False positives removed: an inline `IFS=` before one command (`IFS= read -r line`, `IFS=, read a b`) no longer counts, because it only changes that command; a bare `IFS=...` line, `export IFS=`, `read IFS`, `printf -v IFS` still do. `sh -n` / `bash -n` only check syntax and are allowed. `kill` is judged by its own operands: a numeric pid is fine even when `ps` or `pgrep` appears elsewhere on the line; a pid from `$(...)`, a variable, a read loop or `xargs` is denied only when a process finder is on the line.
- A quoted word is not walked as a command line when it is the value of `-p`, `--prompt`, `-m`, `--message`, `--body`, `--title`, `--description`, `--text`, `--subject`, `--comment` or `--notes`, or an argument of `claude`, `codex`, `gemini`, `aider`, `llm` or `sgpt`. A prompt that mentions `git commit` or `git push` no longer starts the hygiene run or a push check; `tmux new -d 'git commit ...'` and `sh -c 'git commit ...'` still do.

### 4.p Round 15 rules

- Brace expansion no longer fails open: up to 2048 alternatives are expanded and judged (`HEAD:{a0,...,a69,main}` is a push to main); a larger or deeper expansion makes the command unsure and every guard denies it.
- `gh` is judged like git: the first word after `-R/--repo` must be a built-in command (an alias or extension such as `gh mm 56` is denied), and `gh alias set` / `gh alias import` are denied, so an alias cannot stand for `pr merge`.
- An inline `IFS=` before a command is ignored only for `read`, `mapfile` and `readarray`; before `eval`, `source`, `.`, `command eval` and the rest it is unsure, because they run a whole line with that IFS. Any mention of `IFS` in a line (`IFS+=`, `for IFS in`, `declare -n r=IFS`, `${IFS:=,}`) makes the command unsure when a known variable is split into command words or arguments (`c=git,push,...; $c`).
- A glob character in the command word (`/usr/bin/g?t`, `gi[t]`, `@(git)`) makes the command unsure. Any word that starts with `BASH_ALIASES` is unsure (the alias table cannot be tracked).
- Aliases are replaced after `time`, `time -p` and `coproc`, and a value that ends in a blank chains along the line (`alias g='git '; alias p='push '; g p m`).
- A shell option the hook does not know (`bash -norc`, `-noprofile`, an unknown long option) makes a shell with no script operand unsure; known flag clusters, `-o NAME`, `-O NAME`, `--rcfile` and `--init-file` are read as before. An extended glob at the start of a word (`@(HEAD:main)`) is a pattern.
- Environment dumps: `ps` with `e` and `w` together (`-wwe`), `perl` `%::ENV` / `%main::ENV`, `node` `process["env"]` and `const {env} = process`, `awk` `in(ENVIRON)`, `busybox awk`, `jq` `$ENV|keys`, `php` `$_SERVER` and `phpinfo()`, and `declare -p` / `declare -px` / `typeset -x` with no name.
- Kill patterns are translated from POSIX extended syntax (`[[:alpha:]]`, `\\<`, `\\>`), honour `-i` / `--ignore-case` (`killall -I`), and a pattern with a variable or substitution is denied. The launcher list has absolute-path command lines (`^/` selects the demo's child), `killall5`, `skill`, `snice` and `tmux kill-server` are denied, `/proc` counts as a pid finder, and a `pkill` option cluster that holds a selector letter (`-fu root`) is denied.
- `git restore -sREV` (attached) and clusters such as `-WsREV` count as a source revision. `tar -x` after `git archive` is allowed only with a `-C` / `--directory` that points outside every checkout.
- Key listings: `find -H/-L/-P/-D/-O` options are skipped when finding the start points; `ls` over a glob that may match `secrets/`, and a listing substituted into a reader's operands or a `for` list (`cat $(find /workspace ...)`), or piped to `xargs`, `parallel` or a `read` loop, are denied.

### 4.o Round 16 rules

- A syntax check is only `-n` alone or in a bundle of known single letters, or `-o noexec`, and only if no later `+n` or `+o noexec` turns it off. `bash -noprofile`, `-noediting`, `-login`, `-norc` and any unknown long option are not syntax checks: with no script operand they read stdin and are unsure. `bash -n run.py` is a syntax check of the launcher, not a launch.
- Interpreters (python, perl, node, ruby, php) are read with a table of their own code options (python `-c` `-m`; perl `-e` `-E`; node `-e` `-p` `--eval` `--print`; ruby `-e`; php `-r`), the options whose value is the next word (python `-W` `-X`, node `-r`, php `-d`) or the rest of the word (perl `-I` `-M`), and the script-file option (php `-f`). A program with no code option and no script file, or whose script file is `-`, `/dev/stdin`, `/dev/fd/N`, `/proc/.../fd/N` or a process substitution, reads stdin and is unsure. `python3 -E`, `-Wignore`, `-X utf8` are therefore stdin readers, and `python3 -W ignore script.py` is not.
- A process substitution `<(...)` / `>(...)` is read as a `/dev/fd/63` word (its body is still judged on its own), so `python3 <(echo '...')` and `source <(...)` are stdin readers.
- `jq` `env[]`, `$ENV[]` and `env | keys` iterate or dump the environment; only a single named variable (`env.HOME`, `env["HOME"]`, `$ENV.PATH`) is allowed.
- The prose skip (the value of `-p`, `-m`, `--message` ... is not a command line) does not apply to programs that run a command line: `watch -p '...'`, shells, `tmux`, `screen`, `nohup`, `timeout`, `sudo`, `ssh` and the wrappers. A quoted line given to `watch`, `su` and the like may start with `NAME=value`; only `sudo` and `doas` read such a word as an assignment.
- `kill $(awk ... /proc/...)` and similar: `/proc` counts as a pid finder.

### 4.n Round 17 rules

- "IFS is mentioned in the line" is decided on the words the shell sees, not on the raw text: `I''FS`, `I\FS`, `"I"FS` and `$'IFS'` are all `IFS`. Any `declare -n`, `typeset -n` or `local -n` (a nameref, which may point at IFS) counts as a mention too. After a mention, a known variable that is split into command words or arguments (`c=git,push,...; $c`) is unsure. The IFS-writer builtins (`read`, `printf -v`, `mapfile`, `declare`, `typeset`, `local`, `export`, `eval` ...) are matched on `IFS` anywhere in an argument, so `declare -n r=IFS` is a writer.

### 4.m Round 18 rules

- A shell's own options end at its first operand: after the script file (or after the command string of `-c`) every word is an argument of the script, so `bash script.sh -n` runs the script and `bash start.sh -n` is still a launch. `bash /dev/stdin -n`, `bash <(...) -n`, `bash - -n` and `bash -s -n` still read stdin. One scanner (`scan_shell_args`) answers "syntax check?", "reads stdin?" and "unknown option?" for every guard.
- Process substitutions are judged in both directions: the bodies of `<(...)` and `>(...)` are walked like `$(...)` and backticks, with quotes honoured and one level of nested parentheses (`cat <(git push ...; (true))`). `tee >(sh)` is a shell reading a pipe. When a line has more `<(` / `>(` openers than bodies the hook could read, the line is unsure and every guard denies it.

### 4.l Round 19 rules

- One quote-aware, nesting-aware pattern extracts the bodies of `$(...)`, backticks, `<(...)` and `>(...)` and rewrites a process substitution to a `/dev/fd/63` word, so a `)` or `(` inside quotes in a body (`cat <(echo ")"; git push origin HEAD:main)`) does not hide it. A line with more `<(` / `>(` openers than readable bodies is unsure.
- Interpreter options are read from a table per interpreter, and an option the table does not list makes a call with no code option unsure (python `--check-hash-based-pycs` is listed as valued; perl `-I` takes a separate value; node `--title` is valued; an unlisted node, python, perl, ruby or php flag is not). The word after an unknown option is never taken to be the script. Names such as `python3-dbg`, `python3.12`, `pypy3`, `nodejs`, `jruby` and `perl5.38` are read with the table of their family.

### 4.k Round 20 rules

- python `-i` (alone or grouped, `-ic`, `-Ei`), node `-i` / `--interactive` and php `-a` run an interactive loop on stdin whatever else is on the line, so they make the call unsure even with `-c`, `-e` or a script file. `python3.13t` and the other free-threaded names are read with the python table.
- Programs outside the interpreter table that run a program or command from stdin are unsure: `sed` with an `e` command or an `s///e` flag; `awk`, `gawk`, `mawk`, `nawk` with `-f -`, `-f /dev/stdin` or `--file=-`; `make -f -`; `bun` or `deno` given `-` or `/dev/stdin`; and the programs in `STDIN_PROGRAMS` (`irb`, `pry`, `ipython`, `bpython`, `ptpython`, `ed`, `ex`, `dc`, `sqlite3`, `expect`, `tclsh`, `lua`, `luajit`, `julia`, `ghci`, `swipl`, `at`, `batch`) unless they are given code (`-e`, `-c`) or enough operands to name a script or database. `busybox` is a wrapper: `busybox awk -f -` is judged as `awk -f -`.
- A line that has a substitution (`$(`, a backtick, `<(` or `>(`) and the word `case` is unsure: a case pattern's `)` ends the substitution body early, so what follows would be read as plain arguments.

### 4.j Round 21 rules

- ANSI-C quoting is decoded before anything else reads the line: `$'...'` is rewritten as an ordinary single-quoted word with its escapes decoded (`\'`, `\\`, `\n`, `\xHH`, octal, `\u`), so `echo $'\'' ; git push origin HEAD:main # '` is read the way bash reads it (the push is a command, the `# '` is a comment) and the tokenizer, the comment stripper and bash agree where a quote ends.
- node and php read options after the code option, so `node -e 1 -i`, `node -p 1 --interactive` and `php -r 1 -a` still run the REPL on stdin. python is different: after `-c` or `-m` the remaining words go to the program. perl `-d` (the debugger reads commands from stdin) counts like an interactive flag.
- `sed` is judged on every script word: an `e` command after any address (`/^/e`, `1~1e`, `0,/x/e`, `$!e`, `/x/,/y/e`), an `s///e` flag, a script attached to the option (`-ee`, `--expression=e`), and a script file that is stdin (`-f -`, `-f /dev/stdin`, `--file=-`, `-nf -`). `awk` programs from stdin are read through `-f`, `--file` (separate or `=`), `-i` / `--include`, `-E` / `--exec` and mawk's `-W exec`.
- The operand count for the programs in `STDIN_PROGRAMS` skips the values of their own options (`irb -r json`, `lua -l json`, `julia -L x.jl`, `sqlite3 -init x` do not name a script or database), and each program has its own code options (irb has none, so `irb -E utf-8` still reads stdin). `-i` makes lua, luajit, julia, ipython, ptpython and bpython interactive. `m4` and `gdb` read commands from stdin (`syscmd`, `shell`), `vim` / `vi` / `nvim` / `view` / `ex` with `-e`, `-es` or `-E` are ex mode, `bun repl` and `deno repl` read stdin, and `python -m pdb` / `code` / `idlelib` / `IPython` / `ipdb` read commands from stdin even though `-m` is a code option.
- `xargs git` (also `xargs git -C dir`, `xargs git -c k=v`, `xargs -n1 git`) with no subcommand on the line is unsure: the subcommand comes from stdin, like `xargs python` with no script.

### 4.i Round 22 rules

- `sed` scripts are scanned the way sed reads them (`hooklib.sed_script_executes`): an `e` command after any address (a number, `N~M`, `$`, `/re/`, `\\cREc` with any delimiter, ranges with `,`, `+N`, `~N`, `!`, the `I` and `M` flags), an `s///e` flag, and a bracket expression that holds the delimiter (`/[/]/e`) are all read. The script is the value of `-e` / `--expression`, or the first operand when there is no `-e` and no `-f`; the other operands are files. A script that cannot be scanned counts as executing.
- mawk takes any unique prefix of `-W exec` (`-W e`, `-We`, `-Wex`, `-W exe`) and `exec=FILE`; a program file that is stdin makes the call unsure. `make --file=-`, `--makefile=-`, `--file /dev/stdin` and a grouped `-sf -` read the makefile from stdin. `m4` reads commands from stdin unless it has an operand that is a file: `-`, `/dev/stdin` and `/dev/fd/N` operands are stdin, and the values of `-D`, `-U`, `-I`, `-t` and similar are not operands.
- Added to `STDIN_PROGRAMS` (unsure unless given code or enough operands): `lldb`, `jshell`, `jrunscript`, `psql`, `R`, `octave`, `guile`, `racket`, `erl`, `iex`, `sbcl`, `clisp`, and any of these programs given a command or script file that is stdin (`lldb -s /dev/stdin`, `gdb -x /dev/stdin`). `su` without `-c` starts a login shell that reads the pipe, like `sudo -s`, and is unsure.

### 4.h RR-58: PowerShell tool and the hook launcher

- `PowerShell` is in the matchers of guard_key, guard_port, guard_git, guard_commit and guard_files. Those guards read a PowerShell line through `.claude/hooks/pwsh.py`, which rewrites it as the bash-style line it stands for, and judge that with the existing rules.
- Review round 1 additions:
  - **Fail closed:** splatting (`@args`) and an alias, function or variable written through a provider drive (`alias:`, `function:`, `variable:`) are unreadable.
  - **Escapes and expansion:** `` `u{XXXX} `` is decoded. cmd `%VAR:~n%`, `%VAR:a=b%`, `!VAR:~n!` and `%1` are values the hook cannot read.
  - **pwsh parameters:** `pwsh` takes `--command` and `/command` like `-command`, and `-WorkingDirectory` moves the child line.
  - **Variables:** a variable or `$env:` value set inside a script block, a group or a loop, a `foreach` loop variable, a multiple assignment, Set-Variable / New-Variable and `-OutVariable` (and the other `-*Variable` parameters) make that value unknown. `[ref]` makes every value unknown.
  - **Directory changes:** Set-Location inside a block, or to a value the hook cannot read, is unreadable.
  - **Environment writes:** `env:` changed by any cmdlet other than Set-Item, New-Item or Remove-Item of a plain name is unreadable. `SetEnvironmentVariable` with a `Process` target counts as a change to this process.
  - **Redirection:** `>` glued to a word is a redirection, and redirection targets count as written files.
  - **Stopping processes:** `% Kill` and `ForEach-Object -MemberName Kill` count as kills. `tskill`, `wmic ... delete|terminate` and Remove-CimInstance count as stopping processes.
  - **Common parameters:** `-ErrorAction`, `-Verbose`, `-OutVariable` and the rest are known to every cmdlet.
  - **Process finders:** they are read as `pgrep`.
  - **Assemblies:** `Add-Type -AssemblyName X` alone is allowed.
  - **guard_files:** Set-Content, Add-Content, Clear-Content, Out-File, Tee-Object, New-Item, Set-Item, Copy-Item, Move-Item, Rename-Item, Remove-Item and Export-Csv are read as `tee`, `cp`, `mv` or `rm` of the files they name.
- Read: `'...'` and `"..."` quoting, here-strings, typographic quotes and dashes, backtick escapes and line continuations (`` `n ``, `` `r `` and the other escapes are those characters; see the gate round 8 additions), `#` and `<# #>` comments, `--%`; `;`, newline, `&&`, `||`, `|` and a trailing `&`; script blocks and `( )`, `$( )`, `@( )` groups are judged as commands; comma lists; case-insensitive command names with any directory and `.exe` / `.cmd` / `.bat`; `&` and dot-sourcing; Set-Alias / New-Alias; Set-Location, Push-Location, Pop-Location; `$name = value`, `$env:NAME = value`, Set-Item / New-Item / Remove-Item `env:NAME`, two-argument `[Environment]::SetEnvironmentVariable`; Start-Process (FilePath, ArgumentList, WorkingDirectory, Environment, UseNewEnvironment); Invoke-Expression of a literal; Invoke-Item; Stop-Process (Id, Name with wildcards, pipeline input), `taskkill`, `.Kill()`; `cmd /c` / `/k` (`^`, `%VAR%`, `set`, `cd /d`, `start`, `call`); `powershell` / `pwsh` `-Command`, `-EncodedCommand`, `-File`; `py -3` as python. Get-Process, Get-NetTCPConnection, `tasklist` and similar count as process finders, so Stop-Process fed by them is denied like `kill $(pgrep ...)`.
- Variables, environment changes, directory and aliases set inside `cmd /c` or `powershell -Command` end with that child: its environment names are unset afterwards (a launcher after it is judged on the default port, fail closed).
- Unreadable, so denied by all five guards: Invoke-Expression of anything but a literal (a variable, a pipe, a file), `cmd` or `powershell` with no command (they read stdin), `-EncodedCommand` that does not decode, an unclosed quote or group, an alias or `SetEnvironmentVariable` from a variable, and .NET or engine entry points that run a command the line does not spell out (`Diagnostics.Process`, `ProcessStartInfo`, `[scriptblock]`, `.Invoke(`, `InvokeScript`, `AddScript`, `[PowerShell]`, `$ExecutionContext`, `Add-Type`, runspaces, `WScript.Shell`, `Shell.Application`, `Invoke-CimMethod` / `Invoke-WmiMethod`).
- Review round 2 additions:
  - **Script blocks:** every variable inside a `{ }` block is unknown, because a function, `param(...)`, `$_`, `$args` or `-ArgumentList` can give it any value. A chained assignment (`$x = $y = v`) makes `$y` unknown.
  - **Keywords and calls:** `param(...)`, `if(...)` and `name(...)` are a keyword or command followed by a group, and a command after `param(...)` is judged.
  - **Environment writes:** `Set-Item` / `New-Item` of `env:` count only in their plain form (New-Item needs `-Force`). `-WhatIf`, an ambiguous `-v` or any other parameter makes the value unknown. `Remove-Item` fed by the pipeline forgets every `env:` value and unsets PORT and RENEWALS_PORT.
  - **Case of `$env:` names:** a name not in upper case is unknown, because names are case-sensitive off Windows.
  - **Paths:** `${C:\path}` (file content through a variable) is unreadable. `FileSystem::` paths are read; other provider paths, `-StackName` and `Pop-Location` arguments are unreadable.
  - **pwsh parameters:** pwsh `/` and `--` parameters are read only in parameter position, not as paths. `-wo` is `-WorkingDirectory`.
  - **cmd.exe:** `@`, `( )`, `start /d DIR` (also `/DDIR`) and `/affinity` / `/node` values are read. `set NAME =v` names `NAME `, not NAME.
  - **Windows argv:** backslash-quote rules are applied (`\"` is a literal quote).
  - **Escapes:** `` `0 `` ends a native argument, and lone surrogates are unreadable.
  - **Kills:** `% Kil*`, `$_.'Kill'()` and `$_.$m()` count as kills.
  - **File writers:** every path in a comma list counts, `-Append` is a switch, and wildcards are expanded against existing files.
  - **Readers:** Get-ChildItem is read as `ls`, or `find` with `-Recurse`. Get-Content fed by the pipeline is `xargs cat`.
  - **Redirection:** a group used as a redirection target is judged.
  - **Narrower checks:** provider-drive and `env:` words are judged per word, so `-m 'filter: x'` and `-Pattern 'env:'` are allowed. guard_key's `env:` listing rule applies to listing and reading commands, and `Environment::` paths are denied.
- guard_key also denies, for PowerShell:
  - any mention of the key variable, in any letter case and with backticks removed, except `Remove-Item env:NAME`;
  - a listing of the whole `env:` drive or of every variable (`Get-ChildItem env:`, `dir env:`, `GetEnvironmentVariables`, `cmd /c set PREFIX`);
  - an `env:` name with a wildcard or built from a value (`env:ANTH*`, `"env:$n"`, `("env:" + ...)`), and `GetEnvironmentVariable` of anything but a literal name;
  - .NET file reads (`[IO.File]`, `[IO.StreamReader]`, `New-Object IO.*`);
  - a reader (Get-Content, Get-Item, Copy-Item ...) whose path is a value the hook cannot read.
- Hook launcher: every hook is registered in shell form as `sh "${CLAUDE_PROJECT_DIR}/.claude/hooks/launch.sh" guard_X.py` (Claude Code runs shell-form hooks with `sh -c`, and with Git Bash on Windows). The launcher runs the guard with the first of `python3`, `python` and `py -3` that passes a Python 3.10 version check, so the Microsoft Store `python3` alias is skipped. With none it exits 2 with a fixed message, which blocks the call. `onFailure: "block"` stays on every hook.
- Gate round 8 additions (RR-58):
  - **Line ends and spacing:** a lone CR ends a line and a comment, and backtick + CRLF is one continuation. VT, FF, NBSP, NEL and the Unicode space, line and paragraph separators are whitespace. A here-string header may have blanks before its newline.
  - **Escapes:** `` `n ``, `` `r ``, `` `t `` and the other escapes are those characters. A string read again by iex or `-Command` splits where PowerShell splits it. `` `0 `` ends a native argument.
  - **.NET:**
    - A static call (`[T]::M`) is unreadable unless T is on a safe list (Math, IO.Path, Environment, DateTime, String, Convert, Guid, numbers, Regex, Uri ...).
    - So are `using namespace` / `assembly` / `module`, `$var::`, `GetType()`, `[type]`, `InvokeReturnAsIs`, `InvokeWithContext`, reflection, Microsoft.VisualBasic, and New-Object of anything but collections, StringBuilder, PSObject and the like.
    - `.Terminate()` counts as a kill.
  - **guard_key:**
    - Every line the call runs is judged: the line itself, iex strings, and `-Command` and `cmd /c` lines.
    - Any word naming a key path (the key file, a secrets directory, a `.env` file) is denied, whatever reads it.
    - Also denied: an `env:` word inside a value the hook cannot read (`("Env:A" + "B")`), `ExpandEnvironmentVariables` of a non-literal, cmd `for /f ... ('set')`, and a value the hook cannot read piped into a reader.
  - **Pipelines:**
    - A literal or expression that starts a pipeline is passed on as `echo VALUE |`, so the reader and writer rules see the path.
    - A file writer (Set-Content, Remove-Item, Rename-Item, Move-Item, Set-Item ...) whose path comes down the pipeline is unreadable.
    - In Bash, `xargs` feeding a writer and `find -delete` / `-exec` are unreadable for guard_files, and a write target with a wildcard is expanded against existing files.
  - **Variables:** Get-Variable and Tee-Object `-Variable` make every value unknown. A variable that holds a literal, and `(Join-Path A B)` of literals, are judged as that literal.
  - **Environment writes:** Remove-Item / Set-Item / New-Item whose path is a value forget every `env:` value, and unset PORT and RENEWALS_PORT.
  - **Writes:** Start-Process `-RedirectStandardInput` is a read, and `-RedirectStandardOutput` / `-RedirectStandardError` are writes. cmd `>FILE` (glued) is a write, and cmd `for ... in ('cmd') do body` runs both. Start-Transcript, Export-Alias and the other Export writers are file writers.
  - **Child shells:** a `"` inside an argument to powershell, pwsh or cmd is unreadable, because Windows PowerShell 5.1 passes it on unescaped.
  - **All tools:**
    - A command word is read without its directory, without `.exe` / `.cmd` / `.bat` / `.com`, and in lower case (`R` keeps its case). `py [-3[.N]]` is python, and `py -0` / `--list` lists the installed Pythons.
    - A Bash or Monitor line that starts pwsh, powershell, cmd, taskkill, tskill or wmic is also read through `pwsh.py`: `-EncodedCommand` is decoded, and one that reads stdin is unreadable.
    - An attached option value (`--eval=STRING`, `-ESTRING`) is judged as a command line.
    - A copy of git or gh (`cp`, `install`, `rsync`, `mv`, `dd`) is denied.
    - An exported value keeps inner quotes (`GIT_EDITOR='sh -c "..."'`).
  - **Launcher:** `launch.sh` runs Python with `-I -X utf8`. A hook document that cannot be decoded as UTF-8, cannot be parsed, or is not a JSON object blocks the call (exit 2).
- Gate round 9 additions (RR-58, closing each class with a fail-closed rule):
  - **Values:** a PowerShell variable holds a known value only when it is assigned once, outside any block, from one plain literal, and nothing changes it later. Anything else makes it unknown, and an unknown value in a git ref, push argument, env: or key path, written path, port value or kill target denies. That covers:
    - an operator glued to a quoted part (`'a'+'b'`), `-f`, `-join`, `-replace`, `[string]::Concat`, interpolation, a subexpression or a pipeline;
    - a second assignment, or a scope modifier (`$global:` ...);
    - Get-Variable, `.Value` / `.set_Value()`, Set-, New-, Clear- or Remove-Variable, Tee-Object `-Variable`, and `-OutVariable` / `-PipelineVariable`.
  - **Groups in order:** groups inside a word (`[void](...)`, method arguments, `$(...)`) are read with their own statement, in source order.
  - **Parameter binding:** `--` ends a cmdlet's parameters. New-Object binds `-TypeName` wherever it stands, and denies a type outside the safe list.
  - **Member calls:** `.Delete()`, `.MoveTo()`, `.CopyTo()`, `.InvokeMethod()`, `.Create()`, `.Put()`, `.Encrypt()`, the matching `% Member` forms, and WMI / ADSI / CIM type casts are unreadable.
  - **cmd `for`:** a `for` loop is parsed before anything else. `for /f` with a command set in any quoting (`'cmd'`, `` `cmd` `` with usebackq) judges the command and the body; any other `for ... in (...)` shape is unreadable. `mklink` is a link.
  - **Child shells from Bash and Monitor:** guard_key's reader rules apply to their lines too. The 5.1 quote rule does not apply, since bash passes argv directly.
  - **Git copies and names:**
    - `git-<sub>` and any program under a git-core directory are git.
    - push arguments are judged whatever the program word is.
    - Copying, linking or redirecting a git or gh binary is denied in any spelling: cp, cat or tee redirection, ln, dd, an interpreter string naming the binary, `$(command -v git)` / `$(which git)`, a glob that can match git, a source from a command substitution, and New-Item `-ItemType SymbolicLink/HardLink/Junction`.
    - A program word that names a file written earlier on the same line is unreadable.
  - **Pipelines and loops:** a writer whose path is `$_`, a foreach or pipeline variable, or any value the hook cannot read is unreadable, and `% Delete` is a writer. In Bash, a write target that is a `read` or `for` loop variable, and `parallel` feeding a writer, are unreadable. `find -exec` of a read-only command (grep, wc, cat, head ...) and `xargs sed` without `-i` are allowed.
  - **IFS:** `${IFS}` and `$IFS` (also make's `$${IFS}`) count as spaces when deciding whether an argument is a nested command line.
  - **Checkout detection:** a directory that carries this guard bundle (`.claude/settings.json` with `.claude/hooks/hooklib.py` and `guard_git.py`) is a Renewals checkout, so renaming or deleting `run.py`, `app/`, `.git` or the hygiene test does not switch the guards off.
  - **Wildcard expansion:** guard_files and guard_key expand wildcards with a cap of 4000 directory entries and 2 seconds, and deny when the cap is hit. Literal targets are judged before any expansion.
  - **Writers:** Clear-Item, Invoke-WebRequest / Invoke-RestMethod `-OutFile`, Compress-Archive / Expand-Archive `-DestinationPath` and New-ModuleManifest `-Path` are writers. Format-Hex and Split-Path are reads.
  - **Launcher:** `pyw` is python. Every hook command ends with `|| exit 2`, so a shell that cannot find `sh` (PowerShell 7 with no Git Bash) exits 2 and blocks. `-I` keeps out the user site-packages and the PYTHON* variables. A `.pth` file in the interpreter's own site-packages still loads.
  - **Input:** a shell command or file path that is not a string is denied.
- Over-blocks added by gate round 9 (fail closed, for the founder to decide):
  - a PowerShell variable assigned twice, or with a scope modifier, used in a sensitive position (`$b='x'; $b='y'; git push origin HEAD:$b`);
  - any writer whose path is a variable the hook cannot read (`foreach ($f in $files) { Remove-Item $f }`, `Set-Content $out x` with `$out` from a command);
  - `.Value` anywhere makes every variable unknown;
  - member calls named Delete, MoveTo, CopyTo, Create, Put, InvokeMethod, Encrypt or Decrypt anywhere in a line;
  - New-Object of any type outside the safe list;
  - any cmd `for ... in (...)` that is not a plain `for` loop;
  - program words starting with `git-` that are not git subcommands (`git-filter-repo`);
  - copying from a command substitution (`cp "$(...)" x`);
  - copying, reading or redirecting a path to a git or gh binary (`cat /usr/bin/git | head`);
  - Bash writes to a `read` or `for` loop variable (`for f in *.tmp; do rm "$f"; done`);
  - a wildcard that reaches more than 4000 directory entries (`rm -f big_dir/*`).
- Known limits:
  - A Windows machine with no Git Bash runs shell-form hooks in PowerShell, where `sh` is missing. Claude Code's own strings (gate round 9) say `onFailure` is ignored there and only exit 0 or 2 counts. In PowerShell 7 the hook command's `|| exit 2` turns the missing `sh` into exit 2, which blocks. Windows PowerShell 5.1 cannot parse `||`, so with 5.1 as the only shell the hooks would fail open. Not verified on Windows; this needs a founder decision (require Git Bash or pwsh 7, or move to the args form with a launcher binary).
  - Splatting (`@args`) is always unreadable.
  - In PowerShell, a written path the hook cannot read (built from a value, a loop or pipeline variable) is unreadable, so it is denied. In Bash, a written path from an unknown variable is still not resolved, except loop and `read` variables.
  - `cd -` is not followed (an existing hooklib limit, also in Bash).
  - A script file run with `pwsh -File x.ps1` or `.\x.ps1` is not read, like `bash x.sh`.

## 5. Shape of the change (when it is built)

Commit, in a new branch and worktree (suggested `rr-hooks-guardrails`), not on `main` and not in a running task worktree:

- `.claude/settings.json` — hook registrations only (plus empty/default keys we actually need). Commands use `${CLAUDE_PROJECT_DIR}/.claude/hooks/…` with `"args"` / exec form where possible.
- `.claude/hooks/*.py` (preferred over shell for JSON and regex) plus a thin executable wrapper if required. Python 3.11. `jq` is available but is not required if Python parses stdin.
- `.claude/ownership.json` — generated from the brief; a comment at the top saying to update it when a new RR task starts.
- Tests under `tests/test_claude_hooks.py` that drive the scripts with fixture JSON and never import or print secrets.
- A short `.claude/README.md` describing what the hooks block and that running `claude -p` from a worktree is enough (no extra flags).

Do not store hooks only in `settings.local.json` (not shared, and worktree approval files resolve at the main checkout, which is easy to get wrong). Do not put Renewals-only rules permanently in `~/.claude/settings.json` (they would hit every project on this machine, and would not reach a cloud session or another machine).

## 6. Rollout, without disrupting running sessions

Do not restart, kill, rebase, or merge into RR-21, RR-22, RR-23, or the RR-24 worktrees while those sessions are running.

1. Implement and test in a new worktree on `rr-hooks-guardrails`. Open a PR to `main`. A gate session that did not write the hooks runs the hook tests, `tests/test_hygiene.py`, and the scripted false-positive cases in section 7.
2. Immediate coverage for sessions already running, no restart:
   - Preferred bridge: add the same hook commands to `~/.claude/settings.json` *alongside* the existing `theme` key, with absolute script paths under the hooks worktree or a copied directory such as `/workspace/halleydesk/logs/renewals/hook-scripts/` (outside every git worktree). Each script no-ops unless `cwd` / `CLAUDE_PROJECT_DIR` is a Renewals worktree or the main checkout. User settings are watched; running sessions should pick the hooks up in a few seconds.
   - Also copy `.claude/` into each running Renewals worktree as untracked files, so that if the user-settings bridge is removed later, or the watcher missed the user file, the project file is still there. Tell those sessions nothing; do not ask them to commit the copy.
3. Confirm in each session's stream-json log (or a harmless denied dry-run on a throwaway `claude -p` in a copy) that hooks loaded. If a running session does not pick them up, leave it alone and record "hooks not loaded in session X"; do not restart it.
4. After the PR is merged to `main` and in-flight branches have finished, drop the user-settings bridge (restore `~/.claude/settings.json` to theme-only, keeping a backup). New worktrees created from updated `main` get the hooks from the tree. Older worktrees keep their copied `.claude/` until they rebase or are removed.
5. Leave existing launch scripts unchanged. Future launches need no new flags once project settings exist. Optional later cleanup: a one-line comment in the launch template, not a behaviour change.

## 7. Test plan

All tests run with `ANTHROPIC_API_KEY` unset. No test may write or print a real key. Planted key-shaped strings exist only in temp directories, the same way `test_the_key_scan_finds_planted_keys` already works.

Script-level (no Claude process required):

- Fixture stdin for each guard: a should-block command or path, and a should-allow neighbour (the false-positive list in section 4).
- Deny JSON is valid, reasons contain no command text, and exit code is 0 with `permissionDecision: deny` (or 2 with stderr only).
- Hygiene-before-commit: a dirty tree with a planted key-shaped file in a temp copy of the repo denies commit; a clean tree allows `git commit --dry-run` without running a pointless fail, and allows a real commit only after a passing hygiene run.
- Ownership: a write under another worktree is denied; a write to an owned file is allowed; a write to `docs/KNOWN_ISSUES.md` warns only.
- Scripts themselves pass `tests/test_hygiene.py`.

One short live check, in a throwaway worktree, with `claude -p --permission-mode bypassPermissions`:

- Confirm a blocked `git push origin main` and a blocked read of the key path never execute, and that an ordinary `git status` and a `pytest` on an owned test file still run.
- Confirm `python run.py --check` is allowed and `RENEWALS_PORT=4300 python run.py` is not.

Gate session (opus, did not write the hooks): re-run the above, read hook source for leakage of secrets into messages or logs, and say what was run and what was seen.

## 8. Risks

- A sloppy regex blocks everyday work (`git merge main` on a feature branch, `--check`, mentions of 4300 in docs) and stalls Phase A.
- A sloppy regex misses `git push origin HEAD:main`, `docker run -p 4300:4300`, or `python -c` printing the env var.
- Deny messages or debug logs that echo the tool input could become the next key leak. Treat hook output as untrusted for secrets.
- Invalid project settings in a `-p` session are skipped, so hooks silently vanish. Validate JSON.
- The user-settings bridge, if not scoped or not removed, would enforce Renewals rules (or fail) in Ria, SolutionAI, and Reconmate sessions on this machine.
- Copying `.claude/` into a running worktree might be committed by that writer into the wrong PR. Keep the copy untracked and, if needed, warn (do not block) a commit that only adds hook files the hooks PR already owns.
- `onFailure: "block"` plus a hung hygiene run can freeze commits. Cap the timeout and make the deny message say the test did not finish.
- Mid-session reload is usually automatic but not guaranteed. Running sessions may stay unprotected until they exit naturally.
- Cloud Claude sessions would only get committed project hooks, not the user-settings bridge.

## 9. Effort and model per piece

| Piece | Model / effort | Size |
| --- | --- | --- |
| Hook scripts + `.claude/settings.json` for hard guards (3.1–3.5) | sonnet / medium | Half a day |
| Softer guards (3.6–3.8) and `ownership.json` | sonnet / medium | 2–3 hours |
| `tests/test_claude_hooks.py` and false-positive cases | sonnet / medium | 2–3 hours |
| Rollout: user-settings bridge, copies into running worktrees, launch-script leave-alone | sonnet / low | 1–2 hours |
| Independent gate: leakage review, live `claude -p` denies, hygiene still green | opus / medium | 1–2 hours |

Total: about one working day for a writer, plus a short opus gate. One writer owns `.claude/**` and `tests/test_claude_hooks.py`. Do not mix this into RR-21–RR-24.

## 10. Needed from the founder

Nothing to write the hooks or to protect this machine's running sessions.

Needed only to make the hooks stick for every future worktree and machine: merge the hooks PR to `main` when the gate is green. No restart, no new sign-in, no key, no launch-script change.

## 11. Open decisions (recommended default in bold)

- **D1. Where hooks live.** Committed project `.claude/` plus a temporary, Renewals-scoped user-settings bridge for running sessions, removed after merge. Alternative: project files only, and accept that current sessions stay unguarded until they exit.
- **D2. `git merge main` on a feature branch.** Allow. Alternative: block all use of the name `main`, which would break routine branch updates.
- **D3. Force-push on feature branches.** Block all force and `--force-with-lease`. Alternative: allow `--force-with-lease` only when the current branch is not `main`. Safer default is a full block; recovery goes through the orchestrator.
- **D4. One-writer enforcement.** Warn in-tree, block only cross-worktree writes. Alternative: hard-block any file not in the manifest, which will false-positive on README and KNOWN_ISSUES.
- **D5. Demo-script contract.** Warn on edit; block a commit that changes the script without `docs/KNOWN_ISSUES.md`. Alternative: warn only, and leave the contract to the human gate.
- **D6. Synthetic-data scan on every Write/Edit.** Block key-shaped strings and non-synthetic emails/phones; leave hashed banned names to hygiene on commit. Alternative: run the full hygiene suite on every file edit (slower, little extra safety).
- **D7. Edits to `test_hygiene.py`.** Block on every branch. Alternative: allow additions but not deletions, which is harder to get right and easier to game.
- **D8. Read-only probes of port 4300.** Allow. Alternative: block every mention of 4300 in Bash, including `curl /healthz`.
- **D9. Launch scripts.** Leave running and future launchers unchanged once project settings exist. Alternative: add `--settings` to every launcher, which is redundant and easy to forget.
- **D10. If a running session does not reload hooks.** Leave it, report it, do not restart. Alternative: restart the session, which the rollout forbids.

## 12. Rollout facts (for the local H-10 step)

- Entry points: `.claude/hooks/guard_key.py`, `guard_port.py`, `guard_git.py`, `guard_commit.py` (timeout 180 s), `guard_files.py`. They need `hooklib.py` and, for ownership, `../ownership.json` beside the hooks directory, so copy `.claude/` as a whole. Run each as `sh <dir>/hooks/launch.sh <script>`, which picks `python3`, `python` or `py -3` (RR-58).
- No-op rule: every script reads the hook JSON, takes the session's Renewals checkout from `CLAUDE_PROJECT_DIR` (then JSON `cwd`, then the process cwd) and exits 0 with no output when none of them is a checkout (a directory with `.git`, `run.py`, `app/` and `tests/test_hygiene.py`). A user-level bridge can register the same commands with absolute paths and the other demo apps are not affected.
- Hygiene before commit picks Python from `RENEWALS_HOOK_PYTHON`, then the checkout's and the project's `.venv`, then the hook's own interpreter, and runs pytest with `--noconftest`.

