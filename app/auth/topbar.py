"""The Halley Desk top bar (X-07) on the console's pages, for a person signed in with Halley Desk.

The bar is the platform's: ``web/css/hd-topbar.css`` is an unedited copy of its stylesheet (a test checks
its sha256), and the markup here is the platform's sample markup, filled in on the server. The rules are
in the platform's top-bar document; this module is what Ria Renewals does with them:

* The settings (``HD_HOME_URL``, ``HD_HOME_URL_<PRODUCT>`` for the six products, ``HD_SSO_TENANT_NAME``)
  are read at start-up, only while ``HD_SSO=on``, and an address that is not ``https://`` (``http://`` on
  this machine only) stops the start, as the ``HD_SSO_*`` settings do.
* The list is drawn from the person's own shared session (``SharedSession.products``, the ``products``
  claim, written again at every check with the identity service). A product the person does not have is
  never in the page. A product with no address is "not set up yet".
* The pages are files in ``web/`` that the server sends (``app/main.py``, ``app/api/auth.py``). For a
  request with a live shared session, ``add_to_page`` puts the stylesheets, the skip link and the bar
  into the page before it is sent. Inside the split view's frames the page has no bar of its own (the
  split view above them has it), so a request the browser marks as a frame (``Sec-Fetch-Dest``) is
  left alone.

With ``HD_SSO=off``, or for a request with no shared session, pages are sent exactly as before: nothing
here reads a setting, adds a request, a stylesheet or a byte.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from html import escape
from typing import Mapping

from starlette.datastructures import Headers
from starlette.types import Scope

from app.auth import hd_sso, shared
from app.config import ConfigError

# The six products in the bar's fixed order, with the names the bar shows (the `products` claim's names).
PRODUCTS: tuple[tuple[str, str], ...] = (
    ("renewals", "Ria Renewals"),
    ("ria-voice", "Ria Voice"),
    ("solutionai", "SolutionAI"),
    ("ria", "Ria"),
    ("reconmate-runs", "Reconmate Runs"),
    ("reconmate-payouts", "Reconmate Payouts"),
)
assert tuple(product_id for product_id, _ in PRODUCTS) == hd_sso.PRODUCTS

CURRENT = shared.CLIENT_ID  # this product
CURRENT_NAME = dict(PRODUCTS)[CURRENT]
HOME_SETTING = "HD_HOME_URL"
TENANT_NAME_SETTING = "HD_SSO_TENANT_NAME"
STYLESHEET = "/css/hd-topbar.css"  # the platform's stylesheet, unedited
FIT_STYLESHEET = "/css/hd-topbar-fit.css"  # this product's few rules so its full-height pages make room
NOT_SET_UP = "not set up yet"
_FRAME_DESTINATIONS = ("iframe", "frame")


def setting_name(product_id: str) -> str:
    """The setting that holds a product's address, for example HD_HOME_URL_RIA_VOICE."""
    return "HD_HOME_URL_" + product_id.upper().replace("-", "_")


# --------------------------------------------------------------------------------------- settings


@dataclass(frozen=True)
class Settings:
    home_url: str = ""  # HD_HOME_URL; "" when not set: the mark is plain text and there is no Home item
    product_urls: tuple[tuple[str, str], ...] = ()  # (product id, address) for each address that is set
    tenant_name: str = ""  # HD_SSO_TENANT_NAME: the display name of HD_SSO_TENANT

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> "Settings":
        """Read and check the settings. Raises ConfigError naming the setting that is wrong."""
        environ = os.environ if environ is None else environ

        def address(name: str) -> str:
            value = (environ.get(name) or "").strip()
            if not value:
                return ""
            try:
                return hd_sso._checked_url(name, value)  # the helper's own check of the HD_SSO_* addresses
            except ValueError as error:
                raise ConfigError(f"Refusing to start: {error}.") from None

        urls = tuple((product_id, url) for product_id, _ in PRODUCTS if (url := address(setting_name(product_id))))
        return cls(home_url=address(HOME_SETTING), product_urls=urls,
                   tenant_name=" ".join((environ.get(TENANT_NAME_SETTING) or "").split()))


_state = {"settings": Settings()}


def configure(settings: Settings) -> None:
    """Use these settings from now on. Tests pass their own."""
    _state["settings"] = settings


def configure_from_env() -> Settings:
    """Read the bar's settings at start-up, only while the shared sign-in is on. Raises ConfigError."""
    settings = Settings.from_env() if shared.enabled() else Settings()
    configure(settings)
    return settings


def settings() -> Settings:
    return _state["settings"]


# --------------------------------------------------------------------------------------- the bar


@dataclass(frozen=True)
class Item:
    id: str
    name: str
    url: str | None  # None: the person has the product, but its address is not set here
    current: bool


@dataclass(frozen=True)
class Bar:
    home_url: str | None
    current_name: str
    items: tuple[Item, ...]  # only the products the person has, in the fixed order
    name: str
    tenant: str
    sign_out: str  # where the sign-out form is posted
    csrf: str  # the session's form token, which that address checks


