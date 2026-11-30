"""The hosted payment page (FR-10). Plain HTML, no logo, and one small script that stops a double
click on Pay from sending the form twice (the server allows it by its hash, like every inline script).

Everything on the page is read from the database by the route and passed in;
nothing comes from the address. The page is a stand-in for the payment page of
the customer's platform (v2.0) and says so.
"""

from __future__ import annotations

import json
from functools import lru_cache
from html import escape
from typing import Any

from app.config import DEFAULT_PARTNER_NAME, ROOT

DEMO_LABEL = "DEMO. Simulated payment. No money moves."

_CSS = """
*{box-sizing:border-box}
body{font-family:ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif;
background:#F3F5F7;color:#141920;margin:0;display:flex;flex-direction:column;min-height:100vh;
min-height:100dvh;font-variant-numeric:tabular-nums;-webkit-font-smoothing:antialiased}
.banner{min-height:28px;padding:4px 16px;border-bottom:1px solid #F0E3C4;background:#FFF8E8;
color:#6B4A00;font-size:12px;font-weight:500;letter-spacing:.01em;line-height:16px;text-align:center}
.wrap{flex:1 1 auto;display:flex;align-items:center;justify-content:center;padding:24px 16px}
.card{width:100%;max-width:420px;padding:24px;border:1px solid #E3E7ED;border-radius:8px;background:#FFFFFF}
.badge{display:inline-block;margin-bottom:16px;padding:1px 8px;border-radius:4px;background:#FFF3D1;
color:#7A4E00;font-size:11px;font-weight:500;line-height:16px}
h1{margin:0 0 4px;color:#141920;font-size:20px;font-weight:600;letter-spacing:-.01em;line-height:26px}
.sub{margin:0 0 16px;color:#5D6877;font-size:12px;line-height:18px}
.row{display:flex;justify-content:space-between;gap:16px;margin:6px 0;font-size:13px;line-height:20px}
.row span:first-child{color:#5D6877}
.row span:last-child{color:#141920;text-align:right}
.amt{margin:16px 0;color:#141920;font-size:32px;font-weight:600;letter-spacing:-.02em;line-height:36px;
font-variant-numeric:tabular-nums}
form{margin:0}
button{width:100%;min-height:40px;margin-top:8px;padding:0 12px;border:1px solid #2E4FD7;border-radius:6px;
background:#2E4FD7;color:#FFFFFF;font-size:14px;font-weight:500;line-height:20px;cursor:pointer;
transition:background-color 120ms ease-out,border-color 120ms ease-out,color 120ms ease-out}
button:hover{background:#2441B8;border-color:#2441B8}
button.quiet{border-color:#CBD3DE;background:#FFFFFF;color:#141920}
button.quiet:hover{background:#F8F9FB;border-color:#CBD3DE}
button:focus-visible{outline:2px solid #141920;outline-offset:2px}
button:disabled{opacity:.45;cursor:default}
p{color:#5D6877;font-size:12px;line-height:18px;margin:8px 0}
.ok{margin:8px 0;padding:8px 10px;border:1px solid #BFE3CE;border-radius:6px;background:#E6F5EC;
color:#1B6E45;font-size:13px;font-weight:500;line-height:20px}
.bad{margin:8px 0;padding:8px 10px;border:1px solid #EFC4BF;border-radius:6px;background:#FCEAE8;
color:#AE2A22;font-size:13px;font-weight:500;line-height:20px}
a{color:#2E4FD7}
"""

# One press, one payment attempt. The buttons are switched off just after the form has gone, not
# before: a button that is already disabled when the form is read would drop its "outcome" value.
_ONE_SUBMIT = (
    '<script>document.querySelector("form").addEventListener("submit",function(e){var f=e.target;'
    'if(f.dataset.sent){e.preventDefault();return}f.dataset.sent="1";'
    'setTimeout(function(){f.querySelectorAll("button").forEach(function(b){b.disabled=true})},0)});</script>'
)


def inr(amount: int) -> str:
    """Rupees in Indian digit grouping: 1423000 gives 14,23,000."""
    text = str(int(amount))
    if len(text) <= 3:
        return text
    head, tail, parts = text[:-3], text[-3:], []
    while len(head) > 2:
        parts.insert(0, head[-2:])
        head = head[:-2]
    if head:
        parts.insert(0, head)
    return ",".join(parts + [tail])


def mask_registration(registration: str) -> str:
    """DL3CAB1234 becomes DL3C••1234: the owner sees enough to know the car, a stranger does not."""
    text = (registration or "").strip().upper()
    if len(text) > 8:
        return text[:4] + "••" + text[-4:]
    if len(text) > 4:
        return text[:2] + "•" * (len(text) - 4) + text[-2:]
    return "•" * len(text)


