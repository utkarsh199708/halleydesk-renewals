# VAPT plan

**Status: DRAFT. Planned; no test has been run yet.**

## What

A vulnerability assessment and penetration test (VAPT) by a **CERT-In-empanelled** firm, **every 6 months**, and also
after any major change (for example connecting the live messaging channel or a real payment provider). The firm is
`[FIRM NAME]`, to be chosen; check its empanelment on CERT-In's current published list at the time of engagement.

## Scope

| Area | What is tested | Where it lives |
|---|---|---|
| Web app and console | Access-code gate, session cookie, login rate limit, security headers, content security policy | `app/security.py`, `app/api/auth.py` |
| Signed links | Pay links and policy document links: tampering, expiry, replay | `app/security.py`, `app/api/pay.py`, `app/api/policy.py` |
| Payment events | Signature and timestamp check on payment provider events | `app/payments/provider.py`, `app/security.py` |
| Partner integration | The partner feed adapter and the console's Integration tab | `app/v2/`, `app/api/integration.py` |
| AI path | Prompt injection from owner messages; whether the assistant can be made to state wrong figures or insurers | `app/ai/` |
| Messaging webhook | Signature check, repeat delivery (when built) | Planned, `docs/whatsapp-go-live.md` |
| Hosting | Network exposure, secrets handling, container | `Dockerfile`; host TBD |

Out of scope unless agreed: the providers' own platforms (Meta, the AI provider, the host).

## Schedule

| Round | When | Status |
|---|---|---|
| 1 | Before live owner data is used in the pilot (target) | Planned |
| 2 | 6 months after round 1 (target) | Planned |
| Then | Every 6 months, and after major changes | Planned |

## Rules of engagement

- Test against a staging copy with synthetic data only (the seeded cast, partner "Demo Motors Insurance Broking").
- The broker is told the test window in advance.
- Findings are graded by the firm. Target fix times: critical [NUMBER] days, high [NUMBER] days, medium next release.
- A retest confirms fixes. The broker receives the summary report and remediation status under confidentiality
  (DPA clause 7.1).
