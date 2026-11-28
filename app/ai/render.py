"""Reply templates for the simulated assistant, in English and Roman-script Hinglish (PRD 4.6, 4.7, 11.6).

Every function takes tool results (the dicts that ``app.ai.tools.ToolBox`` returns) and a language,
and writes figures only from those results, in the forms ``app.ai.figures`` reads back: ``₹15,508``,
``35%``, ``25 Dec 2026``. Nothing here works out a figure of its own except the gap between two
premiums, which the figure check allows.

The rule-based assistant hands these templates tracked results (``app.ai.claims.track``). Every
figure is then written as a reference to its field (``{{compare_quotes.options[SBI General].premium}}``),
and code fills the value in and checks the sentence around it, exactly as for the model's replies.
With plain results the templates write the figures themselves, as before.

Wording rules: information, not advice. No "best", "recommended", "top pick", "should buy",
"guaranteed", "last chance", "hurry" or "only today" in either language (FR-19). Hinglish text
never uses the two everyday Hindi words that collide with retired product names (PRD 11.3): it
says "car", and phrases past actions another way.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from app.quotes import pricing

BANNED_WORDS = ("best", "recommended", "top pick", "should buy", "guaranteed", "last chance", "hurry", "only today")
"""Words no reply may contain (FR-19). Checked by the tests over every template."""

_ADDON_WORDS = {
    "zero_dep": "zero depreciation",
    "roadside_assistance": "roadside assistance",
    "engine_protect": "engine protect",
    "consumables": "consumables cover",
}
_COVER_WORDS = {"comprehensive": "comprehensive", "own_damage": "own damage only", "third_party": "third party only"}


# ---------------------------------------------------------------------------------------------- formatting


def _by_reference(value: Any) -> str | None:
    """``{{tool.field}}`` for a value that knows its field (``app.ai.claims.track``); None for a plain value.

    The templates below take tool results. When the rule-based assistant hands them tracked results,
    every figure they write is a reference, and code fills the value in from the ledger like any
    other reference: the figure is then tied to its field, not to the template's wording.
    """
    ref = getattr(value, "ref", None)
    return "{{" + ref + "}}" if isinstance(ref, str) and ref else None


def inr(amount: Any) -> str:
    """Rupees with Indian digit grouping: 750000 -> '₹7,50,000'. The sign is dropped."""
    stated = _by_reference(amount)
    if stated:
        return stated
    value = abs(int(round(float(amount))))
    digits = str(value)
    if len(digits) > 3:
        head, tail = digits[:-3], digits[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        digits = ",".join(groups + [tail])
    return f"₹{digits}"


def pct(value: Any) -> str:
    """A percentage as the tool gave it: 35 -> '35%', 99.5 -> '99.5%'."""
    stated = _by_reference(value)
    if stated:
        return stated
    number = float(value)
    return f"{int(number)}%" if number == int(number) else f"{number:g}%"


def count(value: Any) -> str:
    """A count with Indian grouping and no currency sign: 16000 -> '16,000'."""
    return _by_reference(value) or inr(value)[1:]


def day(iso: str | None) -> str:
    """An ISO date as '25 Dec 2026'."""
    if not iso:
        return ""
    stated = _by_reference(iso)
    if stated:
        return stated
    moment = date.fromisoformat(str(iso)[:10])
    return f"{moment.day} {moment.strftime('%b')} {moment.year}"


def month(iso_month: str | None) -> str:
    """'2026-03' as 'March 2026'."""
    if not iso_month:
        return ""
    stated = _by_reference(iso_month)
    if stated:
        return stated
    moment = date.fromisoformat(f"{iso_month[:7]}-01")
    return f"{moment.strftime('%B')} {moment.year}"


def cover_words(cover_type: str, addons: list[str] | None) -> str:
    """'comprehensive, with zero depreciation and roadside assistance'."""
    words = [_ADDON_WORDS.get(code, code) for code in addons or []]
    base = _COVER_WORDS.get(cover_type, cover_type)
    if not words:
        return base
    joined = words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]
    return f"{base}, with {joined}"


def names(items: list[str], language: str = "en") -> str:
    """'A', 'A and B', 'A, B and C' ('aur' in Hinglish)."""
    joiner = " aur " if language == "hinglish" else " and "
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    return ", ".join(items[:-1]) + joiner + items[-1]


def _hi(language: str) -> bool:
    return language == "hinglish"


def _pick(language: str, en: str, hi: str) -> str:
    return hi if _hi(language) else en


def _who(renewal: dict[str, Any], language: str) -> str:
    first = renewal.get("owner_first_name") or ""
    return f"{first} ji" if _hi(language) else first


def _figure_note(figure: dict[str, Any] | None, language: str) -> str:
    """'(sample figure)' or '(Source: X, 2025)'."""
    if not figure:
        return ""
    label = figure.get("label") or "sample figure"
    if label == "sample figure":
        return _pick(language, " (sample figure)", " (sample figure)")
    return f" ({label})"


def _option(facts: dict[str, Any], code: str | None = None, *, current: bool = False) -> dict[str, Any] | None:
    for option in facts.get("options", []):
        if (current and option.get("is_current_insurer")) or (code and option.get("insurer_code") == code):
            return option
    return None


def _lowest(facts: dict[str, Any]) -> dict[str, Any] | None:
    leaders = facts.get("lowest_overall") or []
    return leaders[0] if leaders else None


# ---------------------------------------------------------------------------------------------- simple replies


def greeting(renewal: dict[str, Any], partner: str, language: str) -> str:
    vehicle = renewal["vehicle"]
    car = f"{vehicle['make']} {vehicle['model']}"
    end = day(renewal["end_date"])
    if _hi(language):
        return (f"Namaste {_who(renewal, language)}. Main Ria hoon, {partner} ki automated renewal assistant. "
                f"Aapki {car} ki insurance {end} ko khatam ho rahi hai. Main renewal prices dikha sakti hoon, insurers "
                f"compare kar sakti hoon, ya koi term samjha sakti hoon. Aap kya karna chahenge?")
    return (f"Hello {_who(renewal, language)}. I'm Ria, the automated renewal assistant of {partner}. The insurance on "
            f"your {car} ends on {end}. I can show you renewal prices, compare insurers or explain a term. "
            f"What would you like to do?")


def thanks(renewal: dict[str, Any], language: str) -> str:
    return _pick(language,
                 f"You're welcome, {_who(renewal, language)}. Write here any time if you have a question about your renewal.",
                 f"Koi baat nahi, {_who(renewal, language)}. Renewal ke baare mein koi bhi sawaal ho toh yahan likhiye.")


def who_are_you(renewal: dict[str, Any], partner: str, language: str) -> str:
    dealer = renewal["dealer_name"]
    if _hi(language):
        return (f"Main Ria hoon, ek automated assistant, koi insaan nahi. Main {partner} ke liye kaam karti hoon, aur aapki "
                f"policy {dealer} se aayi thi. Payment sirf link ke payment page par hota hai, aur main is chat mein kabhi "
                f"aapka card number, PIN ya OTP nahi maangungi. Agar aap kisi se baat karna chahein, toh main team ke ek "
                f"person se aapko call karwa sakti hoon.")
    return (f"I'm Ria, an automated assistant, not a person. I work for {partner}, and your policy came through {dealer}. "
            f"Payment happens only on the payment page of the link I send, and I will never ask for your card number, PIN "
            f"or OTP in this chat. If you'd rather speak to someone, I can ask a person from the team to call you.")


def person(partner: str, language: str) -> str:
    return _pick(language,
                 f"Sure. I've asked a person from {partner} to help. They will message or call you on this number.",
                 f"Zaroor. Maine {partner} ke ek person ko bola hai. Woh isi number par message ya call karenge.")


def out_of_scope(renewal: dict[str, Any], partner: str, language: str) -> str:
    vehicle = renewal["vehicle"]
    car = f"{vehicle['make']} {vehicle['model']}"
    return _pick(language,
                 f"That's outside what I can help with here: I handle the motor-insurance renewal for your {car}. "
                 f"If you'd like, I can ask a person from {partner} to help.",
                 f"Yeh mere kaam se bahar hai: main sirf aapki {car} ki motor insurance renewal mein madad karti hoon. "
                 f"Chahein toh main {partner} se kisi person ko bula sakti hoon.")


NOT_UNDERSTOOD = {
    "en": "Sorry, I didn't follow that. I can show renewal prices, compare insurers, explain a term like zero dep or IDV, "
          "or bring in a person.",
    "hinglish": "Maaf kijiye, main samjhi nahi. Main renewal prices dikha sakti hoon, insurers compare kar sakti hoon, "
                "zero dep ya IDV jaisi term samjha sakti hoon, ya kisi person ko bula sakti hoon.",
}
"""The first 'did not understand' reply. A second one in a row hands the conversation to a person."""


def not_understood(language: str) -> str:
    return NOT_UNDERSTOOD["hinglish" if _hi(language) else "en"]


def not_understood_twice(partner: str, language: str) -> str:
    return _pick(language,
                 f"Sorry, I still didn't follow. I've asked a person from {partner} to help you.",
                 f"Maaf kijiye, main ab bhi samjhi nahi. Maine {partner} ke ek person ko madad ke liye bola hai.")


def safe_fallback(language: str) -> str:
    """A reply with no figures at all, used if a drafted reply ever fails the figure check."""
    return _pick(language,
                 "I can show you the renewal prices, compare insurers or explain a term. Tap View policy details, or ask me.",
                 "Main renewal prices dikha sakti hoon, insurers compare kar sakti hoon ya koi term samjha sakti hoon.")


# ---------------------------------------------------------------------------------------------- prices


def options(quotes: dict[str, Any], language: str, *, asked_for_all: bool = False) -> str:
    """What goes with the standard price card. It says what the card shows, never more.

    The card holds the current insurer and the three lowest premiums, by the fixed rule. The
    whole panel is one tap away, on the card's own list, so the reply points there; it does not
    say that every insurer is shown. ``asked_for_all`` is for an owner who asked for all of them.
    """
    answered, panel = quotes["answered"], quotes["panel_size"]
    if _hi(language):
        if answered != panel:
            lead = f"{panel} mein se {answered} insurers ne price bheja hai, wahi cover jo aaj hai."
        elif asked_for_all:
            lead = "Saare insurers ek tap door hain."
        else:
            lead = "Yeh rahe aaj ke renewal prices, wahi cover jo aaj hai."
        return (f"{lead} Neeche card mein pehle aapka current insurer hai, phir teen sabse kam premium. "
                f"Sabhi {panel} dekhne ke liye uski list mein \"Sab {panel} insurers dekhein\" tap kijiye. "
                f"Prices mein GST shaamil hai. (Demo: sample prices.)")
    if answered != panel:
        lead = f"{answered} of {panel} insurers returned a price, for the same cover as today."
    elif asked_for_all:
        lead = "All of them are one tap away."
    else:
        lead = "Here are today's renewal prices, for the same cover as today."
    return (f"{lead} The price card below shows your current insurer first, then the three lowest premiums. "
            f"To see all {panel}, open its list and tap \"See all {panel} insurers\". "
            f"Prices include GST. (Demo: sample prices.)")


def cheapest(facts: dict[str, Any], language: str) -> str:
    low = _lowest(facts)
    current = _option(facts, current=True)
    if low is None:
        return _pick(language, "No insurer returned a price for this cover.", "Is cover ke liye kisi insurer ne price nahi bheja.")
    label = facts.get("lowest_label", "lowest premium")
    if _hi(language):
        lead = ("Sabse kam premium" if label == "lowest premium" else "Jin insurers ne price bheja, unmein sabse kam premium")
        text = f"{lead} {low['insurer_name']} ka hai: {inr(low['premium'])}, wahi cover jo aaj hai."
        if current and current["insurer_name"] == low["insurer_name"]:
            return text + " Yeh aapka current insurer hi hai."
        if current:
            text += (f" Aapke current insurer {current['insurer_name']} ka premium {inr(current['premium'])} hai, "
                     f"yaani {inr(current['difference_vs_lowest'])} zyada.")
        return text
    text = f"The {label} is {low['insurer_name']} at {inr(low['premium'])}, for the same cover as today."
    if current and current["insurer_name"] == low["insurer_name"]:
        return text + " That is your current insurer."
    if current:
        text += (f" Your current insurer, {current['insurer_name']}, is {inr(current['premium'])}, which is "
                 f"{inr(current['difference_vs_lowest'])} more.")
    return text


def _service_bits(option: dict[str, Any], language: str) -> list[str]:
    bits = []
    if "claims_paid" in option:
        bits.append(f"claims paid {pct(option['claims_paid']['value'])}")
    if "garages" in option:
        bits.append(f"{count(option['garages']['value'])} garages")
    return bits


def _workshop_line(facts: dict[str, Any], chosen: list[dict[str, Any]], language: str) -> str:
    """Which of the options are cashless at the dealer's workshop; empty when the dealer record has no list."""
    if not facts.get("workshop_list_known"):
        return ""
    dealer = facts["dealer_name"]
    yes = [o["insurer_name"] for o in chosen if o.get("cashless_at_dealer_workshop")]
    no = [o["insurer_name"] for o in chosen if o.get("cashless_at_dealer_workshop") is False]
    if _hi(language):
        if yes and no:
            return f" {names(yes, language)} ka {dealer} ke workshop par cashless tie-up hai; {names(no, language)} ka nahi."
        if yes:
            return f" {'Dono' if len(yes) == 2 else 'Sab'} ka {dealer} ke workshop par cashless tie-up hai."
        return f" Inmein se kisi ka {dealer} ke workshop par cashless tie-up nahi hai."
    if yes and no:
        verb = "has" if len(yes) == 1 else "have"
        return (f" {names(yes)} {verb} a cashless tie-up with the workshop of {dealer}; "
                f"{names(no)} {'does' if len(no) == 1 else 'do'} not.")
    if yes:
        both = "Both have" if len(yes) == 2 else "All of them have"
        return f" {both} a cashless tie-up with the workshop of {dealer}."
    neither = "Neither has" if len(no) == 2 else "None of them has"
    return f" {neither} a cashless tie-up with the workshop of {dealer}."


