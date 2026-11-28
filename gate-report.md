GATE PASSED

# Cloud gate: RR-74 Hindi (`rr-74-hindi`), round 2

Branch head d7729fe (the fix commit db0ff9d, then a merge of `origin/rr-16-scheduler`). Diff judged: `git diff origin/rr-16-scheduler...HEAD`.
Claude-mode demo_check and llm_smoke were **not** run here, because this VM has no Anthropic key. A separate local step runs them.

## Results

| # | Check | Result |
|---|-------|--------|
| 1 | Diff stat / scope | 11 files. All are in the file list except `app/engine/conversation.py`: 8 lines, 1 of which changes an existing statement (see finding 1). No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/**`, `scripts/*smoke*`, `scripts/demo_check.py`, `web/**`, `agent.py`, `prompt.py`, `router.py`, `quotes`, `payments`. |
| 2 | Previous finding 1 (choice not remembered) | **Fixed.** The 3 original probes now keep `hi`/`mr`/`hi` through `handle_inbound`, and also through the real HTTP path (`/api/sim/conversations/{id}/inbound` on a simulated server). Also kept: an English sentence typed after the choice, Devanagari Hindi, an empty text, STOP then START, and a switch back to `lang:en` followed by Hinglish (stays `en`). Bogus taps (`lang:`, `lang:fr`, `lang:hinglish`, `lang:HI`, `lang:hi;DROP`) store nothing and set no lock. Reminders rendered after a typed message are in Devanagari. |
| 3 | Previous finding 2 (card unreachable) | **Fixed by a typed way in.** These open the card through the engine and through HTTP, with no assistant call: `hindi`, `HINDI`, `language`, `bhasha`, `भाषा`, `मराठी`, `hindi please`, `change language`. These go to the assistant: `which language is the policy document in?`, `Hindustan Motors`, `i want to talk in hindi now`. No card is offered while opted out, or while a person holds the conversation. Still no button or row carries `choose_language` (finding 3). |
| 4 | Previous finding 3 (assistant/KB not in the chosen language) | **Still open, non-blocking, as expected** (the writer may not edit `agent.py`/`prompt.py`). With `hi` locked, the assistant gets `ctx.language = 'en'`. A Marathi owner who types Marathi gets a Roman-script **Hindi** (Hinglish) reply ("Maaf kijiye, main samjhi nahi…"). The writer's own report was not visible to this gate; the orchestrator should check that it states this gap. |
| 5 | Previous finding 4 (template drift) | Lapsed NCB line now carries "expired on {date}" (hi and mr): **fixed**. A supplied `link_title` is kept, and the default is the translated retry title, with the same link URL: **fixed**. `policy_issued` figures now come from a shared `templates.policy_figures`, so the number and dates match English: **fixed**. Marketing-style reminders: **not translated**. A Hindi/Marathi owner gets the English marketing text, which the writer chose deliberately and pinned in a test. Listed below. |
| 6 | Full no-key pytest (required: conversation.py is outside the original list) | **4229 passed**, 0 failed, 0 skipped, in 148.6 s. The real-Chrome ui_smoke tests ran and passed. |
| 7 | `tests/test_hygiene.py` (with the rr74 test files) | **70 passed** |
| 8 | Simulated demo_check (127.0.0.1:4651, temp DB, throwaway code) | **15/15 passed**. Server stopped afterwards. |
| 9 | New tests against the base | Against a `git archive origin/rr-16-scheduler` copy, both rr74 files fail at import (`app.i18n` is missing). The sharper check used that copy with the branch's i18n/cards/templates/language/cards_lang overlaid but the **base** `conversation.py`. There, 12 tests in `test_rr74_remembered.py` fail: all 4 "typed message keeps the choice" cases, "choice reaches later reminders", and all 7 "typed request shows the card" cases. On the branch, all pass. |
| 10 | Gate probes | 34 engine-level probes plus an HTTP probe on 3 renewals: all behave as described above. |
| 11 | `git merge-tree --write-tree origin/main HEAD` | **Clean**, no conflicts. Against `origin/rr-bug-engine-optout` (the owner of `conversation.py`), `conversation.py` and `templates.py` auto-merge. The only conflicts there are in `docs/KNOWN_ISSUES.md` and `docs/PRD.md`, which come from the stack and which this branch does not touch. |

## Findings (non-blocking; the orchestrator should accept and document them)

1. **Edit outside the file list: `app/engine/conversation.py`** (owned by rr-bug-engine-optout).
   - It adds 2 hooks, 8 lines in all.
   - The detection `UPDATE` is wrapped in `if not i18n.is_locked(...)`. This changes an existing line rather than adding one.
   - The typed-request check is inserted after the opt-out, handoff and "talk to a person" checks, and before tap dispatch.
   - The wave plan allows "additive hook lines elsewhere", and the edit merges cleanly with the owner's branch. Still, it must be accepted and described as a hook in `conversation.py`.
   - The lock is stored as a `settings` row `language_locked:<id>`, not as a new column. Demo reset empties `settings`, so the lock does not leak across resets.
2. **Cards are only partly translated.**
   - `cards.STRINGS` has 140 English keys. Hindi and Marathi each register 46 of them.
   - The missing keys fall back to English. These include the opt-out and opt-in confirmations, the break replies, the add-on names and the footers.
   - Some translated fragments end up inside English sentence frames. One Hindi card read: "Current policy: HDFC ERGO, कॉम्प्रिहेंसिव, with zero depreciation और roadside assistance." The Marathi card is the same, with "आणि" for "and".
   - A Hindi or Marathi owner therefore sees mixed-language cards. Native-speaker review should cover the full card set before go-live.
3. **The card is only reachable by typing.** No button or list row offers `choose_language`, and an owner who never types a request will not find it. In addition, the confirmation line (`lang.set`, all 3 languages) says "Tap Choose language any time to change it". There is no such button except the list button on the earlier card message. The wording or the entry point should change.
4. **The typed-request matcher can misfire (minor).** It matches any message of up to 4 words that mentions hindi/marathi/language/bhasha.
   - A short question such as `languages offered by insurer?` gets the card instead of an answer.
   - A closed renewal (for example after "Not my car") also gets the card. It reveals nothing about the policy.
5. **The assistant and KB do not follow the choice** (previous finding 3; see results row 4). This is a follow-up ticket for `agent.py`/`prompt.py`/`simulated.py`/`kb`. It should also cover the Marathi-typed text that gets a Roman Hindi reply.
6. **Marketing-style reminders stay English** for Hindi and Marathi owners. This is deliberate (the writer did not invent marketing copy) and is tested by `test_marketing_style_reminders_stay_english`.

## Doc lines for the orchestrator (docs/KNOWN_ISSUES.md: not edited by this gate)

- RR-74: Hindi/Marathi strings (79 keys each) are pending native-speaker review. Only 46 of 140 card strings are translated. The rest fall back to English, so some cards mix English and Devanagari in one sentence.
- RR-74: The owner opens the language card by typing "language", "hindi", "marathi", "bhasha" or "भाषा" (up to 4 words). No button offers it yet.
- RR-74: The assistant and KB answer in English or Roman Hinglish whatever language the owner chose. A Marathi owner who types Marathi gets a Roman Hindi reply. This needs a follow-up in agent/prompt/simulated/kb.
- RR-74: Marketing-style reminders (`RENEWALS_REMINDER_STYLE=marketing`) are not translated.
- RR-74: The insurer's translated CIS is a hook only (`i18n.cis_path` returns None unless the insurer registers a file).
- RR-74: Hook in `app/engine/conversation.py` (`_before_the_assistant`): detection does not overwrite a chosen language, and a typed language request shows the card.
