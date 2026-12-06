"""Repository hygiene (FR-54) and the demo data set (FR-27, FR-62, PRD sections 5, 7.1 and 13).

Stand-alone: imports no app code, so it runs with 'pytest --noconftest' on a checkout that has only the data files. The retired
product names this repository must never contain are stored in tests/hygiene_hashes.json as SHA-256 digests of the lower-cased
word, word pair or joined pair, never in clear text. The scan hashes every token and every pair of adjacent tokens of every text
file (and every file path) and compares digests, so a planted name is found without the name being written here.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import statistics
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "app" / "data"
HASHES = Path(__file__).with_name("hygiene_hashes.json")
FEED = DATA / "v2_renewals_due.json"

SKIP_DIRS = {".git", ".venv", "var", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", "node_modules"}
BINARY_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".bmp", ".pdf", ".db", ".sqlite", ".woff", ".woff2", ".ttf",
              ".otf", ".eot", ".zip", ".gz", ".pyc", ".mp3", ".mp4", ".wav", ".webm"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".bmp", ".svg", ".avif", ".tif", ".tiff"}
# The one insurer the broker is not tied up with, as a digest: it must never appear in app/data.
EXCLUDED_INSURER_DIGEST = "0fb7124a0f14c68a22b8a801ce8cf21e40860174173c2eb474c1ce72eb20f2c0"
CAR_MAKERS = ["tata", "land rover", "landrover", "range rover", "jaguar", "maruti", "suzuki", "hyundai", "mahindra", "honda",
              "toyota", "kia", "skoda", "volkswagen", "renault", "nissan", "bmw", "mercedes", "audi", "volvo", "mg motor"]
CHAT_APPS = ["whatsapp", "telegram", "messenger", "wechat", "imessage", "viber"]

KEY_PATTERNS = [
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{20,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----"),
]
MOBILE = re.compile(r"^\+9100000001\d{2}$")
EMAIL = re.compile(r"^[a-z0-9._+-]+@example\.com$")
POLICY_NUMBER = re.compile(r"^DEMO-([A-Z_]+)-\d{4}-\d{6}$")
PAYMENT_REF = re.compile(r"^DEMO-PAY-[0-9A-F]{6}$")
EMAIL_IN_TEXT = re.compile(r"[A-Za-z0-9._+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
PLUS91_IN_TEXT = re.compile(r"\+\s?91[\d\s-]{8,}\d")
INDIAN_MOBILE_SHAPE = re.compile(r"(?<!\d)[6-9]\d{9}(?!\d)")

DAY = 1440
CAST = [("Rohan Mehta", "DL3CAB1234"), ("Ananya Deshpande", "MH12AB1234"), ("Kabir Sampath", None), ("Arjun Desai", None),
        ("Meera Iyer", None), ("Dev Prakash", None), ("Isha Sengupta", None), ("Nikhil Fernandes", None),
        ("Vikram Malhotra", None), ("Leela Srinivasan", None), ("Om Tripathi", None), ("Farah Qureshi", None)]
STATES = {"due", "reminded", "engaged", "quotes_shown", "insurer_chosen", "payment_pending", "paid", "issued", "closed"}


# ---------------------------------------------------------------------------------------------------------------- scan helpers

def digest(text: str) -> str:
    """SHA-256 of a lower-cased token or token pair."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def banned_digests() -> set[str]:
    """The digests stored in tests/hygiene_hashes.json."""
    return set(json.loads(HASHES.read_text(encoding="utf-8")))


def iter_files(root: Path = ROOT):
    """Every file under root except the skipped directories, as paths."""
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root)
        if any(part in SKIP_DIRS for part in rel.parts) or not path.is_file():
            continue
        yield path


def read_text(path: Path) -> str | None:
    """The file as text, or None for a binary file."""
    if path.suffix.lower() in BINARY_EXT:
        return None
    raw = path.read_bytes()
    if b"\0" in raw[:8192]:
        return None
    return raw.decode("utf-8", errors="replace")


def token_hits(text: str, digests: set[str]) -> list[int]:
    """Line numbers where a lower-cased token, or two adjacent tokens joined by a space, hash to one of the digests."""
    lowered = text.lower()
    tokens = [(m.group(), m.start()) for m in re.finditer(r"[a-z]+", lowered)]
    offsets = []
    for i, (tok, start) in enumerate(tokens):
        if digest(tok) in digests:
            offsets.append(start)
        if i + 1 < len(tokens) and digest(f"{tok} {tokens[i + 1][0]}") in digests:
            offsets.append(start)
    return sorted({lowered.count("\n", 0, off) + 1 for off in offsets})


