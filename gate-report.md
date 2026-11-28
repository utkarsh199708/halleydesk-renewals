GATE PASSED

# Cloud gate: RR-80 premium segment (`rr-80-premium-segment`), round 2

Checked at `2232bd3` (detached, read-only). Base `origin/rr-68-posp` = `576f506`. The fix round is 2 commits: `5a5715b` (failing tests), then `2232bd3` (fix). Before them, the branch merged `origin/rr-68-posp` (`b54472a`) and `origin/main` at `acd0163` (`45cdc3b`).

There is no Anthropic key in this VM, so every suite ran with `env -u ANTHROPIC_API_KEY`. **Claude-mode demo_check and llm_smoke were not run here.** The separate local step runs them.

## Results

| # | Check | Result |
|---|---|---|
| 1 | Previous finding 1: bulk reminder bypasses the hold | **Fixed.** Live HTTP: `POST /reminders/bulk` on a premium due case gives `sent: false` with the RM reason. Outbound stays 5->5 and 0->0, state stays `due`/0, and one `rm_notified` entry is made. The hold now sits in `reminders.can_send`, so the single remind, bulk and the engine send path all refuse. |
| 2 | Previous finding 2: hold overrides opt-out and no-consent | **Fixed.** Live HTTP: premium + opted out gives `Opted out` (single and bulk). Premium + no consent gives `No consent, not contacted`. Neither gets an RM entry. Importer: GATE03 (Jaguar, `whatsapp_opt_in: false`) gets `No consent, not contacted` and no notification. |
| 3 | Previous finding 3: invisible RM name counts as named | **Fixed.** On DLR-L03, U+200B x2, U+3164, U+115F+U+1160+U+FFA0, U+2800 braille blank and combining-acute-only all fall back to `Tara Example (sample RM)`. A real block name is kept. An invisible name on a dealer with no list gives `manager: None` ("no manager named"). Importer GATE04/GATE05 match. |
| 4 | Previous finding 4: book/detail show a held case as sendable | **Fixed.** Book and detail both give `contactable: False` with the RM reason for every held case. Default cases still give `contactable: True, reason: None`. |
| 5 | Previous finding 5: import/seed notify finished cases | **Fixed.** After a demo reset `/rm-notifications` is empty (was 8). The importer notifies only where `hold_applies` (consented, not opted out, mobile present, due, 0 sent). Importing twice still gives one entry per case. |
| 6 | Previous finding 6 (minor): group names and ZW makes | **Fixed.** `Jaguar Land Rover`, `JLR`, ` jlr `, `Land​Rover` and `Jag­uar` (soft hyphen) are all premium. `Rover` is not. `vip: "yes"`/`1` are coerced at import and count as premium. Raw stored `"yes"`/`"true"` do not (deliberate). `RENEWALS_PREMIUM_MAKES` adds to the list. |
| 7 | Step 1: `git diff origin/rr-68-posp...HEAD --stat` | 64 files. Most of them are `origin/main` content, because the branch merged main directly (see finding 2). The writer's own change, diffed against `merge(rr-68-posp, main@acd0163)`, is 9 files: console.py, **reminders.py**, rm_route.py, models.py, segment.py, **seed.py**, v2/importer.py, v2/mock.py and tests/test_rr80_premium_segment.py. `app/engine/reminders.py` is outside the list. The seed.py edit is a wrapper, not a field. See finding 1. No edits to test_hygiene.py, hygiene_hashes.json, docs/demo-script.md, scripts/*smoke* or scripts/demo_check.py by the writer (the docs/demo-script.md and llm_smoke.py lines in the 3-dot stat come from main). |
| 8 | Full no-key pytest at HEAD | **4145 passed**, 0 failed (113.8 s). Required because the fix touched reminders.py, which is outside the list. |
| 9 | Full no-key pytest on `merge-tree(origin/main @7f878ad, HEAD)` | **4163 passed**, 0 failed. |
| 10 | `tests/test_hygiene.py` alone | **35 passed** |
| 11 | Simulated demo_check (127.0.0.1:4651, temp DB, throwaway code) | **15/15 passed**. Server stopped afterwards. |
| 12 | New tests against base `origin/rr-68-posp` | Collection error: `rm_route`/`segment` don't exist there, so all fail. |
| 13 | New tests against pre-fix code `45cdc3b` | **16 failed, 24 passed.** Every round-2 test fails on the old code: bulk, send path, opt-out, no-consent, 5 invisible names, inner ZW, book/detail, import, seed, and 3 group makes. All 40 pass on HEAD. |
| 14 | Owner writes first (premium held case) | The assistant answers (simulated). State goes to `engaged`. After that, operator remind gives "The owner has replied…", so the default rules take over. |
| 15 | Default path | Non-premium (Hyundai, `Rover`, fullwidth/homoglyph Jaguar, raw `vip` strings): `sent: True`, 1 outbound, no RM entry. |
| 16 | `git merge-tree --write-tree origin/main HEAD` | **Clean**, no conflicts. |
| 17 | Merge against other wave-3 branches | reminders.py merges cleanly with rr-bug-engine-optout, rr-96, rr-74, rr-75 and rr-85. Their conflicts are in app/config.py and docs only, not from RR-80. One RR-80 conflict: **rr-bug-console-js, `app/api/console.py` `detail()`**. It is two adjacent added lines (`taken_over` vs `relationship_manager`). Keep both. |