def _service_line(chosen: list[dict[str, Any]], language: str) -> str:
    parts = []
    note = ""
    for option in chosen:
        bits = _service_bits(option, language)
        if bits:
            parts.append(f"{option['insurer_name']}: {', '.join(bits)}")
            note = note or _figure_note(option.get("claims_paid") or option.get("garages"), language)
    if not parts:
        return ""
    return " " + "; ".join(parts) + (f"{note.replace('figure', 'figures')}." if note else ".")


def compare_options(facts: dict[str, Any], language: str) -> str:
    """Two named options in plain words, or a short line per option for more."""
    chosen = facts.get("options", [])
    cover = cover_words(facts["cover_type"], facts.get("addons"))
    if not chosen:
        return _pick(language, "None of those insurers returned a price for this cover.",
                     "Inmein se kisi insurer ne is cover ke liye price nahi bheja.")
    if len(chosen) == 1:
        return insurer_price(facts, chosen[0]["insurer_code"], language)
    if len(chosen) == 2:
        a, b = sorted(chosen, key=lambda o: o["premium"])
        gap = b["premium"] - a["premium"]
        b_name = b["insurer_name"] + (_pick(language, ", your current insurer", " (aapka current insurer)") if b["is_current_insurer"] else "")
        a_name = a["insurer_name"] + (_pick(language, ", your current insurer", " (aapka current insurer)") if a["is_current_insurer"] else "")
        if _hi(language):
            lead = (f"{a_name} ka premium {inr(a['premium'])} hai aur {b_name} ka {inr(b['premium'])}, yaani "
                    f"{inr(gap)} ka farak." if gap else
                    f"{a['insurer_name']} aur {b['insurer_name']} dono ka premium {inr(a['premium'])} hai.")
            same = f" Cover dono mein ek jaisa hai ({cover}, insured value {inr(facts['idv'])}), toh cover mein kuch kam nahi hota."
            return lead + same + _workshop_line(facts, [a, b], language) + _service_line([a, b], language)
        lead = (f"{a_name} costs {inr(gap)} less than {b_name}: {inr(a['premium'])} against {inr(b['premium'])}."
                if gap else f"{a['insurer_name']} and {b['insurer_name']} cost the same: {inr(a['premium'])}.")
        same = (f" The cover is the same in both ({cover}, insured value {inr(facts['idv'])}), so you lose no cover. "
                f"What differs:")
        return lead + same + _workshop_line(facts, [a, b], language) + _service_line([a, b], language)
    lines = []
    for option in chosen:
        bits = [inr(option["premium"])]
        if "cashless_at_dealer_workshop" in option:
            yes = option["cashless_at_dealer_workshop"]
            bits.append(_pick(language, f"cashless at your dealer's workshop: {'yes' if yes else 'no'}",
                              f"dealer workshop par cashless: {'haan' if yes else 'nahi'}"))
        bits += _service_bits(option, language)
        lines.append(f"• {option['insurer_name']}: " + " · ".join(bits))
    head = _pick(language, "The cover is the same in all of them. Here is what differs:",
                 "Cover sab mein ek jaisa hai. Farak yeh hai:")
    return head + "\n" + "\n".join(lines)


