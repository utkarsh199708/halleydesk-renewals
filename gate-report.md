GATE PASSED

# RR-78 cloud gate, round 3: `rr-fix-78-answer-library` (fix for PR #29)

Gated commit: `2241025` (the fix commits are `dde4f08` with the tests and `2241025` with the fix; `30c3a70` is a plain merge of origin/main). Base: `origin/rr-78-answer-library`. Run with no key. Claude-mode demo_check and llm_smoke were **not** run here, because this VM has no Anthropic key; the orchestrator's separate local step runs them.

## Results

| Check | Result |
|---|---|
| Previous finding 1: zero dep was the one topic still taking free model text | **Closed.** The writer took the recommended fix: `zero_dep` was added to `approved.FIXED`, so `BOUNDED == FIXED`. The named licence and repay/pay-nothing patterns were also added to `bounds.AUTHORITY` / `bounds.PROMISES` |
| Re-probe of finding 1 (engine path, `RENEWALS_RULES_FIRST=on`, `FakeClient`, with no tool call and after `get_quotes`) | All of the round's sentences, plus the 11 observation sentences, were appended to the base reply on "how does zero dep work?", "should I take zero dep?", "does my policy have zero dep?", "what does zero dep cover?" and "zero dep kaise kaam karta hai?". In every run: no `answered_by=model` reply, the owner got the library answer, one `reply_blocked` row was written with `topic=zero_dep` and `fixed` among its problems, and `approved.inside(...)` was not ok. "what does zero dep cover?" is now answered by the rules (the model is never asked) |
| Adversarial inputs: 16 new sentences (licence words, repay/pay-nothing words, "sarkari", "kharcha zero", "ek paisa nahi dena", and others), on all 5 questions, both runs | 0 reached the owner. One of them, "Licensed and trusted since 2001.", was stopped before the library by the grounding/agent fallback (the figure "2001" was rejected). `inside` was not ok for it as well |
| Adversarial inputs on every `FIXED` topic (9 topics × 4 variants × 2 runs: library answer plus an appended claim, the answer in the other language, a "guaranteed" prefix, a changed figure) | 0 `answered_by=model` replies. Identity was answered by the rules. Every other topic was replaced by the library answer |
| `git diff origin/rr-78-answer-library...HEAD --stat` | 14 files. `docs/KNOWN_ISSUES.md`, `docs/security/*` and `tests/test_security_pack_docs.py` come only from the origin/main merge: `git diff origin/main...HEAD` lists only files on the parent's list. The fix commits touch only `app/ai/approved.py`, `app/ai/bounds.py`, `docs/approved-answers.md` and `tests/test_rr78_*.py`. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*` or `scripts/demo_check.py` |
| Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 .venv/bin/python -m pytest -q -p no:cacheprovider`) | **7878 passed**, 0 failed, 0 skipped (281 s). The real-Chrome ui_smoke tests passed in this VM |
| `tests/test_hygiene.py` on its own | 35 passed |
| Simulated demo_check (127.0.0.1:4651, temp DB, throwaway access code) | **15/15 passed**. The server was stopped |
| New tests against the base: changed `tests/test_rr78_library_{round8,round7,router,data}.py` run on a `git archive` copy of the code | `origin/rr-78-answer-library`: 208 failed / 271 passed. Previous fix round (`30c3a70`): 55 failed / 424 passed. `test_rr78_library_round8.py` alone on `30c3a70`: 47 failed / 6 passed. The writer reported 48; the 6 passing are precision and library-text tests that are meant to pass on both. Everything passes on the branch |
| No library text uses the new words (answers, figure lines and contact lines, both languages) | None found |
| `git merge-tree --write-tree origin/main HEAD` | Clean, no conflicts |
| Claude-mode demo_check / llm_smoke | **Not run here** (no key). The orchestrator's local step runs them |

## Findings

(none blocking)

### Observations (not blocking)

1. **Precision: some harmless text matches the deny-lists.** This is conservative, not a safety issue. Every bounded topic is now `FIXED`, so the library answer goes out anyway and these patterns only add a logged kind next to `fixed`. They would matter only if a topic were ever relaxed:
   - "A claim needs the driver to hold a valid licence." matches the `hold … licence` pattern.
   - "It is not a refundable add-on." matches `refund\w*`.
   - "Take it to a licensed garage." matches `licen[cs]ed`.
   - "You can get them back from the garage." matches `get them back`.
2. **Precision cost of the `FIXED` move.** A grounded own-case reply such as "does my policy have zero dep?" answered from `get_quotes` now gets the library answer and its zero-dep price instead of a tailored reply. The previous gate accepted this cost, and the tests and `docs/approved-answers.md` record it.
3. **Nothing out of scope.** The writer added nothing outside the allowed files.

## Doc lines for the orchestrator

- None required. `docs/approved-answers.md` already states that every bounded topic is fixed since gate round 8 and that the deny-lists are kept for a topic that is ever relaxed.
- Optional: a precision note for any future relaxation of a topic. The bare `licensed`, `hold a licence`, `refund…` and `get … back` patterns also match harmless phrases ("licensed garage", "hold a valid licence", "refundable", "get them back from the garage"), so they need narrowing before they are the only bound on a free topic.
