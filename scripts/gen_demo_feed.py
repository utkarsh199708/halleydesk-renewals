"""Write the mock v2.0 feed of renewals due: app/data/v2_renewals_due.json.

Sixty synthetic renewals in the RenewalDue shape of PRD section 7.1. The twelve cast members of PRD section 13 are written by
hand; rows 13 to 60 are "Sample Owner NN" with a believable history of funnel events. A fixed seed and a fixed reference date make
every run produce the same bytes:

    python scripts/gen_demo_feed.py              # rewrites app/data/v2_renewals_due.json
    python scripts/gen_demo_feed.py --out x.json # writes somewhere else (used by the tests)

Standard library only. Dates in the file are relative to REFERENCE_DATE; the mock adapter re-bases them on today from each item's
_demo.expires_in_days, so the screen always looks the same. The _demo block is a mock-only convenience, not part of the contract.

Markers that keep the data visibly synthetic (D-20): mobiles +9100000001NN, emails on example.com, policy numbers
DEMO-<INSURER_CODE>-<YEAR>-<6 digits>, dealer names ending "(sample dealer)".
"""
from __future__ import annotations

import argparse
import json
import math
import random
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "app" / "data"
OUT = DATA / "v2_renewals_due.json"

SEED = 20261125
REFERENCE_DATE = date(2026, 11, 25)
FIRST_REMINDER_TIME = "10:30"           # India time; history minutes count from this moment, 30 days before expiry
OPT_IN_SOURCE = "dealer sale form (sample)"
LENDERS = ["Demo Finance Bank", "Sample Auto Finance"]
NCB_STEPS = [0, 20, 25, 35, 45, 50]
ADDON_ORDER = ["zero_dep", "roadside_assistance", "engine_protect", "consumables"]
DAY = 1440                              # minutes


def load(name: str) -> dict:
    """Read one of the demo data files."""
    return json.loads((DATA / name).read_text(encoding="utf-8"))


PANEL = {i["code"]: i for i in load("insurer_panel.json")["insurers"]}
DEALERS = {d["dealer_code"]: d for d in load("dealers.json")["dealers"]}
VEHICLES = {v["key"]: v for v in load("vehicles.json")["vehicles"]}
SCHEDULE = load("reminder_schedule.json")["steps"]
# Day of each reminder step counted from the first one: 0, 15, 23, 29, 33.
STEP_DAYS = [s["days_from_expiry"] - SCHEDULE[0]["days_from_expiry"] for s in SCHEDULE]
PLATE_PREFIX = {"DL03": "DL3C", "DL09": "DL9C", "MH12": "MH12", "MH14": "MH14", "HR26": "HR26", "HR55": "HR55",
                "UP32": "UP32", "UP14": "UP14"}


# ---------------------------------------------------------------------------------------------------------------- small helpers

def years_before(d: date, years: int) -> date:
    """The same calendar day `years` earlier (28 Feb for 29 Feb)."""
    try:
        return d.replace(year=d.year - years)
    except ValueError:
        return d.replace(year=d.year - years, day=28)


def depreciation(age_years: float) -> float:
    """Share of the ex-showroom price lost with age (the usual motor tariff steps)."""
    for limit, share in ((0.5, 0.05), (1, 0.15), (2, 0.20), (3, 0.30), (4, 0.40), (5, 0.50)):
        if age_years < limit:
            return share
    return min(0.70, 0.50 + 0.05 * (int(age_years) - 4))


