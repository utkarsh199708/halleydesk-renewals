"""Ordering, shortlist and comparison of like-for-like quotes (PRD section 5, rules R-9, FR-28 to FR-31, FR-62).

These functions use only facts: premium, the owner's current insurer, the dealer's
workshop list and the panel's service figures. No function here takes a commission,
payout or sort-by input, and the labels are computed, never opinions.

``order`` and ``shortlist`` apply the broker's approved ranking rule file (RR-71, see
``app.quotes.ranking_rules``): it is the only thing that orders insurers besides price. Each
call on a stored quote set logs the rule version and the reason each insurer was shown.
"""

from __future__ import annotations

from typing import Any

from app.config import get_settings
from app.models import PremiumBreakdown, Quote, QuoteSet
from app.quotes import catalog, neutrality, pricing, ranking_rules
from app.quotes.rules import as_record

LABEL_LOWEST = "lowest premium"
LABEL_LOWEST_ANSWERED = "lowest of the insurers that answered"
LABEL_CURRENT = "your current insurer"
LABEL_CASHLESS = "cashless at your dealer's workshop"
LABEL_CLAIMS = "highest share of claims paid"
LABEL_GARAGES = "largest garage network"
CLOSING_LINE = "The choice is yours."
SHORTLIST_LOWEST_COUNT = 3  # what version 1 of the ranking rule file says; the file decides


def _total(quote: Quote) -> int:
    return int(quote.premium.total or 0)


def _by_price(quotes: list[Quote]) -> list[Quote]:
    """Lowest premium first; equal premiums by insurer code so the order never changes between runs."""
    return sorted(quotes, key=lambda q: (_total(q), q.insurer_code))


def order(quote_set: QuoteSet, current_insurer_code: str | None) -> list[Quote]:
    """Every insurer that answered, in the order of the rule file in force.

    Version 1 (and the built-in order) is the current insurer first, then premium from low to high.
    """
    decision = neutrality.disclose_next_best(ranking_rules.decide_order(quote_set, current_insurer_code))
    ranking_rules.record_decision(decision)
    return decision.quotes


def shortlist(quote_set: QuoteSet, current_insurer_code: str | None, also: str | None = None) -> list[Quote]:
    """The insurers shown first, by the rule file in force: in version 1 the current insurer, then the
    three lowest premiums among the rest. When an insurer of the broker's group leads, the next-best
    option from outside the group is shown too (RR-72, ``app.quotes.neutrality``).

    ``also`` (an insurer code, or a name the owner typed) appends that one insurer when
    it answered and is not already there. The rule file is the only other input.
    """
    decision = neutrality.disclose_next_best(ranking_rules.decide_shortlist(quote_set, current_insurer_code, also))
    ranking_rules.record_decision(decision)
    return decision.quotes


def _figure_view(figure: Any) -> dict[str, Any] | None:
    """A service figure as {value, label}, or None when the panel has no value."""
    if figure is None or figure.value is None:
        return None
    return {"value": figure.value, "label": figure.label or "sample figure"}


def _leaders(quotes: list[Quote], show_service_facts: bool) -> dict[str, set[str]]:
    """Which insurer codes lead on each computed label, across every quote that answered."""
    leaders: dict[str, set[str]] = {"lowest": set(), "claims": set(), "garages": set()}
    if not quotes:
        return leaders
    low = min(_total(q) for q in quotes)
    leaders["lowest"] = {q.insurer_code for q in quotes if _total(q) == low}
    if show_service_facts:
        for key, attr in (("claims", "claims_paid"), ("garages", "garages")):
            known = [(getattr(q, attr).value, q.insurer_code) for q in quotes if getattr(q, attr) and getattr(q, attr).value is not None]
            if known:
                best = max(value for value, _ in known)
                leaders[key] = {code for value, code in known if value == best}
    return leaders


