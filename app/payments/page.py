"""The hosted payment page (FR-10). Plain HTML, no logo, and one small script that stops a double
click on Pay from sending the form twice (the server allows it by its hash, like every inline script).

Everything on the page is read from the database by the route and passed in;
nothing comes from the address. The page is a stand-in for the payment page of
the customer's platform (v2.0) and says so.
"""

from __future__ import annotations

from html import escape
from typing import Any

from app.config import DEFAULT_PARTNER_NAME
from app.quotes import catalog

DEMO_LABEL = "DEMO. Simulated payment. No money moves."

_CSS = """
*{box-sizing:border-box}
:root{color-scheme:light;--bg:#F3F5F7;--surface-1:#FFFFFF;--surface-2:#F8F9FB;--surface-3:#EEF1F5;
--line:#E3E7ED;--line-strong:#CBD3DE;--ink:#141920;--ink-soft:#39424F;--ink-muted:#5D6877;
--accent:#2E4FD7;--accent-hover:#2441B8;--accent-active:#1D369B;--focus-ring:#141920;
--ok:#1B6E45;--ok-bg:#E6F5EC;--ok-line:#BFE3CE;--warn:#7A4E00;--warn-bg:#FFF3D1;--warn-line:#EBD49B;
--danger:#AE2A22;--danger-bg:#FCEAE8;--danger-line:#EFC4BF;
--banner-bg:#FFF8E8;--banner-ink:#6B4A00;--banner-line:#F0E3C4;
--font-sans:ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif;
--font-mono:ui-monospace,"Cascadia Mono","Segoe UI Mono","SFMono-Regular",Menlo,Consolas,monospace}
body{font-family:var(--font-sans);background:var(--bg);color:var(--ink);margin:0;display:flex;
flex-direction:column;min-height:100vh;min-height:100dvh;font-variant-numeric:tabular-nums;
-webkit-font-smoothing:antialiased}
.banner{display:flex;align-items:center;justify-content:center;min-height:28px;padding:4px 16px;
border-bottom:1px solid var(--banner-line);background:var(--banner-bg);color:var(--banner-ink);
font-size:12px;font-weight:500;letter-spacing:.01em;line-height:16px;text-align:center}
.wrap{flex:1 1 auto;display:flex;align-items:center;justify-content:center;padding:24px 16px}
.card{width:100%;max-width:420px;padding:24px;border:1px solid var(--line);border-radius:8px;background:var(--surface-1)}
.badge{display:inline-flex;align-items:center;min-height:20px;margin-bottom:16px;padding:0 6px;
border:1px solid var(--warn-line);border-radius:4px;background:var(--warn-bg);color:var(--warn);
font-size:11px;font-weight:500;line-height:16px}
h1{margin:0;color:var(--ink);font-size:20px;font-weight:600;letter-spacing:-.01em;line-height:26px}
.sub{margin:2px 0 0;color:var(--ink-muted);font-size:12px;line-height:18px}
.facts{margin:20px 0 0;padding:0;border-top:1px solid var(--line)}
.fact{display:flex;align-items:baseline;justify-content:space-between;gap:16px;padding:10px 0;
border-bottom:1px solid var(--line);font-size:13px;line-height:20px}
.fact:last-child{border-bottom:0;padding-bottom:0}
.fact dt{color:var(--ink-muted)}
.fact dd{margin:0;color:var(--ink);font-weight:500;text-align:right;overflow-wrap:anywhere}
.fact--mono dd{font-family:var(--font-mono);font-size:12px;letter-spacing:.01em}
.amount{margin:20px 0 0}
.amount-label{color:var(--ink-muted);font-size:11px;font-weight:500;letter-spacing:.06em;
line-height:16px;text-transform:uppercase}
.amt{margin:2px 0 0;color:var(--ink);font-size:32px;font-weight:600;letter-spacing:-.02em;line-height:36px;
font-variant-numeric:tabular-nums}
.state{display:flex;align-items:flex-start;gap:8px;margin:16px 0 0;padding:10px 12px;
border:1px solid var(--line);border-radius:6px;background:var(--surface-2);color:var(--ink);
font-size:13px;line-height:20px}
.state-word{flex:0 0 auto;font-weight:600}
.state-ok{border-color:var(--ok-line);background:var(--ok-bg)}
.state-ok .state-word{color:var(--ok)}
.state-bad{border-color:var(--danger-line);background:var(--danger-bg)}
.state-bad .state-word{color:var(--danger)}
form{display:grid;gap:8px;margin:20px 0 0}
button{width:100%;min-height:40px;padding:0 12px;border:1px solid var(--accent);border-radius:6px;
background:var(--accent);color:#FFFFFF;font-size:14px;font-weight:500;line-height:20px;cursor:pointer;
transition:background-color 120ms ease-out,border-color 120ms ease-out,color 120ms ease-out}
button:hover:not(:disabled){border-color:var(--accent-hover);background:var(--accent-hover)}
button:active:not(:disabled){border-color:var(--accent-active);background:var(--accent-active)}
button:focus-visible{outline:2px solid var(--focus-ring);outline-offset:2px}
button.quiet{border-color:var(--line-strong);background:var(--surface-1);color:var(--ink)}
button.quiet:hover:not(:disabled){border-color:var(--line-strong);background:var(--surface-2)}
button.quiet:active:not(:disabled){border-color:var(--line-strong);background:var(--surface-3)}
button:disabled{opacity:.45;cursor:progress}
form[data-sent] button{pointer-events:none;cursor:progress}
form[data-sent] button[value="paid"]::before{content:"";display:inline-block;width:12px;height:12px;
margin-right:8px;border:2px solid currentColor;border-right-color:transparent;border-radius:50%;
vertical-align:-2px;animation:spin 800ms linear infinite}
.form-note{display:flex;align-items:flex-start;gap:8px;margin:16px 0 0;padding:10px 12px;
border:1px solid var(--danger-line);border-radius:6px;background:var(--danger-bg);color:var(--ink);
font-size:13px;line-height:20px}
.form-note strong{color:var(--danger);font-weight:600;white-space:nowrap}
.legal{margin:16px 0 0;padding-top:12px;border-top:1px solid var(--line);color:var(--ink-muted);
font-size:12px;line-height:18px}
p{margin:12px 0 0;color:var(--ink-soft);font-size:13px;line-height:20px}
a{color:var(--accent)}
@keyframes spin{to{transform:rotate(360deg)}}
@media (prefers-reduced-motion:reduce){
*,*::before,*::after{animation-duration:.01ms !important;transition-duration:.01ms !important}
}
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


def insurer_name(code: str) -> str:
    """The insurer's name as plain text (never a logo). An unknown code is shown as it is."""
    return catalog.insurer_name(code)


