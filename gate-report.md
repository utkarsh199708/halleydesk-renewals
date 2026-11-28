GATE FAILED

# Cloud gate: RR-12 Tata-fit (`rr-12-tata-fit`), round 1

Judged: `git diff origin/rr-71-ranking-neutrality...HEAD` at `0a51d78` (3 commits on base `a963b83`; the base is an ancestor, so the branch is up to date with its parent).
No Anthropic key in this VM: only no-key suites were run. **Claude-mode demo_check and llm_smoke were NOT run here**; the separate local step runs them.

## Results

| # | Step | Result |
|---|------|--------|
| 1 | Diff scope (`--stat`) | 6 files, all in the writer's list: `app/channel/templates.py` (+2), `app/data/insurer_panel.json` (`_about` only), `app/data/kb/claims_paid_share.md`, `app/engine/cards.py` (+14/-2: flag hooks in `prices_card`, `comparison_card`, `handoff_message` and `lapsed_handoff`; the `comparison_card` and handoff hooks are a few lines each outside the price-card section, which the task needed), NEW `app/engine/cards_tata.py`, NEW `tests/test_rr12_tata_fit.py`. `app/engine/registry.py` was not touched. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `docs/**`, `app/ai/*`, `web/**`. PASS |
| 2a | Full no-key pytest | `3197 passed in 91.46s`, 0 failed, 0 skipped (the real-Chrome ui_smoke tests ran and passed). PASS |
| 2b | `tests/test_hygiene.py` alone | `35 passed`. PASS |
| 3 | Simulated demo_check, flag unset (port 4651) | `All 15 steps passed`. PASS |
| 3+ | Extra: simulated demo_check with `RENEWALS_TATA_FIT=on` (port 4652) | `All 15 steps passed`. PASS |
| 4a | New tests against the base (`git archive origin/rr-71-ranking-neutrality` + the branch's test file) | 21 failed, 7 passed. The 7 that pass on the base are the flag-off invariance tests and "never prints X" tests that hold trivially without the feature (expected). Every flag-on test fails on the base. PASS |
| 4b | Adversarial probes (engine path and real HTTP path) | 1 rule leaks through the assistant path (finding 1); TP-date and figure-label edge cases (findings 2 to 4). FAIL |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean, exit 0, tree `e737ee3d`. No conflicting files. PASS |

All servers were bound to 127.0.0.1 on 4651/4652 with temp `RENEWALS_DB_PATH` under /tmp and throwaway access codes, and were stopped (confirmed with `fuser`: no listener left).

### Probes run (at least 3 per rule)

- **Flag parse** (`enabled`): `"On\n"`, `"\tYES "` on; `"yes please"`, `"y"`, `"2"`, `"enabled"`, `"tru"` off with a warning. Correct.
- **Four-section card**: Hinglish owner; named insurer plus a 900-character note plus optional rows on an own-damage card (4 messages, all within channel limits, list last); every insurer with a loaded CIS link (no "placeholder" left); an empty quote set (renders, "0 of 10", same as the standard card); real HTTP tap `see_options` and two typed questions on the flag-on server: four headings in order, option list on the last message, prices unchanged.
- **Unsourced figures hidden**: comparison card in English and Hinglish (no 91.8 / 5,000); label variants `"Sample figure"`, `" sample figure "`, `"SAMPLE FIGURE"`, `""`, `None`; a panel source of `"   "`; HTTP free text "What is claim settlement ratio of Tata AIG?", "Tata AIG claims paid ratio kitna hai?", "compare all insurers on claims paid", "Which insurer has the best claims paid?", and the scripted demo question "which one should I take?". Leak found (finding 1).
- **Own-damage hero**: `tp_expiry_date` `"31/12/2027"`, `"not a date"`, today (`2026-11-28`), `third_party_expiry_date` alias; registration `2024-02-29`, `2018-09-01`. Findings 2 and 3.
- **1600 handoff line**: real engine path "I want to talk to a person" with the flag on (ends with the line) and off (no "1600"); a tap while with a person (`handoff.tap`, unchanged, no line); paused-pay-link and lapsed handoffs (unit tests). Correct.

## Findings

1. **With the flag on, the Tata demo still shows a sample claims-paid figure, through the assistant.** The rule is that sample claims-paid figures are hidden unless a source label is present, but the change hides them only on `prices_card` and `comparison_card`. The assistant's replies take figures from the compare view through `app/ai/render.py` / `app/ai/binding.py`, which do not filter. Reproduced with `RENEWALS_TATA_FIT=on` and `RENEWALS_LLM=simulated`, on the engine path and over HTTP, with the **second scripted demo question** `which one should I take?`. The reply was: "Highest share of claims paid: HDFC ERGO, 99.5% (sample figure)." Asking "Which insurer has the best claims paid?" gives the same line. Claude mode was not run here, but `app/ai/prompt.py:60` tells the model to quote the figure with its "sample figure" label, so it can leak there too. Item 2 of the ticket (hide or source the sample figures) is therefore not met in the Tata demo flow. The writer's file list forbids `app/ai/*` and `app/quotes/*`, and the commits do not report this gap. Orchestrator decision needed: either let this branch filter the figures where the assistant reads them (for example a flag-gated `cards_tata.sourced_only` in `app.quotes.compare.compare`, or in `app/ai/render.py` / `binding.py`, coordinated with rr-bug-claims-checks, which owns `binding.py`), or narrow the ticket so it covers the cards only and report the gap.
2. **A `tp_expiry_date` on the record that cannot be parsed is ignored without a word, and a different date is shown as fact.** For a record with `tp_expiry_date: "31/12/2027"` and registration 2025-12-12, the hero line says the third-party cover "runs until 11 Dec 2028 (worked out from the registration date…)". That contradicts the record, and nothing is logged. When the record has a TP-date field that does not parse, the line should fall back to the "I do not have its end date on record; please check it" line (or at least log a warning), not to a worked-out date. (`app/engine/cards_tata.py`, `tp_end_date`, via `_as_date`.)
3. **Off by one for a car registered on 29 February.** Registration `2024-02-29` gives "runs until 27 Feb 2027". The three-year cover ends 28 Feb 2027. `_years_on` already clamps to 28 Feb, and the `- timedelta(days=1)` is then taken off again. (`cards_tata.tp_end_date`.) Minor.
4. **`is_sourced` tests for exactly one string.** It treats any label other than exactly `"sample figure"` as sourced: `"Sample figure"` and `"SAMPLE FIGURE"` pass as sourced. A panel `source` of only spaces with an `as_of` also yields the label `"Source:    , 2025"` (from `app/quotes/pricing.py:104`), which passes as sourced and would be printed. Today every label comes from `pricing._figure`, so nothing leaks on the current panel. Even so, a rule that hides figures should check for a real source (for example a label that starts with `Source:` and a source that is not blank), not for the absence of one exact string. Minor.

## Notes (not findings)

- With the flag on, the card is in English only: a Hinglish owner gets English headings and covered/not-covered lines between Hinglish rows (seen in the probe). This is documented in `cards_tata.py` ("a key another language lacks is shown in English"), and the ticket did not ask for Hinglish. Compliance should know that the reviewed lines are English only.
- The new KB sentence ("Figures without a source are samples." / "Bina source ke figures sample hain.") is **not** behind the flag: with the flag off it also changes the assistant's answer to claims-paid questions. That file is in the writer's list, and the sentence is not in `docs/demo-script.md` (the scripted questions do not reach this note), so the demo stays byte-identical. It is still a flag-off change.
- The 1600 line is added to `handoff_message` and `lapsed_handoff` only. The custom paid-after-close handoff (`cards.paid_after_close`, via `_needs_person_after_payment`) does not carry it. That is acceptable, because that message is about money, but it is not "every handoff".
- `docs/demo-script.md` was not changed (good). `docs/KNOWN_ISSUES.md` was not touched by this gate.

## Doc lines for the orchestrator

- New owner-facing lines for compliance review (all English, flag-on only unless marked): every value of `app/engine/cards_tata.py` `STRINGS`: the 4 section headings; the hero lines `hero.od_known`, `hero.od_ended`, `hero.od_unknown` and `hero.od_worked_out`; `pay.hold`; the `covered.*` and `addon.*` lines; the `not.*` lines; and `compares.rule`, `compares.rule_also`, `compares.current_lowest`, `compares.lowest_only`, `compares.claims`, `compares.garages`, `compares.figure`, `compares.factors`, `compares.cis_one`, `compares.cis_head`, `compares.cis_row`, `compares.cis_row_placeholder` and `compares.end`. Also `app/channel/templates.py` `HANDOFF_CALL_LINE` ("To talk now, call our 1600 number: 1600-000-0000. (Demo: placeholder number.)") and the KB sentence in `app/data/kb/claims_paid_share.md` (English and Hinglish; **not flag-gated**).
- Config: `RENEWALS_TATA_FIT` (default off; on = `1/true/yes/on`, case and space insensitive; any other value is off with a warning). CIS links: `cards_tata.CIS_LINKS` (empty; the placeholder is `https://example.com/cis-placeholder`). Price-factor line: shown only if every insurer shown has a `price_factor_source` in `insurer_panel.json` (none has one today).
- Known gap to record until finding 1 is fixed: with `RENEWALS_TATA_FIT=on`, the assistant can still quote a sample claims-paid figure, labelled "(sample figure)".