def key_hits(text: str) -> list[int]:
    """Line numbers holding a key-shaped string."""
    lines = []
    for pattern in KEY_PATTERNS:
        lines += [text.count("\n", 0, m.start()) + 1 for m in pattern.finditer(text)]
    return sorted(set(lines))


def walk_json(node, key=None):
    """(key, value) for every scalar in a JSON document."""
    if isinstance(node, dict):
        for k, v in node.items():
            yield from walk_json(v, k)
    elif isinstance(node, list):
        for v in node:
            yield from walk_json(v, key)
    else:
        yield key, node


def synthetic_problems(doc, panel_codes: set[str]) -> list[str]:
    """Field-level breaches of the synthetic markers (D-20) in one JSON document."""
    problems = []
    for key, value in walk_json(doc):
        if value is None or not isinstance(key, str):
            continue
        k = key.lower()
        if ("mobile" in k or "phone" in k) and not MOBILE.match(str(value)):
            problems.append(f"{key}={value!r} is not +9100000001NN")
        elif "email" in k and not EMAIL.match(str(value)):
            problems.append(f"{key}={value!r} is not on example.com")
        elif k.endswith("policy_number"):
            m = POLICY_NUMBER.match(str(value))
            if not m or m.group(1) not in panel_codes:
                problems.append(f"{key}={value!r} is not DEMO-<INSURER_CODE>-<YEAR>-<6 digits>")
        elif k == "provider_ref" and not PAYMENT_REF.match(str(value)):
            problems.append(f"{key}={value!r} is not DEMO-PAY-<6 hex>")
        elif k == "dealer_name" and not str(value).endswith("(sample dealer)"):
            problems.append(f"{key}={value!r} does not end '(sample dealer)'")
    return problems


def text_marker_problems(text: str) -> list[str]:
    """Emails and phone numbers anywhere in a text that break the synthetic patterns."""
    problems = [f"email {e}" for e in EMAIL_IN_TEXT.findall(text) if not EMAIL.match(e.lower())]
    for raw in PLUS91_IN_TEXT.findall(text):
        number = re.sub(r"[\s-]", "", raw)
        if not MOBILE.match(number):
            problems.append(f"phone {raw}")
    problems += [f"mobile-shaped number {n}" for n in INDIAN_MOBILE_SHAPE.findall(text)]
    return problems


def image_name_problems(paths, brand_words: list[str]) -> list[str]:
    """Image files whose name carries an insurer, car-maker or chat-app name."""
    problems = []
    for p in paths:
        if Path(p).suffix.lower() not in IMAGE_EXT:
            continue
        stem = Path(p).stem.lower()
        squashed = re.sub(r"[^a-z]", "", stem)
        tokens = set(re.findall(r"[a-z]+", stem))
        for word in brand_words:
            w = re.sub(r"[^a-z]", "", word.lower())
            if (len(w) >= 4 and w in squashed) or w in tokens:
                problems.append(f"{p}: {word}")
    return problems


# ------------------------------------------------------------------------------------------------------ data loading helpers

def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def panel() -> list[dict]:
    return load(DATA / "insurer_panel.json")["insurers"]


def panel_codes() -> set[str]:
    return {i["code"] for i in panel()}


def dealers() -> dict[str, dict]:
    return {d["dealer_code"]: d for d in load(DATA / "dealers.json")["dealers"]}


def feed() -> dict:
    return load(FEED)


def brand_words() -> list[str]:
    words = CAR_MAKERS + CHAT_APPS
    for i in panel():
        words += [i["name"], i["short_name"], i["code"].replace("_", " "), *i["aliases"]]
    return words


# ------------------------------------------------------------------------------------------------- feed schema (PRD 7.1)

def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _is_date(v) -> bool:
    try:
        date.fromisoformat(v)
        return True
    except (TypeError, ValueError):
        return False


def _is_datetime_with_offset(v) -> bool:
    try:
        return datetime.fromisoformat(v).utcoffset() is not None
    except (TypeError, ValueError):
        return False