def insurer_price(facts: dict[str, Any], code: str, language: str, *, list_follows: bool = True) -> str:
    """One named insurer's price, its gap to the lowest premium, and (when the price card follows) that it joins the list."""
    option = _option(facts, code)
    if option is None:
        return _pick(language, "That insurer has not returned a price for this cover.",
                     "Is insurer ne is cover ke liye price nahi bheja.")
    name, premium, gap = option["insurer_name"], inr(option["premium"]), option["difference_vs_lowest"]
    if _hi(language):
        text = f"{name} ka premium {premium} hai, wahi cover jo aaj hai."
        text += " Yeh sabse kam premium hai." if not gap else f" Yeh sabse kam premium se {inr(gap)} zyada hai."
        return text + (" Neeche list mein isse bhi jod rahi hoon." if list_follows else "")
    text = f"{name} is {premium} for the same cover as today."
    text += " That is the lowest premium." if not gap else f" That is {inr(gap)} more than the lowest premium."
    return text + (" I've added it to the list below." if list_follows else "")


def choose_by_tap(name: str, language: str) -> str:
    """Typed text never chooses (FR-8): point at the tap."""
    return _pick(language,
                 f"To choose {name}, tap \"Choose {name}\" in the list below. I can't choose for you from a message.",
                 f"{name} chunne ke liye neeche list mein \"Choose {name}\" tap kijiye. Message se main choose nahi kar sakti.")


def list_closed(language: str) -> str:
    """A choice, or the price card, asked for while a payment link is out: the card after this reply says what is open."""
    return _pick(language,
                 "Choosing is done with a tap on the price card, and that card is closed once a payment link has been sent.",
                 "Insurer price card par tap karke chuna jaata hai, aur payment link bhejne ke baad woh card band ho jaata hai.")


def about_stopping(renewal: dict[str, Any], language: str, *, can_snooze: bool = False) -> str:
    """A question about stopping the messages, or a wish to keep them. Nothing is stopped by this reply."""
    end = day(renewal["end_date"])
    if _hi(language):
        policy = (f"aapki policy {end} ko khatam ho chuki hai" if renewal.get("lapsed")
                  else f"aapki policy waise hi rahegi aur {end} ko khatam hogi")
        text = (f"Maine kuch band nahi kiya hai. Yeh messages kabhi bhi band karne ke liye STOP likh kar bhejiye. Isse sirf "
                f"renewal messages band hote hain; {policy}.")
        if can_snooze:
            text += " Agar sirf kuch din ka break chahiye, toh reminder message par \"Remind me later\" tap kijiye."
        return text
    policy = (f"your policy ended on {end}" if renewal.get("lapsed")
              else f"your policy stays as it is and still ends on {end}")
    text = (f"I have not stopped anything. To stop these messages at any time, reply STOP. That only stops the renewal "
            f"messages; {policy}.")
    if can_snooze:
        text += " If you only want a break, tap Remind me later on the reminder message."
    return text


