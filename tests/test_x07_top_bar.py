"""X-07: the Halley Desk top bar on the console's pages, for a person signed in with Halley Desk.

The sign-in is driven through the real addresses against the stand-in identity service, as in
``tests/test_x04_shared_sign_in.py`` (whose fixtures are used here). Sample people of Demo Motors only;
every address is a localhost one.
"""

from __future__ import annotations

import hashlib
import re
import urllib.parse

import pytest
from fastapi.testclient import TestClient

from app.auth import hd_sso, shared, topbar
from app.config import WEB_DIR, ConfigError
from tests.test_x04_shared_sign_in import (  # noqa: F401  (fake and hd are fixtures)
    PASSWORD,
    PRODUCT_URL,
    add_user,
    address,
    browser,
    fake,
    hd,
    in_tenant,
    me,
    signed_in,
)

# The platform's home/topbar/topbar.css. Never edit web/css/hd-topbar.css here: change the platform's
# file, copy it again and record its new digest.
TOPBAR_CSS_SHA256 = "022077c48f9ee48eaf7f984cb176c9d0529b15fce39ea1885cbfb6ed7efa185c"

HOME = "http://localhost:4370"
URLS = {
    "renewals": PRODUCT_URL,
    "solutionai": "http://localhost:4320",
    "reconmate-runs": "http://localhost:4340",
    "reconmate-payouts": "http://localhost:4350/auth/hd/login",
}
PAGES = {"/": "index.html", "/console": "console.html", "/phone": "phone.html"}


def bar_settings(**changes) -> topbar.Settings:
    values = {"home_url": HOME, "product_urls": tuple(URLS.items()), "tenant_name": "Demo Motors", **changes}
    return topbar.Settings(**values)


@pytest.fixture
def bar(hd):
    """The shared sign-in on, with the bar's settings for the localhost addresses above."""
    topbar.configure(bar_settings())
    try:
        yield hd
    finally:
        topbar.configure(topbar.Settings())


def the_bar(page: str) -> str:
    found = re.search(r'<header class="hd-topbar">.*?</header>', page, re.DOTALL)
    assert found, "no top bar on the page"
    return found.group(0)


def items(page: str) -> list[str]:
    """The switcher's items, as text, in order."""
    listed = re.search(r"<ul>(.*?)</ul>", the_bar(page), re.DOTALL).group(1)
    return [re.sub(r"<[^>]+>", "", item).strip() for item in re.findall(r"<li>(.*?)</li>", listed, re.DOTALL)]


# ------------------------------------------------------------------------------------- the copied stylesheet


def test_the_stylesheet_is_the_platforms_copy_unedited() -> None:
    assert hashlib.sha256((WEB_DIR / "css" / "hd-topbar.css").read_bytes()).hexdigest() == TOPBAR_CSS_SHA256


# ------------------------------------------------------------------------------------- nothing changes with it off


@pytest.mark.parametrize("console_sign_in", ["off", "on"])
def test_with_hd_sso_off_every_page_is_sent_exactly_as_before(app, fake, monkeypatch, console_sign_in) -> None:
    monkeypatch.setenv("RENEWALS_AUTH", console_sign_in)
    # A wrong address is not even read while HD_SSO is off.
    monkeypatch.setenv("HD_HOME_URL", "http://not-local.example")
    assert topbar.configure_from_env() == topbar.Settings()
    assert not shared.enabled()
    with TestClient(app, follow_redirects=False) as client:
        client.cookies.set(shared.SESSION_COOKIE, "demo.not-a-session")
        if console_sign_in == "on":
            add_user("sample-viewer", "viewer")
            assert client.post("/api/auth/login", json={"username": "sample-viewer", "password": PASSWORD}).status_code == 200
        for path, file_name in PAGES.items():
            answer = client.get(path)
            assert answer.status_code == 200
            assert answer.text == (WEB_DIR / file_name).read_text(encoding="utf-8"), path
            assert "hd-topbar" not in answer.text and "hd-skip" not in answer.text
            assert "form-action 'self';" in answer.headers["content-security-policy"] + ";"
            assert "form-action 'self' " not in answer.headers["content-security-policy"]
            assert answer.headers["referrer-policy"] == "no-referrer"
        if console_sign_in == "on":
            assert "hd-topbar" not in client.get("/login").text
        assert client.post("/auth/hd/logout", data={"csrf": "x"}).status_code == 404
    assert fake.requests == []


