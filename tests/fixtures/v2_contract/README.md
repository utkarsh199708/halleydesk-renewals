# v2.0 contract fixtures (RR-19)

Synthetic only. Every name, number, reference and address in these files is made up: seed names, phones shaped
`+9100000001NN`, emails on example.com, insurer codes `INSURER_A` to `INSURER_D`, dealer codes `DLR-90N`.

| File | What it is |
|---|---|
| `renewals_due.json` | One feed page of seven valid `RenewalDue` items. Item 3 carries four fields the contract does not name; they must be kept and listed. Item 7 has not opted in. |
| `invalid_renewals.json` | Refusal cases. Each one patches item 1 by dotted path and names the problem code expected per field. |
| `status_update.json` | A valid `StatusUpdate`, the sample of section 3 of the contract. |
| `renewed_policy.json` | A valid `RenewedPolicy`, the sample of section 4 of the contract. |

The contract stub (`app/v2/transport_stub.py`) serves these on 127.0.0.1 only.