def compare(quote_set: QuoteSet, record: Any, insurer_codes: list[str] | None = None) -> dict[str, Any]:
    """Facts and computed labels for the chosen insurers (all that answered when none are given).

    Options keep the order of ``insurer_codes``. Each has the premium, the labels it earns, the
    rupee difference against the lowest premium and against the current insurer, the dealer-
    workshop fact (left out when the dealer record has no list) and the service figures (left
    out when RENEWALS_SHOW_SERVICE_FACTS is false; the workshop fact stays).
    """
    rec = as_record(record)
    show_facts = get_settings().show_service_facts
    current_code = rec.policy.insurer_code
    quotes = quote_set.quotes
    leaders = _leaders(quotes, show_facts)
    lowest = min((_total(q) for q in quotes), default=None)
    current = next((q for q in quotes if q.insurer_code == current_code), None)
    lowest_label = LABEL_LOWEST_ANSWERED if quote_set.unanswered else LABEL_LOWEST

    if insurer_codes is None:
        chosen = order(quote_set, current_code)
    else:
        by_code = {q.insurer_code: q for q in quotes}
        seen: set[str] = set()
        chosen = []
        for code in insurer_codes:
            if code in by_code and code not in seen:
                seen.add(code)
                chosen.append(by_code[code])

    options: list[dict[str, Any]] = []
    for quote in chosen:
        labels: list[str] = []
        if quote.insurer_code in leaders["lowest"]:
            labels.append(lowest_label)
        if quote.insurer_code == current_code:
            labels.append(LABEL_CURRENT)
        if quote.cashless_at_dealer_workshop:
            labels.append(LABEL_CASHLESS)
        if quote.insurer_code in leaders["claims"]:
            labels.append(LABEL_CLAIMS)
        if quote.insurer_code in leaders["garages"]:
            labels.append(LABEL_GARAGES)
        option: dict[str, Any] = {
            "quote_id": quote.quote_id,
            "insurer_code": quote.insurer_code,
            "insurer_name": quote.insurer_name,
            "premium": _total(quote),
            "labels": labels,
            "is_current_insurer": quote.insurer_code == current_code,
            "difference_vs_lowest": _total(quote) - lowest if lowest is not None else None,
            "difference_vs_current": _total(quote) - _total(current) if current is not None else None,
        }
        if quote.cashless_at_dealer_workshop is not None:
            option["cashless_at_dealer_workshop"] = bool(quote.cashless_at_dealer_workshop)
        if show_facts:
            for key, figure in (("claims_paid", quote.claims_paid), ("garages", quote.garages)):
                view = _figure_view(figure)
                if view is not None:
                    option[key] = view
        options.append(option)

    return {
        "cover_type": quote_set.cover_type,
        "addons": list(quote_set.addons),
        "idv": quote_set.idv,
        "answered": len(quotes),
        "panel_size": len(quotes) + len(quote_set.unanswered),
        "unanswered": [catalog.insurer_name(code) for code in quote_set.unanswered],
        "lowest_label": lowest_label,
        "lowest_premium": lowest,
        "current_insurer_code": current_code,
        "current_insurer_answered": current is not None,
        "dealer_name": rec.dealer.dealer_name,
        "workshop_list_known": rec.dealer.workshop_cashless_insurers is not None,
        "show_service_facts": show_facts,
        "options": options,
    }


def _leader_view(quote: Quote, **extra: Any) -> dict[str, Any]:
    return {"insurer_code": quote.insurer_code, "insurer_name": quote.insurer_name, "premium": _total(quote), **extra}


