"""Every label of PRD section 8 is where it belongs (FR-53, FR-59; PRD 8: "a label is part of the feature").

The labels are listed below by name, each with the place it must be found: a served page, one of the
frontend's scripts (``web/js/*.js``), or an API response captured while Rohan Mehta's journey runs
over HTTP after a demo reset. Removing a label from its page, script or response fails the test of
that label by name. A last check makes sure no served page or script points at another origin.
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator
from urllib.parse import urlparse

import pytest
from fastapi.testclient import TestClient

from app import ai, clock

ROOT = Path(__file__).resolve().parent.parent
WEB_JS = ROOT / "web" / "js"
FIXED_NOW = datetime(2026, 11, 25, 10, 0, 0, tzinfo=clock.IST)

BANNER = "Demo. Sample data. No real messages, payments or policies."
PAGES = ("/", "/phone", "/console")


# --------------------------------------------------------------------------
# What the demo shows: pages, scripts and API responses, gathered once
# --------------------------------------------------------------------------


def _message(messages: list[dict[str, Any]], **match: Any) -> dict[str, Any]:
    found = [item for item in messages if all(item.get(key) == value for key, value in match.items())]
    assert found, f"no message with {match}"
    return found[-1]


def _gather(client: TestClient) -> dict[str, str]:
    """Run Rohan's journey over HTTP and keep every page, script and response a label must be in."""
    corpus: dict[str, str] = {}
    for path in PAGES:
        response = client.get(path)
        assert response.status_code == 200, path
        corpus[f"page:{path}"] = response.text
    # Run locally the access gate is off and /login only redirects, so its page is read from web/.
    corpus["page:/login"] = (ROOT / "web" / "login.html").read_text(encoding="utf-8")
    for script in sorted(WEB_JS.glob("*.js")):
        served = client.get(f"/js/{script.name}")
        assert served.status_code == 200, script.name
        corpus[f"script:{script.name}"] = served.text

    assert client.post("/api/demo/reset").status_code == 200
    ids = {row["owner_name"]: row["id"] for row in client.get("/api/sim/conversations").json()}
    rohan = ids["Rohan Mehta"]

    def tap(tap_id: str, kind: str = "button") -> list[dict[str, Any]]:
        clock.advance(seconds=30)
        response = client.post(f"/api/sim/conversations/{rohan}/inbound", json={"kind": kind, "id": tap_id})
        assert response.status_code == 200, response.text
        return response.json()

    def say(text: str) -> list[dict[str, Any]]:
        clock.advance(seconds=30)
        response = client.post(f"/api/sim/conversations/{rohan}/inbound", json={"kind": "text", "text": text})
        assert response.status_code == 200, response.text
        return response.json()

    assert client.post(f"/api/console/renewals/{rohan}/remind").json()["sent"] is True
    prices = _message(tap("see_options"), kind="list")
    corpus["api:prices card"] = prices["body"]["text"]
    corpus["api:compare card"] = _message(tap("compare", "list"), kind="list")["body"]["text"]
    corpus["api:help me choose card"] = " ".join(item["body"].get("text", "") for item in tap("help_me_choose", "list"))
    reply = _message(say("what is zero dep?"), kind="text")
    corpus["api:assistant reply"] = json.dumps(reply, ensure_ascii=False)
    choose = next(row["id"] for row in prices["body"]["rows"] if row["id"].endswith("-SBI_GENERAL"))
    corpus["api:summary card"] = _message(tap(choose, "list"), kind="buttons")["body"]["text"]
    link = _message(tap("confirm_pay"), kind="link_button")
    corpus["api:pay link message"] = link["body"]["text"]
    pay_path = urlparse(link["body"]["link_url"]).path
    corpus["api:pay page"] = client.get(pay_path).text
    clock.advance(seconds=30)
    assert client.post(pay_path + "/submit", data={"outcome": "paid"}).status_code == 200
    messages = client.get(f"/api/sim/conversations/{rohan}/messages").json()
    # RR-96: the policy was issued in the same minute as the payment, so receipt and policy are one message.
    policy_message = _message(messages, template_name="payment_received_policy_issued")
    corpus["api:receipt"] = policy_message["body"]["text"]
    corpus["api:policy message"] = policy_message["body"]["text"]
    document = urlparse(policy_message["body"]["document_url"])
    pdf = client.get(f"{document.path}?{document.query}")
    assert pdf.content.startswith(b"%PDF")
    corpus["api:policy pdf"] = pdf.content.decode("latin-1")

    corpus["api:console summary"] = json.dumps(client.get("/api/console/summary").json(), ensure_ascii=False)
    corpus["api:renewal book"] = json.dumps(client.get("/api/console/renewals").json(), ensure_ascii=False)
    corpus["api:integration"] = json.dumps(client.get("/api/console/integration").json(), ensure_ascii=False)
    corpus["api:healthz"] = json.dumps(client.get("/healthz").json(), ensure_ascii=False)
    corpus["doc:v2-adapter-contract.md"] = (ROOT / "docs" / "v2-adapter-contract.md").read_text(encoding="utf-8")
    return corpus