def test_a_password_session_gets_no_bar_while_hd_sso_is_on(bar) -> None:
    add_user("sample-viewer", "viewer")
    client = browser(bar)
    assert client.post("/api/auth/login", json={"username": "sample-viewer", "password": PASSWORD}).status_code == 200
    for path, file_name in PAGES.items():
        assert client.get(path).text == (WEB_DIR / file_name).read_text(encoding="utf-8")
    assert "hd-topbar" not in client.get("/login").text


def test_a_visitor_with_no_session_gets_no_bar(bar) -> None:
    client = browser(bar)
    assert "hd-topbar" not in client.get("/login").text
    assert client.get("/console").status_code == 303  # to the sign-in page, as before


# ------------------------------------------------------------------------------------- the bar


def test_the_bar_lists_the_persons_products_in_the_fixed_order(bar) -> None:
    person = bar.fake.add_person(address(), roles=["operations"], name="Sample Operations",
                                 products=["reconmate-payouts", "ria-voice", "renewals", "reconmate-runs"])
    page = signed_in(bar, person).get("/console").text
    assert items(page) == ["Home", "Ria Renewals", "Ria Voice not set up yet", "Reconmate Runs", "Reconmate Payouts"]
    header = the_bar(page)
    assert f'<a class="hd-topbar__mark" href="{HOME}">' in header
    assert f'<li><a href="{HOME}">Home</a></li>' in header
    assert '<li><span class="hd-topbar__pending">Ria Voice <span class="hd-topbar__note">not set up yet</span></span></li>' in header
    assert f'<a href="{URLS["reconmate-runs"]}">Reconmate Runs</a>' in header
    assert f'<a href="{URLS["reconmate-payouts"]}">Reconmate Payouts</a>' in header
    assert '<span class="hd-visually-hidden">Switch product. You are in </span>Ria Renewals</summary>' in header
    assert '<span class="hd-topbar__name"><span class="hd-visually-hidden">Signed in as </span>Sample Operations</span>' in header
    assert '<span class="hd-topbar__tenant">Demo Motors</span>' in header


def test_a_product_the_person_lacks_is_not_in_the_page(bar) -> None:
    person = bar.fake.add_person(address(), roles=["operations"], products=["renewals", "ria-voice"])
    page = signed_in(bar, person).get("/console").text
    assert items(page) == ["Home", "Ria Renewals", "Ria Voice not set up yet"]
    for lacking in ("SolutionAI", "Reconmate Runs", "Reconmate Payouts", URLS["solutionai"], URLS["reconmate-runs"],
                    URLS["reconmate-payouts"]):
        assert lacking not in the_bar(page)
    assert not any(item == "Ria" for item in items(page))


def test_only_this_product_carries_aria_current(bar) -> None:
    person = bar.fake.add_person(address(), roles=["operations"], products=list(hd_sso.PRODUCTS))
    page = signed_in(bar, person).get("/console").text
    assert the_bar(page).count("aria-current") == 1
    assert f'<a href="{PRODUCT_URL}" aria-current="true">Ria Renewals</a>' in the_bar(page)


def test_a_missing_address_is_not_set_up_yet_even_for_this_product(bar) -> None:
    topbar.configure(bar_settings(product_urls=()))
    person = bar.fake.add_person(address(), roles=["operations"], products=["renewals", "solutionai"])
    page = signed_in(bar, person).get("/console").text
    assert items(page) == ["Home", "Ria Renewals not set up yet", "SolutionAI not set up yet"]
    assert "aria-current" not in the_bar(page)


def test_without_hd_home_url_the_mark_is_text_and_there_is_no_home_item(bar) -> None:
    topbar.configure(bar_settings(home_url=""))
    person = bar.fake.add_person(address(), roles=["operations"], products=["renewals"])
    header = the_bar(signed_in(bar, person).get("/console").text)
    assert '<span class="hd-topbar__mark"><span class="hd-topbar__glyph" aria-hidden="true"></span>Halley Desk</span>' in header
    assert "hd-topbar__mark\" href" not in header
    assert items(header) == ["Ria Renewals"]


def test_names_are_escaped(bar) -> None:
    person = bar.fake.add_person(address(), roles=["operations"], products=["renewals"],
                                 name='<script>alert(1)</script> "Sample" & Co')
    topbar.configure(bar_settings(tenant_name="Demo <Motors> & \"Sons\""))
    header = the_bar(signed_in(bar, person).get("/console").text)
    assert "<script>" not in header
    assert "&lt;script&gt;alert(1)&lt;/script&gt; &quot;Sample&quot; &amp; Co" in header
    assert "Demo &lt;Motors&gt; &amp; &quot;Sons&quot;" in header


