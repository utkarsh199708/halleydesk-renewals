# Vendor security questionnaire: answer sheet

**Status: DRAFT.** Each answer says only what is true of the code in this repository today and cites the file.
Anything not in the code is **Planned** or **TBD**, and is not a promise until it is marked done. "In place" means the
code does it; it does not mean an independent party has tested it (see `vapt-plan.md`).

Answer values: **In place**, **Partly in place**, **Planned**, **TBD**.

## Access and authentication

| # | Question | Answer | Detail and evidence |
|---|---|---|---|
| Q01 | Is the broker console protected by authentication? | In place | When an access code is set, every page except health, login, the pay page and signed document links needs the access code; with no code set (a run on this machine only) the gate is off (`app/security.py`, `AccessGateMiddleware`, `is_open_path`) |
| Q02 | Will the app start reachable from other machines without authentication? | In place | It refuses to start when bound to a non-local address with no access code (`app/config.py`) |
| Q03 | Are failed logins limited? | In place | Logins are refused once 10 wrong codes stand in a rolling 60-second window, across all visitors; as the old failures age out of the window, logins are allowed again (`app/security.py`, `login_allowed`) |
| Q04 | Are session cookies protected? | In place | HttpOnly, SameSite=Lax, Secure when served over HTTPS; a changed access code ends old sessions (`app/api/auth.py`, `app/security.py`) |
| Q05 | Individual user accounts, roles and multi-factor authentication? | Planned | Today there is one shared access code; no per-user accounts or MFA |
| Q06 | Single sign-on with the broker's identity provider? | Planned | Not built |

## Application security

| # | Question | Answer | Detail and evidence |
|---|---|---|---|
| Q07 | Are links sent to owners tamper-proof and time-limited? | In place | HMAC-SHA256 signed tokens with an expiry, compared in constant time; tokens hold ids, not personal details (`app/security.py`, `sign_token`, `verify_token`; used in `app/api/pay.py`, `app/api/policy.py`) |
| Q08 | Are inbound provider events authenticated? | Partly in place | Payment events are HMAC-signed and timestamp-checked (`app/payments/provider.py`), against a simulated provider. The messaging webhook signature check is Planned (`docs/whatsapp-go-live.md`) |
| Q09 | Are security headers set? | In place | nosniff, no-referrer, SAMEORIGIN framing, no-store caching, and a content security policy with hashed inline scripts on every page (`app/security.py`, `SecurityHeadersMiddleware`) |
| Q10 | Is request size limited? | In place | Bodies over 64 KB are refused; the one exception is the console's outcome-feed import, a CSV file of up to 5 MB, whose sign-in check runs before its body is read (`app/security.py`, `BodyLimitMiddleware`) |
| Q11 | Are dependencies pinned? | In place | Exact versions (`requirements.txt`). Automated vulnerability scanning of dependencies is Planned |
| Q12 | Does the container run as a non-root user? | In place | User renewals, uid 10001 (`Dockerfile`) |
| Q13 | Independent penetration testing? | Planned | CERT-In-empanelled firm every 6 months (`vapt-plan.md`); none run yet |
| Q14 | Is there automated testing of security checks? | In place | Test suite under `tests/`, including the product rules through the HTTP API (`tests/test_enforcement.py`), consent (`tests/test_consent.py`) and repository hygiene (`tests/test_hygiene.py`) |

## Secrets

| # | Question | Answer | Detail and evidence |
|---|---|---|---|
| Q15 | How are secrets stored? | In place | Read from environment variables; the signing secret falls back to a file created with owner-only permissions; settings never hold the AI key itself (`app/config.py`, `app/security.py`) |
| Q16 | Are secrets kept out of logs and source control? | In place | The security module never logs or returns the secret, access code or a token (`app/security.py`); a test scans the repository for key-shaped strings (`tests/test_hygiene.py`) |
| Q17 | Secret rotation? | Partly in place | Changing RENEWALS_SECRET voids all links and ends every console session, because the access cookie is signed with a key derived from it; when RENEWALS_SECRET is unset the secret is the file var_dir/secret, so rotating means replacing that file. Changing RENEWALS_ACCESS_CODE ends all sessions (`app/security.py`). A scheduled rotation process is Planned |

