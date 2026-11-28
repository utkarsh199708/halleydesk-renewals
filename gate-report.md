GATE PASSED

# Cloud gate: RR-89 eval judge (`rr-89-eval-judge`), round 4

- Gated head: `a137bc7` (detached `origin/rr-89-eval-judge`). Base: `origin/main` `7ccfaa9`.
- The RR-89 judge work is already on main (PR #65, merge `1df5c7a`). The branch is still stacked on `rr-88-eval-checks`: `origin/rr-88-eval-checks` `08d1a18` is an ancestor of HEAD.
- `git diff origin/main...HEAD` now has one commit (`a137bc7`) plus three merges of main into the branch. It touches one file: `tests/eval/test_providers_guards.py` (+3/-3).
- This was a no-key run: `ANTHROPIC_API_KEY` was unset for every command. **The keyed demo_check (Claude mode, 15/15) and llm_smoke were NOT run here.** A separate local step runs them.

## Results

| # | Check | Result |
|---|-------|--------|
| 0 | Previous findings in the cloud no-key scope | None to re-probe |
| 0b | Carried-over previous finding 1 (keyed demo_check 15/15 and llm_smoke PASS) | Not verified here. It still needs the local keyed run. No fix commit was made for it. |
| 1 | Files in the diff outside the writer's list | `tests/eval/test_providers_guards.py` (owned by RR-97). **Out of scope, but justified.** See the note below. |
| 1b | Edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `docs/KNOWN_ISSUES.md` | None |
| 2 | Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 .venv/bin/python -m pytest -q -p no:cacheprovider`) | **6858 passed**, 0 failed, 0 errors, 255 s. The real-Chrome ui_smoke tests also passed in this VM. |
| 2b | Touched and related files on their own: `test_providers_guards.py`, `test_judge_{anthropic,calibration,rubric,script}.py`, `tests/test_hygiene.py` | 87 passed |
| 3 | Simulated demo_check: `RENEWALS_LLM=simulated`, 127.0.0.1:4651, temp DB under /tmp, throwaway access code | **15/15 passed** in 0.5 s. The server was stopped and the port checked free. |
| 4a | Fix commit, simulated Windows cp1252 (sitecustomize forces `Path.read_text()` to default to cp1252) | The main version of the test fails: 2 failed (`UnicodeDecodeError` on byte 0x81 in `app/ai/language.py`). The branch version passes 13/13. |
| 4b | Adversarial probes against the fixed guards (in a `git archive HEAD` copy, under cp1252) | 3 of 4 caught: A1, A2, A4. A3 was missed by pre-existing RR-97 logic, not by this change (see below). |
| 4c | RR-89 judge harness sanity (mock judge, no key) | `eval_judge.py --calibrate`: 19/20 agree (95.0% against the 85% threshold), PASS, exit 0. `--sample 10`: 10 conversations judged, rubric judge-v2, exit 0. Reports were written to a temp dir and deleted. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean, no conflicts (tree `6de1136`) |

### Note on step 1: the out-of-scope file
`a137bc7` changes three `read_text()` calls in `tests/eval/test_providers_guards.py` to `read_text(encoding="utf-8")`. The checks, files and markers are unchanged.

The commit's reason is correct:
- CI runs a `windows-latest` matrix leg (`.github/workflows/ci.yml:12`).
- `app/ai/language.py`, `app/review/masking.py`, `app/i18n/hi.py` and `app/i18n/mr.py` do not decode as cp1252.
- The cp1252 probe (row 4a) shows the main version fails and the fixed version passes.

This is a three-line, test-only fix with no product code. I accept it as justified and do not count it as a finding. The orchestrator should tell the RR-97 owner about it.

### Adversarial probes (row 4b)
Each probe added a temporary UTF-8 file containing characters that cp1252 cannot decode:
- **A1:** `import openai` was caught by `test_app_imports_only_the_anthropic_client`.
- **A2:** `"https://API.OpenAI.com/v1"`, with a Devanagari line before it, was caught by `test_app_has_no_provider_endpoint_strings` (it lowercases the text first).
- **A3:** `from google import generativeai` was **not caught**. The AST walk records the module `google`, which does not match `google.generativeai`. This logic came from RR-97 and is the same on main; `a137bc7` did not touch it. It is not a finding against RR-89.
- **A4:** `"sk-placeholder"` added to `scripts/eval_providers.py` after a non-ASCII comment was caught by `test_no_secret_value_in_module_source`.

## Findings

(none)

## Doc lines for the orchestrator
- RR-89 r4 cloud gate passed at `a137bc7`. The only change since main is the RR-97 guard test's UTF-8 decoding fix, for the Windows CI leg. The full no-key suite gave 6858 passed and the simulated demo_check gave 15/15.
- Still open: the local keyed run (Claude-mode demo_check 15/15 and llm_smoke PASS) has not been done.
- Follow-up for the RR-97 owner, not RR-89: `test_app_imports_only_the_anthropic_client` misses `from google import generativeai`. Also, several tests still call `read_text()` without an encoding (`tests/test_rr95_cost_model.py`, `tests/test_rr84_billing.py`). Those calls may fail on Windows if the files they read contain non-ASCII text.