def test_an_address_is_escaped_in_its_attribute() -> None:
    rendered = topbar.render(topbar.Bar(home_url='http://localhost:4370/"><b>x', current_name="Ria Renewals",
                                        items=(), name="n", tenant="t", sign_out="/auth/hd/logout", csrf='a"b'))
    assert 'href="http://localhost:4370/&quot;&gt;&lt;b&gt;x"' in rendered and 'value="a&quot;b"' in rendered


def test_the_tenant_alias_shows_when_no_name_is_set(bar) -> None:
    topbar.configure(bar_settings(tenant_name=""))
    person = bar.fake.add_person(address(), roles=["operations"], products=["renewals"])
    assert '<span class="hd-topbar__tenant">demo-motors</span>' in the_bar(signed_in(bar, person).get("/console").text)


def test_the_list_follows_the_session_at_the_next_check(bar) -> None:
    person = bar.fake.add_person(address(), roles=["operations"], products=["renewals"])
    client = signed_in(bar, person)
    assert items(client.get("/console").text) == ["Home", "Ria Renewals"]
    person.products = ["renewals", "solutionai"]
    bar.clock.advance(301)
    assert items(client.get("/console").text) == ["Home", "Ria Renewals", "SolutionAI"]
    person.products = ["renewals"]
    bar.clock.advance(301)
    assert items(client.get("/console").text) == ["Home", "Ria Renewals"]


def test_a_session_stored_before_the_bar_shows_this_product_until_its_next_check(bar) -> None:
    person = bar.fake.add_person(address(), roles=["operations"], products=["renewals", "solutionai"])
    client = signed_in(bar, person)
    from app import db
    from app import tenancy

    with tenancy.tenant_scope("demo"):
        conn = db.connect()
        try:
            row = conn.execute("SELECT session_hash, identity FROM hd_sessions").fetchone()
            identity = db.from_json(row["identity"], {})
            identity.pop("products")
            conn.execute("UPDATE hd_sessions SET identity = ? WHERE session_hash = ?", (db.to_json(identity), row["session_hash"]))
        finally:
            conn.close()
    assert items(client.get("/console").text) == ["Home", "Ria Renewals"]


# ------------------------------------------------------------------------------------- the pages


def test_every_page_carries_the_bar_with_its_stylesheets_and_a_skip_link(bar) -> None:
    person = bar.fake.add_person(address(), roles=["operations"], products=["renewals"])
    client = signed_in(bar, person)
    targets = {"/": "main", "/console": "console-main", "/phone": "main", "/login": "main"}
    for path, target in targets.items():
        page = client.get(path).text
        head, body = page.split("</head>", 1)
        assert '<link rel="stylesheet" href="/css/hd-topbar.css">' in head
        assert '<link rel="stylesheet" href="/css/hd-topbar-fit.css">' in head
        after_body = re.split(r"<body\b[^>]*>", body, maxsplit=1)[1].lstrip()
        assert after_body.startswith(f'<a class="hd-skip" href="#{target}">Skip to the page</a>\n<header class="hd-topbar">'), path
        main = re.search(r"<main\b[^>]*>", body).group(0)
        assert f'id="{target}"' in main and 'tabindex="-1"' in main, (path, main)
        assert page.count('class="hd-topbar"') == 1
    for name in ("hd-topbar.css", "hd-topbar-fit.css"):
        answer = client.get("/css/" + name)
        assert answer.status_code == 200 and answer.headers["content-type"].startswith("text/css")


def test_a_page_inside_the_split_views_frames_has_no_bar_of_its_own(bar) -> None:
    person = bar.fake.add_person(address(), roles=["operations"], products=["renewals"])
    client = signed_in(bar, person)
    for path in ("/console", "/phone"):
        framed = client.get(path, headers={"Sec-Fetch-Dest": "iframe"})
        assert framed.text == (WEB_DIR / PAGES[path]).read_text(encoding="utf-8")
    assert "hd-topbar" in client.get("/", headers={"Sec-Fetch-Dest": "document"}).text


def test_the_content_security_policy_lets_the_sign_out_reach_the_identity_service(bar) -> None:
    person = bar.fake.add_person(address(), roles=["operations"], products=["renewals"])
    policy = signed_in(bar, person).get("/console").headers["content-security-policy"]
    issuer = urllib.parse.urlsplit(bar.fake.issuer)
    assert f"form-action 'self' {issuer.scheme}://{issuer.netloc}" in policy
    assert "style-src 'self'" in policy


# ------------------------------------------------------------------------------------- signing out


