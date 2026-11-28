"""Hindi and Marathi bodies of the eight WhatsApp templates. All strings pending native-speaker review.

``localise`` takes the English message the template builder made and returns it with the owner's language: same name, same
buttons' ids, same link and document. Anything it cannot translate is left as the English message.
"""
from __future__ import annotations

from typing import Any

from app.channel.templates import format_date
from app.i18n import normalise, t
from app.models import Button, OutboundMessage

REMINDERS = ("renewal_first", "renewal_followup", "renewal_last_week", "renewal_lapsed")


def _ends(facts: Any, lang: str, days_left: int) -> str:
    date = format_date(facts.expiry)
    if days_left == 1:
        return t("tpl.ends_tomorrow", lang, vehicle=facts.vehicle_masked, date=date)
    if days_left == 0:
        return t("tpl.ends_today", lang, vehicle=facts.vehicle_masked, date=date)
    return t("tpl.ends_in", lang, vehicle=facts.vehicle_masked, date=date, days=days_left)


def _body(name: str, facts: Any, lang: str, english: OutboundMessage, params: dict[str, Any]) -> list[str] | None:
    from app.config import get_settings
    days_left = int(params.get("days_left", facts.days_left))
    intro = lambda key: t("tpl.intro", lang, first_name=facts.first_name, partner=facts.partner, name=t(key, lang))  # noqa: E731
    date = format_date(facts.expiry)
    stop = t("tpl.stop", lang)
    if name == "renewal_first":
        return [intro("tpl.name_first"), _ends(facts, lang, days_left), t("tpl.expires", lang, date=date),
                t("tpl.bought_through", lang, dealer=facts.dealer_name), stop]
    if name == "renewal_followup":
        return [intro("tpl.name_again"), _ends(facts, lang, days_left), t("tpl.followup_body", lang), stop]
    if name == "renewal_last_week":
        grace = int(get_settings().ncb_grace_days)
        return [intro("tpl.name_first"), _ends(facts, lang, days_left), t("tpl.expires", lang, date=date),
                t("tpl.ncb_grace", lang, grace=grace), stop]
    if name == "renewal_lapsed":
        lines = [intro("tpl.name_first"), t("tpl.lapsed", lang, vehicle=facts.vehicle_masked, date=date),
                 t("tpl.third_party_law", lang)]
        if int(params.get("ncb_percent", facts.ncb_percent)) > 0:
            lines.append(t("tpl.ncb_grace", lang, grace=int(params.get("grace_days", get_settings().ncb_grace_days))))
        return lines + [t("tpl.buttons_below", lang), stop]
    if name == "payment_received":
        from app.channel.templates import SAMPLE_PROVIDER_REF, rupees
        amount = params.get("amount", facts.premium_total or 0)
        return [t("tpl.payment_received", lang, amount=rupees(amount), reference=params.get("provider_ref", SAMPLE_PROVIDER_REF))]
    if name == "policy_issued":
        return None            # built from the English message's own figures below
    if name == "payment_failed":
        return [t("tpl.payment_failed", lang)]
    if name == "person_followup":
        return [t("tpl.person_followup", lang, first_name=facts.first_name, partner=facts.partner, vehicle=facts.vehicle)]
    return None


def localise(name: str, message: OutboundMessage, facts: Any, language: str | None, params: dict[str, Any]) -> OutboundMessage:
    """The message in Hindi or Marathi; the same message when the language is English or the template has no translation."""
    lang = normalise(language)
    if lang == "en":
        return message
    if name == "policy_issued":
        from datetime import timedelta
        from app.channel.templates import _panel
        insurer = params.get("insurer") or params.get("insurer_name") or facts.insurer_code
        insurer = _panel().get(insurer, insurer)
        start = params.get("period_start") or facts.expiry + timedelta(days=1)
        end = params.get("period_end") or facts.expiry + timedelta(days=365)
        number = params.get("policy_number") or f"DEMO-{facts.insurer_code}-{facts.expiry.year}-000000"
        first = t("tpl.policy_issued", lang, insurer=insurer, number=number, start=format_date(start), end=format_date(end))
        if params.get("document_url"):
            first += " " + t("tpl.policy_doc", lang)
        lines = [first, t("tpl.policy_demo", lang), t("tpl.policy_footer", lang, dealer=facts.dealer_name)]
    else:
        lines = _body(name, facts, lang, message, params)
        if not lines:
            return message
    changes: dict[str, Any] = {"text": "\n".join(lines)}
    if message.buttons:
        changes["buttons"] = [Button(id=b.id, title=t(f"tpl.btn.{b.id}", lang) if f"tpl.btn.{b.id}" in _keys(lang) else b.title)
                              for b in message.buttons]
    if message.link_title:
        changes["link_title"] = t("tpl.link_retry", lang)
    return message.model_copy(update=changes)


def _keys(lang: str):
    from app.i18n import table
    return table(lang)
