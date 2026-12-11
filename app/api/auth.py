"""GET and POST /login: the access code for a demo that is reachable from other machines (D-19),
and, when console sign-in is on (RR-22, ``RENEWALS_AUTH``), the username and password sign-in.

On this machine only (127.0.0.1) no access code is set and there is nothing to
log in to. Anywhere else, the right code sets an HttpOnly cookie.

With sign-in on, /login shows the sign-in form instead (and, once signed in, who you are, the tenant
settings and, for an admin, the users and their roles), and these JSON routes serve it:

* ``POST /api/auth/login``              {username, password}: sets the session and CSRF cookies.
* ``POST /api/auth/logout``             ends the session.
* ``GET  /api/auth/me``                 {enabled, signed_in, user?, csrf_token?}; open, also when sign-in is off.
* ``GET  /api/auth/users``              admin: the users of the tenant and their roles.
* ``POST /api/auth/users``              admin: {username, role, password}: add a user (201).
* ``POST /api/auth/users/{name}/role``  admin: {role}.
* ``POST /api/auth/users/{name}/active`` admin: {active}: switch a user off (their sessions end) or on.
* ``POST /api/auth/users/{name}/password`` admin: {password}: a new password; their sessions end.
* ``GET  /api/auth/tenant-settings``    the tenant's display name, default assistant mode and quiet hours.
* ``PUT  /api/auth/tenant-settings``    admin: change some of them.

The minimum role of each route is in ``app/auth/roles.py``; the gate in ``app/auth/gate.py`` checks it.
While sign-in is off every /api/auth route but /me answers 404.
"""

from __future__ import annotations

import json
import re
from html import escape
from typing import Any
from urllib.parse import parse_qs

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from app import auth, db, security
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


def _login_page(message: str = "", status_code: int = 200, request: Request | None = None) -> HTMLResponse:
    """The login page, with an optional plain-words message above the form. For a person signed in with
    Halley Desk (it is also their account page) it carries the Halley Desk top bar (X-07)."""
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
    page = _keep_block(page, "signin" if auth.enabled() else "code")
    page = _keep_shared_sign_in_blocks(page)
    note = f'<p class="form-error" role="alert">{escape(message)}</p>' if message else ""
    page = page.replace(_MESSAGE_SLOT, note)
    if request is not None:
        from app.auth import topbar

        page = topbar.page_for(request.scope, page)
    return HTMLResponse(page, status_code=status_code)


_BLOCKS = ("code", "signin")
_SIGN_IN_TITLE = "<title>Sign in: Ria Renewals console (demo)</title>"


def _keep_block(page: str, keep: str) -> str:
    """web/login.html holds the access-code form and the sign-in form; keep one, drop the other."""
    for name in _BLOCKS:
        pattern = re.compile(rf"<!--{name}-start-->(.*?)<!--{name}-end-->", re.DOTALL)
        page = pattern.sub((lambda match: match.group(1)) if name == keep else "", page)
    if keep == "signin":
        page = re.sub(r"<title>.*?</title>", _SIGN_IN_TITLE, page, count=1, flags=re.DOTALL)
    return page


def _keep_shared_sign_in_blocks(page: str) -> str:
    """X-04: the "Sign in with Halley Desk" block stays only while the shared sign-in is on, and the
    username and password form goes while HD_SSO_ONLY is on. With HD_SSO off the page is as before."""
    from app.auth import shared

    keep = {"hd": shared.enabled(), "password": shared.password_sign_in_allowed()}
    for name, kept in keep.items():
        pattern = re.compile(rf"<!--{name}-start-->(.*?)<!--{name}-end-->", re.DOTALL)
        page = pattern.sub((lambda match: match.group(1)) if kept else "", page)
    return page


async def _submitted(request: Request, name: str) -> str | None:
    """One field from a form post or a JSON body."""
    raw = await request.body()
    if "application/json" in request.headers.get("content-type", ""):
        try:
            data = json.loads(raw or b"{}")
        except ValueError:
            return None
        value = data.get(name) if isinstance(data, dict) else None
        return value if isinstance(value, str) else None
    try:
        values = parse_qs(raw.decode("utf-8")).get(name)
    except UnicodeDecodeError:
        return None
    return values[0] if values else None


