"""The addresses of the Halley Desk shared sign-in (X-04, Jira RR-149). All 404 while HD_SSO is off.

* ``GET  /auth/hd/login?return_to=/path``  start: set the state cookie, send the browser to the identity service.
* ``GET  /auth/hd/callback``               finish: check everything, link the person's row, start the session.
* ``POST /auth/hd/backchannel-logout``      the identity service says a person signed out: end their sessions.
* ``GET  /auth/hd/logout``                  sign out here and at the identity service.
* ``POST /auth/hd/logout``                  the same, from the top bar's "Sign out" form (X-07). The form's
                                             ``csrf`` field must be the session's form token.

They are open in ``app/auth/roles.py``: the person is not signed in yet, and the back-channel address is
called by the identity service, not a browser, so it sits outside the sign-in and CSRF checks. Every answer
carries ``Cache-Control: no-store``. A person who signed in but may not come in sees a plain page that says
why, with a link to sign out. An error nobody planned for in the callback is answered with a plain page
too (500), and the state cookie is deleted as for a refusal; the log names the kind of error and where it
was raised, never its text. The product logic is in ``app/auth/shared.py``; the helper is ``app/auth/hd_sso.py``.
"""

from __future__ import annotations

import asyncio
import hmac
import logging
import traceback
from html import escape
from pathlib import PurePath
from urllib.parse import parse_qs

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from app.auth import hd_sso, shared

router = APIRouter()
log = logging.getLogger("renewals.shared_sign_in")

