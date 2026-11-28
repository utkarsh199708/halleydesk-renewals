"""Cost per 1,000 conversations for each WhatsApp route (RR-95). Illustrative: rates come only from the environment.

    WA_RATE_UTILITY=... WA_RATE_MARKETING=... WA_RATE_SERVICE=... \\
    BSP_MARKUP_PER_MSG=... BSP_PLAN_FEE_MONTHLY=... python scripts/whatsapp_cost_model.py

Every rate defaults to the literal string TBD. While any rate the chosen options need is TBD, unset or not a plain
non-negative number, the script prints no number at all (exit code 2). No rate, price or quote is stored in the repository.
Nothing here sends anything or touches the network.
"""
from __future__ import annotations

import argparse
import os
import sys
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Mapping

DEFAULTS = {
    "WA_RATE_UTILITY": "TBD",       # Meta charge per billable utility message
    "WA_RATE_MARKETING": "TBD",     # Meta charge per billable marketing message
    "WA_RATE_SERVICE": "TBD",       # Meta charge per billable service message (may be 0 when supplied)
    "BSP_MARKUP_PER_MSG": "TBD",    # reseller markup on every message, inbound and outbound
    "BSP_PLAN_FEE_MONTHLY": "TBD",  # enterprise plan fee per month, spread over monthly conversations
}
META = ("WA_RATE_UTILITY", "WA_RATE_MARKETING", "WA_RATE_SERVICE")
OPTIONS = {
    "direct": META,
    "bsp_enterprise": META + ("BSP_PLAN_FEE_MONTHLY",),
    "bsp_reseller": META + ("BSP_MARKUP_PER_MSG",),
}


class RateError(Exception):
    pass


@dataclass
class Assumptions:
    """Traffic assumptions (not prices). Illustrative defaults; change them with the flags."""
    mix: dict = field(default_factory=lambda: {"utility": Decimal("0.5"), "marketing": Decimal("0.1"), "service": Decimal("0.4")})
    billable_msgs_per_conversation: Decimal = Decimal(2)
    inbound_msgs_per_conversation: Decimal = Decimal(3)
    monthly_conversations: Decimal = Decimal(10000)


def parse_rates(env: Mapping[str, str], names=tuple(DEFAULTS)) -> dict[str, Decimal]:
    """Read the named rates from env. Raises RateError naming every one that is TBD, missing or not a plain number."""
    bad, rates = [], {}
    for name in names:
        raw = str(env.get(name, DEFAULTS[name])).strip()
        try:
            if raw == "" or raw.upper() == "TBD":
                raise InvalidOperation
            value = Decimal(raw)
            if not value.is_finite() or value < 0:
                raise InvalidOperation
            rates[name] = value
        except InvalidOperation:
            bad.append(name)
    if bad:
        raise RateError(", ".join(bad))
    return rates


def compute(rates: Mapping[str, Decimal], a: Assumptions, options=tuple(OPTIONS)) -> dict[str, Decimal]:
    per_msg = (a.mix["utility"] * rates.get("WA_RATE_UTILITY", 0) + a.mix["marketing"] * rates.get("WA_RATE_MARKETING", 0)
               + a.mix["service"] * rates.get("WA_RATE_SERVICE", 0))
    direct = Decimal(1000) * a.billable_msgs_per_conversation * per_msg
    out = {}
    for opt in options:
        if opt == "direct":
            total = direct
        elif opt == "bsp_enterprise":
            total = direct + rates["BSP_PLAN_FEE_MONTHLY"] / a.monthly_conversations * 1000
        else:
            total = direct + Decimal(1000) * (a.billable_msgs_per_conversation + a.inbound_msgs_per_conversation) * rates["BSP_MARKUP_PER_MSG"]
        out[opt] = total.quantize(Decimal("0.01"))
    return out


def main(argv: list[str] | None = None, env: Mapping[str, str] | None = None) -> int:
    env = os.environ if env is None else env
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--option", choices=("all",) + tuple(OPTIONS), default="all")
    p.add_argument("--mix", default="utility=0.5,marketing=0.1,service=0.4", help="share of billable messages per category; sums to 1")
    p.add_argument("--billable-msgs", default="2", help="billable messages per conversation")
    p.add_argument("--inbound-msgs", default="3", help="inbound messages per conversation (reseller markup applies)")
    p.add_argument("--monthly-conversations", default="10000", help="spreads the monthly plan fee")
    args = p.parse_args(argv)
    chosen = tuple(OPTIONS) if args.option == "all" else (args.option,)
    needed = tuple(dict.fromkeys(n for o in chosen for n in OPTIONS[o]))
    try:
        rates = parse_rates(env, needed)
        mix = {k: Decimal(v) for k, v in (kv.split("=") for kv in args.mix.split(","))}
        a = Assumptions(mix=mix, billable_msgs_per_conversation=Decimal(args.billable_msgs),
                        inbound_msgs_per_conversation=Decimal(args.inbound_msgs), monthly_conversations=Decimal(args.monthly_conversations))
        if set(mix) != {"utility", "marketing", "service"} or sum(mix.values()) != 1 or a.monthly_conversations <= 0:
            raise ValueError("--mix needs utility, marketing, service summing to 1; monthly conversations must be above 0")
    except RateError as exc:
        print(f"No number printed: set a real rate for: {exc}", file=sys.stderr)
        return 2
    except (ValueError, InvalidOperation) as exc:
        print(f"Bad input: {exc}", file=sys.stderr)
        return 2
    res = compute(rates, a, chosen)
    print("Cost per 1,000 conversations (illustrative; rates from the environment, traffic mix assumed):")
    for opt, v in res.items():
        print(f"  {opt:<15} {v}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
