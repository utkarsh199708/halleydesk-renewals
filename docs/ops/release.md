# Release process

Status: **proposal, to agree with the customer.** How a change goes from a merged pull request to the broker's owners,
in stages, and how it comes back if something is wrong. Tools and hosts are placeholders; the one hosting guide in the
repository is [../deploy-cloud-run.md](../deploy-cloud-run.md).

## Principles

- Every release can be rolled back in minutes, by one person, without a code change.
- A release never changes the database in a way the previous version cannot read. A change that needs it is split in two
  releases: first add (both versions work), then use.
- Rules in the product (the figure check, the opt-out gate, the payment amount check, the reminder cap) are not loosened
  to get a release out.
- Simulated parts stay labelled as simulated. `/healthz` and the console header say what is real.

## Staged release

| Stage | Where | Who sees it | Gate to move on |
| --- | --- | --- | --- |
| 0. Checks | A clean checkout of the release commit | Nobody | Full no-key test suite green; simulated demo check 15/15; [Checklist](#checklist) part A done |
| 1. Staging | Staging service ("[STAGING HOST]", placeholder) with synthetic data only | Our team | `/healthz` is `ok` with no `problems`; smoke run of the console and phone pages; 30 minutes with no alert |
| 2. Pilot, small | Production, new version takes a small share of traffic ([PERCENT A], placeholder) or one dealer first | A few owners | One business hour with no page and fallback, refusal and push-failure rates no worse than the last release |
| 3. Pilot, all | Production, all traffic | All pilot owners | One business day with no S1 or S2; broker told the release is complete |

Releases go out on business days, not in the last two hours of the day and not on the day before a holiday, so that the
people who can decide are around.

### Stage 0 commands

Run from a clean checkout with no AI key in the environment. The test server binds 127.0.0.1 on a port in 4600-4699 with
a throwaway database outside the repository and a throwaway access code.

```bash
env -u ANTHROPIC_API_KEY .venv/bin/python -m pytest -q -p no:cacheprovider
env -u ANTHROPIC_API_KEY RENEWALS_LLM=simulated RENEWALS_PORT=4601 RENEWALS_DB_PATH=$(mktemp -d)/renewals.db RENEWALS_ACCESS_CODE=throwaway-code .venv/bin/python run.py &
curl -s http://127.0.0.1:4601/healthz
RENEWALS_ACCESS_CODE=throwaway-code .venv/bin/python scripts/demo_check.py http://127.0.0.1:4601
```

Always give `scripts/demo_check.py` the URL. Stop the test server when done.

The model-mode check (`scripts/llm_smoke.py`) needs a real key and is run by a separate gate, not on a developer machine
in this process; see [../llm-smoke.md](../llm-smoke.md).

## Rollback

**When:** any page in the first hour after a stage moves on; `/healthz` not `ok` or showing `problems`; a rate that the
release made worse (fallbacks, channel refusals, v2.0 push failures); or the broker asks.

**Who decides:** the on-call Primary may roll back without asking anyone. Rolling forward with a fix instead needs the
Incident lead's yes.

**How:**

1. Send all traffic back to the previous version (the hosting tool's traffic split; on the hosting in
   [../deploy-cloud-run.md](../deploy-cloud-run.md), that is routing all traffic to the previous revision).
2. Check `/healthz` on the old version: `status` is `ok`, no `problems`, the six modes as expected.
3. Check the console header shows the expected assistant status.
4. Tell the broker through the support channel if owners could have noticed.
5. Leave the bad version deployed but with no traffic, for diagnosis. Do not delete it until the review is done.

**Data:** the audit trail is append-only and is never rolled back. Rows written by the bad version stay; they are the
record of what happened. If the bad version wrote wrong data (for example a wrong state on a renewal), fixing it is a
decision for the Incident lead with the broker operations contact, done through the product's own actions where they
exist, and written in the incident note. There is no tool to edit or delete audit rows, and none is added.

**Configuration-only rollback:** some trouble is fixed by a setting, not a version:

- The assistant: set `RENEWALS_LLM` to `simulated` to stop calling the model (see
  [runbooks/model-outage.md](runbooks/model-outage.md)).
- Reminder wording: `RENEWALS_REMINDER_STYLE` back to `utility`.
- Quiet hours: `RENEWALS_QUIET_HOURS`.

A setting change is a release too: it goes through the checklist part B and is written in the release log.

## Checklist

### A. Before stage 1

- [ ] The pull request is merged after review and the independent gate.
- [ ] Full no-key test suite green on the release commit (including `tests/test_hygiene.py`, untouched).
- [ ] Simulated demo check 15/15 against a local test server on a port in 4600-4699.
- [ ] Model-mode check run by the separate gate, if the release touches the assistant.
- [ ] No database change the previous version cannot read.
- [ ] Release notes written: what changes for owners, for the broker's operators, and for us.
- [ ] Rollback target noted (the version now in production).
- [ ] No secrets in the release; secrets come from the host's secret store (see [../deploy-cloud-run.md](../deploy-cloud-run.md)).

### B. Moving between stages

- [ ] `/healthz` is `ok`, no `problems`, six modes as expected.
- [ ] Console header assistant status as expected.
- [ ] No page since the last stage; rates no worse than the last release.
- [ ] On-call Primary knows a release is in progress.

### C. After stage 3

- [ ] Broker told the release is complete, with the release notes.
- [ ] Release log updated: version, time of each stage, who moved it, any rollback.
- [ ] Previous version kept available for one week (proposed) as the rollback target.

## Release log (template)

| Version | Stage 0 | Stage 1 | Stage 2 | Stage 3 | Rolled back? | By |
| --- | --- | --- | --- | --- | --- | --- |
| [VERSION] | [time] | [time] | [time] | [time] | no / yes, [time], [why] | [NAME A] |
