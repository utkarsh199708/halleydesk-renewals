"""The cards of the other paths (PRD 4.7 and 4.9) and the Hinglish string table.

This file adds, without touching ``app/engine/cards.py``:

* the English words of the extra cards, registered under the same string-table API;
* a Hinglish table (Roman script) for the fixed cards of ``cards.py`` and for the cards here;
* the builders: remind later, change cover, help me choose and the claim teaser.

A key that the Hinglish table does not have falls back to English (see ``cards.text_for``).
Importing this module registers both tables.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Mapping, Sequence

from app.channel.limits import MAX_BUTTON_TITLE, MAX_ROW_TITLE
from app.channel.templates import format_date, rupees
from app.engine import cards
from app.engine.cards import DEFAULT_LANGUAGE, text_for
from app.models import Button, ListRow, OutboundMessage
from app.quotes import compare

HINGLISH = "hinglish"

KEPT_IN_ENGLISH = (
    "optout.confirm", "optout.confirm_lapsed", "optout.confirm_closed",
    "optout.ask", "optout.ask_again", "list.optout_button", "row.optout_yes", "row.optout_no", "optout.expired", "optout.kept",
    "optin.confirm", "optin.confirm_lapsed", "optin.confirm_closed", "optin.already_on",
)
"""The lines the Hinglish table leaves out on purpose: the opt-out confirmation is the one fixed wording
of PRD 4.8, so it is the same in every language (the engine's own tests also expect it in English). The
confirm card, its two rows, the reply to "No, keep them" and the replies to START follow the same rule."""

# The ids of the controls these cards carry.
SNOOZE_3D = "snooze:3d"
SNOOZE_7D = "snooze:7d"
SNOOZE_DAY_BEFORE = "snooze:day_before"
COVER_NO_ZERO_DEP = "cover:no_zero_dep"
COVER_SAME = "cover:same"

# --------------------------------------------------------------------------
# English words of the extra cards
# --------------------------------------------------------------------------

ENGLISH: dict[str, str] = {
    "list.remind_button": "Choose one",
    "row.snooze_3d": "Remind me in 3 days",
    "row.snooze_7d": "Remind me in 7 days",
    "row.snooze_day_before": "A day before it ends",
    "row.renewed_elsewhere": "I already renewed",
    "row.sold": "I sold the car",
    "row.stop_reminders": "Stop reminders",
    "remind.ask": "No problem. What would you like to do?",
    "remind.ask_again": "That reminder date has already passed. What would you like to do?",
    "remind.ask_after_end": "That reminder would come after your policy ends on {expiry}. What would you like to do?",
    "remind.snoozed": "Okay, I will remind you again on {date}. Your policy on {registration} still ends on {expiry}.",
    "remind.snoozed_lapsed": "Okay, I will remind you again on {date}. Your policy on {registration} ended on {expiry}.",
    "button.without_zero_dep": "Without zero dep",
    "button.keep_cover": "Keep as is",
    "cover.ask": (
        "Your current policy includes zero depreciation. It is the add-on that pays for the parts of a claim "
        "that lose value with age. I can show the same prices without it, and you can go back at any time."
    ),
    "cover.nothing": (
        "Your current policy has no zero depreciation, so there is nothing to change here. "
        "A change of cover type or insured value is done by a person. Tap Talk to a person if you would like help."
    ),
    "cover.difference": (
        "Without zero depreciation, {insurer} (your current insurer) costs {difference} less: "
        "{new} instead of {old}."
    ),
    "cover.no_difference": "These prices are for the same cover without zero depreciation.",
    "help.head": "Here are the facts, side by side. I am not picking one for you.",
    "help.lowest": "• Lowest premium: {insurer}, {premium}.",
    "help.lowest_answered": "• Lowest premium of the insurers that answered: {insurer}, {premium}.",
    "help.workshop": "• Cashless at {dealer}'s workshop: {names}.",
    "help.workshop_none": "• Cashless at {dealer}'s workshop: none of these insurers.",
    "help.claims": "• Highest share of claims paid: {insurer}, {value}% ({source}).",
    "help.current": "• Your current insurer: {insurer}, {premium}.",
    "help.current_no_price": "• Your current insurer, {insurer}, did not return a price.",
    "help.same_cover": "All prices are for the same cover.",
    "help.demo": "(Demo: claims-paid figures are samples, not published data.)",
    "help.closing": "The choice is yours.",
    "claim.teaser": (
        "Reporting a claim in this chat is planned for the next phase and is not live in this demo. "
        "For now, please call your insurer's claim helpline printed on your policy."
    ),
}

# --------------------------------------------------------------------------
# Hinglish (Roman script). Same keys and {placeholders} as English.
# --------------------------------------------------------------------------

HINGLISH_TABLE: dict[str, str] = {
    # Buttons and rows
    "button.see_options": "Options dekhein",
    "button.talk_to_person": "Kisi se baat karein",
    "button.confirm_pay": "Confirm aur pay",
    "button.change": "Kuch badlein",
    "button.check_again": "Dobara check karein",
    "list.button": "Chunein ya compare",
    "row.choose": "Choose {insurer}",
    "row.compare": "Ye {count} compare karein",
    "row.help_me_choose": "Choose karne mein madad",
    "row.see_all": "Sab {count} insurers dekhein",
    "row.change_cover": "Cover badlein",
    "row.something_wrong": "Kuch galat hai",
    "row.talk_to_person": "Kisi se baat karein",
    "link.pay": "{amount} pay karein",
    # Words inside sentences
    "cover.comprehensive": "comprehensive",
    "cover.own_damage": "sirf own damage",
    "cover.third_party": "sirf third party",
    "addon.zero_dep": "zero depreciation",
    "addon.roadside_assistance": "roadside assistance",
    "addon.engine_protect": "engine protect",
    "addon.consumables": "consumables cover",
    "join.and": " aur ",
    "label.current": "aapka current insurer",
    "label.lowest": "sabse kam premium",
    "label.lowest_answered": "jawab dene walon mein sabse kam",
    # The prices card
    "prices.record": (
        "Mere record mein yeh hai: {vehicle}, {year}, {registration}. "
        "Current policy: {insurer}, {cover}{addons}. Is policy saal ke claims: {claims}."
    ),
    "prices.addons_with": ", {addons} ke saath",
    "prices.claims_none": "koi nahi",
    "ncb.up": (
        "Aapne koi claim nahi kiya, isliye aapka No Claim Bonus {old}% se badhkar {new}% ho jaata hai. "
        "Yeh discount in prices mein pehle se shaamil hai."
    ),
    "ncb.same": (
        "Aapne koi claim nahi kiya, isliye aapka No Claim Bonus {new}% hi rehta hai. "
        "Yeh discount in prices mein pehle se shaamil hai."
    ),
    "ncb.reset": (
        "Is policy saal mein claim hua tha, isliye aapka No Claim Bonus {old}% se {new}% ho jaata hai. "
        "In prices mein bonus discount nahi hai."
    ),
    "ncb.plain": "Renewal par aapka No Claim Bonus {new}% hai. Yeh in prices mein pehle se shaamil hai.",
    "prices.same_cover": "Cover wahi jo abhi hai, insured value {idv}, {start} se ek saal ke liye:",
    "prices.other_cover": "Cover: {cover}{addons}, insured value {idv}, {start} se ek saal ke liye:",
    "prices.row": "{n}. {insurer}: {premium}{labels}",
    "prices.answered": "{panel} mein se {answered} insurers ne price bheja.",
    "prices.current_no_price": "{insurer}, aapke current insurer, ne price nahi bheja.",
    "prices.footer": (
        "Prices mein GST shaamil hai aur {hold} tak valid hain. Main ek tay niyam se {panel} mein se {shown} insurers "
        "dikha rahi hoon: aapka current insurer, phir sabse kam premium wale teen. "
        "Yeh chunne mein madad ke liye jaankari hai, salah nahi. (Demo: sample prices.)"
    ),
    "prices.footer_also": (
        "Prices mein GST shaamil hai aur {hold} tak valid hain. Main ek tay niyam se {panel} mein se {shown} insurers "
        "dikha rahi hoon: aapka current insurer, phir sabse kam premium wale teen, aur {insurer} kyunki aapne uska naam "
        "likha. Yeh chunne mein madad ke liye jaankari hai, salah nahi. (Demo: sample prices.)"
    ),
    "all.header": "Same cover ke liye jin {answered} insurers ne price bheja woh sab, insured value {idv}:",
    "all.footer": (
        "Prices mein GST shaamil hai aur {hold} tak valid hain. Sabse upar aapka current insurer hai, "
        "phir sabse kam premium se upar ki taraf. Yeh chunne mein madad ke liye jaankari hai, salah nahi. "
        "(Demo: sample prices.)"
    ),
    # The comparison card
    "compare.header": "Sabhi {count} mein cover same hai. Fark yeh hai:",
    "compare.row": "• {insurer}: {premium}{facts}",
    "compare.cashless_yes": "aapke dealer ki workshop mein cashless: haan",
    "compare.cashless_no": "aapke dealer ki workshop mein cashless: nahi",
    "compare.claims": "claims paid {value}%",
    "compare.garages": "{value} garages",
    "compare.cheaper": "Seedhi baat: {low} ka premium {current}, aapke current insurer, se {difference} kam hai.",
    "compare.current_lowest": "Seedhi baat: in {count} mein aapke current insurer {current} ka premium sabse kam hai.",
    "compare.lowest_only": "Seedhi baat: in {count} mein {low} ka premium sabse kam hai.",
    "compare.workshop_all": "Sabhi {count} ka {dealer} ki workshop ke saath cashless tie-up hai.",
    "compare.workshop_none": "In {count} mein se kisi ka bhi {dealer} ki workshop ke saath cashless tie-up nahi hai.",
    "compare.workshop_one": "{names} ka {dealer} ki workshop ke saath cashless tie-up hai; {rest}.",
    "compare.workshop_many": "{names} ka {dealer} ki workshop ke saath cashless tie-up hai; {rest}.",
    "compare.rest_one": "baaki ek ka nahi hai",
    "compare.rest_many": "baaki {count} ka nahi hai",
    "compare.note": (
        '"Claims paid" ek saal mein insurer ne jitne claims pass kiye unka hissa hai. '
        "Isse yeh nahi pata chalta ki aapka koi ek claim kaisa jaayega."
    ),
    "compare.demo_all": (
        "(Demo: claims-paid aur garage ke numbers sample hain, published data nahi. "
        "Workshop tie-up dealer record ka sample data hai.)"
    ),
    "compare.demo_figures": "(Demo: claims-paid aur garage ke numbers sample hain, published data nahi.)",
    "compare.demo_workshops": "(Demo: workshop tie-up dealer record ka sample data hai.)",
    # The summary before payment
    "summary.head": "Aapne {insurer} chuna hai. Payment link banane se pehle kripya yeh check kar lein:",
    "summary.car": "• Car: {vehicle}, {registration}",
    "summary.cover": "• Cover: {cover}",
    "summary.idv": "• Insured value: {idv}",
    "summary.ncb": "• No Claim Bonus: {ncb}%",
    "summary.period": "• Policy period: {start} se {end} tak",
    "summary.premium": "• Premium: {premium}, GST ke saath",
    "summary.kyc": "• KYC record par hai (simulated)",
    "summary.hold": "Yeh price {hold} tak held hai.",
    # Payment
    "pay.link": (
        "Yeh raha {insurer} ke liye {amount} ka payment link. (Demo payment page: asli paisa nahi jaata.)\n"
        "Yeh {hold} tak chalega. Payment confirm hote hi aapki policy issue ho jaayegi.\n"
        "Main is chat mein aapka card number, PIN ya OTP kabhi nahi maangungi."
    ),
    "pay.not_seen": (
        "Maine payment provider se check kiya; is link par abhi koi payment nahi dikh raha. "
        "Agar aapke account se paisa kat gaya hai, toh aam taur par kuch minute mein confirm ho jaata hai. "
        "Kripya do baar pay na karein. Confirm hote hi main aapko message karungi."
    ),
    "pay.open": (
        "{insurer} ke liye {amount} ka payment link pehle se khula hai. Woh pichhle message mein hai. "
        "Insurer ya cover abhi badalna ho toh kripya Kisi se baat karein dabayein."
    ),
    "pay.expired": (
        "{insurer} ke liye {amount} ka payment link expire ho gaya hai, aur woh price ab held nahi hai. "
        "Aaj ke prices par renew karne ke liye kripya Kisi se baat karein dabayein."
    ),
    "pay.expired_not_seen": (
        "Maine payment provider se check kiya; is link par koi payment nahi dikh raha. "
        "{insurer} ke liye {amount} ka link expire ho gaya hai, aur woh price ab held nahi hai. "
        "Agar aapke account se paisa kat gaya hai, ya aaj ke prices par renew karna ho, toh kripya Kisi se baat karein dabayein."
    ),
    "pay.after_close": (
        "Yeh renewal band hone ke baad {amount} ka payment confirm hua hai, isliye koi policy issue nahi hui. "
        "{partner} team ke ek member payment ke baare mein aapse sampark karenge."
    ),
    "pay.confirmed_not_issued": (
        "Aapka {amount} ka payment confirm ho gaya hai. Aapki policy abhi issue nahi hui hai, isliye maine {partner} "
        "team ke ek member se ise poora karne ko kaha hai. Policy isi chat mein bheji jaayegi."
    ),
    "issued.done": (
        "Yeh renewal poora ho chuka hai: aapki policy {policy_number} issue ho gayi hai. "
        "Policy document pichhle message mein hai."
    ),
    "issued.paid": "Aapka payment confirm ho gaya hai. Policy ki details pichhle message mein hain.",
    # Handoff, opt-out, closure
    "handoff.message": (
        "Maine {partner} team ke ek member se madad maangi hai. Woh subah 9:30 se shaam 6:30 tak, somvaar se shanivaar, "
        "kaam karte hain aur isi number par aapko message ya call karenge. Jab tak woh wapas na karein, main chup rahungi."
    ),
    "handoff.pay_paused": "Tab tak payment link ruka hua hai; us par koi paisa nahi katega.",
    "handoff.lapsed": (
        "Policy lapse ho chuki hai, isliye insurer ko pehle car ka inspection karna pad sakta hai. "
        "Maine ek vyakti se madad maangi hai. {partner} team subah 9:30 se shaam 6:30 tak, somvaar se shanivaar, "
        "kaam karti hai aur isi number par aapko message ya call karegi."
    ),
    "handoff.tap": (
        "{partner} team ke ek member abhi aapki madad kar rahe hain, isliye buttons abhi ruke hue hain. "
        "Woh yahin jawab denge."
    ),
    "optout.stopped": (
        "Is number par messages band hain. Dobara shuru karne ke liye START likh kar bhejiye ya {dealer} se sampark karein."
    ),
    "optout.stopped_closed": (
        "Is number par messages band hain. Dobara shuru karne ke liye START likh kar bhejiye ya {partner} se sampark karein."
    ),
    "break.cannot": "Likhe hue message se main messages kuch din ke liye rok nahi sakti, isliye abhi kuch badla nahi hai.",
    "break.snooze": "Break ke liye reminder message par \"Remind me later\" tap kijiye.",
    "break.stop": (
        "Messages hamesha ke liye band karne ke liye STOP likh kar bhejiye: isse sirf renewal messages band hote hain; "
        "{policy}."
    ),
    "break.policy": "aapki policy waise hi rahegi aur {expiry} ko khatam hogi",
    "break.policy_lapsed": "aapki policy {expiry} ko khatam ho chuki hai",
    "closed.not_my_car": "Takleef ke liye maaf kijiye. Main is car ke baare mein is number par dobara message nahi karungi.",
    "closed.sold": "Bataane ke liye shukriya. Maine yeh renewal band kar di hai aur is car ke baare mein ab reminders nahi bhejungi.",
    "closed.renewed_elsewhere": (
        "Bataane ke liye shukriya. Maine note kar liya hai ki car ka renewal ho chuka hai aur yeh renewal band kar di hai. "
        "Is car ke baare mein ab reminders nahi bhejungi."
    ),
    "closed.already": "Yeh renewal band hai, isliye yeh option ab available nahi hai.",
    "closed.text": (
        "Yeh renewal band hai, isliye main is chat mein ismein madad nahi kar sakti. "
        "Kuch galat ho toh Kisi se baat karein dabayein."
    ),
    # Short lines
    "line.expired": "Yeh price ab held nahi hai. Aaj ke prices ke liye Options dekhein dabayein.",
    "line.unknown": "Maaf kijiye, yeh option abhi available nahi hai. Aap apna sawal likh sakte hain, ya neeche ka button dabayein.",
    "line.no_assistant": "Maaf kijiye, abhi main likhe hue sawaalon ka jawab nahi de sakti. Aap neeche ke buttons use kar sakte hain.",
    # The extra cards
    "list.remind_button": "Ek chunein",
    "row.snooze_3d": "3 din baad yaad dilayein",
    "row.snooze_7d": "7 din baad yaad dilayein",
    "row.snooze_day_before": "Khatam se 1 din pehle",
    "row.renewed_elsewhere": "Renewal ho chuka hai",
    "row.sold": "Maine car bech di",
    "row.stop_reminders": "Reminders band karein",
    "remind.ask": "Theek hai. Aap kya karna chahenge?",
    "remind.ask_again": "Woh reminder ki tareekh nikal chuki hai. Aap kya karna chahenge?",
    "remind.ask_after_end": (
        "Woh reminder aapki policy khatam hone ({expiry}) ke baad aayega. Aap kya karna chahenge?"
    ),
    "remind.snoozed": "Theek hai, main aapko {date} ko dobara yaad dilaungi. {registration} par aapki policy {expiry} ko khatam hogi.",
    "remind.snoozed_lapsed": (
        "Theek hai, main aapko {date} ko dobara yaad dilaungi. {registration} par aapki policy {expiry} ko khatam ho chuki hai."
    ),
    "button.without_zero_dep": "Bina zero dep",
    "button.keep_cover": "Jaisa hai waisa",
    "cover.ask": (
        "Aapki current policy mein zero depreciation hai. Yeh woh add-on hai jo claim mein un parts ka paisa deta hai "
        "jinki keemat umar ke saath ghat jaati hai. Main wahi prices bina iske dikha sakti hoon, aur aap kabhi bhi wapas aa sakte hain."
    ),
    "cover.nothing": (
        "Aapki current policy mein zero depreciation nahi hai, isliye yahan badalne ko kuch nahi hai. "
        "Cover type ya insured value badalna kisi vyakti se hota hai. Madad ke liye Kisi se baat karein dabayein."
    ),
    "cover.difference": (
        "Zero depreciation ke bina {insurer} (aapka current insurer) {difference} sasta hai: "
        "{old} ki jagah {new}."
    ),
    "cover.no_difference": "Yeh prices wahi cover hain, bas zero depreciation ke bina.",
    "help.head": "Yeh rahe saare facts ek saath. Main aapke liye koi ek nahi chun rahi.",
    "help.lowest": "• Sabse kam premium: {insurer}, {premium}.",
    "help.lowest_answered": "• Jawab dene wale insurers mein sabse kam premium: {insurer}, {premium}.",
    "help.workshop": "• {dealer} ki workshop mein cashless: {names}.",
    "help.workshop_none": "• {dealer} ki workshop mein cashless: in mein se koi nahi.",
    "help.claims": "• Sabse zyada claims paid ka hissa: {insurer}, {value}% ({source}).",
    "help.current": "• Aapka current insurer: {insurer}, {premium}.",
    "help.current_no_price": "• Aapke current insurer, {insurer}, ne price nahi bheja.",
    "help.same_cover": "Saare prices same cover ke hain.",
    "help.demo": "(Demo: claims-paid ke numbers sample hain, published data nahi.)",
    "help.closing": "Faisla aapka hai.",
    "claim.teaser": (
        "Is chat mein claim report karna agle phase mein aayega aur is demo mein abhi live nahi hai. "
        "Abhi ke liye, kripya apni policy par chhapi hui insurer ki claim helpline par call karein."
    ),
}


def register() -> None:
    """Add the English words of the extra cards and the whole Hinglish table to the string table."""
    cards.register_language(DEFAULT_LANGUAGE, ENGLISH)
    cards.register_language(HINGLISH, HINGLISH_TABLE)


register()


# --------------------------------------------------------------------------
# Remind me later
# --------------------------------------------------------------------------


SNOOZE_ROWS: tuple[tuple[str, str], ...] = (
    (SNOOZE_3D, "row.snooze_3d"),
    (SNOOZE_7D, "row.snooze_7d"),
    (SNOOZE_DAY_BEFORE, "row.snooze_day_before"),
)
"""The three snooze rows, in the order of the list: the tap id and the key of its title."""


def remind_later_card(
    lang: str = DEFAULT_LANGUAGE, *, offered: Sequence[str] | None = None, intro: str = "remind.ask", **params: Any
) -> list[OutboundMessage]:
    """The list under 'Remind me later' (PRD 4.9): the snooze choices, the two closures, Stop reminders.

    ``offered`` holds the ids of the snooze rows to show; None shows all three. The handler leaves
    out a choice that would come after the policy has ended, and the day before the end once that
    day has passed, so the list never offers a date that cannot help. ``intro`` is the key of the
    line above the list (``remind.ask_again`` and ``remind.ask_after_end`` answer a tap on a row
    from an older list); ``params`` fill it.
    """
    rows = [
        ListRow(id=tap_id, title=cards._title(key, lang, MAX_ROW_TITLE))
        for tap_id, key in SNOOZE_ROWS if offered is None or tap_id in offered
    ]
    rows += [
        ListRow(id="renewed_elsewhere", title=cards._title("row.renewed_elsewhere", lang, MAX_ROW_TITLE)),
        ListRow(id="sold", title=cards._title("row.sold", lang, MAX_ROW_TITLE)),
        ListRow(id="stop_reminders", title=cards._title("row.stop_reminders", lang, MAX_ROW_TITLE)),
    ]
    return cards._messages(
        [text_for(intro, lang, **params)], rows=rows,
        list_button=cards._title("list.remind_button", lang, MAX_BUTTON_TITLE),
    )


def snoozed_line(renewal_row: Mapping[str, Any], until: date, lang: str = DEFAULT_LANGUAGE) -> OutboundMessage:
    """The one-line confirmation of a snooze choice: the date of the reminder, and the fact of the end date."""
    facts = cards.Facts(renewal_row)
    text = text_for(
        "remind.snoozed_lapsed" if facts.lapsed else "remind.snoozed", lang,
        date=format_date(until), registration=facts.registration, expiry=format_date(facts.expiry),
    )
    return cards._messages([text])[0]


# --------------------------------------------------------------------------
# Change cover
# --------------------------------------------------------------------------


def cover_choice_card(lang: str = DEFAULT_LANGUAGE) -> list[OutboundMessage]:
    """Shown when the expiring policy has zero depreciation: the prices without it, or keep as is."""
    buttons = [
        cards._button(COVER_NO_ZERO_DEP, "button.without_zero_dep", lang),
        cards._button(COVER_SAME, "button.keep_cover", lang),
    ]
    return cards._messages([text_for("cover.ask", lang)], buttons=buttons)


def nothing_to_change_card(lang: str = DEFAULT_LANGUAGE) -> list[OutboundMessage]:
    """Shown when the expiring policy has no zero depreciation: nothing to change, and a person is offered."""
    buttons = [cards._options_button(lang), cards._person_button(lang)]
    return cards._messages([text_for("cover.nothing", lang)], buttons=buttons)


def difference_note(
    insurer_name: str | None, old_premium: int | None, new_premium: int | None, lang: str = DEFAULT_LANGUAGE
) -> str:
    """The one line added to the prices card: what the current insurer's price changes by.

    The figures come from the quote engine. When the current insurer returned no price in one of
    the two sets, the line only says what the prices are for.
    """
    if insurer_name is None or old_premium is None or new_premium is None:
        return text_for("cover.no_difference", lang)
    return text_for(
        "cover.difference", lang, insurer=insurer_name, difference=rupees(old_premium - new_premium),
        new=rupees(new_premium), old=rupees(old_premium),
    )


# --------------------------------------------------------------------------
# Help me choose
# --------------------------------------------------------------------------


def help_me_choose_card(
    facts: Mapping[str, Any], dealer_name: str, lang: str = DEFAULT_LANGUAGE
) -> list[OutboundMessage]:
    """The fixed card of PRD 4.9, built from ``app.quotes.compare.help_me_choose``.

    It lists four facts and ends with the closing line. It asks nothing, re-sorts nothing and
    names no pick.
    """
    paragraphs = [text_for("help.head", lang)]
    lines: list[str] = []

    lowest = facts.get("lowest_premium")
    if lowest:
        key = "help.lowest_answered" if lowest.get("label") == compare.LABEL_LOWEST_ANSWERED else "help.lowest"
        lines.append(text_for(key, lang, insurer=lowest["insurer_name"], premium=rupees(lowest["premium"])))

    if "cashless_at_dealer_workshop" in facts:
        names = [item["insurer_name"] for item in facts["cashless_at_dealer_workshop"]["insurers"]]
        if names:
            lines.append(text_for("help.workshop", lang, dealer=dealer_name, names=cards._join(names, lang)))
        else:
            lines.append(text_for("help.workshop_none", lang, dealer=dealer_name))

    claims = facts.get("highest_claims_paid")
    sample_only = False
    if claims:
        source = str(claims.get("figure_label") or "")
        sample_only = source == "sample figure"
        lines.append(
            text_for(
                "help.claims", lang, insurer=claims["insurer_name"], value=cards._number(claims["value"]), source=source
            )
        )

    current = facts.get("current_insurer") or {}
    if current.get("answered"):
        lines.append(text_for("help.current", lang, insurer=current["insurer_name"], premium=rupees(current["premium"])))
    elif current.get("insurer_name"):
        lines.append(text_for("help.current_no_price", lang, insurer=current["insurer_name"]))

    paragraphs.append("\n".join(lines))
    paragraphs.append(text_for("help.same_cover", lang))
    if sample_only:
        paragraphs.append(text_for("help.demo", lang))
    paragraphs.append(text_for("help.closing", lang))
    buttons = [cards._options_button(lang), cards._person_button(lang)]
    if lang == DEFAULT_LANGUAGE and cards._choose_for_row_on():  # RR-15: English only, and only with the flag
        buttons.insert(1, Button(id="choose_for", title=cards.CHOOSE_FOR_TITLE))
    return cards._messages([item for item in paragraphs if item], buttons=buttons)


# --------------------------------------------------------------------------
# The phase-2 teaser
# --------------------------------------------------------------------------


def claim_teaser(lang: str = DEFAULT_LANGUAGE) -> OutboundMessage:
    """The reply to 'Report a claim' (PRD 4.9): planned, not live. It carries no control of its own."""
    return cards._messages([text_for("claim.teaser", lang)])[0]


def missing_keys(lang: str) -> Sequence[str]:
    """The English keys that ``lang`` has no entry for (Hinglish should have none)."""
    table = cards.STRINGS.get(lang, {})
    return [key for key in cards.STRINGS[DEFAULT_LANGUAGE] if key not in table]


# RR-14 (FR-15): the cover card and its taps live in cards_cover; loading them here registers them.
from app.engine import cards_cover  # noqa: E402,F401
