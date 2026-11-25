"""GET and POST /login: the access code for a demo that is reachable from other machines (D-19).

On this machine only (127.0.0.1) no access code is set and there is nothing to
log in to. Anywhere else, the right code sets an HttpOnly cookie.
"""

from __future__ import annotations

import json
from html import escape
from urllib.parse import parse_qs

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from app import security
from app.config import WEB_DIR, get_settings

router = APIRouter()

_MESSAGE_SLOT = "<!--login-message-->"
_STYLE_LINK = '<link rel="stylesheet" href="/css/base.css">'
_FALLBACK_PAGE = (
    "<!doctype html><html lang='en'><head><meta charset='utf-8'><title>Access code</title></head><body>"
    "<p>Demo. Sample data. No real messages, payments or policies.</p>" + _MESSAGE_SLOT +
    "<form method='post' action='/login'><label>Access code "
    "<input type='password' name='code' required></label> <button type='submit'>Open the demo</button></form>"
    "</body></html>"
)


def _login_page(message: str = "", status_code: int = 200) -> HTMLResponse:
    """The login page, with an optional plain-words message above the form."""
    try:
        page = (WEB_DIR / "login.html").read_text(encoding="utf-8")
    except FileNotFoundError:
        page = _FALLBACK_PAGE
    try:
        # The stylesheet is behind the access gate, so the login page carries its own copy.
        styles = (WEB_DIR / "css" / "base.css").read_text(encoding="utf-8")
        page = page.replace(_STYLE_LINK, "<style>\n" + styles + "</style>")
    except FileNotFoundError:
        pass
    note = f'<p class="form-error" role="alert">{escape(message)}</p>' if message else ""
    return HTMLResponse(page.replace(_MESSAGE_SLOT, note), status_code=status_code)


async def _submitted_code(request: Request) -> str | None:
    """The code from a form post or a JSON body."""
    raw = await request.body()
    if "application/json" in request.headers.get("content-type", ""):
        try:
            data = json.loads(raw or b"{}")
        except ValueError:
            return None
        code = data.get("code") if isinstance(data, dict) else None
        return code if isinstance(code, str) else None
    try:
        values = parse_qs(raw.decode("utf-8")).get("code")
    except UnicodeDecodeError:
        return None
    return values[0] if values else None


@router.get("/login", include_in_schema=False)
def login_page(request: Request) -> Response:
    """Show the access-code form, or go straight in when no code is needed."""
    if not get_settings().access_code or security.access_cookie_ok(request.cookies.get(security.ACCESS_COOKIE)):
        return RedirectResponse("/", status_code=303)
    return _login_page()


@router.post("/login", include_in_schema=False)
async def login(request: Request) -> Response:
    """Check the code and set the access cookie."""
    if not get_settings().access_code:
        return RedirectResponse("/", status_code=303)
    if not security.login_allowed():
        return _login_page("Too many tries. Please wait a minute and try again.", status_code=429)
    if not security.check_access_code(await _submitted_code(request)):
        security.note_failed_login()
        return _login_page("That code is not right. Please try again.", status_code=401)
    response = RedirectResponse("/", status_code=303)
    response.set_cookie(
        security.ACCESS_COOKIE,
        security.make_access_cookie(),
        max_age=security.ACCESS_COOKIE_TTL,
        httponly=True,
        samesite="lax",
        secure=security.request_scheme(request.scope) == "https",
        path="/",
    )
    return response