def one_thing(renewal: dict[str, Any], language: str, *, can_snooze: bool = False) -> str:
    """A wish about one thing ("don't text me the price", "stop messaging me about offers"): what can and what
    cannot be left out of the messages. Nothing is stopped by this reply, and no card comes with it."""
    end = day(renewal["end_date"])
    if _hi(language):
        policy = (f"aapki policy {end} ko khatam ho chuki hai" if renewal.get("lapsed")
                  else f"aapki policy waise hi rahegi aur {end} ko khatam hogi")
        text = ("Maine kuch band nahi kiya hai. In messages mein se koi ek cheez main hata nahi sakti: reminders fixed "
                "messages hain, aur unka text main badal nahi sakti. Price card aur payment link tabhi aate hain jab aap "
                "maangte hain ya tap karte hain. Saare renewal messages kabhi bhi band karne ke liye STOP likh kar bhejiye. "
                f"Isse sirf renewal messages band hote hain; {policy}.")
        if can_snooze:
            text += " Agar sirf kuch din ka break chahiye, toh reminder message par \"Remind me later\" tap kijiye."
        return text
    policy = (f"your policy ended on {end}" if renewal.get("lapsed")
              else f"your policy stays as it is and still ends on {end}")
    text = ("I have not stopped anything. I can't leave one thing out of these messages: the reminders are fixed messages, "
            "and I can't change what is in them. The price card and the payment link are sent only when you ask or tap for "
            f"them. To stop all renewal messages at any time, reply STOP. That only stops the renewal messages; {policy}.")
    if can_snooze:
        text += " If you only want a break, tap Remind me later on the reminder message."
    return text


def a_break(renewal: dict[str, Any], language: str, *, can_snooze: bool = False) -> str:
    """The owner asks for a pause that ends ("don't message me today", "stop reminders till Monday", "not today").
    Nothing is stopped or paused by this reply: it says what gives a break and how to stop for good."""
    end = day(renewal["end_date"])
    if _hi(language):
        policy = (f"aapki policy {end} ko khatam ho chuki hai" if renewal.get("lapsed")
                  else f"aapki policy waise hi rahegi aur {end} ko khatam hogi")
        text = "Likhe hue message se main messages kuch din ke liye rok nahi sakti, isliye abhi kuch badla nahi hai."
        if can_snooze:
            text += " Break ke liye reminder message par \"Remind me later\" tap kijiye."
        return text + (f" Messages hamesha ke liye band karne ke liye STOP likh kar bhejiye: isse sirf renewal messages band "
                       f"hote hain; {policy}.")
    policy = (f"your policy ended on {end}" if renewal.get("lapsed")
              else f"your policy stays as it is and still ends on {end}")
    text = "I can't pause the messages for a set time from a typed message, so nothing has changed."
    if can_snooze:
        text += " For a break, tap Remind me later on the reminder message."
    return text + f" To stop these messages for good, reply STOP: that only stops the renewal messages; {policy}."


def how_to_pay(state: str, status: dict[str, Any], language: str, *, list_follows: bool = False) -> str:
    """"How do I pay?", "where do I pay?", "pay kaise karu?": what the next step towards the payment is at this
    point of the journey. Typed words never pay, and nothing is chosen, created or changed by this reply.

    ``list_follows``: the owner named an insurer, so the price card with its row is sent right after this
    reply; before a choice the reply then points to the list below, not to the card above.
    """
    if list_follows and state not in ("insurer_chosen", "payment_pending", "paid", "issued") and not status.get("policy"):
        return _pick(language,
                     "You pay on a payment page, through a link in this chat. First choose an insurer: open the list "
                     "below and tap Choose. Then Confirm and pay on the summary creates the payment link. I can't take a "
                     "payment from a typed message.",
                     "Payment is chat ke link se, payment page par hota hai. Pehle insurer chuniye: neeche list kholiye aur "
                     "Choose tap kijiye. Phir summary par \"Confirm aur pay\" tap karne se payment link banta hai. Likhe hue "
                     "message se main payment nahi le sakti.")
    if status.get("policy") or state in ("paid", "issued"):
        done = globals()["status"](status, language)
        return _pick(language, f"There is nothing more to pay. {done}", f"Ab kuch pay nahi karna hai. {done}")
    if state == "payment_pending":
        return pay_on_link(status, language)
    if state == "insurer_chosen":
        chosen = status.get("chosen")
        which = f" for {chosen['insurer_name']} at {inr(chosen['premium'])}" if chosen else ""
        which_hi = f"{chosen['insurer_name']} ({inr(chosen['premium'])}) ka " if chosen else ""
        return _pick(language,
                     f"You pay on a payment page, through a link in this chat. Tap Confirm and pay on the summary above: "
                     f"it creates the payment link{which}. I can't take a payment from a typed message.",
                     f"Payment is chat ke link se, payment page par hota hai. Upar summary par \"Confirm aur pay\" tap "
                     f"kijiye: isse {which_hi}payment link banta hai. Likhe hue message se main payment nahi le sakti.")
    if state == "quotes_shown":
        return _pick(language,
                     "You pay on a payment page, through a link in this chat. First choose an insurer: open the list on "
                     "the price card above and tap Choose. Then Confirm and pay on the summary creates the payment link. "
                     "I can't take a payment from a typed message.",
                     "Payment is chat ke link se, payment page par hota hai. Pehle insurer chuniye: upar price card ki list "
                     "kholiye aur Choose tap kijiye. Phir summary par \"Confirm aur pay\" tap karne se payment link banta "
                     "hai. Likhe hue message se main payment nahi le sakti.")
    return _pick(language,
                 "You pay on a payment page, through a link in this chat. First tap View policy details and choose an "
                 "insurer on the price card. Then Confirm and pay on the summary creates the payment link. I can't take "
                 "a payment from a typed message.",
                 "Payment is chat ke link se, payment page par hota hai. Pehle View policy details tap kijiye aur price card "
                 "par insurer chuniye. Phir summary par \"Confirm aur pay\" tap karne se payment link banta hai. Likhe hue "
                 "message se main payment nahi le sakti.")


