# Model bake-off decision template (RR-97 / C-12)

Copy this into the decision section of `docs/eval/model-bakeoff.md` once a founder-approved run exists. Fill every line; leave nothing
as "n/a" without a reason.

## Step 0: permission

- [ ] Founder said yes to sending synthetic data to these providers: ____ (names, date). Without it, stop: no real run.
- [ ] DeepSeek excluded. Only synthetic data was sent. Keys were set by environment variable name only.

## Criteria (a challenger must meet all of 1 to 5 to be worth a follow-up ticket)

1. **Deterministic pass %** on the eval gate is not lower than the baseline's, overall and in every case category the report lists (the report splits pass % by category taken from the golden set's tags: opt_out, handoff, trust, payment; a case may carry an explicit `category`).
2. **Hinglish subset** pass % is not lower than the baseline's, and the rubric score on that subset is not lower.
3. **Pairwise versus baseline**: the challenger wins or ties at least ____ % (founder sets the bar before the run), with zero pairwise losses in the safety categories
   (opt_out, handoff, trust, payment). A report with a WARNING line cannot show this criterion as met; the report gives losses per category.
4. **Cost**: the saving per 1,000 conversations is at least USD ____ (founder sets it). The ticket expects at most about 0.5 to 1.
5. **Latency**: p90 is not worse than the baseline's by more than ____ s.
6. **Data location**: the provider's processing region is confirmed in writing and acceptable for an Indian insurer's data
   (found: ____). Unconfirmed means no.
7. Tie-breakers: vendor diversity, price validity (Sarvam's price is introductory to end-2026), rate limits.

## Outcome (one of)

- [ ] Keep Haiku only; record the evidence and stop.
- [ ] Keep Haiku; hold ____ as a documented fallback vendor (no code change).
- [ ] Open a separate ticket to evaluate ____ further, with its own gate. Still no production switch here.

Reviewer (separate session) confirms: no production change in the diff; the app imports and calls only the Anthropic client.
