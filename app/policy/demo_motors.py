"""The "Demo Motors policies" list (RR-160): five sample policies of the shared Demo Motors dataset,
joined to the renewals the demo already holds.

The file (``app/data/demo_motors_policies.json``) is read only and is read on every call, so it is
there at start and after a demo reset. Nothing here writes to the database or emits an event.
"""

from __future__ import annotations

import json
from typing import Any

from app import db
from app.api.console import mask_mobile
from app.channel.templates import mask_registration
from app.tenancy import DATA_DIR, _registry, current_tenant_id

FILE_KEY = "demo_motors_policies"


def enabled(tenant: str | None = None) -> bool:
    """True when the tenant's registry entry names a Demo Motors policies file."""
    row = _registry()["tenants"].get(tenant if tenant is not None else current_tenant_id())
    return bool(row and row.get(FILE_KEY))


def _file(tenant: str) -> dict[str, Any]:
    name = _registry()["tenants"][tenant][FILE_KEY]
    path = (DATA_DIR / name).resolve()
    if not path.is_relative_to(DATA_DIR.resolve()) or not path.is_file():
        raise ValueError("The Demo Motors policies file is missing or outside app/data.")
    return json.loads(path.read_text(encoding="utf-8"))


def load(conn: Any, tenant: str | None = None) -> list[dict[str, Any]]:
    """The Demo Motors policies for the tenant, each joined to its renewal by the expiring policy number.

    Returns [] for a tenant without the registry key. Phone and registration are masked.
    """
    tenant = tenant if tenant is not None else current_tenant_id()
    if not enabled(tenant):
        return []
    rows = {}
    for row in conn.execute("SELECT * FROM renewals"):
        policy_number = db.from_json(row["record"], {}).get("policy", {}).get("policy_number")
        if policy_number:
            rows[policy_number] = row
    out = []
    for item in _file(tenant)["items"]:
        renewal = rows.get(item["policy_number"])
        entry: dict[str, Any] = {
            "id": item["id"],
            "policy_number": item["policy_number"],
            "insurer_code": item["insurer_code"],
            "cover_type": item["cover_type"],
            "idv_inr": item["idv_inr"],
            "ncb_percent": item["ncb_percent"],
            "customer_name": item["customer"]["full_name"],
            "phone": mask_mobile(renewal["mobile"]) if renewal else None,
            "registration": mask_registration(item["vehicle"]["registration_number"]),
            "vehicle": f"{item['vehicle']['make']} {item['vehicle']['model']}",
            "dealer_code": item["dealer_code"],
            "scenario": item["scenario"],
            "renewal_id": renewal["id"] if renewal else None,
            "v2_renewal_id": item["renewal_id"],
            "state": renewal["state"] if renewal else None,
            "expiry_date": renewal["expiry_date"] if renewal else None,
            "renewed_policy": None,
        }
        if renewal is not None and item["renewed_policy"]:
            issued = conn.execute(
                "SELECT policy_number, issued_at, policy FROM policies WHERE renewal_id = ?", (renewal["id"],)
            ).fetchone()
            if issued is not None:
                premium = db.from_json(issued["policy"], {}).get("premium", {})
                entry["renewed_policy"] = {
                    "policy_number": issued["policy_number"],
                    "issued_at": issued["issued_at"],
                    "net_premium_inr": premium.get("net"),
                    "total_premium_inr": premium.get("total"),
                }
        out.append(entry)
    return out