STR, INT, BOOL, DATE, STRLIST, DATETIME = "str", "int", "bool", "date", "str[]", "datetime"
CHECKS = {
    STR: lambda v: isinstance(v, str) and v != "",
    INT: _is_int,
    BOOL: lambda v: isinstance(v, bool),
    DATE: _is_date,
    STRLIST: lambda v: isinstance(v, list) and all(isinstance(x, str) for x in v),
    DATETIME: _is_datetime_with_offset,
}
# block -> field -> (type, required); None as the block means a top-level field.
SCHEMA = {
    None: {"renewal_id": (STR, True)},
    "policy": {"policy_number": (STR, True), "insurer_code": (STR, True), "cover_type": (STR, True),
               "start_date": (DATE, True), "expiry_date": (DATE, True), "idv": (INT, True), "premium_total": (INT, False),
               "premium_breakdown": ("object", False), "ncb_percent": (INT, True), "addons": (STRLIST, True),
               "claims_in_term": (INT, True), "last_claim_month": (STR, False), "financier": (STR, False)},
    "vehicle": {"registration_number": (STR, True), "make": (STR, True), "model": (STR, True), "variant": (STR, True),
                "fuel": (STR, True), "cubic_capacity": (INT, True), "manufacture_year": (INT, True),
                "registration_date": (DATE, True), "rto_code": (STR, True), "ex_showroom_price": (INT, False)},
    "customer": {"customer_id": (STR, True), "full_name": (STR, True), "mobile_e164": (STR, True), "email": (STR, False),
                 "preferred_language": (STR, False), "whatsapp_opt_in": (BOOL, True), "opt_in_at": (DATETIME, False),
                 "opt_in_source": (STR, False)},
    "dealer": {"dealer_code": (STR, True), "dealer_name": (STR, True), "city": (STR, True), "brand_tier": (STR, False),
               "workshop_cashless_insurers": (STRLIST, False)},
    "kyc": {"status": (STR, False)},
}
REQUIRED_BLOCKS = {"policy", "vehicle", "customer", "dealer"}
ENUMS = {("policy", "cover_type"): {"comprehensive", "own_damage", "third_party"},
         ("customer", "preferred_language"): {"en", "hi"}, ("dealer", "brand_tier"): {"passenger", "luxury"},
         ("kyc", "status"): {"on_record", "needed"}}
ADDONS = {"zero_dep", "roadside_assistance", "engine_protect", "consumables"}
BREAKDOWN_KEYS = {"own_damage", "ncb_discount", "addons", "third_party", "gst"}


def feed_item_problems(item: dict, codes: set[str]) -> list[str]:
    """Breaches of the RenewalDue table of PRD 7.1 in one feed item (the mock-only _demo block is checked separately)."""
    problems = []
    rid = item.get("renewal_id", "?")
    unknown = set(item) - set(SCHEMA) - set(SCHEMA[None]) - {"_demo"}
    problems += [f"{rid}: unknown top-level field {u}" for u in sorted(unknown)]
    for block, fields in SCHEMA.items():
        node = item if block is None else item.get(block)
        if node is None:
            if block in REQUIRED_BLOCKS:
                problems.append(f"{rid}: missing block {block}")
            continue
        if not isinstance(node, dict):
            problems.append(f"{rid}: {block} is not an object")
            continue
        if block is not None:
            problems += [f"{rid}: unknown field {block}.{u}" for u in sorted(set(node) - set(fields))]
        for name, (kind, required) in fields.items():
            value = node.get(name)
            if value is None:
                if required:
                    problems.append(f"{rid}: missing {block}.{name}")
                continue
            ok = isinstance(value, dict) if kind == "object" else CHECKS[kind](value)
            if not ok:
                problems.append(f"{rid}: {block}.{name}={value!r} is not {kind}")
            allowed = ENUMS.get((block, name))
            if allowed and value not in allowed:
                problems.append(f"{rid}: {block}.{name}={value!r} not in {sorted(allowed)}")
    policy, customer, dealer = item.get("policy") or {}, item.get("customer") or {}, item.get("dealer") or {}
    if policy.get("insurer_code") not in codes:
        problems.append(f"{rid}: insurer_code {policy.get('insurer_code')!r} is not a panel code")
    problems += [f"{rid}: unknown add-on {a}" for a in policy.get("addons") or [] if a not in ADDONS]
    if policy.get("last_claim_month") and not re.match(r"^\d{4}-\d{2}$", policy["last_claim_month"]):
        problems.append(f"{rid}: last_claim_month is not YYYY-MM")
    if isinstance(policy.get("premium_breakdown"), dict) and set(policy["premium_breakdown"]) - BREAKDOWN_KEYS:
        problems.append(f"{rid}: premium_breakdown has unknown keys")
    if customer.get("whatsapp_opt_in") and not (customer.get("opt_in_at") and customer.get("opt_in_source")):
        problems.append(f"{rid}: opted in without opt_in_at and opt_in_source")
    problems += [f"{rid}: workshop code {c} is not a panel code"
                 for c in dealer.get("workshop_cashless_insurers") or [] if c not in codes]
    return problems