_NO_STORE = {"Cache-Control": "no-store"}
_UNEXPECTED = (
    "Something went wrong in Ria Renewals while signing you in, and you are not signed in. Try again. "
    "If it happens again, tell your administrator."
)
_PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}: Ria Renewals</title>
<link rel="stylesheet" href="/css/base.css">
</head>
<body class="theme-dark">
<div class="demo-banner" role="note">Demo. Sample data. No real messages, payments or policies.</div>
<main class="centered">
<div class="card">
<h1>{title}</h1>
<p>{message}</p>
<p>{links}</p>
</div>
</main>
</body>
</html>
"""


def _not_found() -> JSONResponse:
    return JSONResponse({"detail": "Not Found"}, status_code=404, headers=_NO_STORE)


def _page(title: str, message: str, status_code: int, *, sign_out: bool = False) -> HTMLResponse:
    links = ['<a href="/login">Back to the sign-in page</a>']
    if sign_out:
        links.append(f'<a href="{hd_sso.LOGOUT_PATH}">Sign out of Halley Desk</a>')
    body = _PAGE.format(title=escape(title), message=escape(message), links=" &middot; ".join(links))
    return HTMLResponse(body, status_code=status_code, headers=_NO_STORE)


def _where(error: BaseException) -> str:
    """Where an error was raised: file, line and function of its last frames, innermost first. Never
    the error's own text, which could carry part of a token or of the identity service's answer."""
    frames = traceback.extract_tb(error.__traceback__)[-4:]
    return " < ".join(f"{PurePath(frame.filename).name}:{frame.lineno} in {frame.name}" for frame in reversed(frames))


def _secure() -> bool:
    return shared.settings().cookie_secure


def _delete_state_cookie(response: Response) -> None:
    response.delete_cookie(hd_sso.STATE_COOKIE, path=hd_sso.STATE_COOKIE_PATH, secure=_secure(), httponly=True,
                           samesite="lax")


def _delete_session_cookie(response: Response) -> None:
    response.delete_cookie(shared.SESSION_COOKIE, path="/", secure=_secure(), httponly=True, samesite="lax")


@router.get(hd_sso.LOGIN_PATH)
async def hd_login(request: Request) -> Response:
    """Start a sign-in at the identity service."""
    if not shared.enabled():
        return _not_found()
    try:
        start = await asyncio.to_thread(shared.client().begin, request.query_params.get("return_to"))
    except hd_sso.SsoError as error:
        log.warning("Could not start a Halley Desk sign-in: %s", error)
        return _page("Halley Desk sign-in", shared.NOT_REACHED, 503)
    response = RedirectResponse(start.url, status_code=302, headers=_NO_STORE)
    response.set_cookie(hd_sso.STATE_COOKIE, start.state_cookie, max_age=hd_sso.STATE_SECONDS,
                        path=hd_sso.STATE_COOKIE_PATH, secure=_secure(), httponly=True, samesite="lax")
    return response


@router.get(hd_sso.CALLBACK_PATH)
async def hd_callback(request: Request) -> Response:
    """Finish a sign-in: the helper's checks, then this product's (role, tenant, the person's row)."""
    if not shared.enabled():
        return _not_found()
    query = {name: value for name, value in request.query_params.items()}
    try:
        result = await asyncio.to_thread(shared.client().finish, query, request.cookies.get(hd_sso.STATE_COOKIE))
        cookie, _ = await asyncio.to_thread(shared.finish_sign_in, result.tokens)
    except hd_sso.Refused as refused:
        log.info("Halley Desk sign-in refused: %s (%s)", refused.reason, refused.detail)
        response = _page("You cannot open Ria Renewals", refused.message, 403, sign_out=True)
    except shared.NotAllowed as refused:
        log.info("Halley Desk sign-in refused by Renewals: %s", refused.reason)
        response = _page("You cannot open Ria Renewals", refused.message, 403, sign_out=True)
    except hd_sso.SsoError as error:
        log.warning("Could not finish a Halley Desk sign-in: %s", error)
        response = _page("Halley Desk sign-in", shared.NOT_REACHED, 503)
    except Exception as error:  # anything else: the same page, no-store and state-cookie cleanup
        log.error("A Halley Desk sign-in stopped on an unexpected error: %s at %s", type(error).__name__,
                  _where(error))
        response = _page("Halley Desk sign-in", _UNEXPECTED, 500)
    else:
        response = RedirectResponse(result.return_to, status_code=303, headers=_NO_STORE)
        response.set_cookie(shared.SESSION_COOKIE, cookie, max_age=shared.MAX_SECONDS, path="/",
                            secure=_secure(), httponly=True, samesite="lax")
    _delete_state_cookie(response)
    return response


@router.post(hd_sso.BACKCHANNEL_LOGOUT_PATH)
async def hd_backchannel_logout(request: Request) -> Response:
    """The identity service posts a logout token (form field ``logout_token``): end those sessions."""
    if not shared.enabled():
        return _not_found()
    try:
        form = parse_qs((await request.body()).decode("utf-8"))
    except UnicodeDecodeError:
        form = {}
    token = (form.get("logout_token") or [""])[0]
    if not token:
        return JSONResponse({"detail": "No logout token."}, status_code=400, headers=_NO_STORE)
    try:
        notice = await asyncio.to_thread(shared.client().verify_logout_token, token)
    except hd_sso.Refused as refused:
        log.info("A logout token was refused: %s", refused.detail)
        return JSONResponse({"detail": "The logout token was refused."}, status_code=400, headers=_NO_STORE)
    except hd_sso.SsoError as error:
        log.warning("A logout token could not be checked: %s", error)
        return JSONResponse({"detail": "The identity service could not be reached."}, status_code=503,
                            headers=_NO_STORE)
    ended = await asyncio.to_thread(shared.end_sessions, sid=notice.sid, sub=notice.sub)
    log.info("Back-channel logout ended %d shared session(s)", ended)
    return JSONResponse({"ended": ended}, status_code=200, headers=_NO_STORE)


_FORM_REFUSED = (
    "This sign-out did not come from a page of Ria Renewals, or your session here had already ended, so "
    "nothing was changed."
)


def _form_token(body: bytes) -> str:
    try:
        return (parse_qs(body.decode("utf-8")).get("csrf") or [""])[0]
    except UnicodeDecodeError:
        return ""


@router.post(hd_sso.LOGOUT_PATH)
async def hd_logout_form(request: Request) -> Response:
    """Sign out from the top bar's form (X-07). Open in ``app/auth/roles.py`` because the gate's own check
    of a posted form leans on the Origin header, which this product's ``Referrer-Policy: no-referrer``
    turns into ``null``; this address checks the form's token against the session's instead. Without a
    live shared session, or with a wrong token, nothing is ended."""
    if not shared.enabled():
        return _not_found()
    session = shared.session_of(request.scope)
    token = _form_token(await request.body())
    if session is None or not token or not hmac.compare_digest(token.encode("utf-8"), session.csrf_token.encode("utf-8")):
        log.info("A sign-out form was refused: %s", "no shared session" if session is None else "wrong form token")
        return _page("Signing out of Ria Renewals", _FORM_REFUSED, 403, sign_out=True)
    return await _sign_out(request)


@router.get(hd_sso.LOGOUT_PATH)
async def hd_logout(request: Request) -> Response:
    """Sign out: end this session here, then at the identity service (every product)."""
    if not shared.enabled():
        return _not_found()
    return await _sign_out(request)


async def _sign_out(request: Request) -> Response:
    id_token = await asyncio.to_thread(
        shared.end_session_for_cookie, request.cookies.get(shared.SESSION_COOKIE), "signed out"
    )
    try:
        target = await asyncio.to_thread(shared.client().logout_url, id_token, "/login")
    except hd_sso.SsoError as error:
        log.warning("Could not reach the identity service to sign out there: %s", error)
        response: Response = _page(
            "Signed out of Ria Renewals",
            "You are signed out of Ria Renewals. The Halley Desk sign-in could not be reached, so you may still "
            "be signed in to the other products. Try signing out again in a minute.",
            200,
            sign_out=True,
        )
    else:
        response = RedirectResponse(target, status_code=303, headers=_NO_STORE)
    _delete_session_cookie(response)
    return response