def _shell(title: str, body: str) -> str:
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{escape(title)}</title><style>{_CSS}</style></head><body>"
        '<div class="banner" role="note">Demo. Sample data. No real messages, payments or policies.</div>'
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
        note = (
            '<p class="form-note" role="status"><strong>Not completed</strong>'
            "<span>The last attempt did not go through. You can try again.</span></p>"
        )
    body = (
        f"<h1>{escape(view['insurer'])}: payment</h1>"
        f'<div class="sub">Renewal arranged through {escape(partner_name)}</div>'
        '<dl class="facts">'
        f'<div class="fact"><dt>Insurer</dt><dd>{escape(view["insurer"])}</dd></div>'
        f'<div class="fact"><dt>Vehicle</dt><dd>{escape(view["vehicle"])}</dd></div>'
        f'<div class="fact fact--mono"><dt>Registration</dt><dd>{escape(view["registration"])}</dd></div>'
        "</dl>"
        '<div class="amount"><div class="amount-label">Amount due</div>'
        f'<div class="amt">₹{escape(amount)}</div></div>{note}'
        f'<form method="post" action="{action}">'
        f'<button type="submit" name="outcome" value="paid">Pay ₹{escape(amount)}</button>'
        '<button type="submit" name="outcome" value="failed" class="quiet">Simulate a failed payment</button>'
        "</form>"
        '<p class="legal">This page stands in for the payment page of the customer\'s own platform. '
        "Do not enter any card details anywhere in this demo.</p>"
        f"{_ONE_SUBMIT}"
    )
    return _shell("Simulated payment", body)


