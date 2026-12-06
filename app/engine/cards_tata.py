"""The Tata-fit demo fixes (RR-12), behind ``RENEWALS_TATA_FIT``. Off by default: the cards are then as before.

With the flag on:

1. ``prices_card`` is the four-section price card: what you pay, what is covered, what is not covered and how it
   compares. The option list (Choose rows and the rest) is the same list as on the standard card. Each insurer's
   Customer Information Sheet (CIS) has a hook, ``cis_link``; until a link is loaded into ``CIS_LINKS`` it gives
   a placeholder address and the card says it is a placeholder.
2. Claims-paid and garage figures are shown only when the panel names a source for them (``sourced_only``); a
   sample figure is left out, not labelled. The assistant is not given one either: ``for_the_assistant`` filters
   every tool result, and takes out the claims-paid or garage ranking read from sample figures. A price factor is never shown, except as one neutral sentence when the
   panel names a ``price_factor_source`` for every insurer shown (no panel row has one today).
3. An own-damage-only card opens with a line that says so and gives the end date of the separate third-party
   cover: the ``tp_expiry_date`` on the record when there is one, else three years from the registration date for
   a car registered from September 2018 (long-term third-party cover). A date in the past is not guessed at.
4. The handoff messages end with one fixed line, ``app.channel.templates.HANDOFF_CALL_LINE`` (the 1600 number,
   a placeholder for now), through ``with_call_line``.

Every word is fixed here, in English; a key another language lacks is shown in English. Nothing here decides a
price, a rule or an order: the prices, the shortlist and the figures come from ``app.quotes`` as before.
"""

from __future__ import annotations

import logging
import os
import re
from datetime import date, timedelta
from typing import Any, Iterable, Mapping, Sequence

from app import clock
from app.channel.limits import MAX_BUTTON_TITLE
from app.channel.templates import HANDOFF_CALL_LINE, format_date, rupees
from app.config import get_settings
from app.engine import cards
from app.models import OutboundMessage, Quote, QuoteSet
from app.quotes import catalog, compare

log = logging.getLogger(__name__)

FLAG = "RENEWALS_TATA_FIT"
_ON = ("1", "true", "yes", "on")
_OFF = ("", "0", "false", "no", "off")

CIS_PLACEHOLDER_URL = "https://example.com/cis-placeholder"
"""Where a CIS link points until the insurer's own sheet is loaded. A placeholder: it is not a real sheet."""

CIS_LINKS: dict[str, str] = {}
"""Insurer code -> the address of that insurer's Customer Information Sheet. Empty in the demo."""

LONG_TERM_TP_FROM = date(2018, 9, 1)
"""Cars registered from this date carry three years of third-party cover from the registration date."""

SAMPLE_LABEL = "sample figure"
SOURCE_PUBLISHERS = (
    "irdai", "irda", "insurance regulatory and development authority", "gi council", "general insurance council",
    "public disclosure", "public disclosures", "annual report",
)
"""A source name must name one of these (as whole words, lower case, punctuation out, dotted initials joined:
"I.R.D.A.I." reads as "irdai"): the regulator, the GI Council, an insurer's public disclosure or annual report."""

PLACEHOLDER_SOURCES = frozenset({
    "n a", "na", "none", "nil", "null", "unknown", "tbd", "tba", "tbc", "todo", "sample", "samples", "placeholder",
    "placeholders", "not known", "not available", "not applicable", "dummy", "test", "testing", "estimate",
    "estimated", "estimates", "example", "demo", "fake", "xxx", "mock", "illustrative", "hypothetical", "made up",
    "guess", "lorem", "ipsum", "pending", "to be confirmed", "draft",
})
"""Words and phrases that mark a source name as no source, even beside a publisher ("mock IRDAI annual report").
Compared as whole words, like ``SOURCE_PUBLISHERS``."""

NO_SOURCED_FIGURE = {
    "en": "I do not have a published claims-paid share or garage count for these insurers, so I can't compare them on that.",
    "hinglish": (
        "In insurers ke liye mere paas claims-paid share ya garage count ka koi published figure nahi hai, "
        "isliye main us par compare nahi kar sakti."
    ),
}
"""The line the assistant is given (and the simulated reply states) when the flag hides every service figure."""

_SERVICE_FIGURES = ("claims_paid", "garages")
_SORT_KINDS = {"claims": "claims_paid", "garages": "garages"}
_SERVICE_RANKINGS = {"claims_paid": ("highest_claims_paid_overall", compare.LABEL_CLAIMS),
                     "garages": ("largest_network_overall", compare.LABEL_GARAGES)}