def document_again(status: dict[str, Any], language: str) -> str:
    """The owner asks for the policy document or its link again. Without a policy, this is the status reply."""
    policy = status.get("policy")
    if not policy:
        return globals()["status"](status, language)
    return _pick(language,
                 f"Your policy {policy['policy_number']} from {policy['insurer_name']} is issued. The document is attached "
                 f"to the message that begins \"Your policy is issued\", a little above in this chat: tap it there to open it.",
                 f"Aapki {policy['insurer_name']} policy {policy['policy_number']} issue ho chuki hai. Document us message ke "
                 f"saath hai jo \"Your policy is issued\" se shuru hota hai, is chat mein thoda upar: wahan tap karke kholiye.")


def confirm_by_tap(status: dict[str, Any], language: str) -> str:
    """Typed "yes" or "confirm" on the summary never confirms (FR-9): point at the button."""
    chosen = status.get("chosen")
    if not chosen:
        return _pick(language,
                     "To create the payment link, tap Confirm and pay on the summary above. I can't confirm from a "
                     "typed message.",
                     "Payment link banane ke liye upar summary par \"Confirm aur pay\" tap kijiye. Likhe hue message "
                     "se main confirm nahi kar sakti.")
    name, premium = chosen["insurer_name"], inr(chosen["premium"])
    return _pick(language,
                 f"To create the payment link for {name} at {premium}, tap Confirm and pay on the summary above. "
                 f"I can't confirm from a typed message.",
                 f"{name} ({premium}) ka payment link banane ke liye upar summary par \"Confirm aur pay\" tap kijiye. "
                 f"Likhe hue message se main confirm nahi kar sakti.")


def choose_from_list(language: str) -> str:
    """Typed "yes" or "go ahead" on the prices never chooses (FR-8): the card comes back with its list."""
    return _pick(language,
                 "To go ahead, open the list on the price card below and tap Choose next to the insurer you want. "
                 "I can't choose from a typed message.",
                 "Aage badhne ke liye neeche price card ki list kholiye aur jo insurer chahiye uske saamne Choose tap "
                 "kijiye. Likhe hue message se main choose nahi kar sakti.")


def pay_on_link(status: dict[str, Any], language: str) -> str:
    """Typed "yes", "pay now" or "send me the link again" while a payment is open: payment happens on the payment
    page only. A link that has run out with its price hold is never called open."""
    payment = status.get("payment")
    if not payment:
        return _pick(language,
                     "Payment happens only on the payment page of the link in this chat. I can't take it from a "
                     "typed message.",
                     "Payment sirf is chat ke link ke payment page par hota hai. Likhe hue message se main payment "
                     "nahi le sakti.")
    amount, name = inr(payment["amount"]), payment["insurer_name"]
    if payment.get("link_expired"):
        return _pick(language,
                     f"The payment link for {amount} to {name} has expired, and that price is no longer held. Nothing "
                     f"was charged. To renew at today's prices a person from the team has to help: tap Talk to a "
                     f"person, or type \"call me\".",
                     f"{name} ke liye {amount} ka payment link expire ho gaya hai, aur woh price ab held nahi hai. Koi "
                     f"paisa nahi kata. Aaj ke prices par renew karne ke liye team ke ek person ki madad chahiye: Kisi se "
                     f"baat karein tap kijiye, ya \"call me\" likhiye.")
    return _pick(language,
                 f"Your payment link for {amount} to {name} is in an earlier message. To get it again, tap Confirm and "
                 f"pay on the summary. Payment happens only on that page; I can't take it from a typed message.",
                 f"{name} ke liye {amount} ka payment link pichhle message mein hai. Dobara paane ke liye summary par "
                 f"\"Confirm aur pay\" tap kijiye. Payment sirf usi page par hota hai; likhe hue message se main payment "
                 f"nahi le sakti.")


def no_agent_needed(partner: str, language: str) -> str:
    """"Do I need an agent to renew?": no, and a person is still on offer."""
    return _pick(language,
                 f"No, you don't need an agent or a visit. You can renew right here: see the prices, tap Choose for an "
                 f"insurer, check the summary and pay through the link. If you'd rather talk to someone, I can ask a "
                 f"person from {partner}.",
                 f"Nahi, agent ya dealer ke paas jaane ki zaroorat nahi hai. Aap yahin renew kar sakte hain: prices "
                 f"dekhiye, insurer ke liye Choose tap kijiye, summary check kijiye aur link se pay kijiye. Kisi se baat "
                 f"karni ho toh main {partner} se ek person ko bula sakti hoon.")


def commission(language: str) -> str:
    """A question about commission: the assistant holds none, and it plays no part in what is shown (PRD 5)."""
    return _pick(language,
                 "I don't have anyone's commission, and it plays no part in what I show. The price card lists your "
                 "current insurer first and then the lowest premiums, by a fixed rule. The premium on the card includes "
                 "GST and is the amount on your payment link.",
                 "Mere paas kisi ka commission nahi hota, aur jo main dikhati hoon usmein uska koi role nahi hai. Price "
                 "card mein pehle aapka current insurer hota hai, phir sabse kam premium, ek fixed rule se. Card ke "
                 "premium mein GST shaamil hai, aur payment link par wahi amount hota hai.")


def keep_current(facts: dict[str, Any], language: str, *, list_follows: bool = True) -> str:
    current = _option(facts, current=True)
    low = _lowest(facts)
    if current is None:
        return _pick(language, "Your current insurer has not returned a price this time.",
                     "Aapke current insurer ne is baar price nahi bheja.")
    name, premium = current["insurer_name"], inr(current["premium"])
    gap = current["difference_vs_lowest"]
    if _hi(language):
        text = f"Haan, aap {name} ke saath reh sakte hain. Renewal premium {premium} hai, wahi cover."
        if gap and low:
            text += f" Yeh sabse kam premium ({low['insurer_name']}, {inr(low['premium'])}) se {inr(gap)} zyada hai."
        elif not gap:
            text += " Yeh sabse kam premium bhi hai."
        return text + (f" Jab chahein, list mein \"Choose {name}\" tap kijiye." if list_follows else "")
    text = f"Yes, you can stay with {name}. Its renewal premium is {premium} for the same cover."
    if gap and low:
        text += f" That is {inr(gap)} more than the lowest premium ({low['insurer_name']}, {inr(low['premium'])})."
    elif not gap:
        text += " It is also the lowest premium."
    return text + (f" Tap \"Choose {name}\" in the list when you're ready." if list_follows else "")


