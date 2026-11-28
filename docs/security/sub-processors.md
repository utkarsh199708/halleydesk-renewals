# Sub-processors

**Status: DRAFT.** This list names only services the code uses today or that the pilot plan needs. Anything not yet
chosen is **TBD**. Locations of the providers' own processing are **to confirm** against each provider's current terms.

| # | Function | Provider | Data it receives | In the code today | Location | Status |
|---|---|---|---|---|---|---|
| 1 | Hosting (runs the app and holds the database) | TBD | Everything the service stores | One container (`Dockerfile`) with a SQLite file; the provider is not chosen | TBD | OPEN DECISION 2 (`open-decisions.md`) |
| 2 | Messaging channel to owners | Meta Platforms, through the WhatsApp Business Cloud API | Owner's mobile number, messages to and from the owner, delivery status | Not connected. The demo uses a simulated channel (`app/channel/simulator.py`); the go-live work is described in `docs/whatsapp-go-live.md` | To confirm | Planned for the pilot |
| 3 | AI model provider (writes the assistant's replies) | Anthropic, through the Messages API | The owner's messages and the renewal facts the assistant needs to answer (see `data-flow.md`) | Used when a key is set (`app/ai/agent.py`); with no key the simulated assistant runs and nothing is sent out | To confirm; residency is OPEN DECISION 1 | In use in the demo; pilot use depends on OPEN DECISION 1 |
| 4 | Payment provider | TBD | Amount, payment reference, owner's name and contact as the provider needs | Simulated only (`app/payments/provider.py`) | TBD | Not chosen |

## Notes

- The AI provider does not decide anything. Rules in the engine decide quotes, eligibility and figures; the AI only
  writes the reply text, and its figures are checked against the engine's facts before sending (`app/ai/`).
- Whether a provider may use the data to train its models, and for how long it keeps it, is **to confirm** against
  that provider's current commercial terms before the pilot.
- The Broker gets notice before any provider here is added or changed (DPA clause 4.2).