async def _submitted_code(request: Request) -> str | None:
    """The code from a form post or a JSON body."""
    return await _submitted(request, "code")


@router.get("/login", include_in_schema=False)
def login_page(request: Request) -> Response:
    """Show the access-code form, or go straight in when no code is needed.

    With console sign-in on, show the sign-in page (its script shows who is signed in, if anyone).
    """
    if auth.enabled():
        return _login_page(request=request)
    if not get_settings().access_code or security.access_cookie_ok(request.cookies.get(security.ACCESS_COOKIE)):
        return RedirectResponse("/", status_code=303)
    return _login_page()


@router.post("/login", include_in_schema=False)
async def login(request: Request) -> Response:
    """Check the code and set the access cookie (or, with console sign-in on, the username and password)."""
    if auth.enabled():
        return await _form_sign_in(request)
    if not get_settings().access_code:
        return RedirectResponse("/", status_code=303)
    client = security.client_address(request.scope)
    if not security.login_allowed(client):
        return _login_page("Too many tries. Please wait a minute and try again.", status_code=429)
    if not security.check_access_code(await _submitted_code(request)):
        security.note_failed_login(client)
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


# --------------------------------------------------------------------------
# Console sign-in, roles and tenant settings (RR-22). Only while RENEWALS_AUTH is on.
# --------------------------------------------------------------------------

_OFF = {"detail": "Console sign-in is off. Set RENEWALS_AUTH=on to use it."}
_PASSWORD_OFF = "Sign in with Halley Desk. The username and password sign-in is switched off here."
_NO_STORE = {"Cache-Control": "no-store"}
_NEEDS_BODY = "Send a JSON body with a username and a password."


def _json(body: dict[str, Any], status_code: int = 200) -> JSONResponse:
    return JSONResponse(body, status_code=status_code, headers=_NO_STORE)


def _set_session_cookies(response: Response, request: Request, signed: Any) -> None:
    from app.auth import service

    secure = security.request_scheme(request.scope) == "https"
    max_age = int(service.SESSION_MAX.total_seconds())
    response.set_cookie(service.SESSION_COOKIE, signed.cookie, max_age=max_age, httponly=True,
                        samesite="strict", secure=secure, path="/")
    # Readable by the page's script, so it can send the token back in X-CSRF-Token.
    response.set_cookie(service.CSRF_COOKIE, signed.csrf_token, max_age=max_age, httponly=False,
                        samesite="strict", secure=secure, path="/")


def _clear_session_cookies(response: Response) -> None:
    from app.auth import service

    response.delete_cookie(service.SESSION_COOKIE, path="/")
    response.delete_cookie(service.CSRF_COOKIE, path="/")


def _try_sign_in(username: Any, password: Any, client: str = "") -> Any:
    """SignedIn, or the SignInRefused error (returned, not raised).

    Besides the lockout per name, the access code's limit of ten wrong tries a minute per client address
    applies here too, against guessing one password across many names (RR-159: per address, so one caller
    cannot lock everyone out).
    """
    from app.auth import service

    if not security.login_allowed(client):
        return service.SignInRefused("busy")
    conn = db.connect()
    try:
        return service.sign_in(conn, username, password)
    except service.SignInRefused as refused:
        if refused.reason == "bad_credentials":
            security.note_failed_login(client)
        return refused
    finally:
        conn.close()


async def _form_sign_in(request: Request) -> Response:
    """POST /login with sign-in on: the no-script form. Goes to the console when it works."""
    from app.auth import gate, service

    from app.auth import shared

    if gate.cross_site(request.scope):
        return _login_page("This sign-in did not come from this site.", status_code=403)
    if not shared.password_sign_in_allowed():
        return _login_page(_PASSWORD_OFF, status_code=403)
    result = _try_sign_in(await _submitted(request, "username"), await _submitted(request, "password"),
                          security.client_address(request.scope))
    if isinstance(result, service.SignInRefused):
        return _login_page(str(result), status_code=result.status)
    response = RedirectResponse("/console", status_code=303)
    _set_session_cookies(response, request, result)
    return response