def third_party(tp_quotes: dict[str, Any], current_code: str, partner: str, language: str) -> str:
    rows = tp_quotes.get("quotes", [])
    if not rows:
        return _pick(language, "No insurer returned a third-party price.", "Kisi insurer ne third-party price nahi bheja.")
    current = next((row for row in rows if row["insurer_code"] == current_code), None)
    low = min(rows, key=lambda row: row["premium"])
    same = all(row["premium"] == low["premium"] for row in rows)
    if _hi(language):
        if same:
            price = f"Sirf third-party cover har insurer se {inr(low['premium'])} ka hai."
        else:
            price = f"Sirf third-party cover sabse kam {inr(low['premium'])} ka hai ({low['insurer_name']})."
            if current:
                price += f" {current['insurer_name']} se {inr(current['premium'])}."
        return (price + " Isme doosron ko hue nuksaan ka cover hai, lekin aapki apni car ka nuksaan ya chori cover nahi hoti. "
                f"Cover type badalna abhi ek person karta hai; chahein toh main {partner} se kisi ko madad ke liye bula sakti hoon.")
    if same:
        price = f"Third-party-only cover is {inr(low['premium'])} with every insurer that answered."
    else:
        price = f"Third-party-only cover starts at {inr(low['premium'])} ({low['insurer_name']})."
        if current:
            price += f" With {current['insurer_name']} it is {inr(current['premium'])}."
    return (price + " It covers injury or damage you cause to others, but it no longer covers damage to your own car or "
            f"its theft. Switching the cover type is done by a person in this first version; I can ask one from {partner} "
            f"to help.")


def discount(with_quotes: dict[str, Any], without_quotes: dict[str, Any] | None, facts: dict[str, Any],
             language: str) -> str:
    current_code = facts.get("current_insurer_code")
    low = _lowest(facts)
    now = next((row for row in with_quotes.get("quotes", []) if row["insurer_code"] == current_code), None)
    then = None
    if without_quotes is not None:
        then = next((row for row in without_quotes.get("quotes", []) if row["insurer_code"] == current_code), None)
    levers = []
    if now and then:
        gap = now["premium"] - then["premium"]
        levers.append(_pick(language,
                            f"without zero depreciation, {now['insurer_name']} would be {inr(then['premium'])}, "
                            f"{inr(gap)} less",
                            f"zero dep ke bina {now['insurer_name']} ka premium {inr(then['premium'])} hoga, yaani "
                            f"{inr(gap)} kam"))
    if low:
        levers.append(_pick(language,
                            f"the lowest premium for the same cover is {inr(low['premium'])} from {low['insurer_name']}",
                            f"wahi cover ka sabse kam premium {inr(low['premium'])} hai ({low['insurer_name']})"))
    if _hi(language):
        text = "Main discount nahi de sakti: prices insurers se aate hain."
        if levers:
            text += " Jo cheezein price badalti hain: " + "; aur ".join(levers) + "."
        return text
    text = "I can't give a discount: the prices come from the insurers."
    if levers:
        text += " What does change the price: " + "; and ".join(levers) + "."
    return text


def without_zero_dep(with_quotes: dict[str, Any], without_quotes: dict[str, Any] | None, facts: dict[str, Any],
                     language: str, *, list_follows: bool = True) -> str:
    """The price with and without zero depreciation for the current insurer, and where the tap for it is."""
    if without_quotes is None:
        return _pick(language,
                     "Your current cover does not include zero depreciation, so there is nothing to take out.",
                     "Aapke current cover mein zero dep shaamil nahi hai, isliye hataane ko kuch nahi hai.")
    current_code = facts.get("current_insurer_code")
    now = next((row for row in with_quotes.get("quotes", []) if row["insurer_code"] == current_code), None)
    then = next((row for row in without_quotes.get("quotes", []) if row["insurer_code"] == current_code), None)
    low = without_quotes.get("lowest_premium")
    parts = []
    if now and then:
        gap = now["premium"] - then["premium"]
        parts.append(_pick(language,
                           f"Without zero depreciation, {now['insurer_name']} would be {inr(then['premium'])} in place of "
                           f"{inr(now['premium'])}: {inr(gap)} less.",
                           f"Zero dep ke bina {now['insurer_name']} ka premium {inr(now['premium'])} ki jagah "
                           f"{inr(then['premium'])} hoga, yaani {inr(gap)} kam."))
    if low:
        parts.append(_pick(language, f"The lowest premium without it is {inr(low)}.",
                           f"Zero dep ke bina sabse kam premium {inr(low)} hai."))
    if list_follows:
        parts.append(_pick(language,
                           "Without it, the cost of worn parts is cut from a claim. To see every price that way, open the "
                           "list on the price card and tap Change cover. (Demo: sample prices.)",
                           "Iske bina claim ke time parts ki ghisai ka paisa kata jaata hai. Saare prices is tarah dekhne ke "
                           "liye price card ki list mein Change cover tap kijiye. (Demo: sample prices.)"))
    else:
        parts.append(_pick(language,
                           "Without it, the cost of worn parts is cut from a claim. (Demo: sample prices.)",
                           "Iske bina claim ke time parts ki ghisai ka paisa kata jaata hai. (Demo: sample prices.)"))
    return " ".join(parts)


def help_choose(facts: dict[str, Any], partner: str, language: str) -> str:
    """The short version of PRD 4.6. It never names a pick."""
    low = _lowest(facts)
    chosen = facts.get("options", [])
    parts = []
    if low:
        parts.append(_pick(language, f"Lowest premium: {low['insurer_name']}, {inr(low['premium'])}.",
                           f"Sabse kam premium: {low['insurer_name']}, {inr(low['premium'])}."))
    if facts.get("workshop_list_known"):
        yes = [o["insurer_name"] for o in chosen if o.get("cashless_at_dealer_workshop")]
        dealer = facts["dealer_name"]
        if yes:
            parts.append(_pick(language, f"Cashless at the workshop of {dealer}: {names(yes)}.",
                               f"{dealer} ke workshop par cashless: {names(yes, language)}."))
        else:
            parts.append(_pick(language, f"None of the options shown is cashless at the workshop of {dealer}.",
                               f"Dikhaye gaye options mein se koi bhi {dealer} ke workshop par cashless nahi hai."))
    top = (facts.get("highest_claims_paid_overall") or [None])[0]
    if top and top.get("claims_paid"):
        share = f"{pct(top['claims_paid']['value'])}{_figure_note(top['claims_paid'], language)}"
        parts.append(_pick(language, f"Highest share of claims paid: {top['insurer_name']}, {share}.",
                           f"Claims paid ka sabse zyada share: {top['insurer_name']}, {share}."))
    if _hi(language):
        return ("Main aapke liye chun nahi sakti, lekin short mein: " + " ".join(parts) +
                f" Cover sab mein ek jaisa hai. Faisla aapka hai; chahein toh main {partner} se kisi person ko baat karne "
                f"ke liye bula sakti hoon.")
    return ("I can't pick for you, but here is the short version. " + " ".join(parts) +
            f" The cover is the same in all of them. The choice is yours; if you'd like to talk it through, I can ask a "
            f"person from {partner} to help.")


