"""RR-141: replies to two direct questions the simulated assistant used to answer with a stock price line.

* "Is SBI General cashless at my dealer?" / "Which insurers are cashless at my dealer's workshop?"
* "Is HDFC ERGO my current insurer?" / "Who is my current insurer?"

Each answer is read from a tool result (``compare_quotes``: ``cashless_at_dealer_workshop`` per option,
``cashless_at_dealer_workshop_overall`` and ``workshop_list_known``; ``get_renewal``: ``current_insurer``) and says
plainly when the record does not have it. Nothing here names a pick, a figure of its own or an insurer that the tool
results do not hold. Same wording as the existing cashless sentences (``render._workshop_line``) wherever the fact is
the same, so the check on an answer reads it the same way.
"""

from __future__ import annotations

from typing import Any

from app.ai import render
from app.ai.render import _hi, _pick, names
from app.quotes import catalog


def _option(facts: dict[str, Any], code: str) -> dict[str, Any] | None:
    return next((o for o in facts.get("options", []) if o.get("insurer_code") == code), None)


def _cashless_list(facts: dict[str, Any], language: str) -> str:
    """Every insurer on the quotes that is cashless at the dealer's workshop (the whole panel that answered)."""
    dealer = facts["dealer_name"]
    cashless = list(facts.get("cashless_at_dealer_workshop_overall") or [])
    partial = bool(facts.get("unanswered"))
    if _hi(language):
        scope = "Jin insurers ne price bheja unmein se " if partial else ""
        if cashless:
            return f"{scope}{dealer} ke workshop par cashless: {names(cashless, language)}."
        return f"{scope}kisi ka bhi {dealer} ke workshop par cashless tie-up nahi hai."
    scope = "Of the insurers that returned a price, " if partial else ""
    if cashless:
        lead = f"{scope}cashless at the workshop of {dealer}: " if partial else f"Cashless at the workshop of {dealer}: "
        return f"{lead}{names(cashless)}."
    if partial:
        return f"{scope}none has a cashless tie-up with the workshop of {dealer}."
    return f"None of the insurers has a cashless tie-up with the workshop of {dealer}."


def _unknown(facts: dict[str, Any], language: str, partner: str) -> str:
    dealer = facts.get("dealer_name") or ""
    return _pick(language,
                 f"I don't have the list of cashless tie-ups for the workshop of {dealer}, so I can't say which insurers are "
                 f"cashless there. A person from {partner} can confirm it: to ask for one, type \"talk to a person\".",
                 f"Mere paas {dealer} ke workshop ke cashless tie-ups ki list nahi hai, isliye main nahi bata sakti ki kaun "
                 f"sa insurer wahan cashless hai. {partner} ka ek person confirm kar sakta hai: unse baat karne ke liye "
                 f"\"kisi se baat karni hai\" likhiye.")


def cashless_at_dealer(facts: dict[str, Any], asked: list[str], partner: str, language: str) -> str:
    """The answer to a direct cashless question. ``asked`` are the insurer codes the owner named (empty: all of them)."""
    if not facts.get("workshop_list_known"):
        return _unknown(facts, language, partner)
    dealer = facts["dealer_name"]
    if not asked:
        return _cashless_list(facts, language)

    options = [o for code in asked if (o := _option(facts, code))]
    missing = [name for name in facts.get("not_answered", [])]
    parts: list[str] = []
    if len(options) == 1:
        option = options[0]
        name = option["insurer_name"]
        if option.get("cashless_at_dealer_workshop"):
            parts.append(_pick(language, f"Yes, {name} has a cashless tie-up with the workshop of {dealer}.",
                               f"Haan, {name} ka {dealer} ke workshop par cashless tie-up hai."))
        elif option.get("cashless_at_dealer_workshop") is False:
            parts.append(_pick(language, f"No, {name} does not have a cashless tie-up with the workshop of {dealer}.",
                               f"Nahi, {name} ka {dealer} ke workshop par cashless tie-up nahi hai."))
            if facts.get("cashless_at_dealer_workshop_overall"):
                parts.append(_cashless_list(facts, language))
    elif options:
        parts.append(render._workshop_line(facts, options, language).strip())
    if missing:
        parts.append(_pick(language,
                           f"{names(missing)} did not return a price this time, so I can't say from the quotes whether "
                           f"{'it is' if len(missing) == 1 else 'they are'} cashless there.",
                           f"{names(missing, language)} ne is baar price nahi bheja, isliye quotes se main nahi bata sakti ki "
                           f"wahan cashless hai ya nahi."))
    if not parts:
        return _unknown(facts, language, partner)
    return " ".join(parts)


def current_insurer(renewal: dict[str, Any], asked: list[str], language: str) -> str:
    """The answer to "is X my current insurer?" (one insurer named) or "who is my current insurer?" (none, or several)."""
    current = renewal["current_insurer"]
    name = current["name"]
    if len(asked) == 1:
        if asked[0] == current["code"]:
            return _pick(language, f"Yes, your current insurer is {name}.", f"Haan, aapka current insurer {name} hai.")
        other = catalog.insurer_name(asked[0])
        return _pick(language, f"No, your current insurer is {name}, not {other}.",
                     f"Nahi, aapka current insurer {name} hai, {other} nahi.")
    return _pick(language, f"Your current insurer is {name}.", f"Aapka current insurer {name} hai.")
