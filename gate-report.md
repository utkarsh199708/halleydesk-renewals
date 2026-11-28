GATE PASSED

# Cloud gate: RR-134 security review nits, branch `rr-134-security-nits`, round 1

Head judged: `44e021d` (merge of origin/main into the branch). Base: `origin/main` at `97daf13`. The worktree was read-only. No product code or tests were edited.

## Results

| Step | Check | Result |
|---|---|---|
| 1 | `git diff origin/main...HEAD --stat` scope | 5 files: `docs/KNOWN_ISSUES.md` (+1), `docs/security/incident-response.md`, `docs/security/iso27001-plan.md`, `docs/security/vendor-questionnaire.md`, `tests/test_security_pack_docs.py`. Docs and tests only. Not touched: `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `app/**`, `.claude/**`. The KNOWN_ISSUES row is justified: nit 6 of the PR #18 review asks for exactly that line. |
| 2a | Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 .venv/bin/python -m pytest -q -p no:cacheprovider`) | **4075 passed**, 0 failed, 0 skipped (125 s). The real-Chrome ui_smoke tests passed too. |
| 2b | `tests/test_hygiene.py` + `tests/test_security_pack_docs.py` on their own | **77 passed** |
| 3 | Simulated demo_check (port 4651, temp DB, throwaway code) | **15/15 passed**. The server was stopped. |
| 4a | New checks fail on the base checker, pass on the branch | Each new self-test was run against the `git archive origin/main` checker: swapped file/name pair → not caught on base, caught on branch. Free-text `Decided:` → not caught on base, caught on branch. `ISO/IEC 27001:2022 certified` → not caught on base, caught on branch. (Copying the whole branch test file onto base passes 42/42, because the file carries its own checker; the new behaviour was isolated as above.) |
| 4b | Adversarial inputs (each new rule, through the real checker functions) | See notes. CLAIMS 4/6 caught. Row pairing 8/8 correct. DECIDED 4/9 caught; the misses are listed in note 1. |
| 4c | Docs claims vs code | Checked against `app/security.py` and `app/config.py`. Q01 (gate off with no code: `AccessGateMiddleware` returns early when `access_code` is unset), Q03 (rolling 60 s window in `login_allowed`), Q17 and incident step 4 (the access cookie is a `sign_token` keyed by `derive_key`; `secret_path` is `var_dir / "secret"`): all accurate. |
| 4d | PR #18 review nits 1-7 | All 7 addressed (1: DECIDED regex + self-test; 2: Q01; 3: Q03; 4: step 4 + Q17; 5: ISO plan says no calendar date is committed; 6: KNOWN_ISSUES row 30; 7: `27001:YYYY` and per-name file pairing + self-tests). |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean (tree `16288176`), no conflicting files |
| — | Claude-mode demo_check and `llm_smoke` | **Not run here**: there is no Anthropic key in this VM. A separate local step runs them. The change is docs plus a text-only test, with no runtime code touched. |

## Findings

(none blocking)

## Notes for the orchestrator (non-blocking follow-ups)

1. **The new free-text decision rule misses the pack's own label style.** `DECIDED = \b(?:Decided|Decision made|Chosen)\s*:` is case-sensitive and needs a colon right after the word. In `open-decisions.md`, appending any of these still passes: `- **Decided.** Anthropic, US region.` (the same bold-period style as the file's `- **Status.**` lines), `**Decided**: Anthropic.`, `decided: Anthropic.`, `DECIDED: Anthropic.` and `- Decision: Anthropic.`. Caught: `Decided:`, `**Decided:**`, `Decision made :` and `Chosen:`. The writer used the exact regex the PR #18 reviewer suggested, so this is not a writer defect. A follow-up could use `re.I` and allow `[*.:]` after the word, with self-tests for these forms.
2. **Minor CLAIMS misses:** `ISO/IEC 27001 : 2022 certified` (spaces around the colon) and `ISO 27001:22 certified` (2-digit year). Low value; noted only.
3. **Row-pairing edge case:** if a name follows a cited path that does not exist, the name falls through to the next file after it. The row still fails ("cited path does not exist"), so nothing passes wrongly; only the message is less precise.
4. **Pre-existing on main:** `docs/KNOWN_ISSUES.md` has two rows numbered 16 (lines 16 and 46). The branch's new row 30 is unique. Not this change.

## Doc lines to add

None required. Optional KNOWN_ISSUES/backlog line: "The open-decisions free-text check (`DECIDED` in `tests/test_security_pack_docs.py`) is case-sensitive and needs `Decided:`; a `**Decided.**` line in the house style is not caught."
