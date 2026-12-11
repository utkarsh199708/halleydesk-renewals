"""The message templates (PRD 4.3, 4.4 and 4.9).

``render(name, renewal_row, **params)`` gives an ``OutboundMessage`` with category
``template`` and ``meta.template_name`` set. Four are reminders; five are sent
when something has happened and may go out after the 24-hour window has closed
(receipt, policy, the receipt and the policy in one message, payment failure, a
person's follow-up). The wording is plain
and every figure is a parameter or a fact of the renewal record.

The transactional templates take real values from the engine. When a value is
left out, a clearly marked sample value is used so the template can still be
previewed.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Any, Callable, Mapping

from app import clock
from app.config import get_settings
from app.models import Button, MessageMeta, OutboundMessage
from app.quotes import catalog

TEMPLATE_NAMES = (
    "renewal_first",
    "renewal_followup",
    "renewal_last_week",
    "renewal_lapsed",
    "payment_received",
    "policy_issued",
    "payment_received_policy_issued",
    "payment_failed",
    "person_followup",
    "payment_received_no_policy",
    "payment_received_hold_ended",
    "section_ii_offer",
)

REMINDER_BUTTONS = (
    ("see_options", "View policy details"),
    ("remind_later", "Remind me later"),
    ("not_my_car", "Not my car"),
)
MARKETING_REMINDER_BUTTONS = (("see_options", "See renewal options"),) + REMINDER_BUTTONS[1:]
"""The marketing variant keeps its earlier first button; the button id is the same."""


# Intended WhatsApp category per template, and the per-message list rate in rupees, as data.
# The category is what we aim for and write the copy to fit; Meta assigns the real one when the
# template is submitted. Rates are Meta's India list prices from 1 Oct 2026 per delivered
# message, before any BSP mark-up: an estimate, not a bill.
CATEGORY_RATE_INR: dict[str, float] = {"utility": 0.115, "marketing": 0.8631, "service": 0.0}

TEMPLATE_META: dict[str, dict[str, Any]] = {
    name: {"category": category, "rate_inr": CATEGORY_RATE_INR[category]}
    for name, category in (
        ("renewal_first", "utility"),
        ("renewal_followup", "utility"),
        ("renewal_last_week", "utility"),
        ("renewal_lapsed", "utility"),
        ("payment_received", "utility"),
        ("policy_issued", "utility"),
        ("payment_received_policy_issued", "utility"),
        ("payment_failed", "utility"),
        ("person_followup", "utility"),
        ("payment_received_no_policy", "utility"),
        ("payment_received_hold_ended", "utility"),
        # RR-168: mid-term Section II add-on carries the insurer premium and a YES CTA,
        # so it is intended MARKETING (Meta still assigns the live category on submit).
        ("section_ii_offer", "marketing"),
    )
}
"""Reminders are written as utility notices. With RENEWALS_REMINDER_STYLE=marketing they are
marketing (see ``category_for``). ``person_followup`` goes out after the 24-hour window, so it is a template too."""

_MARKETING_REMINDERS = ("renewal_first", "renewal_followup", "renewal_last_week", "renewal_lapsed")


def category_for(name: str) -> str:
    """The intended category of a template under the current RENEWALS_REMINDER_STYLE."""
    if name in _MARKETING_REMINDERS and get_settings().reminder_style == "marketing":
        return "marketing"
    return TEMPLATE_META[name]["category"]


def rate_for(name: str) -> float:
    """The estimated list rate in rupees per delivered message for a template under the current style."""
    return CATEGORY_RATE_INR[category_for(name)]

STOP_LINE = "Reply STOP at any time to stop these messages."
HANDOFF_CALL_LINE = "To talk now, call our 1600 number: 1600-000-0000. (Demo: placeholder number.)"
"""RR-12: the one fixed line the handoff messages end with when RENEWALS_TATA_FIT is on (app.engine.cards_tata)."""
SAMPLE_PROVIDER_REF = "DEMO-PAY-000000"
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


class UnknownTemplate(KeyError):
    """No template has this name."""


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------


def mask_registration(registration: str) -> str:
    """Hide the middle of a registration number: DL3CAB1234 becomes DL3C••1234."""
    plain = "".join(registration.split())
    if len(plain) < 8:
        return plain
    return f"{plain[:4]}••{plain[-4:]}"


def format_date(value: date | str) -> str:
    """A date as people say it: 25 Dec 2026."""
    day = value if isinstance(value, date) else date.fromisoformat(str(value))
    return f"{day.day} {_MONTHS[day.month - 1]} {day.year}"


def rupees(amount: int | float) -> str:
    """Whole rupees with Indian grouping: 750000 becomes ₹7,50,000."""
    digits = str(int(round(amount)))
    sign = "-" if digits.startswith("-") else ""
    digits = digits.lstrip("-")
    if len(digits) > 3:
        head, tail = digits[:-3], digits[-3:]
        groups: list[str] = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        digits = ",".join(groups + [tail])
    return f"{sign}₹{digits}"


def _plural(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


def _panel() -> dict[str, str]:
    """Insurer code to display name, from the active tenant's panel."""
    return {item["code"]: item["name"] for item in catalog.insurers()}