def demo_block_problems(item: dict) -> list[str]:
    """The mock-only _demo block: expires_in_days, scenario, state_at_reset, window_at_reset."""
    rid, demo = item.get("renewal_id", "?"), item.get("_demo")
    if not isinstance(demo, dict):
        return [f"{rid}: missing _demo"]
    problems = []
    if not _is_int(demo.get("expires_in_days")):
        problems.append(f"{rid}: _demo.expires_in_days is not an integer")
    if not isinstance(demo.get("scenario"), str):
        problems.append(f"{rid}: _demo.scenario missing")
    if demo.get("state_at_reset") not in STATES:
        problems.append(f"{rid}: _demo.state_at_reset {demo.get('state_at_reset')!r}")
    if demo.get("window_at_reset") not in {"never", "open", "closed"}:
        problems.append(f"{rid}: _demo.window_at_reset {demo.get('window_at_reset')!r}")
    return problems


# ======================================================================================================== repository scans

def test_hashes_file_holds_only_hex_digests():
    entries = json.loads(HASHES.read_text(encoding="utf-8"))
    assert isinstance(entries, list) and entries
    assert all(isinstance(e, str) and re.fullmatch(r"[0-9a-f]{64}", e) for e in entries)


def test_no_banned_name_anywhere_in_the_repository():
    digests = banned_digests()
    hits = []
    for path in iter_files():
        rel = path.relative_to(ROOT).as_posix()
        if token_hits(rel, digests):
            hits.append(f"{rel} (file name)")
        text = read_text(path)
        if text is not None:
            hits += [f"{rel}:{line}" for line in token_hits(text, digests)]
    assert not hits, "retired product name found at: " + ", ".join(hits)


def test_the_banned_name_scan_finds_a_planted_word_pair_and_joined_pair(tmp_path):
    planted = {digest("zqxplanted"), digest("zqx planted"), digest("qvzone")}
    (tmp_path / "a.md").write_text("line one\nsee ZqxPlanted here\n", encoding="utf-8")
    (tmp_path / "b.js").write_text("const x = 1;\n// zqx_planted\n", encoding="utf-8")
    (tmp_path / "c.txt").write_text("nothing\n\nQvzOne!", encoding="utf-8")
    (tmp_path / "d.txt").write_text("zqxplantedness is a longer word\n", encoding="utf-8")
    assert token_hits((tmp_path / "a.md").read_text(encoding="utf-8"), planted) == [2]
    assert token_hits((tmp_path / "b.js").read_text(encoding="utf-8"), planted) == [2]
    assert token_hits((tmp_path / "c.txt").read_text(encoding="utf-8"), planted) == [3]
    assert token_hits((tmp_path / "d.txt").read_text(encoding="utf-8"), planted) == []


def test_no_key_shaped_string_anywhere():
    hits = []
    for path in iter_files():
        text = read_text(path)
        if text is not None:
            hits += [f"{path.relative_to(ROOT).as_posix()}:{n}" for n in key_hits(text)]
    assert not hits, "key-shaped string at: " + ", ".join(hits)


def test_the_key_scan_finds_planted_keys():
    assert key_hits("x = '" + "sk-" + "ant-" + "a1B2c3D4e5F6g7H8i9J0kLmN" + "'") == [1]
    assert key_hits("\n" + "AKIA" + "ABCDEFGHIJKLMNOP") == [2]
    assert key_hits("-----BEGIN " + "RSA PRIVATE KEY-----") == [1]
    assert key_hits("-----BEGIN " + "PRIVATE KEY-----") == [1]
    assert key_hits("ANTHROPIC_API_KEY is read from the environment") == []


