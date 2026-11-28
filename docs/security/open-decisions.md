# Open decisions

These are founder-only decisions. This pack does not make them. Each one changes text elsewhere in the pack, which is
marked TBD until the decision is recorded.

## OPEN DECISION 1: AI model residency

- **Question.** Where is the AI model run for the pilot, and may owner messages leave India for it?
- **Today in the code.** The assistant calls the Anthropic Messages API through the `anthropic` client
  (`app/ai/agent.py`, `requirements.txt`). With no key set it runs the simulated assistant and sends nothing out.
- **Options to weigh (not ranked).** The provider's own API; the same model through a cloud provider's region in or
  near India, if offered; no AI on live data during the pilot (simulated assistant only).
- **What it changes.** The AI row in [sub-processors.md](sub-processors.md), the cross-border clause in
  [dpa-template.md](dpa-template.md), and the AI answers in [vendor-questionnaire.md](vendor-questionnaire.md).
- **Status.** Open.

## OPEN DECISION 2: Hosting

- **Question.** Which hosting provider and region hold the pilot database and run the app?
- **Today in the code.** One container (`Dockerfile`) with a SQLite file. `docs/deploy-cloud-run.md` describes a demo
  deployment; it is a how-to for the demo, not a decision for the pilot.
- **What it changes.** The hosting row in [sub-processors.md](sub-processors.md), backups, encryption at rest, and the
  scope of the [ISO 27001 plan](iso27001-plan.md).
- **Status.** Open.

## OPEN DECISION 3: Data retention periods

- **Question.** How long are conversations, quotes and the audit trail kept after a renewal closes?
- **Today in the code.** No automatic deletion exists. The audit trail is append-only by design (`app/audit.py`).
- **What it changes.** The retention clause in the DPA and the retention answer in the questionnaire.
- **Status.** Open; needs legal input on what the broker must keep.

## OPEN DECISION 4: Who runs the incident on-call

- **Question.** Who is the named incident lead and deputy, and how is the broker reached out of hours?
- **What it changes.** [incident-response.md](incident-response.md) contacts table.
- **Status.** Open.
