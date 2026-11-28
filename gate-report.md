GATE PASSED

# Gate report: RR-14 cover taps (`rr-14-cover-taps`), round 3

- Change judged: `git diff origin/rr-13-reprice-hold...HEAD` at `23bfc5b`. The base `origin/rr-13-reprice-hold` is an ancestor of HEAD.
- Fix commits since round 2: `45c5ed9` (Hinglish table, live Hinglish card checked again) and `23bfc5b` (Hinglish word "car" for the hygiene scan). The other commits are merges of the base branch.
- Gate run in the cloud VM with no Anthropic key. Every suite ran with `env -u ANTHROPIC_API_KEY`.
- **Not run here:** the Claude-mode demo_check and `llm_smoke`. A separate local step runs them.

## Results

| # | Check | Result |
|---|-------|--------|
| 1 | Files changed vs base (`--stat`) | 7 files. 6 are on the writer's list: `app/engine/cards_cover.py` (new), `app/quotes/cover.py` (new), `app/quotes/catalog.py`, the `cards_more.py` hook (+4), the `registry.py` hook (+14/-2), `tests/test_rr14_cover_taps.py` (new). One is outside the list: `tests/test_engine_more.py` (+15/-6, see Notes item 1). `pricing.py` is unchanged. |
| 1a | Protected files | `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*`, `scripts/demo_check.py` and `docs/KNOWN_ISSUES.md` are all untouched. |
| 2 | Full no-key pytest | **4136 passed**, 0 failed, 0 skipped (117 s). No ui_smoke Chrome failures appeared. |
| 2a | `tests/test_hygiene.py` on its own | 35 passed |
| 3 | Simulated demo_check, 127.0.0.1:4651, temp DB, throwaway code | **15/15 passed**. The server was stopped and port 4651 is free again. |
| 4a | New tests vs base (`git archive origin/rr-13-reprice-hold`) | `test_rr14_cover_taps.py` fails at import on base because `cards_cover` does not exist there. The 3 edited `test_engine_more.py` tests fail on base and pass on the branch. |
| 4b | New Hinglish test vs the round-2 branch (`059c273`) | `test_a_hinglish_owner_gets_every_cover_card_and_line_in_hinglish` and `test_engine_more.py::test_hinglish_for_the_other_paths_and_the_core_cards` both **fail on 059c273** and pass on HEAD. The test catches the round-2 regression. |
| 4c | Adversarial probes (engine and real HTTP) | All behaved correctly (details below). |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean (exit 0, tree `296fd94`), no conflicting files |

## Previous findings, re-probed

1. **Hinglish regression (FR-26): FIXED.**
   - I re-ran the round-2 probe as a full Hinglish journey through `handle_inbound`. It went: Change cover → drop zero dep → same tap again → old row → add engine protect → add consumables → TP only → add-on on TP → card on TP → hold expired, back to comprehensive → own-damage policy.
   - Every cover card, row, list button, change line, refusal and the old-row line is Hinglish. Examples: "Aapke prices abhi comprehensive, zero depreciation aur roadside assistance ke saath ke liye hain.", rows "Zero dep hatayein / Roadside help hatayein / Engine protect jodein / Consumables jodein / Sirf third party / Kisi se baat karein", button "Cover badlein", "Aapne zero depreciation hataya. HDFC ERGO (aapka current insurer) pehle ke cover ke liye ₹15,508 tha aur is cover ke liye ₹12,853 hai: ₹2,655 kam.", "Woh prices pehle ke cover ke the, isliye ab unhe choose nahi kiya ja sakta…", "Aapke prices pehle se usi cover ke hain, isliye kuch nahi badla."
   - A scan for 18 English marker phrases ("Your prices", "Tap a row", "You removed", "your current insurer", "Remove ", "Add ", …) found **0 hits**.
   - The same result came back over real HTTP (`/api/sim/conversations/{id}/inbound`) for a Hinglish demo owner.
   - `STRINGS["hinglish"]` has exactly the same keys and placeholders as `"en"`, so the `text()` fallback on a format error cannot fire. Every Hinglish row title fits `MAX_ROW_TITLE`.
   - The pinned fallback test `test_hinglish_owner_gets_the_card_in_english_words…` was replaced by a test that fails on the round-2 code.