STRINGS: dict[str, str] = {
    # Section headings.
    "head.pay": "What you pay",
    "head.covered": "What is covered",
    "head.not_covered": "What is not covered",
    "head.compares": "How it compares",
    # 3. The own-damage hero line.
    "hero.od_known": (
        "Own damage only: these prices cover damage to your own car. Your third-party cover is a separate policy "
        "that runs until {tp_date}{how}. It is not part of these prices."
    ),
    "hero.od_ended": (
        "Own damage only: these prices cover damage to your own car. Your separate third-party policy ended on "
        "{tp_date}; third-party cover is required by law to drive. It is not part of these prices."
    ),
    "hero.od_unknown": (
        "Own damage only: these prices cover damage to your own car. Third-party cover is a separate policy, "
        "and I do not have its end date on record; please check it. It is not part of these prices."
    ),
    "hero.od_worked_out": (
        " (worked out from the registration date: a new car carries three years of third-party cover)"
    ),
    # What you pay.
    "pay.hold": "Prices include GST and are held until {hold}.",
    # What is covered.
    "covered.comprehensive": (
        "Damage to your car (accident, fire, theft, flood and similar events) and your legal liability to other "
        "people and their property (third party)."
    ),
    "covered.own_damage": (
        "Damage to your car (accident, fire, theft, flood and similar events). Liability to other people stays "
        "with your separate third-party policy."
    ),
    "covered.third_party": "Your legal liability for injury to other people and damage to their property (third party).",
    "covered.addons": "Add-ons: {addons}.",
    "covered.idv": "Insured value: {idv}, the most paid if the car is stolen or cannot be repaired.",
    "addon.zero_dep": "zero depreciation (no deduction for wear on replaced parts)",
    "addon.roadside_assistance": "roadside assistance (help if the car breaks down)",
    "addon.engine_protect": "engine protect (engine damage from water or an oil leak)",
    "addon.consumables": "consumables cover (oil, nuts, bolts and similar items used in a repair)",
    # What is not covered.
    "not.base": (
        "Normal wear and tear, mechanical or electrical breakdown, driving without a valid licence or under the "
        "influence of alcohol or drugs, and anything outside the policy period."
    ),
    "not.third_party": "Damage to your own car, or its theft, and anything outside the policy period.",
    "not.zero_dep": "Without zero depreciation, depreciation on replaced parts is taken off a claim.",
    "not.engine_protect": "Without engine protect, engine damage from water getting in is not covered.",
    "not.consumables": "Without consumables cover, oil, nuts, bolts and similar items are not paid in a claim.",
    "not.wording": "The insurer's policy wording decides what is covered; this is a short summary.",
    # How it compares.
    "compares.rule": (
        "I am showing {shown} of {panel} insurers by a fixed rule: your current insurer, then the three lowest premiums."
    ),
    "compares.rule_also": (
        "I am showing {shown} of {panel} insurers by a fixed rule: your current insurer, then the three lowest "
        "premiums, and {insurer} because you named it."
    ),
    "compares.current_lowest": "In plain words: {current}, your current insurer, has the lowest premium of these {count}: {premium}.",
    "compares.lowest_only": "In plain words: {low} has the lowest premium of these {count}: {premium}.",
    "compares.claims": "Claims paid, where a source is named: {figures}.",
    "compares.garages": "Cashless garages, where a source is named: {figures}.",
    "compares.figure": "{insurer} {value} ({label})",
    "compares.factors": "Each insurer sets its own rate for the same cover (Source: {sources}).",
    "compares.cis_one": (
        "Customer Information Sheet (CIS) of each insurer, setting out the cover in a standard form: "
        "{url} (placeholder link)."
    ),
    "compares.cis_head": "Customer Information Sheet (CIS) of each insurer, setting out the cover in a standard form:",
    "compares.cis_row": "• {insurer}: {url}",
    "compares.cis_row_placeholder": "• {insurer}: {url} (placeholder link)",
    "compares.end": "This is information to help you choose, not advice. (Demo: sample prices.)",
}
"""Every owner-facing line of the Tata-fit card, in English (listed for compliance review)."""

_ADDON_ORDER = ("zero_dep", "roadside_assistance", "engine_protect", "consumables")
_MISSING_ADDON_LINES = ("zero_dep", "engine_protect", "consumables")


