GATE FAILED

# Cloud gate: RR-133 POSP review nits (`rr-133-posp-nits`), round 2

Branch `origin/rr-133-posp-nits` at `8543b8b`, judged with opus at high effort. There is no Anthropic key in this VM, so **the Claude-mode demo_check and llm_smoke were not run here.** The separate local step runs them.

**Read this first: the branch is already merged into main.** PR #61 merged `8543b8b` into main as `4af2ed1` on 2026-11-29, before this gate round. `8543b8b` is an ancestor of `origin/main` (`48b30b7`), so `git diff origin/main...HEAD` is **empty**. I judged the real change instead, `5e39ad9..8543b8b`, where `5e39ad9` is the merge base before PR #61 (14 files). For every file below, `app/policy/*`, `app/v2/builders.py`, `docs/v2-adapter-contract.md`, `tests/test_rr68_posp.py` and `tests/drills/test_drills_failures.py` are identical on HEAD and current main. `conversation.py` differs from main only in code this change does not touch. **So every open finding below is live on main now.** Any fix has to be a follow-up against main, not a push to this branch.

## Results

| # | Step | Result |
|---|---|---|
| 1 | Scope (`git diff 5e39ad9..HEAD --stat`, 14 files) | The 13 files of the original change, plus `tests/drills/test_drills_failures.py`. The previous gate asked for that file's change: V1b moved out of the strict-xfail pin. It is a minimal edit and justified. There are no edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `docs/KNOWN_ISSUES.md`, `scripts/` or `.claude/`. **OK** |
| 2a | Full no-key pytest on HEAD | **8919 passed, 42 skipped, 8 xfailed, 0 failed** (415 s). The 42 skips are environmental: PyYAML is not installed (`test_rr91_eval_gate.py`, `test_rr98_deploy_files.py`), and the file's own skip reason says CI installs it. Real-Chrome ui_smoke ran and passed (21/21). **OK** |
| 2b | `tests/test_hygiene.py` alone | 35 passed. **OK** |
| 3 | Simulated demo_check (127.0.0.1:4651, temp DB, throwaway code) | **15/15 passed.** Step 13: "PDF 2827 bytes" (the Latin-only PDF no longer embeds the font). Server stopped and port freed. **OK** |
| 4a | Branch tests against a `git archive 5e39ad9` copy | These fail on base and pass on the branch, as they should: the length-cap test, the no-person handoff test, the Devanagari glyph-map test, the deflated-font test, the no-write-back test, the summary/policy-message line test, and drills `V1b` and `test_every_failure_is_explained`. **`test_a_non_string_id_or_name_is_never_coerced` (all 6 cases) still passes on base** (finding 2). `test_a_latin_only_policy_does_not_embed_the_font` passes on base, but that is expected: it guards against the round-1 bloat. **Partly OK** |
| 4b | Adversarial probes through `handle_payment_event` (paid event → issue → hand-back → `build_renewed_policy`), scratch copy only | These were refused, staying at `paid` with an operator holding the case, no policy, and an unfixed hand-back still unissued: a 129-character id, a 201-character Latin name, a 201-character Devanagari name, a 120-character id padded with 20 zero-width spaces (140 raw), a 200-digit int id, a float id, a None name, and role `agent`. An id of exactly 128 and a name of exactly 200 were issued. **An int name `-1` was ISSUED, printed and written back as `name: "-1"`** (finding 1). **PDF:** Devanagari now renders (finding R1). An emoji or other non-BMP name still gives invalid UTF-8 in the text layer (finding 3). |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean. The resulting tree `a22b5e4` equals `origin/main^{tree}`: already merged. **OK** |
| – | Claude-mode demo_check and llm_smoke | **Not run here (no key in this VM).** The local key step runs them. |

### Previous findings, re-checked