def _record(renewal_row: Mapping[str, Any]) -> dict[str, Any]:
    """The renewal record (the IN item) from a ``renewals`` row."""
    record = renewal_row["record"]
    return json.loads(record) if isinstance(record, (str, bytes)) else dict(record)


class _Facts:
    """The few facts about a renewal that the templates use."""

    def __init__(self, renewal_row: Mapping[str, Any]) -> None:
        record = _record(renewal_row)
        policy, vehicle, dealer = record["policy"], record["vehicle"], record["dealer"]
        self.partner = get_settings().partner_name
        self.first_name = renewal_row["owner_first_name"]
        self.vehicle = f"{vehicle['make']} {vehicle['model']}"
        self.vehicle_masked = f"{self.vehicle} ({mask_registration(vehicle['registration_number'])})"
        self.dealer_name = dealer["dealer_name"]
        self.expiry = date.fromisoformat(str(policy["expiry_date"]))
        self.days_left = (self.expiry - clock.today()).days
        self.insurer_code = policy["insurer_code"]
        self.ncb_percent = int(policy.get("ncb_percent") or 0)
        self.premium_total = policy.get("premium_total") or (policy.get("premium_breakdown") or {}).get("total")


def _intro(facts: _Facts, lead: str) -> str:
    return f"Hi {facts.first_name}, {lead}, the automated renewal assistant of {facts.partner}."


def _message(name: str, text: str, **fields: Any) -> OutboundMessage:
    return OutboundMessage(
        kind="template",
        category="template",
        text=text,
        meta=MessageMeta(answered_by="system", template_name=name),
        **fields,
    )


def _reminder(name: str, text: str, marketing: bool = False) -> OutboundMessage:
    source = MARKETING_REMINDER_BUTTONS if marketing else REMINDER_BUTTONS
    buttons = [Button(id=button_id, title=title) for button_id, title in source]
    return _message(name, text, buttons=buttons)


def _ends_phrase(facts: _Facts, days_left: int) -> str:
    """'ends on 25 Dec 2026, in 30 days', or 'ends tomorrow at midnight, on ...'."""
    when = format_date(facts.expiry)
    if days_left == 1:
        return f"ends tomorrow at midnight, on {when}"
    if days_left == 0:
        return f"ends today at midnight, on {when}"
    return f"ends on {when}, in {_plural(days_left, 'day')}"


# --------------------------------------------------------------------------
# The four reminders: the marketing variant (the earlier, promotional wording, behind
# RENEWALS_REMINDER_STYLE=marketing). The utility wording is further down.
# --------------------------------------------------------------------------


def _connected_car_lines(renewal_row: Mapping[str, Any]) -> list[str]:
    """RR-178: optional OEM driving-score lines when RENEWALS_CONNECTED_CAR_SCORE is on."""
    try:
        from app.policy import connected_car

        viewed = connected_car.view_for(_record(renewal_row))
    except Exception:
        return []
    return list(viewed.lines) if viewed is not None else []