# --------------------------------------------------------------------------
# The flag and the hooks
# --------------------------------------------------------------------------


def enabled() -> bool:
    """True when RENEWALS_TATA_FIT is on. Read on every call; an unknown value counts as off."""
    raw = (os.environ.get(FLAG) or "").strip().lower()
    if raw in _ON:
        return True
    if raw not in _OFF:
        log.warning("%s=%r is not a yes or no; the Tata-fit cards stay off.", FLAG, raw)
    return False


def with_call_line(text: str) -> str:
    """The handoff text with the fixed 1600-number line at the end when the flag is on; unchanged when it is off."""
    return f"{text} {HANDOFF_CALL_LINE}" if enabled() else text


def cis_link(insurer_code: str) -> str:
    """The address of this insurer's Customer Information Sheet: the loaded one, else the placeholder."""
    return CIS_LINKS.get(insurer_code) or CIS_PLACEHOLDER_URL


def is_sourced(figure: Mapping[str, Any] | None) -> bool:
    """True for a {value, label} figure whose label names a source: 'Source: <name>, <year>' where the name names a
    publisher on ``SOURCE_PUBLISHERS`` and holds no word of ``PLACEHOLDER_SOURCES``. 'sample figure' in any case,
    a blank name and any other label are not sourced."""
    if not figure or figure.get("value") is None:
        return False
    label = figure.get("label")
    if not isinstance(label, str) or label.strip().lower() == SAMPLE_LABEL:
        return False
    head, colon, rest = label.strip().partition(":")
    if not colon or head.strip().lower() != "source":
        return False
    name = rest.rsplit(",", 1)[0] if "," in rest else rest
    plain = " ".join(re.sub(r"[^a-z0-9]+", " ", name.lower()).split())
    plain = re.sub(r"\b[a-z](?: [a-z]\b)+", lambda run: run.group().replace(" ", ""), plain)  # "t b d" -> "tbd"
    padded = f" {plain} "
    if any(f" {word} " in padded for word in PLACEHOLDER_SOURCES):
        return False
    return any(f" {publisher} " in padded for publisher in SOURCE_PUBLISHERS)


def for_the_assistant(result: Any, language: str = cards.DEFAULT_LANGUAGE) -> Any:
    """A tool result as the assistant may see it. Flag off: the result itself, untouched.

    Flag on: a copy with every claims-paid or garage figure that ``is_sourced`` rejects taken out, wherever it sits.
    When one of a kind was taken out, the ranking read from that kind goes too (``highest_claims_paid_overall`` or
    ``largest_network_overall``, and its label on each option), since it was read from sample figures. A result that
    lost a figure says so in ``service_figures_hidden`` and ``service_figures_note`` (``NO_SOURCED_FIGURE``).
    """
    if not enabled() or not isinstance(result, (dict, list)):
        return result
    removed: set[str] = set()

    def strip(value: Any) -> Any:
        if isinstance(value, dict):
            kept = {}
            for key, item in value.items():
                if key in _SERVICE_FIGURES and isinstance(item, dict) and "value" in item and not is_sourced(item):
                    removed.add(key)
                    continue
                kept[key] = strip(item)
            return kept
        if isinstance(value, list):
            return [strip(item) for item in value]
        return value

    cleaned = strip(result)
    if not removed:
        return cleaned
    drop_keys = {_SERVICE_RANKINGS[kind][0] for kind in removed}
    drop_labels = {_SERVICE_RANKINGS[kind][1] for kind in removed}

    def unrank(value: Any) -> Any:
        if isinstance(value, dict):
            return {key: ([label for label in item if label not in drop_labels] if key == "labels" and isinstance(item, list)
                          else unrank(item))
                    for key, item in value.items() if key not in drop_keys}
        if isinstance(value, list):
            return [unrank(item) for item in value]
        return value

    cleaned = unrank(cleaned)
    if isinstance(cleaned, dict):
        if _SORT_KINDS.get(cleaned.get("sorted_by")) in removed and isinstance(cleaned.get("options"), list):
            # The order was read from sample figures: give the options in price order instead.
            cleaned["options"] = sorted(cleaned["options"], key=lambda o: (o.get("premium") or 0, str(o.get("insurer_code"))))
            cleaned["sorted_by"] = "price"
        cleaned["service_figures_hidden"] = True
        cleaned["service_figures_note"] = NO_SOURCED_FIGURE.get(language, NO_SOURCED_FIGURE["en"])
    return cleaned


