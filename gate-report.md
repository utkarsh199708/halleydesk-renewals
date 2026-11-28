GATE FAILED

# Cloud gate: RR-74 Hindi (`rr-74-hindi`), round 1

Judged at `5c9db4b` (diff `origin/rr-16-scheduler...HEAD`; the branch contains the current tip of `origin/rr-16-scheduler`, 1f30cdb).
No-key only. Claude-mode demo_check and llm_smoke were **not** run here; a separate local step runs them.

## Results

| # | Step | Result |
|---|------|--------|
| 1 | Diff scope (`--stat`) | PASS. 9 files, all in the allowed list: `app/ai/language.py`, `app/channel/templates.py` (+12 lines: one `localise` hook in `render`), `app/engine/cards.py` (+7 lines: import `app.i18n` and `cards_lang`, `register_cards`), NEW `app/engine/cards_lang.py`, NEW `app/i18n/{__init__,hi,mr,templates}.py`, NEW `tests/test_rr74_languages.py`. No edits to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/**, scripts/*smoke*, scripts/demo_check.py. No db.py change: the branch reuses the existing `renewals.language` column (see finding 1). |
| 2 | Full no-key pytest | PASS. `3203 passed in 61.35s`, 0 failed, 0 skipped (the real-Chrome ui_smoke tests passed too). `tests/test_hygiene.py` alone: `35 passed`. |
| 3 | Simulated demo_check (127.0.0.1:4651, temp DB, throwaway code) | PASS. `All 15 steps passed`. Server stopped afterwards (checked that /healthz no longer answers). |
| 4a | New tests fail on base | PASS. `tests/test_rr74_languages.py` on a `git archive origin/rr-16-scheduler` copy: collection error (no `app.i18n`). On the branch: `15 passed`. |
| 4b | Adversarial probes (engine path, `handle_inbound`) | FAIL. The remembered choice is lost on the owner's first typed message (3 of 3 probes, finding 1). Bad taps `lang:fr`, `lang:`, `lang:HI`, `lang:hi `, `lang:hinglish`, `lang:en;DROP` were ignored and the language stayed `en` (pass). Unusual `language` values (`HI`, `fr`, `""`, `hinglish`, `mr `) render English templates (pass). `days_left` 0 and 1 render Devanagari (pass). |
| 5 | `git merge-tree --write-tree origin/main HEAD` | PASS. Clean, no conflicting files (tree 51aed8a). |

## Findings

1. **Blocking: the owner's language choice is not remembered.** `cards_lang.language_chosen` stores the choice in `renewals.language`, but `app/engine/conversation.py:424-429` (`_before_the_assistant`) overwrites that column with `detect(text)` on every typed message, and `detect` only returns `en` or `hinglish`. Reproduced through `handle_inbound`:
   - tap `lang:hi`, then type `ok`: language becomes `en`;
   - tap `lang:mr`, then type `मला नूतनीकरण करायचे आहे` (Marathi in Devanagari): language becomes `hinglish`, so the cards switch to Roman Hinglish;
   - tap `lang:hi`, then type `mujhe renew karna hai`: language becomes `hinglish`.

   After that, reminders and cards go back to English or Hinglish. The ticket requires "picked by the owner and remembered". `test_language_is_remembered` and `test_choose_language_card_and_tap` only use taps and `set_language`, so they miss this. The file list allowed an additive owner-preference column or helper in `db.py`/`models.py`. Storing the choice in its own column, which `templates.render` and `cards.language_of` read before the detected language, would avoid touching `conversation.py`. A test is needed that types a message after the choice and checks the choice is still in force.
2. **The choose-language card cannot be reached.** Nothing in the product offers the `choose_language` tap id: no button, list row, menu entry or template button carries it. The `cards_lang.py` docstring says so itself ("Nothing offers the card by itself yet"). `language.requested_language` and `language.devanagari_language` are not called from anywhere in `app/`. So an owner cannot pick Hindi or Marathi in the running product. Wire one entry point within the allowed hook lines (for example, a row on an existing card in `cards.py`, a few lines), or have `requested_language` feed the choice. Otherwise the orchestrator must accept and document it.
3. **Non-blocking scope gap: the assistant and KB do not follow the choice.** For any language other than `hinglish`, `agent.py`/`simulated.py` answer in English. `kb.explain` treats `hi` as Hinglish (Roman script). A Hindi owner therefore gets Devanagari cards, English assistant replies and Roman-script KB notes. The writer was barred from `agent.py`/`prompt.py`, so this is a follow-up item, but the ticket says "assistant ... in that language" and the writer should state the gap in their report.
4. **Minor: the Hindi and Marathi templates drift from the English ones.**
   - In `renewal_lapsed`, the Hindi and Marathi NCB line leaves out "your policy expired on {date}".
   - `payment_failed` ignores a caller-supplied `link_title` and always uses `tpl.link_retry`.
   - With `RENEWALS_REMINDER_STYLE=marketing`, the reminders are translated from the utility wording, not the marketing wording.
   - The `policy_issued` figures (insurer, start and end dates, number) are recomputed in `app/i18n/templates.py`, duplicating `_policy_issued`, so the two can drift.

   None of these breaks English; fix them, or list them in the report.

Checked and fine: English (no language chosen) is byte-identical (`test_english_templates_are_byte_identical_without_a_choice`, and demo_check 15/15). Both tables carry `REVIEW = "pending native-speaker review"` and are listed by `pending_review_keys`. Insurer terms (IDV, NCB, "No Claim Bonus", insurer and plan names) are left as printed; cover types are only transliterated. The CIS is a hook only: `cis_path` returns None unless the insurer registers a path.

## Doc lines for the orchestrator

- KNOWN_ISSUES (if the gaps are accepted): "RR-74: Hindi/Marathi chat replies and KB notes are not yet in the chosen language (assistant stays English; KB `hi` = Roman Hinglish). All hi/mr strings pending native-speaker review before go-live."
- README/hand-off: "Owner language: tap id `choose_language` sends the card; `lang:en|hi|mr` stores it. The insurer's translated CIS is registered with `app.i18n.register_cis(lang, insurer_code, path)`; there is no in-house CIS translation."
