# SolutionAI Section II intake (RR-168)

Cross-repo contract for the four-layer add-on campaign on WhatsApp. Renewals owns the campaign and the YES reply; SolutionAI owns the endorsement case in the inbox.

**Secondary repo changes were not required to demonstrate acceptance** in this build: Renewals ships a mock SolutionAI client that stores cases in `solutionai_cases` and shows them on the console inbox. When SolutionAI exposes the intake route below (RR-164 Section II type + WhatsApp channel), set `RENEWALS_SOLUTIONAI_BASE_URL` to switch from mock to HTTP.

## Acceptance mapping

| Acceptance | Where |
|---|---|
| Campaign targets existing third-party-only customers of the issuing insurer | `app/engine/addon_campaign.py` `list_targets` / `eligible`; demo TP rows via `import_demo_targets` on the console targets/send APIs (not in the 60-row feed) |
| YES reply creates a Section II endorsement case with date and time | `handle_yes_no_text` / `section_ii:yes` → `prepare_accept` then `deliver_section_ii` outside the inbound write lock → `complete_accept` / `persist_section_ii` |
| Halley does not invent or set the premium | `app/data/section_ii_premiums.json` only; refused if missing |
| Sends do not go live until WhatsApp is out of mock mode | `whatsapp_in_mock_mode()`; default channel is simulator; Cloud loopback counts as mock |

## POST `/api/v1/intake/whatsapp-section-ii`

Idempotent on `command_id` / `idempotency_key`. Premium must be treated as insurer-authored; SolutionAI must not reprice.

```json
{
  "command_id": "section-ii-V2-RNW-SII-0001-12",
  "idempotency_key": "section-ii-V2-RNW-SII-0001-12",
  "channel": "whatsapp",
  "endorsement_type": "Section II — Occupant / Pillion",
  "endorsement_types": ["Section II — Occupant / Pillion", "Add-on / Coverage"],
  "effective_at": "2026-11-25T10:05:00+05:30",
  "premium": {
    "amount_inr": 775,
    "source": "insurer_schedule:section_ii_premiums.json",
    "currency": "INR",
    "priced_by": "issuing_insurer"
  },
  "cover": { "kind": "occupant", "label": "Occupant personal accident (Section II)", "section": "II" },
  "policy": {
    "policy_number": "DEMO-TATA_AIG-2025-880101",
    "insurer_code": "TATA_AIG",
    "insurer_name": "Tata AIG",
    "prior_cover_type": "third_party"
  },
  "customer": { "full_name": "Sample Owner 61", "mobile_e164": "+910000000161" },
  "vehicle": { "registration_number": "XX00AB0001", "make_model": "Sample Motors Sample Hatch" },
  "source": {
    "system": "halleydesk-renewals",
    "renewal_id": 61,
    "v2_renewal_id": "V2-RNW-SII-0001",
    "campaign": "section_ii_whatsapp"
  },
  "requested_changes": [
    { "field": "section_ii_occupant", "from_value": "absent", "to_value": "add", "premium_inr": 775 }
  ]
}
```

### Expected response

```json
{
  "case_id": "END-SII-000001",
  "endorsement_id": "END-SII-000001",
  "effective_at": "2026-11-25T10:05:00+05:30",
  "duplicate": false
}
```

## Environment

| Variable | Meaning |
|---|---|
| `RENEWALS_SOLUTIONAI_BASE_URL` | When set, POST the payload to `{base}/api/v1/intake/whatsapp-section-ii`. Must be `https` (plain `http` only on loopback). Client uses a no-proxy, no-redirect opener and refuses any 3xx so the bearer token and PII never follow a `Location`. Unset keeps the mock inbox. |
| `RENEWALS_SOLUTIONAI_TOKEN` | Optional bearer token. |
| `RENEWALS_SOLUTIONAI_TIMEOUT_SECONDS` | Default 10. |
| `RENEWALS_CHANNEL` | `simulator` (default, mock) or `whatsapp_cloud`. |
| `RENEWALS_WA_API_BASE` | Loopback mock Cloud API still counts as mock mode. |

## Follow-ups (regulatory / SolutionAI)

1. Confirm mid-term Section II rules against the official IRDAI circular PDF and annexure (`IRDAI/CIR/MOT/10/2026`). Rules in `app/data/section_ii_rules.json` stay `confirmed_against_official_pdf: false` until then.
2. RR-164: configure the dedicated Section II endorsement type and QC in SolutionAI (today Renewals also sends the existing `Add-on / Coverage` alias).
3. SolutionAI Channel enum today is `email` / `pos`; accepting `whatsapp` (or storing it on case properties) is required for a live hand-off.
4. Replace demo insurer premiums in `section_ii_premiums.json` with each insurer's live schedule before go-live.
5. Meta template approval for `section_ii_offer` before any non-mock Cloud send.