def _renewal_first_marketing(facts: _Facts, **params: Any) -> OutboundMessage:
    days_left = int(params.get("days_left", facts.days_left))
    lines = [
        _intro(facts, "this is Ria"),
        f"The insurance on your {facts.vehicle_masked} {_ends_phrase(facts, days_left)}.",
        f"I can show you renewal prices from {len(_panel())} insurers and help you compare. "
        "It takes about 5 minutes.",
        f"You bought this policy through {facts.dealer_name}.",
    ]
    lines.extend(params.get("connected_car_lines") or [])
    lines.append(STOP_LINE)
    text = "\n".join(lines)
    return _reminder("renewal_first", text, marketing=True)


def _renewal_followup_marketing(facts: _Facts, **params: Any) -> OutboundMessage:
    days_left = int(params.get("days_left", facts.days_left))
    text = "\n".join(
        [
            _intro(facts, "this is Ria again"),
            f"The insurance on your {facts.vehicle_masked} {_ends_phrase(facts, days_left)}.",
            "I can show you renewal prices and help you compare whenever you are ready.",
            STOP_LINE,
        ]
    )
    return _reminder("renewal_followup", text, marketing=True)


def _ncb_countdown_line(facts: _Facts, params: Mapping[str, Any], *, marketing: bool) -> str | None:
    """RR-169 / RR-142: countdown and rupee stake when the bonus can still be kept; nothing when it is already lost.

    The rupee stake is only appended on the countdown path (``days_left_for_bonus`` set). Grafting
    it onto the grace-period sentence matches no WhatsApp Cloud template and the send is refused.
    """
    ncb = int(params.get("ncb_percent", facts.ncb_percent))
    if ncb <= 0 or params.get("ncb_already_lost"):
        return None
    days_left = params.get("days_left_for_bonus")
    stake = params.get("ncb_rupees_at_stake")
    if days_left is not None:
        left = int(days_left)
        if left < 0:
            return None
        stake_bit = f" (about {rupees(int(stake))} on your renewal quote)" if stake not in (None, 0) else ""
        if marketing:
            when = f"in the next {_plural(left, 'day')}" if left > 0 else "today"
            return f"If you renew {when}, your {ncb}% No Claim Bonus is kept{stake_bit}."
        return f"You have {_plural(left, 'day')} left to keep your {ncb}% No Claim Bonus{stake_bit}."
    # Grace-period wording only — no stake clause (must match the approved Cloud template).
    grace = int(params.get("grace_days", get_settings().ncb_grace_days))
    if marketing:
        return f"If you renew within {_plural(grace, 'day')} of the end date, your {ncb}% No Claim Bonus is kept."
    return f"No Claim Bonus is kept only if the policy is renewed within {_plural(grace, 'day')} of expiry."


NO_NCB_LAPSE_FACT = "After the end date the car is not insured."


def _renewal_last_week_marketing(facts: _Facts, **params: Any) -> OutboundMessage:
    days_left = int(params.get("days_left", facts.days_left))
    lines = [
        _intro(facts, "this is Ria"),
        f"The insurance on your {facts.vehicle_masked} {_ends_phrase(facts, days_left)}.",
        "If a policy lapses, the car is not insured. A claim for damage after the end date would not be paid.",
    ]
    # RR-142: do not say the bonus is kept when the owner has none (claim / already lost).
    ncb_line = _ncb_countdown_line(facts, params, marketing=True)
    if ncb_line:
        lines.append(ncb_line)
    elif int(params.get("ncb_percent", facts.ncb_percent)) <= 0:
        pass
    else:
        grace = int(params.get("grace_days", get_settings().ncb_grace_days))
        lines.append(
            f"The No Claim Bonus is kept only if the policy is renewed within {_plural(grace, 'day')}."
        )
    lines.append(STOP_LINE)
    return _reminder("renewal_last_week", "\n".join(lines), marketing=True)


def _renewal_lapsed_marketing(facts: _Facts, **params: Any) -> OutboundMessage:
    lines = [
        _intro(facts, "this is Ria"),
        f"The insurance on your {facts.vehicle_masked} ended on {format_date(facts.expiry)}, "
        "so the car is not insured now.",
        "Third-party cover is required by law to drive.",
    ]
    ncb_line = _ncb_countdown_line(facts, params, marketing=True)
    if ncb_line:
        lines.append(ncb_line)
    elif params.get("ncb_already_lost") or int(params.get("ncb_percent", facts.ncb_percent)) <= 0:
        if facts.ncb_percent > 0 or params.get("ncb_already_lost"):
            lines.append("The No Claim Bonus window for this policy has ended.")
    lines.append("I can help you with the next step.")
    lines.append(STOP_LINE)
    return _reminder("renewal_lapsed", "\n".join(lines), marketing=True)