@pytest.fixture(scope="module")
def corpus(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, str]]:
    """Gathered once for the module, on its own database, with no key and a fixed clock."""
    from app.main import create_app

    patch = pytest.MonkeyPatch()
    for name in list(os.environ):
        if name.startswith("RENEWALS_") or name in ("ANTHROPIC_API_KEY", "PORT"):
            patch.delenv(name)
    patch.setenv("RENEWALS_DB_PATH", str(tmp_path_factory.mktemp("labels") / "var" / "renewals.db"))
    clock.set_fixed(FIXED_NOW)
    ai.reset_status()
    try:
        with TestClient(create_app(seed_on_start=False), follow_redirects=False) as client:
            yield _gather(client)
    finally:
        clock.reset()
        ai.reset_status()
        patch.undo()


# --------------------------------------------------------------------------
# The labels of PRD section 8, by name, with where each belongs
# --------------------------------------------------------------------------


LABELS: list[tuple[str, str, str]] = [
    # (name, where, exact text)
    ("banner on the split page", "page:/", BANNER),
    ("banner on the phone", "page:/phone", BANNER),
    ("banner on the console", "page:/console", BANNER),
    ("banner on the login page", "page:/login", BANNER),
    ("Simulated channel on the phone frame", "page:/phone", "Simulated channel"),
    ("Simulated assistant on the phone's replies", "script:phone.js", "Simulated assistant"),
    ("Simulated assistant on the console's messages", "script:console-detail.js", "Simulated assistant"),
    ("a reply the model did not write is marked simulated", "api:assistant reply", '"answered_by": "simulated"'),
    ("assistant header mode says simulated", "api:console summary", "Simulated (no key)"),
    ("sample prices on the quote card", "api:prices card", "(Demo: sample prices.)"),
    ("sample prices on the console's quote view", "script:console-detail.js", "Sample prices"),
    ("sample figures, not published data, on the comparison", "api:compare card", "sample figures, not published data"),
    ("sample figure beside a figure", "api:help me choose card", "sample figure"),
    ("the workshop sample line", "api:compare card", "Workshop tie-ups are sample data from the dealer record"),
    ("prices header mode on the console page", "page:/console", "sample rate card (stand-in for v2.0)"),
    ("prices header mode in the console script", "script:console.js", "sample rate card (stand-in for v2.0)"),
    ("prices header mode in the API", "api:console summary", "Sample rate card (stand-in for v2.0)"),
    ("issuance header mode on the console page", "page:/console", "simulated (stand-in for v2.0)"),
    ("issuance header mode in the console script", "script:console.js", "simulated (stand-in for v2.0)"),
    ("issuance header mode in the API", "api:console summary", "Simulated (stand-in for v2.0)"),
    ("issuance label on the console's policy view", "script:console-detail.js", "Issuance: simulated (stand-in for v2.0)"),
    ("mock adapter source on the book (page)", "page:/console", "Source: v2.0 adapter (mock file)"),
    ("mock adapter source on the book (API)", "api:renewal book", '"source": "v2.0 adapter (mock file)"'),
    ("mock adapter header mode on the page", "page:/console", "Mock (file)"),
    ("mock adapter header mode in the API", "api:healthz", "mock (file)"),
    ("mock adapter label on the Integration tab (page)", "page:/console", "Mock v2.0 adapter. No real system called."),
    ("mock adapter label on the Integration tab (API)", "api:integration", "Mock v2.0 adapter. No real system called."),
    ("Proposed, not in this demo on the Integration tab (page)", "page:/console", "Proposed, not in this demo"),
    ("Proposed, not in this demo on the Integration tab (API)", "api:integration", "Proposed, not in this demo"),
    ("Proposed, not in this demo in the adapter contract", "doc:v2-adapter-contract.md", "Proposed, not in this demo"),
    ("No money moves on the pay page", "api:pay page", "Simulated payment. No money moves."),
    ("no real money moves on the pay link message", "api:pay link message", "no real money moves"),
    ("No money moves on the console's payment view", "script:console-detail.js", "Simulated payment. No money moves."),
    ("simulated payment on the receipt", "api:receipt", "(Demo: simulated payment.)"),
    ("the policy message stands in for v2.0", "api:policy message", "issued by the simulator, standing in for the v2.0 platform"),
    ("the policy message says it is a sample", "api:policy message", "This is a sample policy, not a real one."),
    ("the PDF sample line", "api:policy pdf", "SAMPLE. NOT A VALID POLICY."),
    ("KYC is one simulated line", "api:summary card", "KYC on record (simulated)"),
    ("sample history on the console page", "page:/console", "sample history"),
    ("sample history on the book rows", "script:console.js", '"sample history"'),
    ("sample history on the renewal detail", "script:console-detail.js", '"sample history"'),
    ("sample history in the phone's owner list", "script:phone.js", '"Sample history"'),
    ("entered by you, not measured (page)", "page:/console", "entered by you, not measured"),
    ("entered by you, not measured (script)", "script:console.js", "entered by you, not measured"),
    ("entered by you, not measured (API)", "api:console summary", '"label": "entered by you, not measured"'),
    ("synthetic emails on example.com", "api:integration", "@example.com"),
    ("synthetic phone numbers starting +91 00000", "api:integration", "+9100000"),
]


