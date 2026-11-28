GATE PASSED

# Gate RR-83 prompt files, round 2

Branch `rr-83-prompt-files` at `5cf8274` (fix commit on top of `46f119d`). Diff judged: `git diff origin/main...HEAD` (merge base `1edc452`; origin/main is now `7f878ad`). Gate run in a cloud VM with no Anthropic key. **The Claude-mode demo_check and llm_smoke were NOT run here.** The separate local step runs them.

## Results

| Check | Result |
|---|---|
| Diff scope (`--stat`) | 4 files: `app/ai/prompt.py`, `app/ai/prompts/system.md`, `app/ai/prompts/turn_context.md`, `tests/test_rr83_prompt_files.py`. All are on the allowed list. The fix commit `5cf8274` touches only `app/ai/prompt.py` (+6) and `tests/test_rr83_prompt_files.py` (+16). No edits to test_hygiene.py, hygiene_hashes.json, docs/*, or scripts/* |
| Finding 1 (duplicate section), original probe | PASS: rejected at load with `turn_context.md has a section name more than once` |
| Finding 1, adversarial (duplicate `heading` prepended; duplicate `comparison` mid-file; duplicate `payment` with no trailing newline; duplicate `chosen` inserted before `today`) | PASS: all 4 rejected |
| Finding 2 (stray `{`), original probe (`{quote} {` in `chosen`) | PASS: rejected at load with `section 'chosen' is malformed: ValueError("Single '{' ...")` |
| Finding 2, adversarial (lone `}` in `state` and in `payment`; positional `{}` / `{0}`; bad conversion `{language!q}`; bad spec `{today:>z}`; nested `{quote:{zz}}`) | PASS: all rejected with RuntimeError. `{comparison.x}` fails at import with AttributeError, which still fails fast. See note A for the two inputs that pass |
| Through the real path: malformed copy, then `get_assistant()` in Claude mode (settings patched in-process, no network, no key) | The loader raises. `app.ai.get_assistant` (not the writer's file) swallows the error, so the app runs on the simulated assistant. See note B |
| New tests vs base (`git archive origin/main` + branch test file) | 8 failed, 4 passed. The 4 that pass are the golden-hash and other old-behaviour tests, which should pass on base |
| The 2 new fix tests vs round-1 code (`46f119d`) | Both FAIL on round 1 and PASS on the branch |
| Tests touching the changed module (test_rr83_prompt_files, test_agent, test_enforcement, test_engine, test_foundation, test_recheck_fixes, test_rehearsal_fixes, test_structured_claims, test_verify_fixes), no key | 1361 passed |
| `tests/test_hygiene.py` on its own | 35 passed. It scans with `rglob("*")`, so `app/ai/prompts/*.md` are covered. Not weakened |
| Full no-key suite | Not run. Round 2, and the fix touched only files on the original list (per gate instructions) |
| Simulated demo_check (127.0.0.1:4651, temp DB, throwaway code) | 15/15 passed. Server stopped |
| `git merge-tree --write-tree origin/main HEAD` | Clean (tree `9bef72d`), no conflicts. Main did not touch the branch's files. On the merged tree, test_rr83_prompt_files + test_agent + test_hygiene: 93 passed |
| Claude-mode demo_check, llm_smoke | NOT RUN (no key in this VM). The separate local step runs them |

## Findings

None blocking. Both previous findings are fixed and tested, and the writer added nothing out of scope.

## Notes for the orchestrator (non-blocking, not the writer's files or beyond this round's scope)

A. **The load-time trial `.format()` still accepts two odd but valid field forms.** Writing `{note[0]}` or `{comparison.__class__}` next to the required field passes the load check, because the trial values are strings and the `_FIELD` regex only checks that the required plain fields are there. At runtime the turn context would then print the first character of the note, or `<class 'str'>`. A wording PR could add this only on purpose, and review would see it. A possible hardening: use `string.Formatter().parse()` to reject any field name that is not a plain `\w+` in `_TURN_SECTIONS[name]`. This is a follow-up, not a gate item.

B. **In Claude mode, a broken prompt file silently drops the service to the simulated assistant.** Two causes, both in files the writer could not touch:
   - `app/ai/__init__.py:get_assistant` wraps `importlib.import_module("app.ai.agent")` in `except Exception: pass`.
   - `assistant_status()` still reports `mode: "claude"` with no reason and no log line.

   I reproduced this with a duplicate section and with a stray `{`: the assistant returned was `SimulatedAssistant`, and the status was `{'mode': 'claude', 'reason': None, ...}`. The loader fails fast, but the service does not. Suggested owner change: in `get_assistant`, log the exception and record it as the fallback reason, so /healthz and llm_smoke show it.

C. **Two follow-ups are still open in `app/ai/agent.py` (another writer's file), as in round 1.** `PROMPT_VERSION` is not yet logged with each turn's numbers. `check_prompt_files_unchanged()` is not called anywhere, so "edited-at-runtime files fail fast" is not wired in yet. Both are needed for the ticket's acceptance, but not for this PR.

## Doc lines to add

- KNOWN_ISSUES (orchestrator to place): "In Claude mode a malformed or missing prompt file makes `get_assistant()` fall back to the simulated assistant with no log, and /healthz still says `claude` (app/ai/__init__.py swallows the import error)."
- KNOWN_ISSUES: "`PROMPT_VERSION` is not yet logged per turn, and `check_prompt_files_unchanged()` is not yet called from agent.py (RR-83 follow-up in agent.py)."