def sourced_only(options: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The compare options with every service figure that has no source taken out (the rest is kept as it is)."""
    kept: list[dict[str, Any]] = []
    for option in options:
        copy = dict(option)
        for key in ("claims_paid", "garages"):
            if key in copy and not is_sourced(copy[key]):
                del copy[key]
        kept.append(copy)
    return kept


def sourced_quote_set(quote_set: QuoteSet) -> QuoteSet:
    """A copy of the quote set with every claims-paid or garage figure that ``is_sourced`` rejects set to None.
    The quote set itself is not changed."""
    copy = quote_set.model_copy(deep=True)
    for quote in copy.quotes:
        for attr in _SERVICE_FIGURES:
            figure = getattr(quote, attr)
            if figure is not None and not is_sourced({"value": figure.value, "label": figure.label}):
                setattr(quote, attr, None)
    return copy


def tap_handler(tap_id: str, handler: Any) -> Any:
    """The handler ``app.engine.registry.dispatch`` returns. Flag off, or any tap but two: ``handler`` itself.

    Flag on: "Help me choose" and the "sort:" answers of RR-15 run on the prices the owner is looking at with every
    figure that has no source taken out, so they never show a sample figure or an order read from one. A sort with
    no sourced figure of its kind is sent in price order, saying so (``cards_choose`` wording)."""
    if not enabled():
        return handler
    from app.engine import cards_choose, handlers_more

    if handler is handlers_more.help_me_choose:
        return _help_me_choose
    if handler is cards_choose.answer:
        return _sorted_answer
    return handler


def _help_me_choose(conn: Any, renewal_id: int, tap_id: str) -> None:
    """``handlers_more.help_me_choose`` on quotes with no unsourced figure. It changes no state and picks nothing."""
    from app.engine import cards_more, handlers, handlers_more
    from app.engine import send as outbound

    renewal = handlers_more._renewal(conn, renewal_id)
    if not handlers_more._is_open(conn, renewal) or handlers._hand_off_if_lapsed(conn, renewal):
        return
    quote_set, _ = handlers._current_view(conn, renewal)
    record = handlers_more._record(renewal)
    facts = compare.help_me_choose(sourced_quote_set(quote_set), record)
    outbound.send_all(conn, renewal_id, cards_more.help_me_choose_card(facts, record.dealer.dealer_name, cards.language_of(renewal)))


def _sorted_answer(conn: Any, renewal_id: int, tap_id: str) -> None:
    """``cards_choose.answer`` on quotes with no unsourced figure. No state changes."""
    from app.engine import cards_choose, handlers
    from app.engine import send as outbound

    sort = tap_id[len(cards_choose.SORT_PREFIX):]
    renewal = cards_choose._ready(conn, renewal_id)
    if renewal is None:
        return
    lang = cards.language_of(renewal)
    if sort not in cards_choose.SORTS:
        outbound.send_all(conn, renewal_id, cards_choose.question_card(lang))
        return
    quote_set, _ = handlers._current_view(conn, renewal)
    cleaned = sourced_quote_set(quote_set)
    attr = _SORT_KINDS.get(sort)
    facts = get_settings().show_service_facts and (
        attr is None or any(getattr(quote, attr) is not None for quote in cleaned.quotes))
    outbound.send_all(conn, renewal_id, cards_choose.sorted_card(cleaned, sort, lang, service_facts=facts))


def _text(key: str, **params: Any) -> str:
    return STRINGS[key].format(**params)


# --------------------------------------------------------------------------
# 3. The third-party date and the own-damage hero line
# --------------------------------------------------------------------------


def _years_on(day: date, years: int) -> date:
    """The same day ``years`` later; 29 February becomes 1 March, so the day before is 28 February."""
    try:
        return day.replace(year=day.year + years)
    except ValueError:  # 29 February
        return date(day.year + years, 3, 1)


def _as_date(value: Any) -> date | None:
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)) if value else None
    except ValueError:
        return None


def tp_end_date(facts: cards.Facts) -> tuple[date | None, bool]:
    """(end date of the third-party cover, worked out?) for an own-damage policy.

    The record's ``policy.tp_expiry_date`` (or ``third_party_expiry_date``) when it has one; when that value cannot
    be read as a date, None (and a warning), never a worked-out date. Else three years from the registration date
    for a car registered from September 2018, when that date is still to come. Else None.
    """
    extra = facts.record.policy.model_extra or {}
    for name in ("tp_expiry_date", "third_party_expiry_date"):
        if extra.get(name) in (None, ""):
            continue
        on_record = _as_date(extra.get(name))
        if on_record is None:
            # The record has a date we cannot read: never put a worked-out date in its place.
            log.warning("policy.%s=%r on renewal %s is not a YYYY-MM-DD date; the card says the TP date is not on "
                        "record.", name, extra.get(name), facts.record.renewal_id)
            return None, False
        return on_record, False
    registered = facts.record.vehicle.registration_date
    if registered < LONG_TERM_TP_FROM:
        return None, False
    worked_out = _years_on(registered, 3) - timedelta(days=1)
    if worked_out < clock.today():
        return None, False
    return worked_out, True


def own_damage_hero(facts: cards.Facts) -> str:
    """The first line of an own-damage-only card."""
    tp_date, worked_out = tp_end_date(facts)
    if tp_date is None:
        return _text("hero.od_unknown")
    if tp_date < clock.today():
        return _text("hero.od_ended", tp_date=format_date(tp_date))
    how = _text("hero.od_worked_out") if worked_out else ""
    return _text("hero.od_known", tp_date=format_date(tp_date), how=how)


# --------------------------------------------------------------------------
# 1. The four sections
# --------------------------------------------------------------------------


def _covered(quote_set: QuoteSet) -> list[str]:
    cover = quote_set.cover_type
    lines = [_text(f"covered.{cover}")] if f"covered.{cover}" in STRINGS else []
    known = [code for code in _ADDON_ORDER if code in quote_set.addons]
    others = [code.replace("_", " ") for code in quote_set.addons if code not in _ADDON_ORDER]
    addons = [_text(f"addon.{code}") for code in known] + others
    if addons and cover != "third_party":
        lines.append(_text("covered.addons", addons="; ".join(addons)))
    if cover != "third_party":
        lines.append(_text("covered.idv", idv=rupees(quote_set.idv)))
    return lines


def _not_covered(quote_set: QuoteSet) -> list[str]:
    if quote_set.cover_type == "third_party":
        lines = [_text("not.third_party")]
    else:
        lines = [_text("not.base")]
        lines += [_text(f"not.{code}") for code in _MISSING_ADDON_LINES if code not in quote_set.addons]
    lines.append(_text("not.wording"))
    return lines


def _difference_line(options: Sequence[Mapping[str, Any]], lang: str) -> str | None:
    """The price difference in plain words, with a rupee figure, so a price sits next to the option list."""
    if not options:
        return None
    low = min(options, key=lambda option: (option["premium"], option["insurer_code"]))
    current = next((option for option in options if option["is_current_insurer"]), None)
    if current is None:
        return _text("compares.lowest_only", low=low["insurer_name"], count=len(options), premium=rupees(low["premium"]))
    if current["premium"] == low["premium"]:
        return _text(
            "compares.current_lowest", current=current["insurer_name"], count=len(options), premium=rupees(low["premium"])
        )
    return cards.text_for(
        "compare.cheaper", lang, low=low["insurer_name"], current=current["insurer_name"],
        difference=rupees(abs(low["difference_vs_current"])),
    )


def _figure_lines(options: Sequence[Mapping[str, Any]], lang: str) -> list[str]:
    """The sourced claims-paid and garage figures of the insurers shown; nothing for a sample figure."""
    lines: list[str] = []
    claims = [
        _text("compares.figure", insurer=o["insurer_name"], value=f"{cards._number(o['claims_paid']['value'])}%",
              label=o["claims_paid"]["label"])
        for o in options if is_sourced(o.get("claims_paid"))
    ]
    garages = [
        _text("compares.figure", insurer=o["insurer_name"], value=cards._count(o["garages"]["value"]),
              label=o["garages"]["label"])
        for o in options if is_sourced(o.get("garages"))
    ]
    if claims:
        lines.append(_text("compares.claims", figures="; ".join(claims)))
        lines.append(cards.text_for("compare.note", lang))
    if garages:
        lines.append(_text("compares.garages", figures="; ".join(garages)))
    return lines


def _factor_line(shown: Sequence[Quote]) -> str | None:
    """One neutral sentence on price factors, only when the panel names a source for every insurer shown."""
    sources: list[str] = []
    for quote in shown:
        value = (catalog.insurer(quote.insurer_code) or {}).get("price_factor_source")
        source = value.strip() if isinstance(value, str) else ""
        if not source:
            return None
        if source not in sources:
            sources.append(source)
    return _text("compares.factors", sources="; ".join(sources)) if sources else None


def _cis_lines(shown: Sequence[Quote]) -> list[str]:
    links = [(quote.insurer_name, cis_link(quote.insurer_code)) for quote in shown]
    if all(url == CIS_PLACEHOLDER_URL for _, url in links):
        return [_text("compares.cis_one", url=CIS_PLACEHOLDER_URL)]
    lines = [_text("compares.cis_head")]
    for name, url in links:
        key = "compares.cis_row_placeholder" if url == CIS_PLACEHOLDER_URL else "compares.cis_row"
        lines.append(_text(key, insurer=name, url=url))
    return lines


def prices_card(
    renewal_row: Mapping[str, Any],
    quote_set: QuoteSet,
    shown: Sequence[Quote],
    lang: str = cards.DEFAULT_LANGUAGE,
    *,
    also: str | None = None,
    optional_rows: Iterable[str] = (),
    note: str | None = None,
) -> list[OutboundMessage]:
    """The four-section price card. Same inputs, prices, rule and option list as ``cards.prices_card``.

    Each section is packed whole (a heading never ends a message with its lines in the next one); the option
    list goes on the last message, under "How it compares".
    """
    facts = cards.Facts(renewal_row)
    policy = facts.record.policy
    intro: list[str] = []
    if quote_set.cover_type == "own_damage":
        intro.append(own_damage_hero(facts))
    addons = cards._addon_words(policy.addons, lang)
    claims = cards.text_for("prices.claims_none", lang) if policy.claims_in_term == 0 else str(policy.claims_in_term)
    intro.append(
        cards.text_for(
            "prices.record", lang, vehicle=facts.vehicle_long, year=facts.year, registration=facts.registration,
            insurer=facts.current_name, cover=cards._cover_words(policy.cover_type, lang),
            addons=cards.text_for("prices.addons_with", lang, addons=cards._join(addons, lang)) if addons else "",
            claims=claims,
        )
    )
    # RR-178: imported OEM driving score and eligible own-damage benefit (programme terms; subject to insurer).
    try:
        from app.policy import connected_car

        viewed = connected_car.view_for(facts.record.model_dump(mode="python", by_alias=True))
        if viewed is not None:
            intro.extend(viewed.lines)
    except Exception:
        pass

    panel = len(quote_set.quotes) + len(quote_set.unanswered)
    pay = [_text("head.pay"), cards._cover_phrase(facts, quote_set, lang), *cards._price_rows(facts, quote_set, shown, lang)]
    if note:
        pay.append(note)
    if quote_set.unanswered:
        pay.append(cards.text_for("prices.answered", lang, answered=len(quote_set.quotes), panel=panel))
        if all(quote.insurer_code != facts.current_code for quote in quote_set.quotes):
            pay.append(cards.text_for("prices.current_no_price", lang, insurer=facts.current_name))
    pay.append(_text("pay.hold", hold=cards.hold_text(quote_set.valid_until)))
    ncb = cards._ncb_line(facts, quote_set, lang)
    if ncb:
        pay.append(ncb)

    covered = [_text("head.covered"), *_covered(quote_set)]
    not_covered = [_text("head.not_covered"), *_not_covered(quote_set)]

    compares = [_text("head.compares")]
    named = also if also and any(quote.insurer_code == also for quote in shown) else None
    standard = compare.shortlist(quote_set, facts.current_code)
    if named and all(quote.insurer_code != named for quote in standard):
        compares.append(_text("compares.rule_also", shown=len(shown), panel=panel, insurer=catalog.insurer_name(named)))
    else:
        compares.append(_text("compares.rule", shown=len(shown), panel=panel))
    view = compare.compare(quote_set, facts.record, [quote.insurer_code for quote in shown])
    difference = _difference_line(view["options"], lang)
    if difference:
        compares.append(difference)
    compares += _figure_lines(view["options"], lang)
    factors = _factor_line(shown)
    if factors:
        compares.append(factors)
    compares += _cis_lines(shown)
    compares.append(_text("compares.end"))

    blocks = ["\n".join(lines) for lines in ([*intro, *pay], covered, not_covered, compares)]
    return cards._messages(
        blocks, rows=cards.option_rows(shown, quote_set, lang, optional_rows),
        list_button=cards._title("list.button", lang, MAX_BUTTON_TITLE),
    )
