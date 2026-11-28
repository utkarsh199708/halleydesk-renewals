# Incident response process

**Status: DRAFT.** Roles are placeholders until OPEN DECISION 4 is made. Legal notification duties (to owners or to a
regulator) belong to the broker and must be confirmed by counsel; this process only makes sure the broker hears first
and fast.

## Commitment to the broker

The processor notifies the broker's named security contact **within 1-2 hours** of confirming a security incident that
affects, or may affect, the broker's data or service. "Confirming" means the incident lead has decided it is a real
incident, not a false alarm. If confirming takes longer than an hour, the broker gets an early "we are investigating"
message anyway.

## Severity

| Level | Example | Broker notice |
|---|---|---|
| S1 | Personal data exposed or taken; access-code or signing secret leaked; unknown party in the console | Within 1-2 hours of confirming, by phone and in writing |
| S2 | Service down or messages not sending; a check bypassed without data exposure | Within 1-2 hours of confirming, in writing |
| S3 | A weakness found with no sign of use | In the next scheduled security update, and within [NUMBER] working days |

## Steps

1. **Detect.** From monitoring (Planned), a staff report, the broker, an owner, a provider notice, or a tester.
2. **Log.** Open an incident record: time found, who found it, what is known. Times are kept in IST.
3. **Confirm and grade.** The incident lead decides real or not, and the level. Start the 1-2 hour clock.
4. **Contain.** Examples: rotate `RENEWALS_SECRET` (this voids every pay and document link and ends every console
   session, because the access cookie is signed with a key derived from it, `app/security.py`; when the variable is
   unset the secret is the file `<var_dir>/secret`, so rotating means replacing that file); change
   `RENEWALS_ACCESS_CODE` (this ends every console session, `app/security.py`); revoke the AI key or channel token;
   take the service offline.
5. **Notify the broker** (template below), within 1-2 hours of step 3.
6. **Preserve evidence.** Copy the database file and logs before changing them. The audit trail cannot be edited by the
   app (`app/audit.py`).
7. **Fix and recover.** Fix the cause, test, restore service, tell the broker.
8. **Review.** Within [NUMBER] working days, a written review to the broker: cause, impact, timeline, fixes, follow-ups.

## Broker notice template

```
Subject: [S1/S2] Security incident: [short title]

Confirmed at: [DATE TIME IST]
What happened: [plain description]
Data and owners affected: [categories, approximate count, or "not yet known"]
What we have done: [containment steps]
What you may need to do: [e.g. decide on owner notice; nothing yet]
Next update by: [DATE TIME IST]
Contact: [INCIDENT LEAD NAME, role, phone]
```

## Contacts

| Role | Name | How to reach |
|---|---|---|
| Incident lead | [TBD: OPEN DECISION 4] | [TBD] |
| Deputy | [TBD] | [TBD] |
| Broker security contact | [BROKER CONTACT] | [TBD] |

## Practice

A table-top exercise with the broker before the pilot and then [every 6 months / TBD], using a synthetic scenario (for
example: the signing secret for "Demo Motors Insurance Broking" is found in a public place).
