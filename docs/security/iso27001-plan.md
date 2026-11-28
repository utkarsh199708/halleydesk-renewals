# ISO/IEC 27001 plan

**Status: DRAFT.** This is a plan, not a commitment. No certification is held today. Every date below is a target, not
a commitment, and counts from a start date (M0) that is itself TBD. No calendar date is committed anywhere: the plan
names no month or year, only offsets from M0. The certification body is `[CERTIFICATION BODY]`, to be chosen; it must
be accredited.

## Scope (proposed)

The renewal assistant service: the app in this repository, its hosting (OPEN DECISION 2), the people who build and run
it, and its sub-processors as suppliers.

## Phases

| Phase | Work | Target |
|---|---|---|
| 0. Start | Name an owner for the security programme; agree scope; set M0 | M0 = TBD |
| 1. Gap assessment | Compare what exists (see `vendor-questionnaire.md`) with the standard's requirements and Annex A controls | target M0 + 1 month |
| 2. Risk assessment | Asset list, risk register, risk treatment plan, Statement of Applicability | target M0 + 2 months |
| 3. Policies | Information security policy, access control, supplier security, incident management (`incident-response.md`), secure development, backup, logging | target M0 + 3 months |
| 4. Operate controls | Run the controls and keep evidence; first VAPT round (`vapt-plan.md`) | target M0 + 3 to M0 + 6 months |
| 5. Internal audit and management review | Independent internal audit; management review of results | target M0 + 6 months |
| 6. Stage 1 audit | Certification body reviews documents and readiness | target M0 + 7 months |
| 7. Stage 2 audit | Certification body tests controls in operation | target M0 + 9 months |
| 8. Surveillance | Yearly surveillance audits; recertification every 3 years | target, after certification |

## Dependencies

- OPEN DECISION 2 (hosting) fixes much of the scope and the physical and infrastructure controls.
- OPEN DECISION 1 (AI residency) affects supplier controls and cross-border transfer controls.
- Staff and budget for the programme: TBD.

## Starting point from the code

Some technical controls already exist and will be evidence for phase 1; they are listed with their files in
`vendor-questionnaire.md`. Organisational controls (policies, training, supplier reviews, HR) do not exist yet.
