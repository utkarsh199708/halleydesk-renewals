"""A tiny, dependency-free PDF writer for the sample policy schedule.

One A4 page, Helvetica text only. The output is a valid PDF 1.4 file (header, 6
objects, xref table, trailer) so a browser's built-in viewer shows it inline.
The page says in capital letters that it is not a real policy.
"""

from __future__ import annotations

from typing import Any

SAMPLE_LINE = "SAMPLE. NOT A VALID POLICY."

_COVER_NAMES = {
    "comprehensive": "Comprehensive (own damage and third party)",
    "own_damage": "Own damage only",
    "third_party": "Third party only",
}
_ADDON_NAMES = {
    "zero_dep": "Zero depreciation",
    "roadside_assistance": "Roadside assistance",
    "engine_protect": "Engine protect",
    "consumables": "Consumables",
}


def _esc(text: str) -> str:
    """Escape text for a PDF string. Helvetica has no rupee sign in the base set, so spell it out."""
    text = text.replace("₹", "Rs ")
    text = text.encode("latin-1", "replace").decode("latin-1")
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _inr(amount: Any) -> str:
    """Whole rupees in Indian digit grouping."""
    text = str(int(amount or 0))
    if len(text) <= 3:
        return text
    head, tail, parts = text[:-3], text[-3:], []
    while len(head) > 2:
        parts.insert(0, head[-2:])
        head = head[:-2]
    if head:
        parts.insert(0, head)
    return ",".join(parts + [tail])


def _date_text(value: Any) -> str:
    """2026-12-26 as 26 Dec 2026; anything else as it is."""
    from datetime import date

    try:
        return date.fromisoformat(str(value)[:10]).strftime("%d %b %Y").lstrip("0")
    except ValueError:
        return str(value or "-")


def build_policy_pdf(policy: dict[str, Any]) -> bytes:
    """The sample policy schedule for a policy as returned by ``issue_policy``."""
    owner = policy.get("owner") or {}
    vehicle = policy.get("vehicle") or {}
    dealer = policy.get("dealer") or {}
    premium = policy.get("premium") or {}
    car = " ".join(str(part) for part in (vehicle.get("make"), vehicle.get("model"), vehicle.get("variant")) if part)
    addons = ", ".join(_ADDON_NAMES.get(code, code) for code in policy.get("addons") or []) or "None"
    cover = policy.get("cover_type", "")

    rows: list[tuple[str, str]] = [
        ("Policy number", str(policy.get("policy_number", "-"))),
        ("Insurer", str(policy.get("insurer_name") or policy.get("insurer_code") or "-")),
        ("Cover", _COVER_NAMES.get(cover, cover or "-")),
        ("Add-ons", addons),
        ("Policyholder", str(owner.get("name", "-"))),
        ("Vehicle", f"{car or '-'}  |  {vehicle.get('registration_number', '-')}"),
        ("Period of insurance", f"{_date_text(policy.get('start_date'))} to {_date_text(policy.get('end_date'))}"),
        ("Insured declared value", f"Rs {_inr(policy['idv'])}" if policy.get("idv") else "Not applicable"),
        ("No Claim Bonus", f"{policy.get('ncb_percent', 0)}%"),
        ("Own damage premium", f"Rs {_inr(premium.get('own_damage'))}"),
        ("No Claim Bonus discount", f"- Rs {_inr(premium.get('ncb_discount'))}"),
        ("Add-on premium", f"Rs {_inr(premium.get('addons'))}"),
        ("Third party premium", f"Rs {_inr(premium.get('third_party'))}"),
        ("GST", f"Rs {_inr(premium.get('gst'))}"),
        ("Total premium paid", f"Rs {_inr(premium.get('total'))}"),
        ("Renewed through", str(dealer.get("dealer_name") or "-")),
    ]
    person = policy.get("qualified_person") or {}
    if person.get("person_id") and person.get("name"):
        rows.append((f"Qualified person ({person.get('role') or 'POSP'})", f"{person['name']}  |  ID {person['person_id']}"))
    return _schedule_pdf(
        "MOTOR INSURANCE - POLICY SCHEDULE (SAMPLE)",
        "Demo document made by the Ria Renewals simulator, standing in for the v2.0 platform.",
        rows,
        "Every detail in this demo is synthetic. No insurer issued this document.",
    )


def _schedule_pdf(title: str, subtitle: str, rows: list[tuple[str, str]], footer: str) -> bytes:
    lines: list[tuple[int, int, str, int, str]] = []  # (x, y, text, size, font)
    lines.append((50, 800, SAMPLE_LINE, 14, "F2"))
    lines.append((50, 778, title, 14, "F2"))
    lines.append((50, 760, subtitle, 9, "F1"))
    y = 725
    for label, value in rows:
        lines.append((50, y, label, 10, "F1"))
        lines.append((230, y, value, 11, "F1"))
        y -= 24
    lines.append((50, y - 10, footer, 9, "F1"))
    lines.append((50, y - 30, SAMPLE_LINE, 12, "F2"))

    content = ["0.6 w 50 752 m 545 752 l S"]
    for x, yy, text, size, font in lines:
        content.append(f"BT /{font} {size} Tf {x} {yy} Td ({_esc(text)}) Tj ET")
    stream = "\n".join(content).encode("latin-1")

    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R /F2 6 0 R >> >> >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objs, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n".encode() + b"0000000000 65535 f \n"
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)