## Findings

1. **Scope (accepted, orchestrator sign-off needed, not blocking):**
   - **`app/engine/reminders.py`** is outside the file list. The edit is 1 import plus a 3-line hook in `can_send`, placed after the consent and opt-out checks. Round 1 called this the cleaner place but said to raise it as a follow-up; the writer made the change instead. It is justified: it is the only place that covers the single remind, the bulk remind and the engine send path. It will also cover the RR-16 background scheduler from rr-bug-engine-optout, which goes through `can_send`. It merges cleanly with every wave-3 branch that edits reminders.py.
   - **`app/seed.py`** gets a 7-line wrapper, not an "additive optional field". `_build` now runs inside `rm_route.history_seeding()`, a ContextVar that turns the hold off while the seeder drives the real engine. This is the writer's answer to round-1 item 5: the demo history keeps the automated flow first for the Land Rover cases, and no RM entries are made for them. The ContextVar is per-context, so a live request is not affected.
   - Orchestrator: please accept both, or ask for them to be reverted.
2. **Process (not blocking):** the branch merged `origin/main` directly (`45cdc3b`), not through `rr-68-posp` (which does not yet contain main). Until rr-68-posp takes main, the stacked PR against rr-68-posp will show about 55 files of main's changes as if they were RR-80's. Review the writer's 9 files: `git diff $(git merge-tree --write-tree origin/rr-68-posp acd0163) 2232bd3`.
3. **Minor (not blocking, follow-ups):**
   - (a) The hold runs before the state and handler checks in `can_send`. A premium due case with 0 sent that a person already holds reads the RM reason instead of "A person has this conversation". A console `/remind` on it also writes the RM entry.
   - (b) A held case's detail still carries a `next_reminder` preview. Opted-out cases do the same, so this is not new.
   - (c) The make shown is `_visible(make)` as given, so the reason can read `LandRover` or `jlr`. This is cosmetic.
   - (d) Fullwidth `Ｊａｇｕａｒ` and a Cyrillic-а homoglyph are not premium. NFKC before comparing would catch the fullwidth form.
   - (e) The segment.py docstring says the list can be "changed" with `RENEWALS_PREMIUM_MAKES`. The variable only adds to the list.
   - (f) No demo case is ever held: every premium row in the seed is past the first message. So the RM-first behaviour is not visible in the demo without importing a new premium case.

## Doc lines for the orchestrator

- KNOWN_ISSUES (follow-up): the RR-80 hold is checked before "a person has this conversation" in `reminders.can_send`, so a held premium case taken over by a person reads the RM reason.
- KNOWN_ISSUES (follow-up): premium make matching does not apply NFKC (fullwidth letters) or catch homoglyphs. `RENEWALS_PREMIUM_MAKES` adds to the default list; it does not replace it.
- KNOWN_ISSUES / demo-script note: the seeded demo history runs with the premium hold off (`rm_route.history_seeding`). No seeded premium case is held, and `/api/console/rm-notifications` is empty after a reset.
- Merge note: resolving rr-bug-console-js against RR-80 in `app/api/console.py` `detail()` means keeping both `taken_over` and `relationship_manager`.
- Not run here (no key): Claude-mode demo_check and llm_smoke. The local step runs them.