# --------------------------------------------------------------------------
# The four reminders, utility wording (the default): a factual notice about the
# owner's existing policy. No prices, no offers, no urgency, no ask to renew.
# --------------------------------------------------------------------------


def _renewal_first(facts: _Facts, **params: Any) -> OutboundMessage:
    days_left = int(params.get("days_left", facts.days_left))
    lines = [
        _intro(facts, "this is Ria"),
        f"The insurance policy on your {facts.vehicle_masked} {_ends_phrase(facts, days_left)}.",
        f"You bought this policy through {facts.dealer_name}.",
    ]
    lines.extend(params.get("connected_car_lines") or [])
    lines.append(STOP_LINE)
    return _reminder("renewal_first", "\n".join(lines))


def _renewal_followup(facts: _Facts, **params: Any) -> OutboundMessage:
    days_left = int(params.get("days_left", facts.days_left))
    text = "\n".join(
        [
            _intro(facts, "this is Ria again"),
            f"The insurance policy on your {facts.vehicle_masked} {_ends_phrase(facts, days_left)}.",
            "After the end date the car is not insured. The buttons below show your policy details, "
            "or you can ask to be reminded later.",
            STOP_LINE,
        ]
    )
    return _reminder("renewal_followup", text)


def _renewal_last_week(facts: _Facts, **params: Any) -> OutboundMessage:
    days_left = int(params.get("days_left", facts.days_left))
    lines = [
        _intro(facts, "this is Ria"),
        f"The insurance policy on your {facts.vehicle_masked} {_ends_phrase(facts, days_left)}.",
    ]
    # RR-169 countdown when params carry days/stake; RR-142: skip when the bonus is already gone.
    ncb_line = _ncb_countdown_line(facts, params, marketing=False)
    if ncb_line:
        lines.append(ncb_line)
    elif int(params.get("ncb_percent", facts.ncb_percent)) > 0 and not params.get("ncb_already_lost"):
        grace = int(params.get("grace_days", get_settings().ncb_grace_days))
        lines.append(
            f"No Claim Bonus is kept only if the policy is renewed within {_plural(grace, 'day')} of expiry."
        )
    else:
        # RR-142 / PRD 4.3 step 3, "one fact: what a lapse means": true for an owner with no bonus to keep.
        lines.append(NO_NCB_LAPSE_FACT)
    lines.append(STOP_LINE)
    return _reminder("renewal_last_week", "\n".join(lines))


def _renewal_lapsed(facts: _Facts, **params: Any) -> OutboundMessage:
    lines = [
        _intro(facts, "this is Ria"),
        f"The insurance policy on your {facts.vehicle_masked} ended on {format_date(facts.expiry)}, "
        "so the car is not insured now.",
        "Third-party cover is required by law to drive.",
    ]
    ncb_line = _ncb_countdown_line(facts, params, marketing=False)
    if ncb_line and params.get("days_left_for_bonus") is not None:
        # RR-169 countdown + stake; still name the expiry for the record.
        lines.append(f"{ncb_line} Your policy expired on {format_date(facts.expiry)}.")
    elif params.get("ncb_already_lost"):
        lines.append(
            f"The No Claim Bonus window for this policy has ended; your policy expired on {format_date(facts.expiry)}."
        )
    elif int(params.get("ncb_percent", facts.ncb_percent)) > 0:
        grace = int(params.get("grace_days", get_settings().ncb_grace_days))
        lines.append(
            f"No Claim Bonus is kept only if the policy is renewed within {_plural(grace, 'day')} of expiry; "
            f"your policy expired on {format_date(facts.expiry)}."
        )
    lines.append("The buttons below show your policy details.")
    lines.append(STOP_LINE)
    return _reminder("renewal_lapsed", "\n".join(lines))


# --------------------------------------------------------------------------
# The four transactional templates
# --------------------------------------------------------------------------