def form_token(page: str) -> str:
    return re.search(r'<input type="hidden" name="csrf" value="([^"]+)">', the_bar(page)).group(1)


def test_the_sign_out_form_ends_the_session_here_and_at_the_service(bar) -> None:
    person = bar.fake.add_person(address(), roles=["operations"], products=["renewals"])
    client = signed_in(bar, person)
    page = client.get("/console").text
    assert '<form class="hd-topbar__signout" method="post" action="/auth/hd/logout">' in the_bar(page)
    token = form_token(page)
    assert token == me(client)["csrf_token"]
    out = client.post("/auth/hd/logout", data={"csrf": token}, headers={"Origin": "null"})
    assert out.status_code == 303 and out.headers["cache-control"] == "no-store"
    assert out.headers["location"].startswith(bar.fake.issuer + "/protocol/openid-connect/logout?")
    assert in_tenant("demo", "SELECT * FROM hd_sessions") == []
    client.cookies.clear()
    assert client.get("/api/console/summary").status_code == 401


@pytest.mark.parametrize("token", ["", "not-the-token"])
def test_a_sign_out_form_without_the_sessions_token_changes_nothing(bar, token) -> None:
    person = bar.fake.add_person(address(), roles=["operations"], products=["renewals"])
    client = signed_in(bar, person)
    out = client.post("/auth/hd/logout", data={"csrf": token} if token else {})
    assert out.status_code == 403 and "nothing was changed" in out.text
    assert len(in_tenant("demo", "SELECT * FROM hd_sessions")) == 1
    assert client.get("/api/console/summary").status_code == 200


def test_a_sign_out_form_without_a_session_changes_nothing(bar) -> None:
    out = browser(bar).post("/auth/hd/logout", data={"csrf": "anything"})
    assert out.status_code == 403 and "location" not in out.headers


def test_the_sign_out_link_still_works(bar) -> None:
    person = bar.fake.add_person(address(), roles=["operations"], products=["renewals"])
    client = signed_in(bar, person)
    assert client.get("/auth/hd/logout").status_code == 303
    assert in_tenant("demo", "SELECT * FROM hd_sessions") == []


# ------------------------------------------------------------------------------------- settings


def test_the_settings_are_read_and_checked_like_the_sign_in_settings() -> None:
    environ = {
        "HD_HOME_URL": " http://localhost:4370/ ",
        "HD_HOME_URL_RENEWALS": "http://localhost:4300",
        "HD_HOME_URL_RIA_VOICE": "https://localhost:4310/auth/hd/login",
        "HD_HOME_URL_SOLUTIONAI": "",
        "HD_SSO_TENANT_NAME": "  Demo   Motors ",
    }
    settings = topbar.Settings.from_env(environ)
    assert settings.home_url == "http://localhost:4370"
    assert dict(settings.product_urls) == {"renewals": "http://localhost:4300",
                                           "ria-voice": "https://localhost:4310/auth/hd/login"}
    assert settings.tenant_name == "Demo Motors"
    assert [topbar.setting_name(product_id) for product_id, _ in topbar.PRODUCTS] == [
        "HD_HOME_URL_RENEWALS", "HD_HOME_URL_RIA_VOICE", "HD_HOME_URL_SOLUTIONAI", "HD_HOME_URL_RIA",
        "HD_HOME_URL_RECONMATE_RUNS", "HD_HOME_URL_RECONMATE_PAYOUTS"]


@pytest.mark.parametrize("name, value", [
    ("HD_HOME_URL", "http://home.example"),
    ("HD_HOME_URL_RIA", "ftp://localhost"),
    ("HD_HOME_URL_RECONMATE_RUNS", "https://user:pass@localhost"),
    ("HD_HOME_URL_RECONMATE_PAYOUTS", "javascript:alert(1)"),
])
def test_a_wrong_address_stops_the_start_naming_the_setting(name, value) -> None:
    with pytest.raises(ConfigError, match=name):
        topbar.Settings.from_env({name: value})


def test_start_up_reads_the_bar_settings_only_while_hd_sso_is_on(bar, monkeypatch) -> None:
    monkeypatch.setenv("HD_HOME_URL", "http://localhost:4370")
    monkeypatch.setenv("HD_HOME_URL_RENEWALS", "http://localhost:4300")
    assert topbar.configure_from_env().home_url == "http://localhost:4370"
    monkeypatch.setenv("HD_HOME_URL", "http://home.example")
    with pytest.raises(ConfigError, match="HD_HOME_URL must use https"):
        topbar.configure_from_env()
    shared.configure(hd_sso.Settings())
    assert topbar.configure_from_env() == topbar.Settings()