def bar_for(session: shared.SharedSession | None) -> Bar | None:
    """The bar for a shared session, or None (no session, or the shared sign-in is off)."""
    if session is None or not shared.enabled():
        return None
    config = settings()
    urls = dict(config.product_urls)
    held = set(session.products)
    items = tuple(
        Item(product_id, name, urls.get(product_id), product_id == CURRENT and product_id in urls)
        for product_id, name in PRODUCTS
        if product_id in held
    )
    own_tenant = session.hd_tenant == shared.settings().tenant
    tenant = config.tenant_name if config.tenant_name and own_tenant else session.hd_tenant
    return Bar(
        home_url=config.home_url or None,
        current_name=CURRENT_NAME,
        items=items,
        name=session.name or session.email,
        tenant=tenant,
        sign_out=hd_sso.LOGOUT_PATH,
        csrf=session.csrf_token,
    )


def render(bar: Bar) -> str:
    """The bar's markup: the platform's sample, filled in. Every value is escaped."""
    e = escape  # quotes too, so a value is safe in an attribute as well as in text
    if bar.home_url:
        mark = (f'<a class="hd-topbar__mark" href="{e(bar.home_url)}"><span class="hd-topbar__glyph" '
                'aria-hidden="true"></span>Halley Desk</a>')
    else:
        mark = '<span class="hd-topbar__mark"><span class="hd-topbar__glyph" aria-hidden="true"></span>Halley Desk</span>'
    lines = []
    if bar.home_url:
        lines.append(f'            <li><a href="{e(bar.home_url)}">Home</a></li>')
    for item in bar.items:
        if item.url:
            current = ' aria-current="true"' if item.current else ""
            lines.append(f'            <li><a href="{e(item.url)}"{current}>{e(item.name)}</a></li>')
        else:
            lines.append(f'            <li><span class="hd-topbar__pending">{e(item.name)} '
                         f'<span class="hd-topbar__note">{NOT_SET_UP}</span></span></li>')
    items = "\n".join(lines)
    return f"""<header class="hd-topbar">
    <div class="hd-topbar__row">
      {mark}
      <nav class="hd-topbar__switcher" aria-label="Products">
        <details>
          <summary><span class="hd-visually-hidden">Switch product. You are in </span>{e(bar.current_name)}</summary>
          <ul>
{items}
          </ul>
        </details>
      </nav>
      <p class="hd-topbar__who">
        <span class="hd-topbar__name"><span class="hd-visually-hidden">Signed in as </span>{e(bar.name)}</span>
        <span class="hd-topbar__tenant">{e(bar.tenant)}</span>
      </p>
      <form class="hd-topbar__signout" method="post" action="{e(bar.sign_out)}">
        <input type="hidden" name="csrf" value="{e(bar.csrf)}">
        <button type="submit">Sign out</button>
      </form>
    </div>
  </header>"""


_HEAD_END = re.compile(r"</head\s*>", re.IGNORECASE)
_BODY_START = re.compile(r"<body\b[^>]*>", re.IGNORECASE)
_MAIN_START = re.compile(r"<main\b[^>]*>", re.IGNORECASE)
_ID = re.compile(r"""\sid\s*=\s*["']([^"']+)["']""", re.IGNORECASE)
_TABINDEX = re.compile(r"\stabindex\s*=", re.IGNORECASE)


def add_to_page(page: str, bar: Bar) -> str:
    """The page with the bar's stylesheets in its head, and the skip link and the bar first in its body.
    The skip link points at the page's ``<main>``, which gets ``id="main"`` (when it has no id) and
    ``tabindex="-1"`` (when it has none) so focus can move there. A page without ``<body>`` is unchanged."""
    body = _BODY_START.search(page)
    if body is None:
        return page
    main = _MAIN_START.search(page, body.end())
    skip = ""
    if main is not None:
        tag = main.group(0)
        found = _ID.search(tag)
        target = found.group(1) if found else "main"
        extra = ("" if found else ' id="main"') + ("" if _TABINDEX.search(tag) else ' tabindex="-1"')
        if extra:
            page = page[: main.start()] + tag[:-1] + extra + ">" + page[main.end():]
        skip = f'<a class="hd-skip" href="#{escape(target)}">Skip to the page</a>\n'
    page = page[: body.end()] + "\n" + skip + render(bar) + page[body.end():]
    links = f'<link rel="stylesheet" href="{STYLESHEET}">\n<link rel="stylesheet" href="{FIT_STYLESHEET}">\n'
    head = _HEAD_END.search(page)
    if head is not None:
        page = page[: head.start()] + links + page[head.start():]
    return page


def in_a_frame(scope: Scope) -> bool:
    """True when the browser says this page is loaded in a frame (the split view's phone and console)."""
    return (Headers(scope=scope).get("sec-fetch-dest") or "").strip().lower() in _FRAME_DESTINATIONS


def page_for(scope: Scope, page: str) -> str:
    """The page as this request should get it: with the bar for a live shared session at the top level,
    else exactly as it is."""
    if not shared.enabled():
        return page
    bar = bar_for(shared.session_of(scope))
    if bar is None or in_a_frame(scope):
        return page
    return add_to_page(page, bar)


__all__ = ["Bar", "Item", "PRODUCTS", "Settings", "add_to_page", "bar_for", "configure", "configure_from_env",
           "in_a_frame", "page_for", "render", "setting_name", "settings"]