2. **`tests/test_engine_more.py` outside the file list: still needs orchestrator ratification. The code side is now right.**
   - The third edit now checks the live Hinglish Change cover card again ("Zero dep hatayein", "Roadside help hatayein", list button "Cover badlein", "ke saath"). The round-2 gate asked for exactly this.
   - The first two edits are unchanged and match the new behaviour.
   - Nothing else was added outside scope in the fix commits.
3. **Nit, carried:** rr-13 is still reused through private functions (`reprice._last_card_set`, `store._price_and_store`, `store._renewal_record`, `handlers._renewal/_was_offered/_optional_rows/_not_available/_hand_off_if_lapsed`). Non-blocking.
4. **Nit, carried:**
   - The `registry.py` `pin=` hook is still 14 lines (`_pinned` set plus the `pin` keyword).
   - The `choose:` override still depends on `cards_cover` loading after `handlers`, through the import at the end of `cards_more.py`. Both are covered by tests.
5. **Nit, base code, carried:** the TP-only prices card still says "insured value ₹7,50,000", and every row is "(lowest premium)" because all TP premiums are equal (₹4,031). This comes from `app/engine/cards.py` `prices_card`, which is not the writer's file.

## Adversarial probes (step 4)

- **Add-ons not offered or not on the card:** I tried `cover:add:bogus`, `cover:add:`, `cover:drop:ncb_protect`, `cover:add:ZERO_DEP`, `cover:add:zero_dep ` (trailing space), `cover:tp_only:x`, `cover:comprehensive` before any cover card, and `cover:add:nitrogen` over HTTP. Each got the standard "option not available" card, no quote set was created (count stayed 1), and the assistant was never called.
- **Add-on on TP only:**
  - When it is not on the card, it gets "not available".
  - When the id is valid, it gets the `third_party_no_addons` refusal (in Hinglish too).
  - Nothing changes in either case.
- **Double tap:**
  - A second `cover:add:engine_protect` gets "already for that cover, so nothing has changed".
  - Exactly one new set was made (1 → 2).
  - The same applies over HTTP to a second `cover:drop:roadside_assistance`.
- **Prices are honest:**
  - The stored set after adding engine protect matches `pricing.price_renewal(record, comprehensive, [zero_dep, roadside, engine_protect])` for all 10 insurers.
  - The change line's earlier and new figures match the stored sets (₹15,508 → ₹17,278, +₹1,770).
- **TP only:**
  - The new set is `third_party` with no add-ons and NCB 0.
  - The note says what is dropped: "no own damage cover, no no-claim bonus discount (it was 35% before) and no add-ons".
  - Its row can be chosen, and the summary says "Cover: third party only, No Claim Bonus: 0%".
- **Old rows:**
  - A row of the first prices card after a change is refused. So is a row of a later card that was superseded.
  - A row the owner had already chosen, tapped after a further cover change, is refused and the state goes back to `quotes_shown` with `chosen_quote_id` NULL.
- **Expired hold:**
  - After 169 h, a drop tap re-prices at today's prices with a new hold from now (valid until 12 Dec, now 5 Dec).
  - The note names the ended hold and compares with today's price for the earlier cover.
  - An old row is still refused.
  - The new row can be chosen and leads to Confirm and pay.
- **Own-damage policy:** the card has no TP-only row, and a forced `cover:tp_only` tap is refused with "not available".

## Notes for the orchestrator

1. **Ratify before merge:** `tests/test_engine_more.py` is outside the writer's file list. Accepting it is the "option A" decision from round 1. With finding 1 fixed, all three edits now check the live behaviour, including Hinglish.
2. **New nit (non-blocking):** the old-row refusal ("Those prices were for an earlier cover…" / "Woh prices pehle ke cover ke the…") is sent with no buttons in both languages. The owner has to scroll back to the latest card. A "Cover badlein" or "View policy details" button would help.
3. **New nit (non-blocking):** some Hinglish lines read a little stiffly because the cover words are slotted into a template: "…roadside assistance ke saath ke liye hain" and "Aap wapas comprehensive, … ke saath par aa gaye." They are understandable and have no English left in them.
4. Claude-mode demo_check and `llm_smoke` were not run in this VM (no key). The separate local step must run them.

## Doc lines to add

- docs/KNOWN_ISSUES.md (orchestrator to add; the gate did not touch it): "TP-only prices card shows the insured value and labels every row '(lowest premium)' because all third-party premiums are equal (app/engine/cards.py prices_card)."
- docs/KNOWN_ISSUES.md (optional): "After a cover change, the 'earlier cover' refusal carries no buttons."