def dealer_quoted_less(facts: dict[str, Any], partner: str, language: str) -> str:
    low = _lowest(facts)
    price = ""
    if low:
        price = _pick(language, f" The lowest premium on this panel for the same cover is {inr(low['premium'])} from "
                                f"{low['insurer_name']}.",
                      f" Is panel par wahi cover ka sabse kam premium {inr(low['premium'])} hai ({low['insurer_name']}).")
    return _pick(language,
                 f"I can't see that quote, so I won't argue with it.{price} If you'd like, a person from {partner} can "
                 f"look at it with you.",
                 f"Woh quote main dekh nahi sakti, isliye us par bahas nahi karungi.{price} Chahein toh {partner} se ek "
                 f"person aapke saath dekh sakta hai.")


# ---------------------------------------------------------------------------------------------- price change


def _line_words(key: str, language: str) -> str:
    words = {
        "own_damage": ("Own damage", "Own damage"),
        "ncb_discount": ("No Claim Bonus discount", "No Claim Bonus discount"),
        "addons": ("Add-ons", "Add-ons"),
        "third_party": ("Third-party cover", "Third-party cover"),
        "gst": ("GST", "GST"),
    }[key]
    return words[1] if _hi(language) else words[0]


def price_change(change: dict[str, Any], renewal: dict[str, Any], language: str) -> str:
    """The line items of ``explain_price_change`` and nothing else (FR-20)."""
    if not change.get("available"):
        return _pick(language,
                     "I don't have last year's figures for your policy, so I can't break the change down.",
                     "Mere paas pichhle saal ke figures nahi hain, isliye main badlaav ka hisaab nahi de sakti.")
    who = _who(renewal, language)
    name, new, previous, diff = change["insurer_name"], change["new_total"], change["previous_total"], change["difference"]
    lines = [line for line in change["lines"] if line["change"]]
    claim_month = change.get("last_claim_month")
    bullets = []
    for line in lines:
        amount = inr(line["change"])
        up = line["change"] > 0
        if line["key"] == "ncb_discount":
            p, n = pct(change["previous_ncb_percent"]), pct(change["new_ncb_percent"])
            if _hi(language):
                why = (f"{month(claim_month)} mein claim hua tha, isliye bonus {p} se {n} ho gaya" if claim_month and up
                       else f"bonus {p} se {n} ho gaya")
                bullets.append(f"• No Claim Bonus: {why}. Is wajah se premium {amount} {'zyada' if up else 'kam'} hai.")
            else:
                why = (f"because of the claim in {month(claim_month)}, your bonus went from {p} to {n}" if claim_month and up
                       else f"your bonus goes from {p} to {n}")
                bullets.append(f"• No Claim Bonus: {why}, which makes the premium {amount} {'higher' if up else 'lower'}.")
            continue
        label = _line_words(line["key"], language)
        if _hi(language):
            bullets.append(f"• {label}: {amount} {'zyada' if up else 'kam'}.")
        else:
            bullets.append(f"• {label}: {amount} {'more' if up else 'less'}.")

    if _hi(language):
        if diff > 0:
            head = (f"{who}, is baar {name} ka premium {inr(new)} hai, pichhle saal se {inr(diff)} zyada "
                    f"(pichhle saal {inr(previous)} tha). Wajah:")
        elif diff < 0:
            head = f"{who}, is baar {name} ka premium {inr(new)} hai, pichhle saal ({inr(previous)}) se {inr(diff)} kam. Badlaav:"
        else:
            head = f"{who}, {name} ka premium pichhle saal jitna hi hai: {inr(new)}."
        tail = "\nYeh sab milakar poora farak banta hai." if bullets else ""
        note = " (Pichhle saal ke figures sample rate card se estimate kiye gaye hain.)" if change.get("generated") else ""
        return "\n".join([head, *bullets]) + tail + note
    if diff > 0:
        head = f"Your renewal premium with {name} is {inr(new)}, {inr(diff)} more than last year's {inr(previous)}. Here is what changed:"
    elif diff < 0:
        head = (f"Your renewal premium with {name} is actually {inr(diff)} lower than last year: {inr(new)} against "
                f"{inr(previous)}. Here is what changed:")
    else:
        head = f"Your renewal premium with {name} is the same as last year: {inr(new)}."
    tail = "\nThese lines add up to the difference." if bullets else ""
    note = " (Last year's figures are estimated from the sample rate card.)" if change.get("generated") else ""
    return "\n".join([head, *bullets]) + tail + note


# ---------------------------------------------------------------------------------------------- terms and claims


def term(note: dict[str, Any], language: str) -> str:
    """Two sentences from the knowledge note, then this owner's own figure for that term."""
    if not note.get("found"):
        return _pick(language,
                     "I don't have a note on that term. I can explain IDV, No Claim Bonus, zero dep, roadside assistance, "
                     "engine protect, consumables, third party, own damage, cashless garages and claims paid.",
                     "Is term par mere paas note nahi hai. Main IDV, No Claim Bonus, zero dep, roadside assistance, engine "
                     "protect, consumables, third party, own damage, cashless garage aur claims paid samjha sakti hoon.")
    text = note["text"]
    figure = note.get("your_figure") or {}
    if "price_before_gst" in figure:
        label = pricing.ADDON_TABLE.get(figure["addon"], {}).get("label", figure["addon"]).lower()
        text += _pick(language,
                      f" In your quote from {figure['insurer_name']}, {label} costs {inr(figure['price_before_gst'])} before GST.",
                      f" Aapke {figure['insurer_name']} quote mein {label} {inr(figure['price_before_gst'])} ka hai (GST se pehle).")
    elif figure.get("included_in_your_quote") is False:
        text += _pick(language, " Your current cover does not include it.", " Aapke current cover mein yeh shaamil nahi hai.")
    elif "insured_value_at_renewal" in figure:
        text += _pick(language,
                      f" Your insured value at renewal is {inr(figure['insured_value_at_renewal'])} "
                      f"({inr(figure['insured_value_now'])} on the current policy).",
                      f" Renewal par aapki IDV {inr(figure['insured_value_at_renewal'])} hai "
                      f"(abhi ki policy par {inr(figure['insured_value_now'])}).")
    elif "ncb_percent_at_renewal" in figure:
        now, then = pct(figure["ncb_percent_now"]), pct(figure["ncb_percent_at_renewal"])
        text += _pick(language, f" Your bonus is {now} now and {then} at this renewal.",
                      f" Aapka bonus abhi {now} hai, is renewal par {then} hoga.")
    elif "policy_end_date" in figure:
        end, window = day(figure["policy_end_date"]), figure["bonus_kept_if_renewed_within_days_of_the_end_date"]
        if figure.get("lapsed"):
            text += _pick(language,
                          f" Your policy ended on {end}. The bonus is kept if you renew within {window} days of that date.",
                          f" Aapki policy {end} ko khatam ho chuki hai. Us date ke {window} din ke andar renew karein toh "
                          f"bonus bana rehta hai.")
        else:
            text += _pick(language,
                          f" Your policy ends on {end}. The bonus is kept if you renew within {window} days of that date.",
                          f" Aapki policy {end} ko khatam hoti hai. Us date ke {window} din ke andar renew karein toh "
                          f"bonus bana rehta hai.")
    return text