def _payment_received(facts: _Facts, **params: Any) -> OutboundMessage:
    amount = params.get("amount", facts.premium_total or 0)
    reference = params.get("provider_ref", SAMPLE_PROVIDER_REF)
    text = f"Payment of {rupees(amount)} received. Reference {reference}. (Demo: simulated payment.)"
    return _message("payment_received", text)


def _payment_received_no_policy(facts: _Facts, **params: Any) -> OutboundMessage:
    """RR-104: the receipt for a payment confirmed after its renewal was closed. It says that no policy
    follows, and it is a template, so it goes out whether or not the 24-hour window is open."""
    amount = params.get("amount", facts.premium_total or 0)
    reference = params.get("provider_ref", SAMPLE_PROVIDER_REF)
    text = (
        f"Payment of {rupees(amount)} received. Reference {reference}. "
        "This renewal was closed before the payment was confirmed, so no policy has been issued. "
        f"A member of the {facts.partner} team will contact you about the payment. (Demo: simulated payment.)"
    )
    return _message("payment_received_no_policy", text)


def _payment_received_hold_ended(facts: _Facts, **params: Any) -> OutboundMessage:
    """RR-105: the receipt for a payment confirmed after its price hold ended. No policy is issued at the
    price that is no longer held; a person decides. A template, so it goes out with the window closed."""
    amount = params.get("amount", facts.premium_total or 0)
    reference = params.get("provider_ref", SAMPLE_PROVIDER_REF)
    text = (
        f"Payment of {rupees(amount)} received. Reference {reference}. "
        "The price hold had ended before the payment was confirmed, so no policy has been issued. "
        f"A member of the {facts.partner} team will contact you about the payment. (Demo: simulated payment.)"
    )
    return _message("payment_received_hold_ended", text)


def policy_figures(facts: _Facts, params: Mapping[str, Any]) -> tuple[str, Any, Any, str]:
    """(insurer name, period start, period end, policy number) of the policy_issued template; shared with app.i18n.templates."""
    insurer = params.get("insurer") or params.get("insurer_name") or facts.insurer_code
    insurer = _panel().get(insurer, insurer)
    start = params.get("period_start") or facts.expiry + timedelta(days=1)
    end = params.get("period_end") or facts.expiry + timedelta(days=365)
    number = params.get("policy_number") or f"DEMO-{facts.insurer_code}-{facts.expiry.year}-000000"
    return insurer, start, end, number


def _policy_issued(facts: _Facts, **params: Any) -> OutboundMessage:
    insurer, start, end, number = policy_figures(facts, params)
    document_url = params.get("document_url")

    first = f"Your policy is issued. {insurer}, policy number {number}, valid {format_date(start)} to {format_date(end)}."
    if document_url:
        first += " The policy document is attached."
    lines = [
        first,
        "(Demo: issued by the simulator, standing in for the v2.0 platform. This is a sample policy, not a real one.)",
        f"Renewed through {facts.dealer_name}. Reply here any time if you need help.",
    ]
    person_line = params.get("person_line")
    if person_line:
        lines.insert(1, person_line)
    text = "\n".join(lines)
    fields: dict[str, Any] = {"buttons": [Button(id="report_claim", title="Report a claim")]}
    if document_url:
        fields["document_url"] = document_url
        fields["document_name"] = params.get("document_name") or f"{number}.pdf"
    return _message("policy_issued", text, **fields)


def _payment_received_policy_issued(facts: _Facts, **params: Any) -> OutboundMessage:
    """The receipt and the policy message as one utility message (RR-96).

    Used when the policy is issued in the same minute as the payment is confirmed. The text is the
    receipt, then the policy message, word for word; the buttons and the document are the policy's.
    """
    receipt = _payment_received(facts, **params)
    issued = _policy_issued(facts, **params)
    text = f"{receipt.text}\n{issued.text}"
    fields: dict[str, Any] = {"buttons": issued.buttons}
    if issued.document_url:
        fields["document_url"] = issued.document_url
        fields["document_name"] = issued.document_name
    return _message("payment_received_policy_issued", text, **fields)


def _payment_failed(facts: _Facts, **params: Any) -> OutboundMessage:
    text = "The payment did not go through. No money was taken.\nYou can try again with the same payment link."
    return _message(
        "payment_failed",
        text,
        link_title=params.get("link_title") or "Try payment again",
        link_url=params.get("pay_url") or params.get("link_url"),
    )