# A folder on somebody's own machine: a drive letter and a Users folder, or the same as a POSIX shell writes it.
OWN_MACHINE_PATH = re.compile(r"\b[A-Za-z]:[\\/]+Users[\\/]|(?<![\w.])/[a-z]/Users/")


def test_no_path_on_somebodys_own_machine_anywhere():
    """The build plan named five files by their path under one developer's Users folder until 27 Nov 2026."""
    hits = []
    for path in iter_files():
        text = read_text(path)
        if text is not None and OWN_MACHINE_PATH.search(text):
            hits.append(path.relative_to(ROOT).as_posix())
    assert not hits, "a path on somebody's own machine in: " + ", ".join(hits)


def test_the_own_machine_scan_finds_planted_paths():
    drive, folder = "C:", "Users"
    assert OWN_MACHINE_PATH.search(f"read {drive}/{folder}/someone/project/file.py first")
    assert OWN_MACHINE_PATH.search(f"read {drive}\\{folder}\\someone\\project first")
    assert OWN_MACHINE_PATH.search(f"cd /c/{folder}/someone/project")
    assert not OWN_MACHINE_PATH.search("Users of the console: the operations team. See docs/PRD.md and hdpr/ria/src.")


def test_the_excluded_insurer_is_not_in_app_data():
    hits = []
    for path in iter_files(DATA):
        rel = path.relative_to(ROOT).as_posix()
        if token_hits(rel, {EXCLUDED_INSURER_DIGEST}):
            hits.append(rel)
        text = read_text(path)
        if text is not None:
            hits += [f"{rel}:{n}" for n in token_hits(text, {EXCLUDED_INSURER_DIGEST})]
    assert not hits, "the excluded insurer appears at: " + ", ".join(hits)


def test_every_marker_in_app_data_is_synthetic():
    codes = panel_codes()
    problems = []
    for path in iter_files(DATA):
        text = read_text(path)
        if text is None:
            continue
        rel = path.relative_to(ROOT).as_posix()
        problems += [f"{rel}: {p}" for p in text_marker_problems(text)]
        if path.suffix == ".json":
            problems += [f"{rel}: {p}" for p in synthetic_problems(json.loads(text), codes)]
    assert not problems, "\n".join(problems)


def test_the_marker_checks_catch_a_real_looking_email_phone_and_policy_number():
    doc = feed()
    real_looking = "+91" + "98" + "7654" + "3210"      # built here so no real-looking number is written in the repo
    doc["items"][3]["customer"]["email"] = "arjun@mail.invalid"
    doc["items"][4]["customer"]["mobile_e164"] = real_looking
    doc["items"][5]["policy"]["policy_number"] = "POL-12345"
    problems = synthetic_problems(doc, panel_codes())
    assert any("mail.invalid" in p for p in problems)
    assert any(real_looking in p for p in problems)
    assert any("POL-12345" in p for p in problems)
    text = json.dumps(doc)
    assert any("mail.invalid" in p for p in text_marker_problems(text))
    assert any(real_looking[3:] in p for p in text_marker_problems(text))
    assert text_marker_problems(FEED.read_text(encoding="utf-8")) == []


def test_no_image_file_is_named_after_an_insurer_car_maker_or_chat_app():
    paths = [p.relative_to(ROOT).as_posix() for p in iter_files()]
    assert image_name_problems(paths, brand_words()) == []


def test_the_image_name_check_finds_brand_named_files():
    paths = ["web/img/hdfc-ergo.png", "web/img/whatsapp_bg.svg", "web/img/tata.jpg", "web/img/chat-tail.svg", "docs/tata.md"]
    found = image_name_problems(paths, brand_words())
    assert any(p.startswith("web/img/hdfc-ergo.png") for p in found)
    assert any(p.startswith("web/img/whatsapp_bg.svg") for p in found)
    assert any(p.startswith("web/img/tata.jpg") for p in found)
    assert not any(p.startswith(("web/img/chat-tail.svg", "docs/tata.md")) for p in found)


# ========================================================================================================== the insurer panel