def claim_on_record(renewal: dict[str, Any], change: dict[str, Any] | None, language: str) -> str:
    """A claim the record shows: the bonus resets as the rules say, with the rupee effect from the tool."""
    claims, when = renewal["claims_in_term"], renewal.get("last_claim_month")
    p, n = pct(renewal["ncb_percent_now"]), pct(renewal["ncb_percent_at_renewal"])
    effect = None
    if change and change.get("available"):
        effect = next((line for line in change["lines"] if line["key"] == "ncb_discount" and line["change"]), None)
    when_text = f" ({month(when)})" if when else ""
    if _hi(language):
        text = (f"Haan, record mein is policy saal {claims} claim hai{when_text}. Isliye renewal par No Claim Bonus "
                f"{p} se {n} ho jaata hai.")
        if effect:
            text += f" {change['insurer_name']} ke saath is wajah se premium {inr(effect['change'])} zyada hai."
        return text
    text = (f"Yes, the record shows {claims} claim this policy year{when_text}. So your No Claim Bonus goes from {p} to "
            f"{n} at this renewal.")
    if effect:
        text += f" With {change['insurer_name']} that makes the premium {inr(effect['change'])} higher."
    return text


def claim_not_on_record(partner: str, language: str) -> str:
    return _pick(language,
                 f"Your record shows no claim this policy year, and I can't change the price on a message. I've asked a "
                 f"person from {partner} to check it with you.",
                 f"Aapke record mein is policy saal koi claim nahi hai, aur main message ke basis par price nahi badal "
                 f"sakti. Maine {partner} ke ek person ko yeh check karne ke liye bola hai.")


POLICY_CHANGES = {
    "bank_name": ("Removing the bank's name after a loan is closed", "Loan band hone ke baad bank ka naam hatana"),
    "loan": ("Changing what the policy says about the loan or the bank", "Policy par loan ya bank ki jaankari badalna"),
    "insured_value": ("A change of insured value", "Insured value badalna"),
    "other": ("That", "Yeh"),
}


def policy_change(kind: str, partner: str, language: str) -> str:
    en, hi = POLICY_CHANGES.get(kind, POLICY_CHANGES["other"])
    return _pick(language,
                 f"{en} is a change to the policy itself (an endorsement), which is outside this renewal chat. I've asked "
                 f"a person from {partner} to help with it; the renewal prices stay as they are.",
                 f"{hi} policy mein badlaav (endorsement) hai, jo is renewal chat se bahar hai. Maine {partner} ke ek "
                 f"person ko madad ke liye bola hai; renewal prices waise hi rahenge.")


def outside_renewal(partner: str, language: str) -> str:
    """A question that mentions the loan, the bank's name or a change to the policy and asks us to do something
    about it ("..., can you fix it?"): a person is asked, and no change is named, because the owner named none."""
    return _pick(language,
                 f"That is outside what I can answer in this renewal chat, so I've asked a person from {partner} to help "
                 f"with it; the renewal prices stay as they are.",
                 f"Yeh is renewal chat mein mere jawab se bahar hai, isliye maine {partner} ke ek person ko madad ke liye "
                 f"bola hai; renewal prices waise hi rahenge.")


def a_person_can_answer(partner: str, language: str) -> str:
    """A question that only mentions the loan, the bank's name or a change to the policy, with nothing asked
    for: nobody is brought in and nothing is called a request. The reply says who can answer and how to ask."""
    return _pick(language,
                 f"That is outside what I can answer in this renewal chat, and nothing has been changed. A person from "
                 f"{partner} can answer it: to ask for one, type \"talk to a person\".",
                 f"Yeh is renewal chat mein mere jawab se bahar hai, aur kuch badla nahi hai. {partner} ka ek person "
                 f"iska jawab de sakta hai: unse baat karne ke liye \"kisi se baat karni hai\" likhiye.")


def status(st: dict[str, Any], language: str) -> str:
    policy, payment, chosen = st.get("policy"), st.get("payment"), st.get("chosen")
    if policy:
        return _pick(language,
                     f"Your policy is issued: {policy['insurer_name']}, policy number {policy['policy_number']}, valid "
                     f"{day(policy['start_date'])} to {day(policy['end_date'])}. The document is in this chat.",
                     f"Aapki policy issue ho gayi hai: {policy['insurer_name']}, policy number {policy['policy_number']}, "
                     f"{day(policy['start_date'])} se {day(policy['end_date'])} tak. Document isi chat mein hai.")
    if payment and payment["status"] != "paid" and payment.get("link_expired"):
        return pay_on_link(st, language)
    if payment and payment["status"] == "paid":
        return _pick(language, f"Your payment of {inr(payment['amount'])} is confirmed. The policy follows in this chat.",
                     f"Aapka {inr(payment['amount'])} ka payment confirm ho gaya hai. Policy isi chat mein aayegi.")
    if payment:
        return _pick(language,
                     f"I don't see a confirmed payment yet on your link for {inr(payment['amount'])} to "
                     f"{payment['insurer_name']}. Please do not pay twice; I'll message you the moment it is confirmed.",
                     f"{payment['insurer_name']} ke {inr(payment['amount'])} wale link par abhi confirm payment nahi dikh "
                     f"raha. Kripya do baar pay mat kijiye; confirm hote hi main message karungi.")
    if chosen:
        return _pick(language,
                     f"You chose {chosen['insurer_name']} at {inr(chosen['premium'])}. Nothing has been paid yet; tap "
                     f"Confirm and pay on the summary when you're ready.",
                     f"Aapne {chosen['insurer_name']} chuna hai, {inr(chosen['premium'])}. Abhi tak koi payment nahi hua; "
                     f"jab chahein summary par Confirm and pay tap kijiye.")
    return _pick(language,
                 "I don't see a payment for this renewal: nothing has been chosen or paid in this chat yet. Tap View "
                 "policy details to see today's prices.",
                 "Is renewal par mujhe koi payment nahi dikh raha: is chat mein abhi tak kuch chuna ya pay nahi hua hai. "
                 "Aaj ke prices ke liye View policy details tap kijiye.")
