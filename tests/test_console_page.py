"""Static checks of the operations console page (RR-15): ids, labels, no HTML from strings, no URLs.

Runs with no key and no network.
"""
import hashlib
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
HTML = WEB / "console.html"
JS = [WEB / "js" / "console.js", WEB / "js" / "console-detail.js"]
CSS = WEB / "css" / "console.css"
# SHA-256 of the excluded insurer's lower-cased name, as in tests/test_hygiene.py (never written in clear text).
EXCLUDED_INSURER_DIGEST = "0fb7124a0f14c68a22b8a801ce8cf21e40860174173c2eb474c1ce72eb20f2c0"

P0_IDS = ["hdr-modes", "this-renewal", "funnel", "tat", "needs-person", "book", "detail", "tab-integration"]
P1_IDS = ["dealers", "insurer-mix", "tab-audit"]
LABELS = [
    "Source: v2.0 adapter (mock file)",
    "Mock v2.0 adapter. No real system called.",
    "Proposed, not in this demo",
    "Sample data",
    "sample history",
    "entered by you, not measured",
    "stand-in for v2.0",
]
BANNER = "Demo. Sample data. No real messages, payments or policies."


def _text(path):
    return path.read_text(encoding="utf-8")


def _all():
    return _text(HTML) + "".join(_text(path) for path in JS)


def test_section_ids_present():
    html = _text(HTML)
    for name in P0_IDS + P1_IDS:
        assert f'id="{name}"' in html, name


def test_every_console_label_is_in_the_page_or_its_scripts():
    source = _all()
    for label in LABELS:
        assert label in source, label
    assert BANNER in _text(HTML)
    assert "Prices: sample rate card (stand-in for v2.0)" in re.sub(r"<[^>]+>", "", _text(HTML)).replace("  ", " ")
    assert "Issuance: simulated (stand-in for v2.0)" in re.sub(r"<[^>]+>", "", _text(HTML)).replace("  ", " ")
    assert "Send a reminder to start the clock." in source
    assert "Reminder to policy:" in source and "First reply to policy:" in source


def test_no_html_from_strings():
    for path in JS:
        assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write", _text(path)), path


def test_no_external_urls_and_no_images():
    for path in [HTML, CSS, *JS]:
        text = _text(path)
        assert not re.search(r"https?://", text), path
        assert "<img" not in text and "url(" not in text, path


def test_no_excluded_insurer_and_no_advice_words():
    source = (_all() + _text(CSS)).lower()
    tokens = set(re.findall(r"[a-z0-9]+", source))
    assert EXCLUDED_INSURER_DIGEST not in {hashlib.sha256(token.encode("utf-8")).hexdigest() for token in tokens}
    for word in ("best", "recommended", "top pick", "should buy"):
        assert not re.search(rf"\b{word}\b", source), word


def test_page_contract():
    html = _text(HTML)
    main = _text(JS[0])
    assert 'maxlength="40"' in html
    assert 'src="/js/console.js"' in html and 'type="module"' in html
    assert "markReady()" in main
    assert "POLL_MS = 2000" in main
    assert "/api/console/summary" in main and "/api/console/baseline" in main and "/api/demo/reset" in main
    assert "/api/console/integration" in main and "window.confirm(" in main
    detail = _text(JS[1])
    for route in ("/takeover", "/release", "/reply", "/remind", "/api/console/renewals/"):
        assert route in detail, route


def test_duration_rules_are_written_as_the_task_says():
    detail = _text(JS[1])
    # under an hour: "4 min 12 s", seconds padded to two digits ("0 min 09 s") so a live tick keeps its width (RR-24)
    assert 'min ${String(total % 60).padStart(2, "0")} s' in detail
    assert "h ${Math.floor((total % 3600) / 60)} min" in detail  # under two days: "5 h 20 min"
    assert "toFixed(1)" in detail                   # otherwise days with one decimal


def test_page_and_files_served(client):
    response = client.get("/console")
    assert response.status_code == 200 and 'id="this-renewal"' in response.text
    for path in ("/js/console.js", "/js/console-detail.js", "/css/console.css"):
        answer = client.get(path)
        assert answer.status_code == 200, path
    assert client.get("/js/console.js").headers["content-type"].split(";")[0] == "text/javascript"


def test_cost_panel_is_a_section_and_stays_text_only():
    assert 'id="cost"' in _text(HTML)
    assert "drawCost" in _text(JS[0]) and "Estimate from list prices" in _all()
