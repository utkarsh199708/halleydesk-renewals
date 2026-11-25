"""Static checks of the owner's phone page: ids, no innerHTML, no external URL, the cap."""
import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "web"
FILES = [WEB / "phone.html", WEB / "js" / "phone.js", WEB / "css" / "phone.css"]


def test_phone_ids_present():
    html = (WEB / "phone.html").read_text(encoding="utf-8")
    for name in ("owner-switcher", "chat", "composer"):
        assert f'id="{name}"' in html


def test_no_html_from_strings():
    js = (WEB / "js" / "phone.js").read_text(encoding="utf-8")
    assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write", js)


def test_no_external_urls():
    for path in FILES:
        assert not re.search(r"https?://", path.read_text(encoding="utf-8")), path


def test_labels_and_cap():
    html = (WEB / "phone.html").read_text(encoding="utf-8")
    js = (WEB / "js" / "phone.js").read_text(encoding="utf-8")
    assert "Simulated channel" in html and "Automated renewal assistant" in html
    assert 'maxlength="2000"' in html
    assert '"Simulated assistant"' in js and '"Team member"' in js
    assert "markReady()" in js


def test_page_served(client):
    response = client.get("/phone")
    assert response.status_code == 200 and 'id="owner-switcher"' in response.text
    assert client.get("/js/phone.js").status_code == 200
    assert client.get("/css/phone.css").status_code == 200