@lru_cache(maxsize=1)
def _insurer_names() -> dict[str, str]:
    data = json.loads((ROOT / "app" / "data" / "insurer_panel.json").read_text(encoding="utf-8"))
    return {item["code"]: item["name"] for item in data.get("insurers", [])}


def insurer_name(code: str) -> str:
    """The insurer's name as plain text (never a logo). An unknown code is shown as it is."""
    return _insurer_names().get(code, code)


def _shell(title: str, body: str) -> str:
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{escape(title)}</title><style>{_CSS}</style></head><body>"
        '<div class="banner">Demo. Sample data. No real messages, payments or policies.</div>'
        f'<main class="wrap"><div class="card"><div class="badge">{escape(DEMO_LABEL)}</div>{body}</div></main>'
        "</body></html>"
    )


def payment_page(view: dict[str, Any], token: str, partner_name: str = DEFAULT_PARTNER_NAME) -> str:
    """The page with the amount and the two buttons.

    ``view`` holds ``insurer``, ``vehicle``, ``registration`` (already masked) and ``amount``,
    all read from the database. ``token`` is only used for the form address.
    """
    amount = inr(view["amount"])
    action = escape(f"/pay/{token}/submit", quote=True)
    note = ""
    if view.get("failed_before"):
        note = '<p class="bad">The last attempt did not go through. You can try again.</p>'
    body = (
        f"<h1>{escape(view['insurer'])}: payment</h1>"
        f'<div class="sub">Renewal arranged through {escape(partner_name)}</div>'
        f'<div class="row"><span>Insurer</span><span>{escape(view["insurer"])}</span></div>'
        f'<div class="row"><span>Vehicle</span><span>{escape(view["vehicle"])}</span></div>'
        f'<div class="row"><span>Registration</span><span>{escape(view["registration"])}</span></div>'
        f'<div class="amt">₹{escape(amount)}</div>{note}'
        f'<form method="post" action="{action}">'
        f'<button type="submit" name="outcome" value="paid">Pay ₹{escape(amount)}</button>'
        '<button type="submit" name="outcome" value="failed" class="quiet">Simulate a failed payment</button>'
        "</form>"
        "<p>This page stands in for the payment page of the customer's own platform. "
        "Do not enter any card details anywhere in this demo.</p>"
        f"{_ONE_SUBMIT}"
    )
    return _shell("Simulated payment", body)


def success_page(view: dict[str, Any]) -> str:
    """Shown after a payment is confirmed."""
    body = (
        '<h1>Payment received</h1><p class="ok">'
        f"₹{escape(inr(view['amount']))} to {escape(view['insurer'])}. Reference {escape(view['reference'])}."
        "</p><p>You can close this page. Your policy will arrive in the chat.</p>"
    )
    return _shell("Payment received", body)


def already_paid_page(view: dict[str, Any]) -> str:
    """Shown when the link is opened again after the payment went through.

    The policy is mentioned only when one was issued. A payment that was confirmed after its
    renewal was closed has no policy: the page then says what the chat says, that a member of the
    team will be in touch about the payment.
    """
    if view.get("policy_issued", True):
        rest = "Nothing more to do here. Your policy is in the chat."
    else:
        partner = view.get("partner") or DEFAULT_PARTNER_NAME
        rest = (
            "No policy has been issued on this payment, because the renewal was closed first. "
            f"A member of the {escape(partner)} team will contact you about it."
        )
    body = (
        '<h1>Already paid</h1><p class="ok">'
        f"This payment of ₹{escape(inr(view['amount']))} to {escape(view['insurer'])} is already done."
        f"</p><p>Reference {escape(view['reference'])}. {rest}</p>"
    )
    return _shell("Already paid", body)


def failed_page(view: dict[str, Any], token: str) -> str:
    """Shown after a failed attempt, with a way to try again."""
    action = escape(f"/pay/{token}", quote=True)
    body = (
        '<h1>Payment did not go through</h1><p class="bad">'
        "The payment was not completed and nothing was charged.</p>"
        f'<p>You can try again with the same link.</p><form method="get" action="{action}">'
        '<button type="submit">Try again</button></form>'
    )
    return _shell("Payment did not go through", body)


def problem_page(title: str, message: str) -> str:
    """A page for a link that cannot be used. It shows no payment details."""
    return _shell(title, f"<h1>{escape(title)}</h1><p>{escape(message)}</p>")