async def _json_body(request: Request) -> Any:
    """The parsed JSON body, or None when it is not JSON."""
    try:
        return json.loads(await request.body() or b"{}")
    except ValueError:
        return None


@router.post("/api/auth/login")
async def api_sign_in(request: Request) -> Response:
    """{username, password} -> {user, csrf_token} and the session cookies; 401 or 429 when refused."""
    from app.auth import gate, service

    if not auth.enabled():
        return _json(_OFF, 404)
    if gate.cross_site(request.scope):
        return _json({"detail": "This sign-in did not come from this site."}, 403)
    from app.auth import shared

    if not shared.password_sign_in_allowed():
        return _json({"detail": _PASSWORD_OFF}, 403)
    body = await _json_body(request)
    if body is None:
        return _json({"detail": _NEEDS_BODY}, 400)
    if not isinstance(body, dict) or not all(isinstance(body.get(k), str) for k in ("username", "password")):
        return _json({"detail": _NEEDS_BODY}, 422)
    result = _try_sign_in(body["username"], body["password"], security.client_address(request.scope))
    if isinstance(result, service.SignInRefused):
        return _json({"detail": str(result)}, result.status)
    response = _json({"user": result.user.public(), "csrf_token": result.csrf_token})
    _set_session_cookies(response, request, result)
    return response


@router.post("/api/auth/logout")
def api_sign_out(request: Request) -> Response:
    """End this session (the gate has already checked the session and the CSRF token)."""
    from app.auth import service

    if not auth.enabled():
        return _json(_OFF, 404)
    from app.auth import hd_sso, shared

    if shared.session_of(request.scope) is not None:
        # X-04: a Halley Desk session ends here at once; GET /auth/hd/logout also signs out there.
        shared.end_session_for_cookie(request.cookies.get(shared.SESSION_COOKIE), "signed out")
        response = _json({"signed_in": False, "halley_desk_sign_out": hd_sso.LOGOUT_PATH})
        response.delete_cookie(shared.SESSION_COOKIE, path="/", secure=shared.settings().cookie_secure,
                               httponly=True, samesite="lax")
        return response
    conn = db.connect()
    try:
        service.sign_out(conn, request.cookies.get(service.SESSION_COOKIE))
    finally:
        conn.close()
    response = _json({"signed_in": False})
    _clear_session_cookies(response)
    return response


@router.get("/api/auth/me")
def api_me(request: Request) -> Response:
    """Whether sign-in is on, and who is signed in. Open: the sign-in page asks before anyone signs in."""
    from app.auth import gate

    from app.auth import hd_sso, shared

    if not auth.enabled():
        return _json({"enabled": False, "signed_in": False})
    # X-04: only while the shared sign-in is on does the answer say so (the page then offers it).
    extra: dict[str, Any] = {}
    if shared.enabled():
        extra["halley_desk"] = {
            "on": True,
            "sign_in": hd_sso.LOGIN_PATH + "?return_to=/console",
            "password_sign_in": shared.password_sign_in_allowed(),
        }
    session = gate.current_session(request.scope)
    if session is None:
        return _json({"enabled": True, "signed_in": False, **extra})
    hd_session = shared.session_of(request.scope)
    if hd_session is not None:
        extra.update(hd_session.public())
        extra["halley_desk"]["sign_out"] = hd_sso.LOGOUT_PATH
    return _json(
        {"enabled": True, "signed_in": True, "user": session.user.public(), "csrf_token": session.csrf_token, **extra}
    )


def _signed_in_user(request: Request) -> Any:
    """The user the gate let through (``request.state.auth_user``), or None while sign-in is off."""
    if not auth.enabled():
        return None
    return getattr(request.state, "auth_user", None)


@router.get("/api/auth/users")
def api_users(request: Request) -> Response:
    """Admin: the users of the tenant and their roles (never a hash)."""
    from app.auth import ROLES, service

    user = _signed_in_user(request)
    if user is None:
        return _json(_OFF, 404)
    conn = db.connect()
    try:
        return _json({"users": service.list_users(conn, user.tenant_id), "roles": list(ROLES)})
    finally:
        conn.close()


