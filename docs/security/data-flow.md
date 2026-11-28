# Data flow

**Status: DRAFT.** The diagram shows the pilot design. Today the channel is simulated and the payment provider is
simulated; both are labelled so below.

## Owner message to audit

```mermaid
flowchart LR
    Owner["Owner (vehicle owner's phone)"]
    Channel["Channel<br/>pilot: WhatsApp Business Cloud API (Meta)<br/>today: simulated (app/channel/simulator.py)"]
    Engine["Engine<br/>rules decide: state, consent, quotes, figures<br/>(app/engine/)"]
    DB[("Database<br/>SQLite file (app/db.py)<br/>host: TBD")]
    AI["AI model provider<br/>writes reply text only<br/>(app/ai/agent.py)<br/>no key: simulated assistant"]
    Check["Checks on AI output<br/>figures and claims bound to engine facts<br/>(app/ai/)"]
    Audit[("Audit trail<br/>append-only<br/>(app/audit.py)")]
    Console["Broker console<br/>behind access code<br/>(app/security.py)"]
    Pay["Payment page<br/>signed, expiring link<br/>today: simulated provider"]

    Owner -- "1 message" --> Channel
    Channel -- "2 inbound message" --> Engine
    Engine -- "3 store message" --> DB
    Engine -- "4 owner text + renewal facts" --> AI
    AI -- "5 draft reply" --> Check
    Check -- "6 checked reply or refusal" --> Engine
    Engine -- "7 every step" --> Audit
    Engine -- "8 reply / cards / templates" --> Channel
    Channel -- "9 reply" --> Owner
    Engine -- "pay link" --> Pay
    Audit --> Console
    DB --> Console
```

## What crosses each line

| Step | Data | Leaves the service? | Protection today |
|---|---|---|---|
| 1, 9 | Message text, owner's number | Yes, via the channel provider (pilot) | Pilot: HTTPS and signed webhook (Planned, `docs/whatsapp-go-live.md`). Today: simulated, in-process |
| 2 | Inbound message | No | Request body capped at 64 KB (`app/security.py`) |
| 3 | Message, renewal record | No | Stored in SQLite on the host; encryption at rest depends on hosting (TBD) |
| 4 | Owner's message and the assistant's tool results: the owner's first name, the full registration number, vehicle, insurer, quotes and dates; never the mobile number or email (`app/ai/tools.py`, module docstring and `get_renewal`) | Yes, to the AI provider, only when a key is set | HTTPS by the provider's client library; key read only from an environment variable (`app/config.py`). Tools are bound to the one renewal in the conversation (`app/ai/tools.py`) |
| 5, 6 | Draft and checked reply | No | Figures and insurer claims are checked against engine facts before sending (`app/ai/`) |
| 7 | Actor, action, time, detail | No | Append-only: no update or delete function (`app/audit.py`) |
| 8 (reminders) | Reminder templates to the owner | Yes, via the channel provider (pilot) | Registration numbers are masked in reminder templates (`app/channel/templates.py`, `mask_registration`) |
| Pay link | Signed token with ids only, no personal details | Yes, to the owner | HMAC-SHA256 signed with expiry (`app/security.py`) |
| Console | Funnel, timelines, records | To the broker's staff | Access-code gate, rate-limited login, security headers (`app/security.py`) |

## Open points

- What exactly is sent to the AI provider, and whether any field can be removed or masked first, is reviewed as part of
  OPEN DECISION 1.
- Hosting region and encryption at rest: OPEN DECISION 2.
