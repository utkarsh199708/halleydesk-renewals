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

_CSS = """body{font-family:Inter,system-ui,Segoe UI,Roboto,sans-serif;background:#F7F7F8;color:#18181B;margin:0;display:flex;
min-height:100vh;align-items:center;justify-content:center;font-variant-numeric:tabular-nums}.card{background:#fff;border-radius:8px;
border:1px solid #E4E4E7;padding:24px;max-width:380px;width:92%;box-sizing:border-box}h1{font-size:16px;font-weight:600;margin:0 0 4px}
.sub{color:#71717A;font-size:13px;margin-bottom:16px}.row{display:flex;justify-content:space-between;font-size:14px;
margin:6px 0}.row span:first-child{color:#71717A}.amt{font-size:24px;font-weight:600;margin:16px 0}
button{width:100%;border:0;border-radius:6px;height:36px;font-size:14px;font-weight:500;color:#fff;background:#18181B;cursor:pointer;margin-top:8px}
button:hover{background:#3F3F46}button.quiet{background:#fff;color:#18181B;border:1px solid #E4E4E7}button.quiet:hover{background:#F4F4F5}
.badge{display:inline-block;background:#FFFBEB;color:#B45309;border:1px solid #FDE68A;border-radius:4px;padding:1px 6px;font-size:12px;margin-bottom:12px}
.ok{color:#15803D;font-size:14px;font-weight:500;line-height:1.5}.bad{color:#B91C1C;font-size:14px;font-weight:500;line-height:1.5}
p{color:#52525B;font-size:14px;line-height:1.5;margin:8px 0}form{margin:0}a{color:#18181B}
button:disabled{opacity:.5;cursor:default}"""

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
        f"<title>{escape(title)}</title><style>{_CSS}</style></head><body><main class=\"card\">"
        f'<div class="badge">{escape(DEMO_LABEL)}</div>{body}</main></body></html>'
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
    team will be in touch about the payment. A payment confirmed while a person holds the conversation
    has its policy issued at the hand-back: the page says so. A payment confirmed after its price hold
    ended has no policy either (RR-105): the page says why, and that a person will be in touch.
    """
    if view.get("policy_issued", True):
        rest = "Nothing more to do here. Your policy is in the chat."
    elif view.get("paid_after_hold"):
        partner = view.get("partner") or DEFAULT_PARTNER_NAME
        rest = (
            "No policy has been issued on this payment, because the price hold had ended before it was confirmed. "
            f"A member of the {escape(partner)} team will contact you about it."
        )
    elif view.get("policy_held"):
        partner = view.get("partner") or DEFAULT_PARTNER_NAME
        rest = (
            f"No policy has been issued yet: a member of the {escape(partner)} team is helping with this renewal. "
            "Your policy will be sent in the chat when they are done."
        )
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
