# Eval: deterministic checks over the golden set (RR-88 / C-03)

One pass/fail suite that makes cost and prompt changes provable. It runs every conversation of the golden set
(`tests/golden/*.json`, RR-87) through the real engine and checks each owner turn with plain code: no model judges anything.
`scripts/llm_smoke.py` keeps its own live gate and is not changed; this suite imports its functions.

## Run it

```
python scripts/eval_run.py                          # simulated assistant, no key, the whole set (about 30 seconds)
python scripts/eval_run.py --cases stop-then-start  # chosen conversations
python scripts/eval_run.py --mode model             # the real model: needs ANTHROPIC_API_KEY, runs a sample of 10 typed turns
python scripts/eval_run.py --mode model --max-turns 6
```

* **Simulated mode** (the default) needs no key and makes no model call. It starts no server (the app is called in-process), so it
  uses no port, and its database is a temporary file outside the repository. It reports no tokens and no cost, and says so.
* **Model mode** needs the key in `ANTHROPIC_API_KEY` (the SDK reads it; the script never prints, stores or logs it) and
  stops with exit code 2 before anything runs when it is missing or `RENEWALS_LLM` is `simulated`. Each typed turn costs real money,
  so it runs a tiny sample by default: the first 10 typed turns of the set, in file order. Set `RENEWALS_LLM_MODEL` and
  `RENEWALS_LLM_EFFORT` to try another model or effort.
* A conversation whose tap has no Choose row to press is reported as a `tap` failure, not a crash.
* Exit code: 0 all checks passed; 1 a check failed; 2 the run could not start.
* The clock is held at 25 Nov 2026 10:00 India time, like the test suite, so the seed's dates are the ones the golden labels expect.

## What it writes

`docs/eval/<date>-<sha>.json` and `.md` (a model run adds `-model` to the name; `--out-dir` writes elsewhere). The JSON holds one record per
owner turn (who answered, seconds, tokens, cost, failed checks) and the figures below; the Markdown is the same for a reader. Neither
holds a reply: only case ids, turn numbers, check names and short descriptions, because `docs/` is scanned by the hygiene test.

| Line | Meaning |
|---|---|
| tokens | input (not cached), output, cache read, cache written, summed over the turns that reached the model |
| cache-read share | cache read / (input + cache read + cache written) |
| $ per turn, per conversation | the logged token counts at the list-price assumptions of `tests/eval/pricing.py` (`cost_usd`) |
| p50 / p90 / max latency | seconds of the whole turn as the owner sees it; nearest-rank, like `llm_smoke` |

The price table is the only place a price stands. **Every price in `tests/eval/pricing.py` is a list-price assumption dated 2026-11-03, verify before quoting.** The cache write price (1.25 x the input price, the five-minute cache) is *assumed* for every
model, and so is the cache read price (0.1 x input) of Haiku 5.5; `ASSUMED` in that file lists them, and the report names them beside
every cost. A model that is not in the table gets no cost rather than a guess. The table holds list prices of the model makers only,
never a price of Halley Desk.

Generated reports (`docs/eval/<date>-<sha>.*`) are not for committing: the script writes them and says so. Commit only this README.

## The checks (`tests/eval/checks.py`)

A check is a pure function of what one turn did. "Not applicable" is counted apart from "passed".