def test_the_panel_has_exactly_the_ten_insurers():
    names = [i["name"] for i in panel()]
    assert names == ["Bajaj Allianz", "HDFC ERGO", "ICICI Lombard", "Tata AIG", "SBI General", "Digit General",
                     "Royal Sundaram", "Chola MS", "New India", "IFFCO Tokio"]
    assert len(panel_codes()) == 10
    for i in panel():
        words = " ".join([i["code"], i["name"], i["short_name"], *i["aliases"]])
        assert not token_hits(words, {EXCLUDED_INSURER_DIGEST})


def test_every_service_figure_carries_value_source_and_as_of():
    for i in panel():
        assert re.fullmatch(r"[A-Z_]+", i["code"])
        assert i["short_name"] and i["aliases"] and isinstance(i["price_factor"], (int, float))
        assert "payout" not in json.dumps(i).lower()
        for fact in ("claims_paid", "cashless_garages"):
            assert set(i[fact]) == {"value", "source", "as_of"}, (i["code"], fact)
            assert i[fact]["value"] is not None
            if i[fact]["as_of"] is not None:
                assert _is_date(i[fact]["as_of"])
        assert 50 < i["claims_paid"]["value"] < 100, "a claims-paid share of 100 or more is not plausible"


def test_two_insurers_cap_the_insured_value():
    capped = [i for i in panel() if i.get("max_idv")]
    assert len(capped) == 2
    defender = next(i for i in feed()["items"] if i["vehicle"]["model"] == "Defender")
    assert all(defender["policy"]["idv"] > i["max_idv"] for i in capped)


def test_every_dealer_lists_workshop_insurers_from_the_panel():
    codes = panel_codes()
    ds = dealers()
    assert set(ds) == {"DLR-014", "DLR-027", "DLR-L03", "DLR-G41"}
    for d in ds.values():
        assert 4 <= len(d["workshop_cashless_insurers"]) <= 6
        assert set(d["workshop_cashless_insurers"]) <= codes
        assert d["dealer_name"].endswith("(sample dealer)")
        assert d.get("workshop_cashless_is_sample") is True
    dwarka = set(ds["DLR-014"]["workshop_cashless_insurers"])
    assert {"HDFC_ERGO", "BAJAJ_ALLIANZ"} <= dwarka and not {"SBI_GENERAL", "NEW_INDIA"} & dwarka
    assert [d["dealer_code"] for d in ds.values() if d["brand_tier"] == "luxury"] == ["DLR-L03"]


def test_the_vehicles_and_the_reminder_schedule():
    vehicles = load(DATA / "vehicles.json")["vehicles"]
    assert [v["model"] for v in vehicles] == ["Nexon", "Punch", "Harrier", "Safari", "Tiago", "Nexon EV", "Defender",
                                              "Range Rover Evoque", "Range Rover Velar"]
    for v in vehicles:
        assert {"make", "model", "variant", "fuel", "cubic_capacity", "ex_showroom_price", "brand_tier"} <= set(v)
        assert v["brand_tier"] in {"passenger", "luxury"}
        assert (v["cubic_capacity"] == 0) == (v["fuel"] == "Electric")
    steps = load(DATA / "reminder_schedule.json")["steps"]
    assert [(s["step"], s["days_from_expiry"], s["template"]) for s in steps] == [
        (1, -30, "renewal_first"), (2, -15, "renewal_followup"), (3, -7, "renewal_last_week"), (4, -1, "renewal_last_week"),
        (5, 3, "renewal_lapsed")]


# ================================================================================================================== the feed

def test_every_feed_item_matches_the_renewal_due_contract():
    codes = panel_codes()
    items = feed()["items"]
    problems = [p for item in items for p in feed_item_problems(item, codes) + demo_block_problems(item)]
    assert not problems, "\n".join(problems)
    ds = dealers()
    for item in items:
        d = ds[item["dealer"]["dealer_code"]]
        assert item["dealer"]["workshop_cashless_insurers"] == d["workshop_cashless_insurers"]
        assert item["dealer"]["dealer_name"] == d["dealer_name"]


def test_the_schema_check_catches_a_broken_item():
    item = json.loads(json.dumps(feed()["items"][0]))
    del item["policy"]["idv"]
    item["customer"]["whatsapp_opt_in"] = "yes"
    item["policy"]["cover_type"] = "platinum"
    item["dealer"]["workshop_cashless_insurers"] = ["NOT_A_CODE"]
    problems = " | ".join(feed_item_problems(item, panel_codes()))
    for expected in ("missing policy.idv", "whatsapp_opt_in", "platinum", "NOT_A_CODE"):
        assert expected in problems


