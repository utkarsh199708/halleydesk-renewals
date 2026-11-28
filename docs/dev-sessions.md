# Claude Code dev sessions: cost policy (RR-99)

Claude Code sessions run on the founder's Claude login, so the cost is plan limits and wall-clock time, not money per call. The aim is fewer plan-limit stalls and a shorter cycle time (rough target: 30-50% fewer opus turns per merged PR). Quality guardrails come first: nothing here lets a task skip the gate.

## Model and effort per task type

| Task type | Model / effort |
|---|---|
| Jira, docs, copy, config | haiku or sonnet / low |
| well-specified code with tests | sonnet / medium |
| agent.py tool loop, grounding, cross-cutting design | opus / high (fable / high where accepted) |
| separate-session gate | opus / high, never the writer |
| review rounds (RR-25 checkers) | opus / medium, three in parallel |

## Rules

1. **Turn cap.** Every session is launched with a turn cap (for example `--max-turns`). After repeated failures of the same step (two is the default), the session must stop and report instead of working around the problem.
2. **Targeted tests while iterating.** Run only the tests for the files being changed. Run one full suite run before the gate, not after every edit (the suite is large and the machine is often busy).
3. **Reuse worktree venvs.** Create the virtualenv once per worktree and reuse it; do not reinstall per session.
4. **Stable brief first.** Put the stable part of the brief (rules, setup, parallel-work rules) first in every prompt and the task-specific part last, so Claude Code's prompt cache hits.
5. **Separate-session gate is mandatory.** Every change is reviewed by a different session (opus / high), never the writer. No task skips the gate to save cost.
6. **One writer per file set.** Only one writing session owns a given set of files at a time; others describe needed changes as follow-ups.
7. **Writers never open PRs.** The orchestrator opens the PR after the gate passes.
8. **Guardrail hooks stay on.** The hooks that protect the API key, port 4300, main, force-push, and hygiene before commit are never disabled to save time.

## Tracking

One row per session in the sessions log kept outside the repository (logs/renewals/sessions.csv), with the columns: model, effort, turns, wall time, outcome. The launch scripts also live outside the repository.

## Review after two weeks

Compare the reopen rate of PRs by model tier. Raise the tier for any task type whose gate fails twice.
