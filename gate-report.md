GATE FAILED

# Cloud gate: RR-14 cover taps (`rr-14-cover-taps`), round 1

Reviewed commit `5e1dcae` (the branch head). Diff base: `origin/rr-13-reprice-hold` at `ec921ce`. The branch already contains the parent's tip, so nothing from the parent was missing.
No Anthropic key exists in this VM. Only no-key suites were run. **The Claude-mode demo_check and llm_smoke were NOT run here**; a separate local step runs them.

## Results

| # | Check | Result |
|---|-------|--------|
| 1 | Diff scope (`git diff origin/rr-13-reprice-hold...HEAD --stat`) | PASS. 6 files: `app/engine/cards_cover.py` (new), `app/quotes/cover.py` (new), `app/quotes/catalog.py` (+16), `app/engine/cards_more.py` (+4, a single import hook), `app/engine/registry.py` (+14/-2, a `pin=` keyword on `on_tap`), `tests/test_rr14_cover_taps.py` (new). All are on the allowed list. There are no edits to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/demo-script.md, scripts/\*smoke\*, scripts/demo_check.py or docs/KNOWN_ISSUES.md. `pricing.py` is unchanged. |
| 2a | Full no-key pytest (`env -u ANTHROPIC_API_KEY ... pytest -q -p no:cacheprovider`) | PASS. 3131 passed, 0 failed, 0 skipped, in 72 s. The real-Chrome ui_smoke tests also passed here. |
| 2b | `tests/test_hygiene.py` on its own | PASS. 35 passed. |
| 3 | Simulated demo_check on 127.0.0.1:4651, with a temp DB and a throwaway access code | PASS. 15/15 steps. The server was stopped. |
| 4a | New tests fail on the base | PASS. A `git archive origin/rr-13-reprice-hold` copy plus `tests/test_rr14_cover_taps.py` stops at collection with `ImportError: cannot import name 'cards_cover'`, so all 22 tests fail on the base. |
| 4b | New tests pass on the branch | PASS. 22/22. |
| 4c | Adversarial inputs through the engine (`handle_inbound`) and through HTTP (`/api/sim/conversations/{id}/inbound`, port 4652, server stopped) | **FAIL**. See findings 1 and 2. With the flag forced on, 16 of 18 engine checks passed. |
| 5 | Merge-readiness (`git merge-tree --write-tree origin/main HEAD`) | PASS. Clean, no conflicting files (tree `a5ab306`, main at `b9be754`). |
| - | Claude-mode demo_check and llm_smoke | NOT RUN here (no key). The separate local step runs them. |

### Adversarial checks run

The flag `cards_cover.FULL_CARD_ON_CHANGE_COVER` was forced on for these, except where noted.

- **Add-on rule.** These ids changed nothing: no new quote set, no Choose rows, state stayed `quotes_shown`, no assistant call.
  - `cover:add:`
  - `cover:add:ZERO_DEP`
  - `cover:add:zero_dep ` (trailing space)
  - `cover:add:zero_dep:x`
  - `cover:drop:../../x`
  - `cover:add:` followed by 5000 characters
  - `cover:tp_only:x`
  - `cover:comprehensivex`
  - `cover:add:personal_accident`
  - Over HTTP, a 3000-character id is refused by request validation.
- **Refused add-ons and double taps.** An add-on tap on third-party-only is refused. A second `cover:tp_only` is refused with "already" and prices nothing. The third-party-only premiums equal `pricing.price_renewal(..., cover_type="third_party", addons=[])` exactly.
- **Third-party-only policy.** The card shows only "Comprehensive cover". `cover:tp_only` and `cover:add:zero_dep` price nothing. "Comprehensive cover" gives a new comprehensive set with no add-ons.
- **Old-row rule.**
  - A middle set is refused after two changes.
  - A third-party-only row is refused after switching back to comprehensive.
  - An old row tapped in `insurer_chosen` leaves the choice unchanged.
  - Expired rows stay refused.
  - The gap after returning to standard prices is in finding 2.