@router.post("/api/auth/users/{username}/role")
async def api_change_role(username: str, request: Request) -> Response:
    """Admin: {role}. The change counts at once, also for a session that is already open."""
    from app.auth import service

    user = _signed_in_user(request)
    if user is None:
        return _json(_OFF, 404)
    body = await _json_body(request)
    role = body.get("role") if isinstance(body, dict) else None
    conn = db.connect()
    try:
        changed = service.change_role(conn, username, role if isinstance(role, str) else "", by=user)
    except service.UserError as error:
        return _json({"detail": str(error)}, error.status)
    finally:
        conn.close()
    return _json({"user": changed.public()})


@router.post("/api/auth/users")
async def api_add_user(request: Request) -> Response:
    """Admin: {username, role, password}. The new user is in the admin's tenant; audited with ``by``."""
    from app.auth import service

    user = _signed_in_user(request)
    if user is None:
        return _json(_OFF, 404)
    body = await _json_body(request)
    if not isinstance(body, dict) or not all(isinstance(body.get(k), str) for k in ("username", "role", "password")):
        return _json({"detail": "Send a JSON body with a username, a role and a first password."}, 422)
    conn = db.connect()
    try:
        made = service.create_user(
            conn, body["username"], body["password"], body["role"], tenant_id=user.tenant_id, by=user.username
        )
    except service.UserError as error:
        return _json({"detail": str(error)}, error.status)
    finally:
        conn.close()
    return _json({"user": made.public()}, 201)


@router.post("/api/auth/users/{username}/active")
async def api_switch_user(username: str, request: Request) -> Response:
    """Admin: {active: false} switches a user off (their open sessions end for good); true switches them on."""
    from app.auth import service

    user = _signed_in_user(request)
    if user is None:
        return _json(_OFF, 404)
    body = await _json_body(request)
    active = body.get("active") if isinstance(body, dict) else None
    if not isinstance(active, bool):
        return _json({"detail": "Send active: true or false."}, 422)
    conn = db.connect()
    try:
        result = service.set_active(conn, username, active, by=user)
    except service.UserError as error:
        return _json({"detail": str(error)}, error.status)
    finally:
        conn.close()
    return _json({"user": result})


@router.post("/api/auth/users/{username}/password")
async def api_reset_password(username: str, request: Request) -> Response:
    """Admin: {password}. The user's open sessions end; the password is never echoed or audited."""
    from app.auth import service

    user = _signed_in_user(request)
    if user is None:
        return _json(_OFF, 404)
    body = await _json_body(request)
    password = body.get("password") if isinstance(body, dict) else None
    conn = db.connect()
    try:
        changed = service.reset_password(conn, username, password if isinstance(password, str) else "", by=user)
    except service.UserError as error:
        return _json({"detail": str(error)}, error.status)
    finally:
        conn.close()
    return _json({"user": changed.public()})


def _settings_body(record: dict[str, Any], user: Any) -> dict[str, Any]:
    from app.auth import roles, tenant

    return {**record, "editable": roles.at_least(user.role, "admin"), "choices": tenant.choices()}


@router.get("/api/auth/tenant-settings")
def api_tenant_settings(request: Request) -> Response:
    """The signed-in user's tenant settings: the data of the settings page."""
    from app.auth import tenant

    user = _signed_in_user(request)
    if user is None:
        return _json(_OFF, 404)
    conn = db.connect()
    try:
        return _json(_settings_body(tenant.read(conn, user.tenant_id), user))
    finally:
        conn.close()


@router.put("/api/auth/tenant-settings")
async def api_update_tenant_settings(request: Request) -> Response:
    """Admin: change some of display_name, assistant_mode_default and quiet_hours."""
    from app.auth import tenant

    user = _signed_in_user(request)
    if user is None:
        return _json(_OFF, 404)
    body = await _json_body(request)
    conn = db.connect()
    try:
        saved = tenant.update(conn, user.tenant_id, body, by=user.username)
    except tenant.TenantSettingsError as error:
        return _json({"detail": str(error)}, 422)
    finally:
        conn.close()
    return _json(_settings_body(saved, user))