| Prev | Status | Evidence |
|---|---|---|
| R1 Devanagari not drawn (string code points) | **Fixed** | `code_points.update(map(ord, plain))`. `/W` = `[32 [222] 45 [280] ...]`, and CIDToGIDMap is 4764 bytes (was 2). A `pdftoppm` render shows `अनुराग शर्मा  \|  ID POSP-DEMO-0099` drawn in Mukta on the page. The reph in शर्मा is unshaped, as the docstring says. The new test checks `/W` and every CIDToGIDMap entry, and it fails on base. |
| R2 merge with main, int-as-text rule | **Merged; the rule is only half-settled** | Main's `_scalar_text` was kept, so an int id is read as text and main's `12345 → "12345"` test passes. But that function applies to the **name** too, while the contract says only "a number for the **id** is read as text", and the `clean_person` docstring still says "The id and name must be strings (a non-string value is never str()-coerced)". See finding 1. |
| R3 refusal reason cut at 200 | **Fixed** | `REASON_NO_PERSON` is 168 characters and is stored whole (`row["handoff_reason"] == REASON_NO_PERSON` through the real engine path). `REFUSAL` (290) is no longer used as the reason. |
| R4 432 KB font in every PDF | **Fixed** | A Latin-only PDF is 2808 bytes, with no `Mukta` and no `/F3`. demo_check step 13 shows 2827 bytes. A Devanagari PDF is about 204 KB: the font is deflated but not subset (accepted, documented in the code comment). |
| R5 the coercion test does not test the change | **Not fixed** | The test still covers only `True`, `{"a": 1}` and `["x"]`, and all 6 cases pass on base. There is no int or float case for the id or name. |
| R6 non-BMP surrogates | **Not fixed (nit)** | `_utf16_hex` still writes surrogate pairs. `pdftotext` output for `Tara 😀 Sample` and `𝐀𝐁 Sample` fails a strict UTF-8 decode. The module docstring does not mention it. |

## Findings

1. **Should-fix: an integer qualified-person *name* is accepted, printed on the policy and written back to v2.0, and the code contradicts its own docstring and the contract.**
   - **Code:** `clean_person` (`app/policy/posp.py:127`) runs `_scalar_text` over every field, and `_scalar_text` (`posp.py:95-101`) returns `str(value)` for any int.
   - **Reproduced:** a record with `qualified_person = {"person_id": "POSP-DEMO-0099", "name": -1, "role": "POSP"}` went through `handle_payment_event` with outcome `issued`. `build_renewed_policy(...).qualified_person` = `{"name": "-1", ...}`. `{"name": 12345}` is also accepted.
   - **What is documented:** the `clean_person` docstring (`posp.py:119-123`) says "The id and name must be strings (a non-string value is never str()-coerced into an id or name)". `docs/v2-adapter-contract.md` allows a number only for the id.
   - **Not new:** the `rr-fix-133-posp-nits` gate (round 1, finding 2) raised the same issue, and it was merged unfixed.
   - **Fix (against main):** accept an int only for `person_id`, refuse a non-string `name`, correct the docstring to "the id may be a whole number, read as text; the name must be a string", and add tests (finding 2).
2. **Should-fix: no test covers the type rule the branch actually set (previous R5).** `test_a_non_string_id_or_name_is_never_coerced` passes unchanged on base. Add cases that fail on the wrong rule, through `clean_person` and the engine:
   - `person_id=12345` gives `"12345"` (already pinned by main's test);
   - `person_id=1.5` is refused;
   - `name=12345` and `name=-1` are refused, once finding 1 is fixed.
3. **Nit (previous R6, still open): a non-BMP character in a name is written as UTF-16 surrogate halves.** Each half becomes a glyph-less CID, and the text layer is invalid UTF-8. Either replace or drop characters above U+FFFF before drawing, or state it in the `app/policy/pdf.py` module docstring next to the conjunct-shaping note.
4. **Nit (observation, new): a name at the 200-character cap is drawn on one line with no wrap or clip,** so it runs far past the right edge of the A4 page (200 × ~8 pt at 11 pt Helvetica). Real names are far shorter. Either list it, or truncate the drawn line with an ellipsis (the stored and written-back name stays whole).
5. **Process note for the orchestrator (not a code defect):** PR #61 merged `rr-133-posp-nits` into main before this round-2 gate ran. Findings 1–4 are therefore on main, and the fix needs a new branch from main.

## Doc lines for the orchestrator

- `docs/drills/README.md:100` and `:114` still list F-FAIL-3 (V1b, "no receipt when the policy cannot be issued after payment") as an open finding. RR-133 fixed it: `tests/drills/test_drills_failures.py` now expects V1b to pass and the finding set to be `{F-FAIL-1, F-FAIL-2}`. Mark it fixed in RR-133.
- `docs/KNOWN_ISSUES.md` (orchestrator only): "Policy PDF: a qualified-person name in a script Mukta does not cover (Tamil, emoji) prints as empty boxes; a non-BMP character makes the PDF text layer invalid UTF-8; a Devanagari PDF is about 204 KB because the font is embedded whole (deflated, not subset)."
