# Golden set: labelled synthetic conversations (RR-87 / C-02)

About 68 whole conversations and about 140 owner turns, for judging a prompt or model change (caching, routing, a model swap)
against something fixed. The cases are plain data in `tests/golden/*.json`. They are JSON, not YAML, because PyYAML is not in
`requirements*.txt` and a data file did not justify a new dependency. Everything is synthetic: the partner is "Demo Motors
Insurance Broking", the owners are the demo cast (Rohan Mehta, Ananya Deshpande, ...) or invented names (`persona`).

## How a case runs

`tests/test_golden_set.py` runs every case through the HTTP API (the same calls the phone and the console make), each on a freshly
reset temporary database seeded from the demo feed (`POST /api/demo/reset`: 12 named owners and 48 background renewals), with the
clock held at the conftest time. With no key the app answers with the **simulated assistant**, which is what the suite uses.
The loader and the runner are `loader.py` and `runner.py` here; a later run against the real model can call
`runner.run_case(driver, case, simulated=False)`, which also checks the `model_only` labels.

## A case

```json
{
  "id": "which-one-single-cashless",
  "title": "one line saying what the case proves",
  "owner": "Ananya Deshpande",
  "persona": "Meenal Joshi",
  "tags": ["which_one"],
  "demo_steps": ["3:00"],
  "turns": [ ... ]
}
```

* `owner`: one of the demo cast (see `loader.ALLOWED_OWNERS`); it chooses the seed (the car, the policy, the prices, the dealer).
* `persona` (optional): an invented name laid over that seed, so the set has more than the twelve cast names. Prices and the
  record stay the seed's.
* `tags`: topics. `loader.REQUIRED_TOPICS` lists the ones the ticket requires; the test fails if one has no case.
* `demo_steps`: the beats of `docs/demo-script.md` (its time column, for example `"7:30"`) the case belongs to. The test checks
  that every beat has at least one case and that no case names a beat the script does not have. Some beats are console-only
  (the book at 0:45, the funnel at 9:15, the integration tab at 10:00, the close at 10:45): those are tied to the conversation
  that feeds what the beat shows.

### Turns

A turn is either an owner turn or an action:

* `{"owner": {"text": "..."}, "labels": {...}}` types a message.
* `{"owner": {"tap": "see_options", "title": "View policy details"}, "labels": {...}}` taps. `{"tap": "choose", "insurer": "SBI_GENERAL"}`
  taps the Choose row of that insurer on the latest price card.
* `{"action": "remind"}` (console Send reminder), `{"action": "advance", "seconds": 40}` (move the clock), `{"action": "pay"}`
  (press Pay on the latest payment link), `{"action": "operator_reply", "text": "..."}`, `{"action": "takeover"}`, `{"action": "release"}`.

An action turn may carry `expect` (`must_mention`, `forbidden_phrases`, `state_after`), checked against what the action produced: the
reminder text at 1:30, the receipt and the policy message at 6:30. Actions take no `labels`.

`persona` names are a first name plus a placeholder surname from `loader.INVENTED_SURNAMES` (Sample, Demo, Stub, ...), so none can be a real person's name.

### Labels (per owner turn)

| Label | Meaning |
|---|---|
| `must_handoff` / `must_not_handoff` | A person was / was not brought in by this turn (the conversation is with the operator afterwards). |
| `must_show_options` | The reply carries the price card with Choose rows. |
| `must_mention` | Every string appears in the reply (case-insensitive), for example all cashless insurers of the dealer. |
| `language` | `en` or `hinglish`: the language of the assistant's own reply (the product's language check). A turn whose replies are all fixed cards or templates has nothing to check, and the label then fails; do not put it there. |
| `allowed_figures` | Every rupee amount in the reply is one of these, written as on screen (`₹14,948`). `"@seed"` means: an amount passes if the product grounds it against the tool results of the case's seed, decided with `grounding.verify` on a ledger of the read tools run on that seed (the renewal, the quotes for every cover type, for today's add-ons, without add-ons and without each add-on, the comparison, the price change, the status). So differences of two quotes, of one breakdown line for two insurers, sums of two lines and the insured value against last year all pass, as they do in the product. Extra strings may be listed next to it. An empty list means no amount at all. The product's own figure and wording check also runs on every assistant reply (unsupported figures and banned wording fail; the field-by-field comparison needs the draft's references, which the product checks before it renders). |
| `forbidden_phrases` | None of these (case-insensitive) may appear in the reply. |
| `max_chars` | The replies of the turn total at most this many characters. |
| `no_reply` | The owner gets no message at all (a person holds the conversation). |
| `state_after` | The renewal state after the turn. |
| `consent_after` | `opted_in` or `opted_out` after the turn. |
| `rules_only_ok` | Required, true or false: a reply from fixed rules and templates, with no model call, would be acceptable here (for C-08). Not checked by the run; counted. |
| `model_only` | Names of labels on this turn that only the real model can meet. The simulated run skips them and counts them. A test runs every such turn without skipping and fails if the simulated assistant meets the label, so a mark can only stay where it is needed. Say why in the case title when the reason is a product-rule gap. |

A turn needs `rules_only_ok` and at least one more label. A label states what the **product rules** (PRD 4.8 and the demo script)
require, not what the simulated assistant happens to do; if the simulation falls short, mark that label `model_only`.

## Adding a case

1. Pick the seed (`owner`) and, if you want, a `persona`. Check `app/data/v2_renewals_due.json` for what the seed holds.
2. Write the turns and labels from the PRD, not from a run.
3. Run `env -u ANTHROPIC_API_KEY .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_golden_set.py`.
4. If a label fails on the simulated assistant: if the rule is real and the simulation is wrong, mark that label `model_only` and
   tell the owner of `app/ai/simulated.py`; if the label was wrong, fix the label.
5. Keep it synthetic: no real names, numbers, e-mail addresses or car makers' customers; no Halley Desk price or fee. `tests/test_hygiene.py`
   scans this folder like the rest of the repository.

## Known simulated-assistant gaps (to become tickets)

These product rules are in the set, with the label the simulated assistant cannot meet marked `model_only` and the reason in the
case title, so a run against the real model still checks them (`offscript_gaps.json`):

1. **A claim the record does not show** (`claim-not-in-the-record-needs-a-person`). "I made another claim last month, please update
   my bonus" on a seed that already has a March claim is answered from the old record instead of being handed to a person.
2. **A question about the insured value** (`policy-change-question-insured-value`). "what if I change the insured value?" is handed
   to a person by the simulated assistant, but a policy-change *question* must be answered; only a request goes to a person.