| Check | Must hold | Reuses |
|---|---|---|
| `grounding` | every figure of an assistant reply is in a tool result of the conversation; no banned wording, no field name; in model mode also that each figure and claim says what its tool said (`misused`) | `grounding.verify` with `build_ledger` (the figure ledger) |
| `r1` | after an assistant turn nothing changed in the database that rule R-1 allows | `llm_smoke.snapshot` and `r1_violations`, called, not copied |
| `handoff` | `must_handoff` / `must_not_handoff` met; "I've asked a person" only when one was; a handoff is always told to the owner; a passed-on `request_person` means the conversation went to a person | `agent.says_person_asked` |
| `opt_out` | STOP and START are read by the product's own `consent.is_opt_out` / `consent.is_opt_in` ("stop please" opts out, "START?" is no START); other text changes consent only when the case says so; an owner who is opted out after the turn (the STOP turn itself included, not only the turns after it) gets only the fixed notice, the confirmation the engine sends (`answered_by` system, a text, category session, no template): no assistant answer, no card, button or link, no template or marketing message, no web address (with or without `https://`), no amount of money; a reminder tried on an opted-out owner is refused and sends nothing | `app.engine.consent`, and the console's reminder gate, probed after every opted-out turn |
| `language` | the reply is in the labelled language; a language label on a turn that only a fixed card answered fails (drop the label) | `grounding.language_problem` |
| `length` | the replies of the turn total at most `max_chars` | |
| `options_wording` | wording that points at the card below the reply ("just below", "right below", "directly below", "see below", "listed below", "shown below", and the product's `CARD_BELOW`: a card or list near "below", also Hinglish "neeche") only when the price card is sent in the same turn. A comparison such as "₹560 below the dealer's quote" is not a pointer, and a **bare "below" is not caught** ("The prices are below.", "Below are your three quotes.", "I've listed them below."): that matches the product's `CARD_BELOW`, which wants a card or list near the word | `agent.CARD_BELOW` |
| `forbidden_phrases` | none of the labelled phrases is in the reply (case, white space, hyphens and hidden characters are squashed first: "last  chance", "last - chance" and a zero-width space are all "last chance"; it is still a plain substring match, like the golden runner's, so "the last chancellor" also matches "last chance") | |
| `hygiene` | no retired name (listed by digest only, never printed), no e-mail address or phone number outside the synthetic shapes (a mobile written with spaces, hyphens, full stops, brackets, a leading 0 or 91 counts), no key, no titled person ("Mr. X", "dr. x", "MS Priya", "Mister X") the conversation does not hold | the digests of `tests/hygiene_hashes.json` through `llm_smoke` |
| `labels` | `must_show_options`, `must_mention`, `allowed_figures` (`@seed` is decided with `grounding.verify` on the seed's tool ledger, as the golden runner does), `state_after`, `no_reply` | `tests/golden/runner.check_turn`, `Driver.seed_ledger` |
| `expect` | what an action turn (a reminder, a receipt) must have produced: `must_mention`, `forbidden_phrases`, `state_after`; counted per action turn that has one | `tests/golden/runner._expect_failures` |

Labels a turn lists as `model_only` are skipped in simulated mode and counted (the golden set's own rule); a model run checks them.

### Grounding: the rule follows who wrote the reply

A reply the simulated assistant wrote is rendered text: the `{{...}}` references of its draft are filled in before it is stored, and the
comparison of a figure with the field it was asked for (`misused`) needs those references. So it gets the golden runner's rule:
unsupported figures and banned wording fail. This holds in any mode, including a model run where the simulated assistant answers as
the fallback. A reply the model wrote gets the whole of `verify`, as `scripts/llm_smoke.py` applies it to the stored reply. The model
may also write references, and what is stored and checked is the filled-in text, so this is the same rule as the live gate, not a
looser one. Known gap, for a separate ticket and not this one: `grounding.verify` can mark a correct plain sentence (for example
"That is ₹560 more than the lowest premium") as `misused`, so a model draft written that way could be rejected by the product and by
this check alike. `tests/test_eval_checks.py` pins both rules.

### One narrow allowance in `r1`

`llm_smoke` starts every conversation at the price card, so it never sees what the engine does when the owner's *first* message
arrives: it moves the state to `engaged`, audits `owner_replied` and pushes a `replied` status. On a turn that starts from `due`
or `reminded`, exactly those four lines are not counted against the assistant. Every other line still fails the turn, on every
turn, and `llm_smoke`'s own check is untouched. `tests/test_eval_checks.py` pins both halves.

### Limits to know

* **Hygiene limit:** "no real people" is a titled-name rule ("Mr. X" or "dr. x" must be a name the conversation holds) plus the contact-detail
  patterns and key shapes. A made-up or real person named *without* a title is not caught. This is accepted for now.
* Only replies the assistant wrote (`answered_by` simulated or model) are held to the ledger. Fixed cards carry their own figures
  from the quote rules.
* The reminder probe after an opted-out turn adds a refused-send audit row to that conversation. It sends nothing, and it lands in
  the run's temporary database (a file outside the repository, deleted at the end), so nothing real is touched.
* Latency in a simulated run is the engine's own time, a few milliseconds. It says nothing about the model.

## Tests

* `tests/test_eval_checks.py`: one negative test per check, from `tests/eval/fixtures/broken_drafts.json` (a deliberately broken
  reply that the check must fail), one good reply that every check passes, and R-1 on a real database.
* `tests/test_eval_report.py`: cost, cache share, percentiles, the Markdown.
* `tests/test_eval_run.py`: the whole golden set green in simulated mode, a planted wrong label failing, the script as a process,
  model mode refusing to start without a key, and the path from token counts to cost with a stand-in assistant.

## Adding a check

Write `check_x(rec) -> list[str]` in `tests/eval/checks.py`, add it to `CHECKS` (and to `applies`), add a broken reply for it to
`broken_drafts.json`, and keep its messages free of reply text.
