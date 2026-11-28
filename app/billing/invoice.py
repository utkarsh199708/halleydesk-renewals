"""Invoice for one tenant and month: a flat fee per renewed case plus Meta's message cost at list rate.

``build_invoice`` takes the usage counts and the flat fee, and nothing else about money. There is
no premium, brokerage or commission input, and a usage dict that carries one is refused. Money is
integer paise; rates are Decimal. The invoice has no clock input, so the same tenant, month and
inputs always give the same invoice number and the same bytes.
"""
from __future__ import annotations

import csv
import io
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from app.billing.config import load_rates
from app.billing.usage import check_month, check_tenant

_USAGE_KEYS = {"tenant", "month", "closed_cases", "not_renewed_closures", "billable_messages", "free_messages", "sender_numbers"}


def invoice_number(tenant: str, month: str) -> str:
    return f"HD-{tenant.upper()}-{month.replace('-', '')}"


def _paise(value: Decimal) -> int:
    return int(value.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def build_invoice(
    usage: dict[str, Any],
    *,
    flat_fee_paise: int,
    demo_fee: bool = False,
    rates: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Price ``usage`` (from ``collect_usage``). Returns a JSON-ready dict with integer paise only."""
    extra = set(usage) - _USAGE_KEYS
    if extra:
        raise ValueError(f"unexpected usage fields (only counts are priced): {sorted(extra)}")
    if isinstance(flat_fee_paise, bool) or not isinstance(flat_fee_paise, int) or flat_fee_paise < 0:
        raise ValueError("flat_fee_paise must be a whole number of paise, 0 or more")
    tenant, month = check_tenant(usage["tenant"]), check_month(usage["month"])
    rates = rates or load_rates()
    cases = int(usage["closed_cases"])
    numbers = max(int(usage.get("sender_numbers", 1)), 1)
    counts = {c: int(usage["billable_messages"].get(c, 0)) for c in rates["rates_inr"]}

    allowance = int(rates["free_messages_per_number_per_month"]) * numbers
    free = {c: int(usage.get("free_messages", {}).get(c, 0)) for c in counts}
    if any(free[c] < 0 or free[c] > counts[c] for c in counts) or sum(free.values()) > allowance:
        raise ValueError("free_messages does not fit the counts or the free allowance")
    if sum(free.values()) < min(allowance, sum(counts.values())):
        raise ValueError("free_messages must cover the earliest messages up to the allowance (use collect_usage)")
    free_total = sum(free.values())
    charged = {c: counts[c] - free[c] for c in counts}

    lines = [{
        "item": "Flat fee per renewed case",
        "quantity": cases,
        "unit_paise": flat_fee_paise,
        "amount_paise": cases * flat_fee_paise,
    }]
    for category in sorted(charged):
        rate = Decimal(rates["rates_inr"][category])
        lines.append({
            "item": f"Meta {category} messages at cost",
            "quantity": charged[category],
            "unit_rate_inr": str(rate),
            "amount_paise": _paise(rate * 100 * charged[category]),
        })
    return {
        "invoice_number": invoice_number(tenant, month),
        "tenant": tenant,
        "month": month,
        "currency": "INR",
        "demo_fee": bool(demo_fee),
        "usage": {
            "closed_cases": cases,
            "not_renewed_closures": int(usage["not_renewed_closures"]),
            "billable_messages": counts,
        },
        "meta": {
            "free_messages": free_total,
            "charged_messages": sum(charged.values()),
            "charged_by_category": charged,
            "source_note": rates["source_note"],
        },
        "lines": lines,
        "total_paise": sum(line["amount_paise"] for line in lines),
    }


def _rs(paise: int) -> str:
    return f"Rs {paise // 100}.{paise % 100:02d}"


def render_text(invoice: dict[str, Any]) -> str:
    out = [f"Invoice {invoice['invoice_number']}", f"Tenant: {invoice['tenant']}   Month: {invoice['month']}"]
    if invoice["demo_fee"]:
        out.append("DEMO: the flat fee is a placeholder, not a real price.")
    out.append("")
    for line in invoice["lines"]:
        out.append(f"{line['item']:<36} {line['quantity']:>6} x  {_rs(line['amount_paise']):>12}")
    out += ["", f"{'Total':<36} {'':>6}    {_rs(invoice['total_paise']):>12}", "",
            f"Message rates: {invoice['meta']['source_note']}.",
            f"Free messages applied: {invoice['meta']['free_messages']}."]
    return "\n".join(out) + "\n"


def render_csv(invoice: dict[str, Any]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(["invoice_number", "tenant", "month", "demo_fee", "item", "quantity", "amount_paise"])
    for line in invoice["lines"]:
        writer.writerow([invoice["invoice_number"], invoice["tenant"], invoice["month"],
                         str(invoice["demo_fee"]).lower(), line["item"], line["quantity"], line["amount_paise"]])
    writer.writerow([invoice["invoice_number"], invoice["tenant"], invoice["month"],
                     str(invoice["demo_fee"]).lower(), "TOTAL", "", invoice["total_paise"]])
    return buf.getvalue()
