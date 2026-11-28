GATE PASSED

# Cloud gate: RR-133 fix branch `rr-fix-133-posp-nits` (PR #61 stack), round 1

Head checked: `8292e4e`, a merge of `origin/main` (`c45c29d`) into the base `origin/rr-133-posp-nits` (`94ec5b7`), with the writer's fixes in the merge.
Because the branch merged main, `git diff origin/rr-133-posp-nits...HEAD` lists main's 321 files. To see only the writer's own work I diffed HEAD against a clean `git merge-tree` of base and main (that merge has conflicts in `app/policy/posp.py`, `docs/v2-adapter-contract.md` and `tests/test_rr68_posp.py`, which the writer resolved). I also diffed HEAD against `origin/main`.

## Results

| # | Check | Result |
|---|-------|--------|
| 1 | Files outside the allowed list | None. Compared with `origin/main`, only 13 allowed files change. The writer's own edits, beyond resolving the merge, are in `app/engine/conversation.py`, `app/policy/pdf.py`, `app/policy/posp.py`, `docs/v2-adapter-contract.md` and `tests/test_rr68_posp.py`. Nothing in `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `docs/KNOWN_ISSUES.md`, `scripts/*smoke*`, `scripts/demo_check.py` or `.claude/**` changed. |
| 2 | Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 ... pytest -q -p no:cacheprovider`) | **6870 passed, 0 failed, rc 0** (229 s). No ui_smoke failures. |
| 2b | `tests/test_hygiene.py` on its own | 35 passed |
| 3 | Simulated demo_check (port 4651, temp DB, throwaway access code) | **15/15 passed**. Step 13: a Latin-only policy PDF is 2828 bytes, so the font is not embedded. Server stopped and temp DB removed. |
| 4a | New tests on the base code (`git archive origin/rr-133-posp-nits` with the branch's `tests/test_rr68_posp.py`) | They fail on base as they should. `test_a_paid_renewal_with_no_person_is_flagged_for_a_person` fails on import: there is no `REASON_NO_PERSON`. `test_a_devangari_name_is_drawn_not_a_question_mark` fails on `0x7c not in /W`, a real base bug: code points were added as `str` chars, not ints, so the font mapped nothing. `test_a_latin_only_policy_does_not_embed_the_font` and `test_a_devanagari_policy_embeds_the_font_deflated` fail because base always embedded the 435 KB raw font. The placeholder tests also fail on base; they come from main. All pass on the branch. |
| 4b | Adversarial inputs (35 cases, run in a throwaway copy of HEAD, through `clean_person`, `issue_policy`, `build_policy_pdf`, `build_renewed_policy` and the real `handle_payment_event` / `release` path) | 34 passed. The one failure is old code from main and cannot be reached through import (observation 1). |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean, no conflicts (tree `4833ac4`). `origin/main` is still `c45c29d`. |
| - | Claude-mode demo_check and llm_smoke | **Not run here.** This VM has no Anthropic key; the orchestrator's local key step runs them. |

### Adversarial cases tried
- **Length cap** (raw text, checked before cleaning):
  - id at exactly 128 is accepted; 129 is refused.
  - An id of 120 visible characters plus 10 zero-width ones (raw 130) is refused.
  - Leading spaces that push the id to 129 are refused.
  - A name at exactly 200 is accepted; 199 plus 2 zero-width characters is refused.
  - A 201-character Devanagari name is refused.
  - The int `10**127` (128 digits) is accepted as text; `10**128` is refused.
- **Types:**
  - Refused for the id and the name: float, `1.0`, NaN, `None`, bytes, `object()`, dict, list, `True`, `False`.
  - An int id is read as `"12345"`.
  - Role: `None`, `1`, `["POSP"]`, `True` and `"POSPX"` are refused. `"posp "` and `"​BQP"` are normalised to POSP and BQP.
- **Refused-issue hand-back, through the real payment event:**
  - Four inputs: a placeholder name, an oversized id, a bool id, and a block given as a plain string.
  - Each one: outcome is "needs a person", the state is `paid`, `handled_by` is operator, and the handoff reason is exactly `REASON_NO_PERSON` (144 characters, not cut at the 200 cap; the full refusal is 290 characters).
  - No policy row is created, and the oversized id does not appear in the outbox.
  - Releasing before the record is fixed stays `paid` with the operator and the same reason. After the fix, `release` issues the policy.
- **PDF:**
  - A curly apostrophe (outside latin-1) embeds the font. Latin-1 accents do not (2.8 KB file).
  - Devanagari with an emoji, Tamil (a script Mukta does not cover) and a 200-character Devanagari name all build.
  - In every case the PDF is valid: each FlateDecode font stream inflates to `/Length1`, and every xref offset points at its object.
  - Files with the font embedded are about 200–216 KB.
- **Write-back "as printed":**
  - When the record's person changes after issue, the person written back is still the one printed on the policy.
  - A tampered policy person with a 500-character id is written back as `null`, and the `RenewedPolicy` still validates.

## Findings

(none blocking)

### Observations (non-blocking, for the orchestrator to decide)
1. **Old code from main, not this change:** `_scalar_text` in `app/policy/posp.py:100` calls `str(int)`. A whole number over 4300 digits raises `ValueError` instead of being refused. This cannot happen through the import, because `json.loads` rejects such a number first. A direct `clean_person` call would raise.
2. **Nit:** the `clean_person` docstring (`app/policy/posp.py:121`) still says the id and name "must be strings (a non-string value is never str()-coerced)". After the merge, a whole number id or name is read as text, as main's docs say. Likewise, `test_a_non_string_id_or_name_is_never_coerced` covers only bool, dict and list.
3. **Nit:** in `test_a_paid_renewal_with_no_person_is_flagged_for_a_person`, the second assertion (`... in NO_PERSON or "qualified person" in ...`) adds nothing after the exact-equality check above it.
4. **Observation:** with no subsetting library, any policy that has one character outside latin-1 (a curly apostrophe is enough) embeds the whole deflated Mukta font, about 200 KB. A Latin-only policy stays about 2.8 KB.

## Doc lines the orchestrator may add
- None required. `docs/v2-adapter-contract.md` already covers the write-back "as printed on the policy" (null for a policy issued before the rule) and the 128/200 caps (refused, not truncated).
- Optional, for KNOWN_ISSUES (the gate did not touch it): "A policy PDF with any character outside latin-1 embeds the whole Mukta font, deflated (about 200 KB); there is no font subsetting."