def test_the_feed_has_sixty_items_led_by_the_named_cast():
    items = feed()["items"]
    assert len(items) == 60
    assert len({i["renewal_id"] for i in items}) == 60
    assert len({i["vehicle"]["registration_number"] for i in items}) == 60
    for item, (name, plate) in zip(items[:12], CAST):
        assert item["customer"]["full_name"] == name
        if plate:
            assert item["vehicle"]["registration_number"] == plate
        assert item["_demo"]["scenario"] != "background"
        assert "history" not in item["_demo"]
    for n, item in enumerate(items[12:], start=13):
        assert item["customer"]["full_name"] == f"Sample Owner {n}"
        assert item["_demo"]["scenario"] == "background"
    assert all(i["_demo"]["window_at_reset"] in {"never", "open", "closed"} for i in items)


def test_the_cast_matches_prd_section_13():
    by_name = {i["customer"]["full_name"]: i for i in feed()["items"][:12]}
    rohan, ananya = by_name["Rohan Mehta"], by_name["Ananya Deshpande"]
    assert rohan["_demo"]["expires_in_days"] == 30 and rohan["policy"]["insurer_code"] == "HDFC_ERGO"
    assert rohan["policy"]["ncb_percent"] == 25 and rohan["policy"]["claims_in_term"] == 0
    assert rohan["vehicle"]["model"] == "Nexon" and rohan["dealer"]["dealer_code"] == "DLR-014"
    assert ananya["vehicle"]["model"] == "Harrier" and ananya["policy"]["claims_in_term"] == 1
    assert ananya["policy"]["ncb_percent"] == 20 and ananya["policy"]["financier"]
    assert by_name["Kabir Sampath"]["_demo"]["expires_in_days"] == -12
    assert by_name["Arjun Desai"]["vehicle"]["model"] == "Defender" and by_name["Arjun Desai"]["_demo"]["window_at_reset"] == "open"
    assert by_name["Meera Iyer"]["vehicle"]["model"] == "Range Rover Evoque"
    leela = by_name["Leela Srinivasan"]["customer"]
    assert by_name["Kabir Sample"]["_demo"]["expires_in_days"] == -78  # RR-169: 12 days left in the 90-day car NCB window
    assert by_name["Arjun Demo"]["vehicle"]["model"] == "Defender" and by_name["Arjun Demo"]["_demo"]["window_at_reset"] == "open"
    assert by_name["Meera Example"]["vehicle"]["model"] == "Range Rover Evoque"
    leela = by_name["Leela Synthetic"]["customer"]
    assert leela["whatsapp_opt_in"] is False and leela["opt_in_at"] is None
    assert [i["customer"]["full_name"] for i in feed()["items"] if not i["customer"]["whatsapp_opt_in"]] == ["Leela Srinivasan"]
    fail_first = [i["customer"]["full_name"] for i in feed()["items"] if i["_demo"]["scenario"] == "fail_first_payment"]
    assert fail_first == ["Dev Prakash"]
    assert by_name["Dev Prakash"]["_demo"]["window_at_reset"] == "closed"
    assert by_name["Om Tripathi"]["policy"]["cover_type"] == "own_damage"
    assert by_name["Farah Qureshi"]["_demo"]["closed_reason"] == "sold"
    assert "opted_out" in by_name["Isha Sengupta"]["_demo"]["flags"]


def test_the_generator_is_deterministic(tmp_path):
    script = ROOT / "scripts" / "gen_demo_feed.py"
    outs = []
    for n in (1, 2):
        out = tmp_path / f"feed{n}.json"
        subprocess.run([sys.executable, str(script), "--out", str(out)], check=True, capture_output=True, cwd=tmp_path)
        outs.append(out.read_bytes())
    assert outs[0] == outs[1]
    assert outs[0] == FEED.read_bytes(), "app/data/v2_renewals_due.json is stale: run python scripts/gen_demo_feed.py"


# ===================================================================================================== background histories

def background() -> list[dict]:
    return [i for i in feed()["items"] if i["_demo"]["scenario"] == "background"]