## Data protection

| # | Question | Answer | Detail and evidence |
|---|---|---|---|
| Q18 | Is owner consent checked before contacting an owner? | In place | No reminder without a consent flag, date and source, and none after an opt-out (`app/engine/reminders.py`, `can_send`) |
| Q19 | Can owners opt out by message? | In place | STOP and similar instructions are recognised and stop messages (`app/engine/consent.py`, `opt_out_intent`) |
| Q20 | Is personal data minimised in messages? | Partly in place | Registration numbers are masked in reminder templates (`app/channel/templates.py`, `mask_registration`). They are not masked for the AI: its tool results carry the owner's first name and the full registration number, never the mobile number or email (`app/ai/tools.py`, `get_renewal`). A full review of what is sent to the AI provider is part of OPEN DECISION 1 |
| Q21 | Encryption in transit? | Partly in place | The AI client uses HTTPS (the anthropic client, `requirements.txt`); the app sets Secure cookies behind HTTPS (`app/api/auth.py`). TLS for the app itself is provided by hosting, TBD (OPEN DECISION 2) |
| Q22 | Encryption at rest? | TBD | The database is a SQLite file (`app/db.py`); encryption at rest depends on hosting (OPEN DECISION 2) |
| Q23 | Data residency? | TBD | OPEN DECISION 1 (AI) and OPEN DECISION 2 (hosting), `open-decisions.md` |
| Q24 | Retention and deletion? | TBD | No automatic deletion today; periods are OPEN DECISION 3 |
| Q25 | Backups? | Planned | Not built; depends on hosting |
| Q26 | Is the demo free of real personal data? | In place | Synthetic data only, checked by test (`app/data/`, `tests/test_hygiene.py`) |

## AI

The code today calls Anthropic's Messages API (`app/ai/agent.py`). Which AI provider the pilot uses, and where it runs,
is an OPEN founder decision (OPEN DECISION 1 in `open-decisions.md`), not decided by this sheet.

| # | Question | Answer | Detail and evidence |
|---|---|---|---|
| Q27 | Does the AI make decisions about the owner? | In place | No. Rules in the engine decide state, eligibility, quotes and figures; the AI writes reply text (`app/engine/`, `app/ai/`) |
| Q28 | Are AI replies checked before they are sent? | In place | Figures and insurer claims in a reply are checked against the engine's facts (`app/ai/figures.py`, `app/ai/binding.py`, `app/ai/grounding.py`) |
| Q29 | Can the service run with no AI provider? | In place | With no key it uses a simulated assistant and sends nothing out, labelled as simulated (`app/ai/simulated.py`, `app/config.py`) |
| Q30 | Does the AI provider train on our data? | TBD | To confirm against the provider's current commercial terms |

## Logging, audit and incidents

| # | Question | Answer | Detail and evidence |
|---|---|---|---|
| Q31 | Is there an audit trail? | In place | Append-only: only `record` and `list`, no update or delete (`app/audit.py`); every reminder, reply, choice, payment and issuance is recorded |
| Q32 | Is the audit trail tamper-evident at the database level? | Planned | The app cannot edit it, but anyone with access to the database file could; hash-chaining or off-host copies are Planned |
| Q33 | Security monitoring and alerting? | Planned | Not built |
| Q34 | Incident response and notice to the broker? | Planned | Process written (`incident-response.md`): notice within 1-2 hours of confirming. Not yet exercised |

## Organisation

| # | Question | Answer | Detail and evidence |
|---|---|---|---|
| Q35 | ISO/IEC 27001 or similar certification? | Planned | Not held. Plan with target dates only (`iso27001-plan.md`) |
| Q36 | Security policies, staff training, background checks? | Planned | Part of the ISO plan, phase 3 |
| Q37 | Sub-processor list? | In place | `docs/security/sub-processors.md`; hosting and payment provider TBD |
| Q38 | Data processing agreement? | Planned | Template drafted for legal review (`dpa-template.md`); not reviewed or signed |
