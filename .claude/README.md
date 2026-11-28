# Guardrail hooks

`settings.json` registers `PreToolUse` hooks (plain Python 3, standard library only) that hold even under
`claude -p --permission-mode bypassPermissions`. Running Claude from a worktree is enough; no extra flags.

| Script | Guard |
| --- | --- |
| `hooks/guard_key.py` | Never read, print, write or commit the Anthropic key file or the key variable |
| `hooks/guard_port.py` | Never start, stop or reuse port 4300 (read-only probes are fine) |
| `hooks/guard_git.py` | No commit, push or merge onto `main`; no force-push of any kind |
| `hooks/guard_commit.py` | `tests/test_hygiene.py` must pass before a commit; a demo-script change needs `docs/KNOWN_ISSUES.md` staged |
| `hooks/guard_files.py` | Hygiene files are read-only; demo-script reminder; one writer per file (`ownership.json`); synthetic data only |

Each script does nothing unless the session belongs to a Renewals checkout. Update `ownership.json` when a new RR task starts.