def _person_followup(facts: _Facts, **params: Any) -> OutboundMessage:
    text = (
        f"Hi {facts.first_name}, a member of the {facts.partner} team has an update on the renewal "
        f"of your {facts.vehicle}. Reply here to continue."
    )
    return _message("person_followup", text)


def _section_ii_offer(facts: _Facts, **params: Any) -> OutboundMessage:
    """RR-168 preview helper. Live campaign sends use ``addon_campaign.build_offer_message``."""
    from app.models import Button

    insurer = str(params.get("insurer_name") or _panel().get(facts.insurer_code) or facts.insurer_code)
    cover = str(params.get("cover_label") or "occupant cover")
    premium = params.get("premium_inr")
    amount = rupees(int(premium)) if premium is not None else "₹{insurer figure}"
    text = "\n".join(
        [
            f"Hi {facts.first_name}, this is Ria.",
            f"Your {facts.vehicle_masked} is on third-party cover with {insurer} today.",
            f"You can add {cover} (Section II) mid-term for {amount} "
            "(premium set by your insurer; Halley does not price this).",
            "Reply YES to add it from the time of your reply, or tap Not now.",
            STOP_LINE,
        ]
    )
    return _message(
        "section_ii_offer",
        text,
        buttons=[
            Button(id="section_ii:yes", title="Yes, add cover"),
            Button(id="section_ii:no", title="Not now"),
        ],
    )


_MARKETING_REGISTRY: dict[str, Callable[..., OutboundMessage]] = {
    "renewal_first": _renewal_first_marketing,
    "renewal_followup": _renewal_followup_marketing,
    "renewal_last_week": _renewal_last_week_marketing,
    "renewal_lapsed": _renewal_lapsed_marketing,
}

_REGISTRY: dict[str, Callable[..., OutboundMessage]] = {
    "renewal_first": _renewal_first,
    "renewal_followup": _renewal_followup,
    "renewal_last_week": _renewal_last_week,
    "renewal_lapsed": _renewal_lapsed,
    "payment_received": _payment_received,
    "policy_issued": _policy_issued,
    "payment_received_policy_issued": _payment_received_policy_issued,
    "payment_failed": _payment_failed,
    "person_followup": _person_followup,
    "payment_received_no_policy": _payment_received_no_policy,
    "payment_received_hold_ended": _payment_received_hold_ended,
    "section_ii_offer": _section_ii_offer,
}


def render(name: str, renewal_row: Mapping[str, Any], **params: Any) -> OutboundMessage:
    """Fill the template ``name`` for this renewal.

    ``renewal_row`` is a ``renewals`` row (it needs ``owner_first_name`` and
    ``record``). Reminders work out the days left from the clock; pass
    ``days_left`` to override. Transactional templates take their figures as
    parameters: ``amount`` and ``provider_ref`` (payment_received, payment_received_no_policy,
    payment_received_hold_ended);
    ``insurer``, ``policy_number``, ``period_start``, ``period_end``,
    ``document_url``, ``document_name`` (policy_issued);
    all of those together (payment_received_policy_issued); ``pay_url``
    (payment_failed).
    """
    try:
        builder = _REGISTRY[name]
    except KeyError:
        raise UnknownTemplate(f"There is no template called '{name}'.") from None
    if name in _MARKETING_REGISTRY and get_settings().reminder_style == "marketing":
        builder = _MARKETING_REGISTRY[name]
    facts = _Facts(renewal_row)
    # RR-178: append the imported OEM score / OD benefit on the first reminder when the flag is on.
    if name == "renewal_first" and "connected_car_lines" not in params:
        params = {**params, "connected_car_lines": _connected_car_lines(renewal_row)}
    message = builder(facts, **params)
    # RR-74: Hindi/Marathi body when the owner picked one; English (no language chosen) is returned untouched.
    try:
        lang = renewal_row["language"]
    except (KeyError, IndexError, TypeError):
        lang = None
    if lang in ("hi", "mr"):
        from app.i18n.templates import localise

        message = localise(name, message, facts, lang, params)
    return message