@pytest.mark.parametrize("name, where, text", LABELS, ids=[name for name, _, _ in LABELS])
def test_the_label_is_where_it_belongs(corpus: dict[str, str], name: str, where: str, text: str) -> None:
    assert where in corpus, f"{name}: nothing was gathered for {where}"
    assert text in corpus[where], f"{name}: {text!r} is missing from {where}"


def test_sample_data_sits_beside_each_chart(corpus: dict[str, str]) -> None:
    """Funnel, TAT, dealer table and insurer mix each carry a "Sample data" label."""
    page = corpus["page:/console"]
    for section in ("funnel", "tat", "dealers", "insurer-mix"):
        start = page.index(f'id="{section}"')
        end = page.find("</section>", start)
        assert "Sample data" in page[start:end], f'"Sample data" is missing beside the {section} chart'


def test_every_assistant_reply_on_the_phone_gets_its_label(corpus: dict[str, str]) -> None:
    """The phone labels a reply by who wrote it, from ``answered_by`` (no reply goes unlabelled)."""
    script = corpus["script:phone.js"]
    assert re.search(r"simulated:\s*\"Simulated assistant\"", script)
    assert "answered_by" in script


def test_no_banned_wording_in_the_cards(corpus: dict[str, str]) -> None:
    """Labels are computed facts only (PRD 5, FR-19)."""
    for where in ("api:prices card", "api:compare card", "api:help me choose card", "api:summary card"):
        lowered = corpus[where].lower()
        for word in ("best", "recommended", "top pick", "should buy", "hurry", "only today", "last chance"):
            assert not re.search(rf"\b{re.escape(word)}\b", lowered), f"{word!r} in {where}"


# --------------------------------------------------------------------------
# Same origin only (D-2: no CDN)
# --------------------------------------------------------------------------


_OTHER_ORIGIN = re.compile(r"""(?:\bhttps?:)?//(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,}(?::\d+)?[/"'\s)]|\bhttps?://""")
_REFERENCE = re.compile(r"""(?:src|href|action)\s*=\s*["']([^"']+)["']|url\(\s*["']?([^"')]+)|\bfrom\s+["']([^"']+)["']|import\(\s*["']([^"']+)["']|fetch\(\s*["']([^"']+)["']""")


def _served(corpus: dict[str, str]) -> dict[str, str]:
    return {key: value for key, value in corpus.items() if key.startswith(("page:", "script:")) or key == "api:pay page"}


def test_no_served_page_or_script_references_another_origin(corpus: dict[str, str], client: TestClient) -> None:
    served = _served(corpus)
    for css in sorted((ROOT / "web" / "css").glob("*.css")):
        response = client.get(f"/css/{css.name}")
        assert response.status_code == 200, css.name
        served[f"style:{css.name}"] = response.text

    for where, text in served.items():
        for match in _REFERENCE.finditer(text):
            target = next(group for group in match.groups() if group)
            if target.startswith(("data:", "#", "javascript:", "mailto:")):
                continue
            parsed = urlparse(target)
            assert not parsed.scheme and not parsed.netloc and not target.startswith("//"), \
                f"{where} references another origin: {target}"
        found = _OTHER_ORIGIN.search(text)
        assert found is None, f"{where} names another origin: {found.group(0) if found else ''}"