def test_the_background_funnel_narrows_like_a_real_book():
    hist = [i["_demo"]["history"] for i in background()]
    assert len(hist) == 48
    count = lambda key: sum(h[key] is not None for h in hist)
    assert all(h["reminders"] >= 1 for h in hist)
    assert 32 <= count("replied_min") <= 36
    assert 28 <= count("quotes_min") <= 32
    assert 22 <= count("chosen_min") <= 26
    assert count("paid_min") == count("issued_min") == 21
    for h in hist:
        marks = [h[k] for k in ("replied_min", "quotes_min", "chosen_min", "paid_min", "issued_min")]
        reached = [m for m in marks if m is not None]
        assert marks[:len(reached)] == reached, "a later mark without an earlier one"
        assert reached == sorted(reached)
        assert (h["chosen_insurer_code"] is None) == (h["chosen_min"] is None)


def test_first_replies_spread_over_minutes_hours_and_days():
    replies = [i["_demo"]["history"]["replied_min"] for i in background()]
    replies = [r for r in replies if r is not None]
    within_hour = sum(r <= 60 for r in replies) / len(replies)
    within_day = sum(r <= DAY for r in replies) / len(replies)
    assert 0.2 <= within_hour <= 0.3
    assert 0.4 <= within_day <= 0.6
    assert sum(r > 2 * DAY for r in replies) >= 8
    assert all(r <= DAY or r >= 2 * DAY for r in replies)


def test_reply_to_policy_times_have_a_believable_median_and_90th_percentile():
    hist = [i["_demo"]["history"] for i in background() if i["_demo"]["history"]["issued_min"] is not None]
    gaps = sorted(h["issued_min"] - h["replied_min"] for h in hist)
    assert len(gaps) == 21
    assert 30 <= statistics.median(gaps) <= 120
    nearest_rank = gaps[math.ceil(0.9 * len(gaps)) - 1]
    interpolated = statistics.quantiles(gaps, n=10, method="inclusive")[-1]
    assert 12 * 60 <= nearest_rank <= 30 * 60
    assert 12 * 60 <= interpolated <= 30 * 60
    thirds = [sum(g <= 15 for g in gaps), sum(15 < g <= 240 for g in gaps), sum(g > 240 for g in gaps)]
    assert all(5 <= t <= 9 for t in thirds), thirds


def test_three_policies_were_issued_after_expiry():
    issued = [i["_demo"]["history"]["issued_min"] for i in background()]
    late = [m for m in issued if m is not None and m >= 31 * DAY]
    assert len(late) == 3
    assert all(m is None or m >= 31 * DAY or m < 30 * DAY for m in issued)


def test_about_sixty_percent_of_choosers_stayed_with_their_insurer():
    choosers = [i for i in background() if i["_demo"]["history"]["chosen_insurer_code"]]
    stayed = sum(i["_demo"]["history"]["chosen_insurer_code"] == i["policy"]["insurer_code"] for i in choosers)
    assert 0.5 <= stayed / len(choosers) <= 0.7


def test_histories_agree_with_the_schedule_and_happened_before_the_reset():
    step_days = [s["days_from_expiry"] + 30 for s in load(DATA / "reminder_schedule.json")["steps"]]
    for item in background():
        h, expires_in = item["_demo"]["history"], item["_demo"]["expires_in_days"]
        elapsed = (30 - expires_in) * DAY              # minutes from the first reminder to the reset day
        assert h["reminders_min"] == [d * DAY for d in step_days[:h["reminders"]]]
        marks = [m for m in (h["replied_min"], h["quotes_min"], h["chosen_min"], h["paid_min"], h["issued_min"])
                 if m is not None] + h["reminders_min"]
        assert max(marks) + DAY <= elapsed, item["renewal_id"]
        if h["replied_min"] is not None:
            assert h["reminders"] == sum(d * DAY <= h["replied_min"] for d in step_days), item["renewal_id"]
            assert item["_demo"]["window_at_reset"] == "closed"
        else:
            assert item["_demo"]["window_at_reset"] == "never"
        issued = h["issued_min"] is not None
        assert (item["_demo"]["state_at_reset"] == "issued") == issued


@pytest.mark.parametrize("field", ["replied_min", "quotes_min", "chosen_min", "chosen_insurer_code", "paid_min",
                                   "issued_min", "reminders"])
def test_every_history_has_every_mark(field):
    assert all(field in i["_demo"]["history"] for i in background())