def help_me_choose(quote_set: QuoteSet, record: Any) -> dict[str, Any]:
    """The four facts of the fixed 'Help me choose' card (PRD 4.9). It does not re-sort and does not pick.

    Keys: ``lowest_premium``, ``cashless_at_dealer_workshop`` (left out when the dealer record has
    no list), ``highest_claims_paid`` (left out when service facts are hidden or unknown),
    ``current_insurer`` and ``closing`` ("The choice is yours.").
    """
    rec = as_record(record)
    show_facts = get_settings().show_service_facts
    quotes = quote_set.quotes
    card: dict[str, Any] = {"closing": CLOSING_LINE, "answered": len(quotes), "panel_size": len(quotes) + len(quote_set.unanswered)}

    if quotes:
        cheapest = _by_price(quotes)[0]
        label = LABEL_LOWEST_ANSWERED if quote_set.unanswered else LABEL_LOWEST
        card["lowest_premium"] = _leader_view(cheapest, label=label)
    else:
        card["lowest_premium"] = None

    names = rec.dealer.workshop_cashless_insurers
    if names is not None:
        card["cashless_at_dealer_workshop"] = {
            "dealer_name": rec.dealer.dealer_name,
            "insurers": [{"insurer_code": q.insurer_code, "insurer_name": q.insurer_name, "premium": _total(q)}
                         for q in _by_price(quotes) if q.cashless_at_dealer_workshop],
        }

    if show_facts:
        known = [q for q in quotes if q.claims_paid is not None and q.claims_paid.value is not None]
        if known:
            top = sorted(known, key=lambda q: (-float(q.claims_paid.value), q.insurer_code))[0]
            card["highest_claims_paid"] = _leader_view(top, value=top.claims_paid.value, figure_label=top.claims_paid.label)

    current = next((q for q in quotes if q.insurer_code == rec.policy.insurer_code), None)
    card["current_insurer"] = {
        "insurer_code": rec.policy.insurer_code,
        "insurer_name": catalog.insurer_name(rec.policy.insurer_code),
        "answered": current is not None,
        "premium": _total(current) if current is not None else None,
    }
    return card


def _adds_up(breakdown: PremiumBreakdown) -> bool:
    """Do the lines of a breakdown sum to its net and total? A record whose lines do not cannot be explained."""
    net = breakdown.own_damage - breakdown.ncb_discount + breakdown.addons + breakdown.third_party
    return net == breakdown.net and net + breakdown.gst == breakdown.total


_LINE_LABELS = (
    ("own_damage", "Own damage", 1),
    ("ncb_discount", "No Claim Bonus discount", -1),
    ("addons", "Add-ons", 1),
    ("third_party", "Third-party cover", 1),
    ("gst", "GST", 1),
)


def explain_price_change(record: Any, quote_set: QuoteSet) -> dict[str, Any]:
    """Why this year's price for the current insurer differs from last year's, line by line.

    The lines (own damage, bonus discount, add-ons, third party, GST) carry signed amounts as
    they count towards the total, and their ``change`` values add up exactly to ``difference``
    (this year's total minus last year's). Last year's figures come from the record when it has a
    breakdown; otherwise they are worked out from the sample rate card and ``generated`` is true
    (D-13). When neither works, ``available`` is false.
    """
    rec = as_record(record)
    code = rec.policy.insurer_code
    current = next((q for q in quote_set.quotes if q.insurer_code == code), None)
    if current is None:
        return {"available": False, "reason": "no price this year from the current insurer"}

    previous: PremiumBreakdown | None = rec.policy.premium_breakdown
    generated = False
    if previous is None or not previous.total or not _adds_up(previous):
        try:
            previous = pricing.price_previous_term(rec)
        except ValueError:
            return {"available": False, "reason": "last year's figures cannot be worked out"}
        generated = True

    lines: list[dict[str, Any]] = []
    for key, label, sign in _LINE_LABELS:
        before = sign * int(getattr(previous, key))
        after = sign * int(getattr(current.premium, key))
        lines.append({"key": key, "label": label, "previous": before, "new": after, "change": after - before})

    previous_total, new_total = int(previous.total), int(current.premium.total)
    return {
        "available": True,
        "generated": generated,
        "insurer_code": code,
        "insurer_name": current.insurer_name,
        "previous_total": previous_total,
        "new_total": new_total,
        "difference": new_total - previous_total,
        "lines": lines,
        "previous_idv": rec.policy.idv,
        "new_idv": quote_set.idv,
        "previous_ncb_percent": rec.policy.ncb_percent,
        "new_ncb_percent": quote_set.ncb_percent,
        "previous_addons": list(rec.policy.addons),
        "new_addons": list(quote_set.addons),
    }
