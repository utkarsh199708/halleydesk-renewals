# AI model on an India endpoint (RR-23, T-45)

A **config option**, not built here. This branch does not touch `app/ai/`. It answers the open point in
`docs/adr/hosting.md` (RR-98): where the model call goes decides what personal data crosses the border.

## The settings

| Name | Meaning | Default |
|---|---|---|
| `RENEWALS_MODEL_BASE_URL` | Base address of the model API to call, for example an India-region endpoint of a cloud that serves Claude models | unset: the client's own default address |
| `RENEWALS_MODEL_REGION` | The region that endpoint runs in, shown on `/healthz` and the console so nobody has to guess | unset |

Both are listed in `hosting.env.template`. Neither holds a secret; the key stays `ANTHROPIC_API_KEY`.

Whether an India endpoint offers the model the app uses (`RENEWALS_LLM_MODEL`), at what quality and latency, and
whether calling it keeps message text in India: to confirm before choosing (with the provider, and with an insurance
professional / the customer's compliance team for the data-in-India reading).

## The hook for the owner of `app/ai/`

Today the client is built in `app/ai/agent.py`:

```python
client = anthropic.AsyncAnthropic(timeout=REQUEST_TIMEOUT_S, max_retries=SDK_RETRIES)
```

The exact change, for the branch that owns `app/ai/`:

```python
base_url = os.environ.get("RENEWALS_MODEL_BASE_URL", "").strip() or None
client = anthropic.AsyncAnthropic(timeout=REQUEST_TIMEOUT_S, max_retries=SDK_RETRIES, base_url=base_url)
```

Notes for that change:

- With the variable unset the call is the same as today, so no test changes.
- The SDK already honours its own `ANTHROPIC_BASE_URL`; a named `RENEWALS_` setting keeps every app setting in one
  family (`app/config.py`) and lets `/healthz` show it. A test should point it at a local mock on 127.0.0.1 (port
  4650-4699), never a real host.
- A cloud that needs its own client class or signed requests (not a plain base address) needs more than this line; that
  choice belongs with the hosting ADR (`docs/adr/hosting.md`, RR-98).
- `RENEWALS_MODEL_REGION` would be read in `app/config.py` and shown by `app/api/health.py`; both are owned elsewhere.

## Monitoring

`AssistantFallbackHigh` (`deploy/monitoring/alert-rules.json`) fires when more than 1 in 5 replies fall back. After a
switch of endpoint, watch it for a day.