def idv_for(vehicle_key: str, registration: date, start: date) -> int:
    """Insured value of the expiring policy: ex-showroom less depreciation at the policy start, to the thousand below."""
    age = (start - registration).days / 365.25
    value = VEHICLES[vehicle_key]["ex_showroom_price"] * (1 - depreciation(age))
    return int(value // 1000 * 1000)


def mobile(n: int) -> str:
    """The synthetic mobile of row n: +91 00000 001NN."""
    return f"+9100000001{n:02d}"


def reminders_before(minute: int) -> int:
    """How many schedule steps were sent by `minute` after the first reminder."""
    return sum(1 for d in STEP_DAYS if d * DAY <= minute)


def build_item(n: int, *, name: str, email: str, language: str, opt_in: bool, vehicle: str, year: int, registration: date,
               plate: str, rto: str, dealer: str, insurer: str, cover: str, ncb: int, addons: list[str], claims: int,
               last_claim_month: str | None, financier: str | None, kyc: str, demo: dict) -> dict:
    """One RenewalDue item (PRD 7.1) with its mock-only _demo block."""
    expiry = REFERENCE_DATE + timedelta(days=demo["expires_in_days"])
    start = years_before(expiry, 1) + timedelta(days=1)
    v = VEHICLES[vehicle]
    d = DEALERS[dealer]
    return {
        "renewal_id": f"V2-RNW-{n:06d}",
        "policy": {
            "policy_number": f"DEMO-{insurer}-{start.year}-{100000 + n * 101:06d}",
            "insurer_code": insurer,
            "cover_type": cover,
            "start_date": start.isoformat(),
            "expiry_date": expiry.isoformat(),
            "idv": idv_for(vehicle, registration, start),
            "ncb_percent": ncb,
            "addons": [a for a in ADDON_ORDER if a in addons],
            "claims_in_term": claims,
            "last_claim_month": last_claim_month,
            "financier": financier,
        },
        "vehicle": {
            "registration_number": plate,
            "make": v["make"],
            "model": v["model"],
            "variant": v["variant"],
            "fuel": v["fuel"],
            "cubic_capacity": v["cubic_capacity"],
            "manufacture_year": year,
            "registration_date": registration.isoformat(),
            "rto_code": rto,
            "ex_showroom_price": v["ex_showroom_price"],
        },
        "customer": {
            "customer_id": f"V2-CUS-{n:06d}",
            "full_name": name,
            "mobile_e164": mobile(n),
            "email": email,
            "preferred_language": language,
            "whatsapp_opt_in": opt_in,
            "opt_in_at": f"{registration.isoformat()}T11:00:00+05:30" if opt_in else None,
            "opt_in_source": OPT_IN_SOURCE if opt_in else None,
        },
        "dealer": {
            "dealer_code": d["dealer_code"],
            "dealer_name": d["dealer_name"],
            "city": d["city"],
            "brand_tier": d["brand_tier"],
            "workshop_cashless_insurers": list(d["workshop_cashless_insurers"]),
        },
        "kyc": {"status": kyc},
        "_demo": demo,
    }


def cast_demo(expires_in_days: int, scenario: str, state: str, window: str, story: str, *, flags: list[str] | None = None,
              closed_reason: str | None = None, connected_car: dict | None = None) -> dict:
    """The _demo block of a cast member: the seeder drives the real engine to reach `state`."""
    block = {"expires_in_days": expires_in_days, "scenario": scenario, "state_at_reset": state, "window_at_reset": window,
             "flags": flags or [], "closed_reason": closed_reason, "story": story}
    if connected_car is not None:
        # RR-178: mock-only OEM driving score. Read only when RENEWALS_CONNECTED_CAR_SCORE is on.
        block["connected_car"] = connected_car
    return block


# --------------------------------------------------------------------------------------------------------------------- the cast

def cast() -> list[dict]:
    """The twelve named cast members of PRD section 13, written by hand."""
    rows = [
        dict(name="Rohan Mehta", email="rohan.mehta@example.com", language="en", opt_in=True, vehicle="nexon", year=2022,
             registration=date(2023, 1, 10), plate="DL3CAB1234", rto="DL03", dealer="DLR-014", insurer="HDFC_ERGO",
             cover="comprehensive", ncb=25, addons=["zero_dep", "roadside_assistance"], claims=0, last_claim_month=None,
             financier=None, kyc="on_record",
             demo=cast_demo(30, "hero_english", "due", "never",
                            "Ends in 30 days, no reminder sent, no claim, bonus 25% to 35%. Live main path in English. "
                            "RR-178 demo: mocked OEM driving score 82 for the connected-car own-damage benefit.",
                            connected_car={
                                "oem": "Demo OEM connected programme (sample)",
                                "programme_id": "demo-oem-payd-phyd-2026",
                                "driving_score": 82,
                                "score_as_of_days_ago": 3,
                                "source": "mock_oem_import",
                            })),
        dict(name="Ananya Deshpande", email="ananya.deshpande@example.com", language="hi", opt_in=True, vehicle="harrier",
             year=2021, registration=date(2021, 12, 1), plate="MH12AB1234", rto="MH12", dealer="DLR-027",
             insurer="ICICI_LOMBARD", cover="comprehensive", ncb=20, addons=["zero_dep", "roadside_assistance"], claims=1,
             last_claim_month="2026-03", financier="Demo Finance Bank", kyc="on_record",
             demo=cast_demo(5, "hero_hinglish", "reminded", "never",
                            "Ends in 5 days, three reminders sent, no reply, one claim (bonus 20% to 0%), a bank on the "
                            "policy. Live Hinglish path, price-change answer, handoff on the bank-name request.")),
        dict(name="Kabir Sampath", email="kabir.sampath@example.com", language="en", opt_in=True, vehicle="punch", year=2021,
             registration=date(2021, 11, 14), plate="UP32DM0303", rto="UP32", dealer="DLR-G41", insurer="BAJAJ_ALLIANZ",
             cover="comprehensive", ncb=35, addons=["roadside_assistance"], claims=0, last_claim_month=None, financier=None,
             kyc="on_record",
             demo=cast_demo(-12, "lapsed", "reminded", "never", "Lapsed 12 days ago, all five reminders sent.",
                            flags=["lapsed"])),
        dict(name="Arjun Desai", email="arjun.desai@example.com", language="en", opt_in=True, vehicle="defender", year=2024,
        # RR-169: 12 days left to keep NCB under the default car window (90). expires = -(90 - 12) = -78.
        dict(name="Kabir Sample", email="kabir.sample@example.com", language="en", opt_in=True, vehicle="punch", year=2021,
             registration=date(2021, 11, 14), plate="UP32DM0303", rto="UP32", dealer="DLR-G41", insurer="BAJAJ_ALLIANZ",
             cover="comprehensive", ncb=35, addons=["roadside_assistance"], claims=0, last_claim_month=None, financier=None,
             kyc="on_record",
             demo=cast_demo(-78, "lapsed", "reminded", "never",
                            "Lapsed; 12 days left to keep the 35% No Claim Bonus (RR-169 rescue countdown).",
                            flags=["lapsed", "ncb_rescue"])),
        dict(name="Arjun Demo", email="arjun.demo@example.com", language="en", opt_in=True, vehicle="defender", year=2024,
             registration=date(2024, 12, 14), plate="HR26DM0404", rto="HR26", dealer="DLR-L03", insurer="ICICI_LOMBARD",
             cover="comprehensive", ncb=20, addons=["zero_dep", "roadside_assistance", "engine_protect"], claims=0,
             last_claim_month=None, financier=None, kyc="on_record",
             demo=cast_demo(18, "luxury_handoff", "quotes_shown", "open",
                            "Handed to a person three hours ago after asking for a higher insured value than the rules "
                            "allow; two insurers return no price.", flags=["handoff"])),
        dict(name="Meera Iyer", email="meera.iyer@example.com", language="en", opt_in=True, vehicle="evoque",
             year=2023, registration=date(2023, 12, 16), plate="HR26DM0505", rto="HR26", dealer="DLR-L03",
             insurer="HDFC_ERGO", cover="comprehensive", ncb=25,
             addons=["zero_dep", "roadside_assistance", "engine_protect", "consumables"], claims=0, last_claim_month=None,
             financier=None, kyc="on_record",
             demo=cast_demo(20, "luxury_issued", "issued", "closed",
                            "Issued four days ago, stayed with the current insurer.")),
        dict(name="Dev Prakash", email="dev.prakash@example.com", language="en", opt_in=True, vehicle="punch",
             year=2023, registration=date(2023, 12, 5), plate="DL9CDM0606", rto="DL09", dealer="DLR-014",
             insurer="TATA_AIG", cover="comprehensive", ncb=20, addons=["zero_dep"], claims=0, last_claim_month=None,
             financier=None, kyc="on_record",
             demo=cast_demo(9, "fail_first_payment", "payment_pending", "closed",
                            "Insurer chosen yesterday, payment pending; the first payment attempt always fails.")),
        dict(name="Isha Sengupta", email="isha.sengupta@example.com", language="en", opt_in=True, vehicle="punch",
             year=2022, registration=date(2022, 12, 10), plate="MH14DM0707", rto="MH14", dealer="DLR-027",
             insurer="SBI_GENERAL", cover="comprehensive", ncb=25, addons=["roadside_assistance"], claims=0,
             last_claim_month=None, financier=None, kyc="on_record",
             demo=cast_demo(14, "opted_out", "engaged", "closed", "Replied STOP: a later send is refused on screen.",
                            flags=["opted_out"])),
        dict(name="Nikhil Fernandes", email="nikhil.fernandes@example.com", language="en", opt_in=True, vehicle="nexon",
             year=2021, registration=date(2021, 12, 21), plate="UP14DM0808", rto="UP14", dealer="DLR-G41",
             insurer="NEW_INDIA", cover="comprehensive", ncb=35, addons=["zero_dep", "roadside_assistance"], claims=0,
             last_claim_month=None, financier=None, kyc="on_record",
             demo=cast_demo(25, "top_of_funnel", "reminded", "never", "One reminder sent, no reply.")),
        dict(name="Vikram Malhotra", email="vikram.malhotra@example.com", language="en", opt_in=True, vehicle="nexon", year=2020,
             registration=date(2020, 12, 8), plate="DL3CDM0909", rto="DL03", dealer="DLR-014", insurer="BAJAJ_ALLIANZ",
             cover="comprehensive", ncb=45, addons=["zero_dep"], claims=0, last_claim_month=None, financier=None,
             kyc="on_record",
             demo=cast_demo(12, "mid_funnel", "quotes_shown", "closed", "Quote viewed two days ago, no choice.")),
        dict(name="Leela Srinivasan", email="leela.srinivasan@example.com", language="en", opt_in=False, vehicle="harrier",
             year=2022, registration=date(2022, 12, 18), plate="MH12DM1010", rto="MH12", dealer="DLR-027",
             insurer="HDFC_ERGO", cover="comprehensive", ncb=25, addons=["zero_dep", "roadside_assistance"], claims=0,
             last_claim_month=None, financier=None, kyc="on_record",
             demo=cast_demo(22, "no_consent", "due", "never", "No WhatsApp consent: not contacted.")),
        dict(name="Om Tripathi", email="om.tripathi@example.com", language="en", opt_in=True, vehicle="nexon", year=2025,
             registration=date(2025, 12, 12), plate="UP32DM1111", rto="UP32", dealer="DLR-G41", insurer="ROYAL_SUNDARAM",
             cover="own_damage", ncb=0, addons=["zero_dep", "roadside_assistance"], claims=0, last_claim_month=None,
             financier=None, kyc="on_record",
             demo=cast_demo(16, "own_damage_issued", "issued", "closed",
                            "One-year-old car: own-damage-only renewal (long-term third-party cover), issued with the "
                            "current insurer.")),
        dict(name="Farah Qureshi", email="farah.qureshi@example.com", language="en", opt_in=True, vehicle="tiago",
             year=2019, registration=date(2019, 12, 5), plate="DL9CDM1212", rto="DL09", dealer="DLR-014",
             insurer="CHOLA_MS", cover="comprehensive", ncb=50, addons=["roadside_assistance"], claims=0,
             last_claim_month=None, financier=None, kyc="on_record",
             demo=cast_demo(10, "closed_sold", "closed", "closed", "Closed: sold the car. A closure that is not a failure.",
                            closed_reason="sold")),
    ]
    items = [build_item(i + 1, **row) for i, row in enumerate(rows)]
    for item in items:
        item["_demo"]["preissue"] = cast_preissue(item)
    return items


def cast_preissue(item: dict) -> dict:
    """RR-73: the cast's synthetic pre-issue facts, all passing, in the mock-only _demo block. Day offsets, not dates,
    so they hold on any day the demo is reset (read only by the mock adapter path of app/policy/checks.py)."""
    return {
        "kyc": {"status": "verified", "method": "ckyc"},
        "ncb": {"declaration": "no_claim", "verification": "match", "verified_percent": item["policy"]["ncb_percent"],
                "checked_days_ago": 1},
        "puc": {"valid_for_days": 180},
    }


# -------------------------------------------------------------------------------------------------------- the background rows

# First reply, minutes after the first reminder (34 owners replied). About a quarter within an hour, half within a day, the rest
# after 2 to 12 days, some of those on the second, third or fourth reminder.
REPLY_WITHIN_HOUR = [4, 7, 11, 16, 22, 29, 38, 47, 55]
REPLY_WITHIN_DAY = [75, 130, 210, 320, 480, 690, 900, 1260]
REPLY_LATER = [round(d * DAY) for d in (2.2, 2.9, 3.6, 4.4, 5.3, 6.5, 8.1, 9.7, 11.6)]
REPLY_SECOND_REMINDER = [15 * DAY + m for m in (45, 180, 1200)]
REPLY_THIRD_REMINDER = [23 * DAY + m for m in (30, 300)]
# Replies on the day the policy ends, after the fourth reminder: these three are issued the day after expiry.
REPLY_EXPIRY_DAY = [30 * DAY + m for m in (360, 480, 600)]
# First reply to policy issued, minutes (21 owners): a third within 15 minutes, a third 15 minutes to 4 hours, a third next day.
TO_POLICY_FAST = [6, 8, 9, 11, 12, 13, 14]
TO_POLICY_MID = [18, 26, 41, 55, 78, 115, 205]
TO_POLICY_NEXT_DAY = [870, 990, 1110, 1200, 1290, 1410, 1530]
# Where the 48 stopped: 14 never replied, 4 replied only, 6 viewed quotes, 3 chose and did not pay, 21 paid and were issued.
STOPPED = ["replied"] * 4 + ["quotes"] * 6 + ["chosen"] * 3
NO_REPLY_REMINDERS = [1, 1, 1, 1, 2, 2, 2, 3, 3, 3, 4, 4, 5, 5]
STAYED = 14                             # of the 24 who chose, about 60 percent stayed with the current insurer
BACKGROUND_DEALERS = ["DLR-014"] * 15 + ["DLR-027"] * 13 + ["DLR-L03"] * 6 + ["DLR-G41"] * 14
PASSENGER_MIX = ["nexon"] * 4 + ["punch"] * 3 + ["harrier"] * 2 + ["safari"] + ["tiago"] * 2 + ["nexon_ev"]
LUXURY_MIX = ["evoque", "evoque", "velar"]
INSURER_MIX = (["HDFC_ERGO"] * 7 + ["ICICI_LOMBARD"] * 6 + ["BAJAJ_ALLIANZ"] * 6 + ["TATA_AIG"] * 5 + ["SBI_GENERAL"] * 4
               + ["NEW_INDIA"] * 4 + ["DIGIT_GENERAL"] * 3 + ["ROYAL_SUNDARAM"] * 3 + ["CHOLA_MS"] * 3 + ["IFFCO_TOKIO"] * 3)
# Days until expiry for an owner who never replied, by reminders sent, so the count matches the schedule.
NO_REPLY_EXPIRY = {1: (16, 28), 2: (8, 14), 3: (2, 6), 4: (-2, 0), 5: (-20, -4)}


def histories(rng: random.Random) -> list[dict]:
    """48 funnel histories in minutes from the first reminder, shuffled into a fixed order."""
    others = REPLY_WITHIN_HOUR + REPLY_WITHIN_DAY + REPLY_LATER + REPLY_SECOND_REMINDER + REPLY_THIRD_REMINDER
    rng.shuffle(others)
    issued_replies = REPLY_EXPIRY_DAY + others[:18]
    stopped_replies = others[18:]
    gaps_rest = TO_POLICY_FAST + TO_POLICY_MID + TO_POLICY_NEXT_DAY[:4]
    rng.shuffle(gaps_rest)
    gaps = TO_POLICY_NEXT_DAY[4:] + gaps_rest           # the three expiry-day replies take the longest next-day gaps
    stages = list(STOPPED)
    rng.shuffle(stages)

    out = []
    for replied, gap in zip(issued_replies, gaps):
        quotes = replied + max(1, min(4, gap // 5))
        chosen = max(quotes + 1, replied + round(gap * 0.45))
        out.append(dict(stage="issued", replied=replied, quotes=quotes, chosen=chosen, paid=replied + gap))
    for replied, stage in zip(stopped_replies, stages):
        quotes = replied + rng.randint(1, 8) if stage in ("quotes", "chosen") else None
        chosen = quotes + rng.randint(3, 45) if stage == "chosen" else None
        out.append(dict(stage=stage, replied=replied, quotes=quotes, chosen=chosen, paid=None))
    for reminders in NO_REPLY_REMINDERS:
        out.append(dict(stage="none", replied=None, quotes=None, chosen=None, paid=None, reminders=reminders))

    stay = [True] * STAYED + [False] * (24 - STAYED)
    rng.shuffle(stay)
    choosers = [h for h in out if h["chosen"] is not None]
    for h, s in zip(choosers, stay):
        h["stay"] = s
    rng.shuffle(out)
    return out


def switch_target(rng: random.Random, current: str) -> str:
    """Another panel insurer for an owner who switched: one cheaper than the current one when there is one."""
    cheaper = [c for c, i in PANEL.items() if c != current and i["price_factor"] < PANEL[current]["price_factor"]]
    return rng.choice(cheaper or [c for c in PANEL if c != current])


def background(rng: random.Random) -> list[dict]:
    """Rows 13 to 60: 'Sample Owner NN' with a _demo.history of funnel events and no chat."""
    hist = histories(rng)
    dealers = list(BACKGROUND_DEALERS)
    rng.shuffle(dealers)
    items = []
    for n, h, dealer in zip(range(13, 61), hist, dealers):
        luxury = DEALERS[dealer]["brand_tier"] == "luxury"
        vehicle = rng.choice(LUXURY_MIX if luxury else PASSENGER_MIX)
        year = rng.choice([2021, 2022, 2023] if luxury else [2019, 2020, 2021, 2021, 2022, 2022, 2023, 2023, 2024])
        insurer = rng.choice(INSURER_MIX)
        rto = rng.choice(DEALERS[dealer]["rto_codes"])

        if h["replied"] is None:
            reminders = h["reminders"]
            low, high = NO_REPLY_EXPIRY[reminders]
            expires_in = rng.randint(low, high)
        else:
            reminders = reminders_before(h["replied"])
            last = max(m for m in (h["replied"], h["quotes"], h["chosen"], h["paid"]) if m is not None)
            elapsed = math.ceil(last / DAY) + 1 + rng.randint(0, 8)
            expires_in = max(-25, 30 - elapsed)

        expiry = REFERENCE_DATE + timedelta(days=expires_in)
        start = years_before(expiry, 1) + timedelta(days=1)
        registration = start.replace(year=year) if year < start.year else start
        age = start.year - registration.year
        cover = "own_damage" if REFERENCE_DATE.year - year <= 2 else "comprehensive"
        claims = 1 if rng.random() < 0.12 else 0
        ncb = NCB_STEPS[min(age, 5)]
        if age and rng.random() < 0.25:
            ncb = NCB_STEPS[rng.randint(0, min(age, 5))]
        last_claim_month = None
        if claims:
            claim_day = start + timedelta(days=rng.randint(30, max(31, (REFERENCE_DATE - start).days - 30)))
            last_claim_month = claim_day.strftime("%Y-%m")
        addons = [a for a, p in (("zero_dep", 0.8 if age <= 5 else 0.0), ("roadside_assistance", 0.6),
                                 ("engine_protect", 0.25), ("consumables", 0.2)) if rng.random() < p]
        financier = rng.choice(LENDERS) if rng.random() < 0.2 else None
        language = "hi" if rng.random() < 0.25 else "en"
        kyc = "on_record" if rng.random() < 0.85 else "needed"

        chosen_code = None
        if h["chosen"] is not None:
            chosen_code = insurer if h["stay"] else switch_target(rng, insurer)
        state = {"none": "reminded", "replied": "engaged", "quotes": "quotes_shown", "chosen": "insurer_chosen",
                 "issued": "issued"}[h["stage"]]
        demo = {
            "expires_in_days": expires_in,
            "scenario": "background",
            "state_at_reset": state,
            "window_at_reset": "never" if h["replied"] is None else "closed",
            "flags": [],
            "closed_reason": None,
            "history": {
                "reminders": reminders,
                "reminders_min": [d * DAY for d in STEP_DAYS[:reminders]],
                "replied_min": h["replied"],
                "quotes_min": h["quotes"],
                "chosen_min": h["chosen"],
                "chosen_insurer_code": chosen_code,
                "paid_min": h["paid"],
                "issued_min": h["paid"],
            },
        }
        plate = f"{PLATE_PREFIX[rto]}SX{n:02d}{(n * 37) % 100:02d}"
        items.append(build_item(
            n, name=f"Sample Owner {n}", email=f"sample.owner.{n}@example.com", language=language, opt_in=True,
            vehicle=vehicle, year=year, registration=registration, plate=plate, rto=rto, dealer=dealer, insurer=insurer,
            cover=cover, ncb=ncb, addons=addons, claims=claims, last_claim_month=last_claim_month, financier=financier,
            kyc=kyc, demo=demo))
    return items


# ---------------------------------------------------------------------------------------------------------------------- output

def build_feed() -> dict:
    """The whole feed document."""
    rng = random.Random(SEED)
    return {
        "_about": ("Mock v2.0 feed of renewals due (PRD 7.1). Synthetic data, generated by scripts/gen_demo_feed.py with a "
                   "fixed seed: do not edit by hand. Dates are relative to reference_date; the mock adapter re-bases them "
                   "on today from _demo.expires_in_days. The _demo block is mock-only and not part of the contract. "
                   "History minutes count from the first reminder, sent 30 days before expiry at first_reminder_time "
                   "(India time); null means the step was not reached."),
        "reference_date": REFERENCE_DATE.isoformat(),
        "first_reminder_time": FIRST_REMINDER_TIME,
        "seed": SEED,
        "items": cast() + background(rng),
    }


def render(feed: dict) -> str:
    """The feed as stable JSON text (LF line ends, trailing newline)."""
    return json.dumps(feed, indent=2, ensure_ascii=False) + "\n"


def main(argv: list[str] | None = None) -> int:
    """Write the feed and say where."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=OUT, help="where to write (default: app/data/v2_renewals_due.json)")
    args = parser.parse_args(argv)
    text = render(build_feed())
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with open(args.out, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    print(f"wrote {len(json.loads(text)['items'])} items to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
