# Security pack (RR-77)

**Status: DRAFT.** Nothing in this folder is legal advice, a certification or a contract. Every legal text is a template for
legal review. Every date is a target, not a commitment. Where the code does not do something today, the documents say
**Planned** or **TBD**.

This pack answers the questions a broker's security and compliance team asks before a pilot.

| File | What it is |
|---|---|
| [dpa-template.md](dpa-template.md) | Data processing agreement template, with placeholders for both parties. Draft for legal review. |
| [sub-processors.md](sub-processors.md) | Who else touches personal data: hosting (TBD), the messaging channel (Meta), the AI model provider. |
| [data-flow.md](data-flow.md) | Mermaid diagram: owner message -> channel -> engine -> AI -> audit, with what data crosses each line. |
| [incident-response.md](incident-response.md) | Incident process, with notice to the broker within 1-2 hours of confirming an incident. |
| [vapt-plan.md](vapt-plan.md) | Vulnerability assessment and penetration testing by a CERT-In-empanelled firm every 6 months. |
| [iso27001-plan.md](iso27001-plan.md) | Path to ISO/IEC 27001, with target dates only. |
| [vendor-questionnaire.md](vendor-questionnaire.md) | Answer sheet for a vendor security questionnaire: what is in the code today, citing files; the rest is Planned. |
| [open-decisions.md](open-decisions.md) | Founder-only decisions that this pack depends on and that are not yet made. |

## Ground rules for this folder

- Say only what is true of the code today, and cite the file. Everything else is **Planned** or **TBD**.
- No firm names (testing labs, auditors, certification bodies, law firms). Use `[FIRM NAME]`.
- No prices, fees or commercial terms of any kind.
- No real people or customer data. Examples use the synthetic cast (for instance Rohan Mehta) and the partner
  "Demo Motors Insurance Broking".
- `tests/test_security_pack_docs.py` checks these rules.