- **Shipped default, flag off, engine and HTTP.**
  - "Change cover" returns `['cover:no_zero_dep', 'cover:same']`, the first build's card.
  - Each of `cover:tp_only`, `cover:add:engine_protect`, `cover:add:sunroof`, `cover:drop:zero_dep` and `cover:comprehensive` answers "Sorry, that option is not available right now" and prices nothing.
  - See finding 1.

## Findings

1. **Blocking: FR-15 ships switched off, so no owner can change cover by taps.** `app/engine/cards_cover.py:41` sets `FULL_CARD_ON_CHANGE_COVER = False`.
   - With that default, the "Change cover" row still sends the first build's single zero-dep toggle (`handlers_more.change_cover`).
   - No card ever offers a `cover:add:*`, `cover:drop:*` or `cover:tp_only` row. Because `cover_tap` requires `handlers._was_offered`, every cover tap is refused as an unknown option, through both the engine and HTTP.
   - The guard on old Choose rows also never fires, because no `cover_changed` audit row can be written.
   - The new code only runs in the branch's own tests, which monkeypatch the flag on.
   - The ticket says "the owner can change cover by taps … every add-on and third-party-only". That is not delivered.
   - Cause, from the test docstring: turning the flag on breaks the first-build card tests in `tests/test_engine_more.py` (around lines 198, 277, 434), and that file is outside the writer's allowed list.
   - This needs an orchestrator decision. Either let the writer update those `tests/test_engine_more.py` cases and turn the flag on, or explicitly accept a dark launch and move FR-15 delivery to a follow-up ticket.
   - The rules code itself behaved correctly under test once the flag was on.

2. **Medium: a row from a changed cover can still be chosen after the owner returns to the standard prices.** The guard `_shown_before_a_change` (`app/engine/cards_cover.py:295-308`) only refuses sets with an id lower than the latest `cover_changed.to_quote_set_id`.
   - Steps (flag on):
     1. View prices. This shows set 1.
     2. Tap "Change cover", then `cover:drop:zero_dep`. This creates set 2.
     3. Tap `see_options`. The standard card shows set 1 again, because it is still held.
     4. Tap the set-2 row "Choose SBI General".
   - Result: the state becomes `insurer_chosen` on the no-zero-dep quote, although the last card the owner saw is for the policy's own cover.
   - The same applies to any set shown after a change and then superseded by a card that is not a cover tap.
   - Fix suggestion for the writer: refuse any Choose row whose set is not the set of the last card once a cover change has happened. Alternatively, record every set superseded by a later card.
   - Add a test for this order.

3. **Nit: the parent's re-pricing path is reused through private functions.** `cover.new_quote_set` calls `store._price_and_store`, and `cards_cover` calls `reprice._last_card_set` and several `handlers._*` helpers.
   - This is reuse, not a re-implementation. `store.fresh_quote_set` cannot be used because it requires an ended hold and the same inputs.
   - The coupling to private names is fragile if rr-13 renames them.
   - Consider asking the rr-13 owner for a small public wrapper. This does not block.

4. **Nit: the `registry.py` hook is 14 lines, at the upper edge of "a few lines".** It adds a `pin=` keyword with a `_pinned` set so that `handlers_more`'s later `@on_tap("change_cover")` is silently ignored.
   - `cards_cover` also re-registers the `choose:` prefix to wrap `handlers.choose`. It does so by relying on import order: `cards_more` is imported from `handlers_more`, which loads after `handlers`.
   - Both work and both are covered by `test_the_cover_taps_are_registered_and_change_cover_is_pinned`.
   - The writer should describe both hooks in their report.

## Doc lines for the orchestrator

- docs (status/decisions): "RR-14: the FR-15 cover card is behind `app.engine.cards_cover.FULL_CARD_ON_CHANGE_COVER`, which is off by default. While it is off, Change cover is the first build's single zero-dep toggle. Turning it on requires updating the first-build card tests in tests/test_engine_more.py."
- If a dark launch is accepted, add one line to KNOWN_ISSUES (orchestrator only): "FR-15 change cover by taps is implemented but not enabled (flag off); owners still see only the zero-dep toggle."