def success_page(view: dict[str, Any]) -> str:
    """Shown after a payment is confirmed."""
    amount = escape(inr(view["amount"]))
    insurer = escape(view["insurer"])
    reference = escape(view["reference"])
    body = (
        "<h1>Payment received</h1>"
        '<div class="amount"><div class="amount-label">Amount paid</div>'
        f'<div class="amt">₹{amount}</div></div>'
        '<dl class="facts">'
        f'<div class="fact"><dt>Paid to</dt><dd>{insurer}</dd></div>'
        f'<div class="fact fact--mono"><dt>Reference</dt><dd>{reference}</dd></div>'
        "</dl>"
        '<p class="state state-ok" role="status"><span class="state-word">Paid</span>'
        "<span>No money moves.</span></p>"
        '<p class="legal">You can close this page. Your policy will arrive in the chat.</p>'
    )
    return _shell("Payment received", body)


def already_paid_page(view: dict[str, Any]) -> str:
    """Shown when the link is opened again after the payment went through.

    The policy is mentioned only when one was issued. A payment that was confirmed after its
    renewal was closed has no policy: the page then says what the chat says, that a member of the
    team will be in touch about the payment ("closed first" only when the renewal is closed, RR-333). A payment
    confirmed and not finished yet (a crash between the two) says the policy is not issued yet. A payment
    confirmed while a person holds the conversation has its policy issued at the hand-back: the page says so.
    A payment confirmed after its price hold ended has no policy either (RR-105): the page says why, and that a person will be in touch.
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
    elif view.get("renewal_state", "closed") == "payment_pending":
        # RR-333: confirmed, and not finished yet (a crash between the two): the restart or the provider's retry
        # finishes it, and an owner who writes in the chat is answered by a person.
        rest = "The policy has not been issued yet. It will be sent in the chat once it is issued."
    elif view.get("renewal_state", "closed") != "closed":
        partner = view.get("partner") or DEFAULT_PARTNER_NAME
        rest = (
            "No policy has been issued on this payment, because the renewal was no longer waiting for this payment. "
            f"A member of the {escape(partner)} team will contact you about it."
        )
    else:
        partner = view.get("partner") or DEFAULT_PARTNER_NAME
        rest = (
            "No policy has been issued on this payment, because the renewal was closed first. "
            f"A member of the {escape(partner)} team will contact you about it."
        )
    body = (
        "<h1>Already paid</h1>"
        '<p class="state state-ok" role="status"><span class="state-word">Paid</span>'
        f"<span>This payment of ₹{escape(inr(view['amount']))} to {escape(view['insurer'])} is already done.</span></p>"
        f'<p class="legal">Reference {escape(view["reference"])}. {rest}</p>'
    )
    return _shell("Already paid", body)


def failed_page(view: dict[str, Any], token: str) -> str:
    """Shown after a failed attempt, with a way to try again."""
    action = escape(f"/pay/{token}", quote=True)
    body = (
        "<h1>Payment did not go through</h1>"
        '<p class="state state-bad" role="status"><span class="state-word">Not completed</span>'
        "<span>The payment was not completed and nothing was charged.</span></p>"
        '<div class="amount"><div class="amount-label">Amount due</div>'
        f'<div class="amt">₹{escape(inr(view["amount"]))}</div></div>'
        f'<form method="get" action="{action}"><button type="submit">Try again</button></form>'
        '<p class="legal">You can try again with the same link.</p>'
    )
    return _shell("Payment did not go through", body)


def problem_page(title: str, message: str) -> str:
    """A page for a link that cannot be used. It shows no payment details."""
    return _shell(title, f"<h1>{escape(title)}</h1><p>{escape(message)}</p>")
