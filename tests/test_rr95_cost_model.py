"""RR-95: the WhatsApp cost model refuses without rates, and computes per-1,000 cost from supplied (fake) rates."""
from __future__ import annotations

import ast
import importlib.util
import re
import sys
from decimal import Decimal
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "whatsapp_cost_model.py"
ADR = ROOT / "docs" / "adr" / "whatsapp-route.md"

# Clearly fake rates, easy to check by hand.
FAKE = {
    "WA_RATE_UTILITY": "0.10",
    "WA_RATE_MARKETING": "1.00",
    "WA_RATE_SERVICE": "0",
    "BSP_MARKUP_PER_MSG": "0.05",
    "BSP_PLAN_FEE_MONTHLY": "2000",
}


@pytest.fixture(scope="module")
def cm():
    spec = importlib.util.spec_from_file_location("whatsapp_cost_model", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def run(cm, env, argv=(), capsys=None):
    code = cm.main(list(argv), env=env)
    out = capsys.readouterr()
    return code, out.out, out.err


def test_defaults_are_the_literal_tbd(cm):
    assert all(v == "TBD" for v in cm.DEFAULTS.values())
    assert set(cm.DEFAULTS) == set(FAKE)


def test_no_rates_prints_no_number(cm, capsys):
    code, out, err = run(cm, {}, capsys=capsys)
    assert code == 2
    assert out == ""
    assert not re.search(r"\d", out)
    for name in FAKE:
        assert name in err


def test_literal_tbd_is_refused_like_unset(cm, capsys):
    env = {k: "TBD" for k in FAKE}
    code, out, err = run(cm, env, capsys=capsys)
    assert code == 2 and out == ""


def test_one_missing_rate_refuses_everything(cm, capsys):
    env = dict(FAKE)
    env["WA_RATE_MARKETING"] = "TBD"
    code, out, err = run(cm, env, capsys=capsys)
    assert code == 2 and out == ""
    assert "WA_RATE_MARKETING" in err and "WA_RATE_UTILITY" not in err


@pytest.mark.parametrize("bad", ["abc", "-1", "nan", "inf", ""])
def test_invalid_rates_are_refused(cm, capsys, bad):
    env = dict(FAKE)
    env["WA_RATE_UTILITY"] = bad
    code, out, err = run(cm, env, capsys=capsys)
    assert code == 2 and out == ""


def test_direct_only_needs_the_meta_rates(cm, capsys):
    env = {k: FAKE[k] for k in ("WA_RATE_UTILITY", "WA_RATE_MARKETING", "WA_RATE_SERVICE")}
    code, out, _ = run(cm, env, ["--option", "direct"], capsys)
    assert code == 0 and "direct" in out


def test_fake_rates_give_hand_checked_numbers(cm):
    a = cm.Assumptions(mix={"utility": Decimal("0.5"), "marketing": Decimal("0.1"), "service": Decimal("0.4")},
                       billable_msgs_per_conversation=Decimal(2), inbound_msgs_per_conversation=Decimal(3),
                       monthly_conversations=Decimal(10000))
    rates = cm.parse_rates(FAKE)
    res = cm.compute(rates, a)
    # direct: 1000 conv * 2 msgs * (0.5*0.10 + 0.1*1.00 + 0.4*0) = 2000 * 0.15 = 300
    assert res["direct"] == Decimal("300.00")
    # enterprise BSP: no markup, plan fee 2000 / 10000 conv * 1000 = 200
    assert res["bsp_enterprise"] == Decimal("500.00")
    # reseller: markup on every message, in and out: 1000 * (2+3) * 0.05 = 250
    assert res["bsp_reseller"] == Decimal("550.00")


def test_direct_is_cheapest_with_fake_rates(cm):
    res = cm.compute(cm.parse_rates(FAKE), cm.Assumptions())
    assert res["direct"] < res["bsp_enterprise"]
    assert res["direct"] < res["bsp_reseller"]


def test_cli_prints_all_three_options_and_a_simulated_notice(cm, capsys):
    code, out, _ = run(cm, FAKE, capsys=capsys)
    assert code == 0
    for opt in ("direct", "bsp_enterprise", "bsp_reseller"):
        assert opt in out
    assert "illustrative" in out.lower()


def test_environment_is_the_only_rate_source(cm):
    tree = ast.parse(SCRIPT.read_text())
    imports = {n.names[0].name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import)}
    imports |= {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    assert not imports & {"requests", "httpx", "urllib", "socket", "http", "aiohttp"}


def test_adr_documents_every_variable_and_the_decision():
    text = ADR.read_text()
    for name in FAKE:
        assert name in text
    for heading in ("Context", "Options", "Decision", "Consequences", "Simulated", "Open items"):
        assert re.search(rf"^#+ .*{heading}", text, re.M | re.I), heading
    assert "Meta Cloud API direct" in text
    assert "http://" not in text and "https://" not in text


# --- gate findings: nonsense traffic flags and odd number forms must refuse (exit 2, nothing on stdout) ---
BAD_FLAGS = [
    ["--mix", "utility=1.5,marketing=-0.5,service=0"],
    ["--mix", "utility=nan,marketing=0.5,service=0.5"],
    ["--billable-msgs", "-5"],
    ["--billable-msgs", "nan"],
    ["--billable-msgs", "inf"],
    ["--option", "bsp_reseller", "--inbound-msgs", "-100"],
    ["--option", "bsp_reseller", "--inbound-msgs", "inf"],
    ["--option", "bsp_enterprise", "--monthly-conversations", "inf"],
    ["--option", "bsp_enterprise", "--monthly-conversations", "0"],
    ["--option", "bsp_enterprise", "--monthly-conversations", "-3"],
    ["--billable-msgs", "1e999999"],
]


@pytest.mark.parametrize("flags", BAD_FLAGS)
def test_nonsense_traffic_flags_are_refused(cm, capsys, flags):
    code, out, err = run(cm, FAKE, flags, capsys)
    assert code == 2
    assert out == ""
    assert err.strip() and "Traceback" not in err


@pytest.mark.parametrize("bad", ["1e999999", "1e3", "1_000", "٠.١", "1" + "0" * 40])
def test_odd_or_huge_rate_forms_are_refused_not_crashed(cm, capsys, bad):
    env = dict(FAKE)
    env["WA_RATE_UTILITY"] = bad
    code, out, err = run(cm, env, ["--option", "direct"], capsys)
    assert code == 2 and out == ""


def test_adr_states_the_rate_format_and_the_rr18_contract_items():
    text = ADR.read_text()
    assert "pricing.category" in text and "billable" in text
    assert re.search(r"session message", text, re.I)
    assert re.search(r"no exponent", text, re.I)
