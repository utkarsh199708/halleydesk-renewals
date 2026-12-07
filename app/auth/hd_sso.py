"""Halley Desk shared sign-in: the helper every Python product uses.

One file, no framework. It is copied into each product (see the README beside it); change it
in the platform repository, never in a product. It needs PyJWT[crypto].

What it does, and nothing else:

- reads the HD_SSO_* settings (Settings.from_env);
- starts a sign-in (Client.begin) and finishes it (Client.finish): authorization code flow
  with PKCE, state and nonce, then every check of docs/sign-in.md section 4;
- checks again later with the refresh token (Client.refresh), so that a changed role, a
  removed product or a disabled account reaches the product within five minutes;
- builds the sign-out address (Client.logout_url) and checks the logout token the identity
  service posts when the person signs out anywhere (Client.verify_logout_token);
- seals what a product must keep for a session (Client.seal / Client.unseal), so a refresh
  token is never stored in clear text.

What the product does itself: its own session cookie and session table, mapping the shared
role onto its own permissions, linking the person to its own user row, and the pages.

With HD_SSO=off nothing here contacts the identity service.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import http.client
import json
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Callable, Mapping

import jwt
from cryptography.fernet import Fernet, InvalidToken

VERSION = "1.0.2"

PRODUCTS = ("renewals", "ria-voice", "solutionai", "ria", "reconmate-runs", "reconmate-payouts")
ROLES = ("administrator", "operations", "finance", "compliance", "dealer", "read-only")

# Addresses every product serves. They are fixed in the identity service's realm file.
LOGIN_PATH = "/auth/hd/login"
CALLBACK_PATH = "/auth/hd/callback"
LOGOUT_PATH = "/auth/hd/logout"
BACKCHANNEL_LOGOUT_PATH = "/auth/hd/backchannel-logout"

# The short-lived cookie that carries one sign-in attempt from begin() to finish().
STATE_COOKIE = "hd_sso_state"
STATE_COOKIE_PATH = "/auth/hd"
STATE_SECONDS = 600

LEEWAY_SECONDS = 30
HTTP_TIMEOUT_SECONDS = 10
MAX_ANSWER_BYTES = 1024 * 1024  # no answer of the identity service is anywhere near this long
DISCOVERY_SECONDS = 3600
# After the identity service changes its signing key, a token can name a key we have not read
# yet. The key list is then read again, but not more often than this, so that junk tokens
# posted by a stranger cannot make a product hammer the identity service.
KEY_RELOAD_SECONDS = 10
LOGOUT_EVENT = "http://schemas.openid.net/event/backchannel-logout"
# A logout token is posted the moment the person signs out. One that is older than this, or
# that claims to be good for longer than this, is refused, so a captured one cannot be replayed.
LOGOUT_TOKEN_SECONDS = 300

_TENANT_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
_LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")


class Refused(Exception):
    """The person may not come in. `reason` is a fixed code; `message` is safe to show them."""

    MESSAGES = {
        "sign_in_failed": "The sign-in could not be completed. Start again.",
        "wrong_product": "This sign-in was made for another product.",
        "no_access": "Your account does not include this product. Ask your administrator.",
        "wrong_tenant": "Your account belongs to another organisation.",
        "no_role": "Your account has no role yet. Ask your administrator.",
        "dealer_code_missing": "Your dealer account has no dealer code. Ask your administrator.",
        "email_not_verified": "Your email address is not verified yet.",
        "session_ended": "You have been signed out. Sign in again.",
    }

    def __init__(self, reason: str, detail: str = ""):
        if reason not in self.MESSAGES:
            raise ValueError(f"unknown refusal reason: {reason}")
        self.reason = reason
        self.message = self.MESSAGES[reason]
        self.detail = detail  # for the product's log only; never shown to the person
        super().__init__(f"{reason}: {detail}" if detail else reason)


class SsoError(Exception):
    """The identity service could not be reached or answered wrongly. Not the person's fault."""


class _UnknownKey(Exception):
    """The service's key list does not show the key a token names."""


def _same(left: str, right: str) -> bool:
    """Compare two texts without giving away where they differ. Any text is allowed."""
    return hmac.compare_digest(left.encode("utf-8", "surrogatepass"), right.encode("utf-8", "surrogatepass"))


def _checked_url(name: str, value: str, *, path_allowed: bool = True) -> str:
    """A setting that is an address: tidied (scheme and host in lower case, no closing slash)
    or ValueError naming the setting."""
    value = value.strip().rstrip("/")
    try:
        parts = urllib.parse.urlsplit(value)
        scheme, host, port = parts.scheme.lower(), parts.hostname, parts.port
    except ValueError:
        scheme, host, port = "", None, None
    if scheme not in ("http", "https") or not host or parts.query or parts.fragment:
        raise ValueError(f"{name} must be an address such as https://example.com")
    if parts.username is not None or parts.password is not None:
        raise ValueError(f"{name} must not carry a user name or a password")
    if parts.path and not path_allowed:
        raise ValueError(f"{name} must not have a path: the product is served at the top of its address")
    if scheme == "http" and host not in _LOCAL_HOSTS:
        raise ValueError(f"{name} must use https (http is accepted only for localhost)")
    where = f"[{host}]" if ":" in host else host
    return f"{scheme}://{where}{'' if port is None else f':{port}'}{parts.path}"


def _service_address_ok(value: object) -> bool:
    """An address the identity service names for itself: https, or http on this machine."""
    if not isinstance(value, str):
        return False
    try:
        parts = urllib.parse.urlsplit(value)
        scheme, host, _ = parts.scheme.lower(), parts.hostname, parts.port
    except ValueError:
        return False
    if not host or parts.username is not None or parts.password is not None:
        return False
    return scheme == "https" or (scheme == "http" and host in _LOCAL_HOSTS)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """The identity service's addresses answer themselves. A redirect is never followed, so
    the product's secret is never sent on to another address."""

    def redirect_request(self, *args, **kwargs):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def _switch(environ: Mapping[str, str], name: str) -> bool:
    value = (environ.get(name) or "off").strip().lower()
    if value not in ("on", "off"):
        raise ValueError(f"{name} must be on or off")
    return value == "on"


@dataclass(frozen=True)
class Settings:
    """The HD_SSO_* settings, the same names in every product."""

    enabled: bool = False  # HD_SSO
    only: bool = False  # HD_SSO_ONLY: the product's own sign-in is switched off
    issuer: str = ""  # HD_SSO_ISSUER
    client_id: str = ""  # HD_SSO_CLIENT_ID: the product's name
    client_secret: str = field(default="", repr=False)  # HD_SSO_CLIENT_SECRET; never printed with the rest
    tenant: str = ""  # HD_SSO_TENANT: the one tenant this deployment serves
    public_url: str = ""  # HD_SSO_PUBLIC_URL: the product's own address as the browser sees it

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> "Settings":
        """Read and check the settings. Raises ValueError naming the setting that is wrong.

        With HD_SSO=off (the default) the other settings are not read at all.
        """
        environ = os.environ if environ is None else environ
        if not _switch(environ, "HD_SSO"):
            if _switch(environ, "HD_SSO_ONLY"):
                raise ValueError("HD_SSO_ONLY=on needs HD_SSO=on")
            return cls()
        values = {}
        for name in ("HD_SSO_ISSUER", "HD_SSO_CLIENT_ID", "HD_SSO_CLIENT_SECRET", "HD_SSO_TENANT", "HD_SSO_PUBLIC_URL"):
            values[name] = (environ.get(name) or "").strip()
            if not values[name]:
                raise ValueError(f"HD_SSO=on needs {name}")
        if values["HD_SSO_CLIENT_ID"] not in PRODUCTS:
            raise ValueError("HD_SSO_CLIENT_ID must be one of: " + ", ".join(PRODUCTS))
        if len(values["HD_SSO_CLIENT_SECRET"]) < 32:
            raise ValueError("HD_SSO_CLIENT_SECRET must be at least 32 characters")
        if not _TENANT_RE.match(values["HD_SSO_TENANT"]):
            raise ValueError("HD_SSO_TENANT must be a tenant alias such as demo-motors")
        return cls(
            enabled=True,
            only=_switch(environ, "HD_SSO_ONLY"),
            issuer=_checked_url("HD_SSO_ISSUER", values["HD_SSO_ISSUER"]),
            client_id=values["HD_SSO_CLIENT_ID"],
            client_secret=values["HD_SSO_CLIENT_SECRET"],
            tenant=values["HD_SSO_TENANT"],
            public_url=_checked_url("HD_SSO_PUBLIC_URL", values["HD_SSO_PUBLIC_URL"], path_allowed=False),
        )

    @property
    def redirect_uri(self) -> str:
        return self.public_url + CALLBACK_PATH

    @property
    def cookie_secure(self) -> bool:
        """Cookies are HTTPS-only everywhere except a developer's machine."""
        return urllib.parse.urlsplit(self.public_url).scheme.lower() == "https"


@dataclass(frozen=True)
class Identity:
    """Who signed in, after every check. Keep `sub` in the product's user row as `hd_sub`."""

    sub: str  # stable id from the identity service
    sid: str  # the identity session; back-channel logout names it
    email: str  # verified, lower case
    name: str
    tenant: str
    roles: tuple[str, ...]  # only the six shared roles
    products: tuple[str, ...]
    dealer: str | None  # set when the person holds the dealer role
    amr: tuple[str, ...]  # how they signed in: pwd, otp

    def has(self, *roles: str) -> bool:
        return any(role in self.roles for role in roles)


@dataclass(frozen=True)
class Tokens:
    """One answer from the identity service. Keep id_token and refresh_token sealed."""

    identity: Identity
    id_token: str  # needed to sign out
    refresh_token: str
    check_again_at: float  # call refresh() at or after this time (about five minutes on)
    refresh_until: float | None  # the refresh token is useless after this time


@dataclass(frozen=True)
class LoginStart:
    url: str  # send the browser here
    state_cookie: str  # set as STATE_COOKIE: HttpOnly, SameSite=Lax, Path=STATE_COOKIE_PATH, Max-Age=STATE_SECONDS


@dataclass(frozen=True)
class LoginResult:
    tokens: Tokens
    return_to: str  # a path inside the product, already checked


@dataclass(frozen=True)
class LogoutNotice:
    sub: str | None
    sid: str | None


def safe_return_to(value: str | None) -> str:
    """Only a path inside the product. Anything else becomes "/"."""
    if not value or len(value) > 512 or not value.startswith("/") or value.startswith("//"):
        return "/"
    if "\\" in value or any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        return "/"
    return value


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _derived_key(secret: str, purpose: str) -> bytes:
    return base64.urlsafe_b64encode(hmac.new(secret.encode(), purpose.encode(), hashlib.sha256).digest())


class Client:
    """Talks to the identity service for one product. Make one per process and share it."""

    def __init__(self, settings: Settings, *, clock: Callable[[], float] = time.time):
        if not settings.enabled:
            raise ValueError("HD_SSO is off; do not create a Client")
        self.settings = settings
        self._clock = clock
        self._state_box = Fernet(_derived_key(settings.client_secret, "hd-sso/state/v1"))
        self._seal_box = Fernet(_derived_key(settings.client_secret, "hd-sso/seal/v1"))
        self._lock = threading.Lock()
        self._discovery: dict | None = None
        self._discovery_at = 0.0
        self._keys_lock = threading.Lock()  # held while the key list is read: one reader at a time
        self._keys: dict[str, object] = {}
        self._keys_read_at: float | None = None  # when the key list was last read successfully
        self._keys_tried_at = float("-inf")  # when it was last asked for, successfully or not
        self._keys_trouble: str | None = None  # why the last read failed

    # --- talking to the identity service ---

    def _request(self, url: str, form: dict | None = None) -> tuple[int, dict]:
        request = urllib.request.Request(url, method="POST" if form is not None else "GET")
        request.add_header("Accept", "application/json")
        data = None
        if form is not None:
            data = urllib.parse.urlencode(form).encode()
            request.add_header("Content-Type", "application/x-www-form-urlencoded")
            pair = f"{urllib.parse.quote(self.settings.client_id, safe='')}:{urllib.parse.quote(self.settings.client_secret, safe='')}"
            request.add_header("Authorization", "Basic " + base64.b64encode(pair.encode()).decode())
        try:
            try:
                with _OPENER.open(request, data, timeout=HTTP_TIMEOUT_SECONDS) as response:
                    status, raw = response.status, response.read(MAX_ANSWER_BYTES + 1)
            except urllib.error.HTTPError as error:
                status, raw = error.code, error.read(MAX_ANSWER_BYTES + 1)
        except (OSError, http.client.HTTPException, ValueError) as error:
            # Refused, timed out, cut short, not HTTP at all: all of it is trouble at the service.
            raise SsoError(f"the identity service cannot be reached: {type(error).__name__}: {error}") from None
        if 300 <= status < 400:
            raise SsoError(f"the identity service redirected the request ({status}); HD_SSO_ISSUER must be its own address")
        if len(raw) > MAX_ANSWER_BYTES:
            raise SsoError("the identity service sent an answer that is far too long")
        try:
            body = json.loads(raw) if raw else {}
        except ValueError:
            body = {}
        if not isinstance(body, dict):
            body = {}
        if status >= 500:
            raise SsoError(f"the identity service answered {status}")
        return status, body

    def discovery(self) -> dict:
        with self._lock:
            if self._discovery is not None and self._clock() - self._discovery_at < DISCOVERY_SECONDS:
                return self._discovery
        status, found = self._request(self.settings.issuer + "/.well-known/openid-configuration")
        if status != 200:
            raise SsoError(f"the identity service has no discovery document ({status})")
        if found.get("issuer") != self.settings.issuer:
            raise SsoError("the identity service names a different issuer than HD_SSO_ISSUER")
        for name in ("authorization_endpoint", "token_endpoint", "jwks_uri", "end_session_endpoint"):
            if not isinstance(found.get(name), str) or not found[name]:
                raise SsoError(f"the discovery document has no {name}")
            if not _service_address_ok(found[name]):
                raise SsoError(f"the discovery document's {name} is not an https address")
        with self._lock:
            self._discovery, self._discovery_at = found, self._clock()
        return found

    def _read_keys(self, uri: str) -> dict[str, object]:
        """The service's signing keys by name. The helper reads the list itself, through
        _request, so the same rules hold as for every other call: no redirect, a time limit,
        and every kind of failure is SsoError."""
        status, body = self._request(uri)
        if status != 200:
            raise SsoError(f"the identity service's key list answered {status}")
        listed = body.get("keys")
        keys: dict[str, object] = {}
        for entry in listed if isinstance(listed, list) else []:
            if not isinstance(entry, dict) or entry.get("kty") != "RSA" or entry.get("use", "sig") != "sig":
                continue
            name = entry.get("kid")
            if not isinstance(name, str) or not name:
                continue
            try:
                key = jwt.algorithms.RSAAlgorithm.from_jwk(json.dumps(entry))
            except (jwt.PyJWTError, ValueError, TypeError, KeyError):
                continue
            keys[name] = key.public_key() if hasattr(key, "public_key") else key
        if not keys:
            raise SsoError("the identity service's key list shows no signing key")
        return keys

    def _signing_key(self, token: str):
        """The key that signed this token.

        The key list is kept for DISCOVERY_SECONDS. A token that names a key we do not know
        (the service has just changed keys) makes us read the list again, but never more often
        than KEY_RELOAD_SECONDS, whether the last read worked or not.
        """
        try:
            name = jwt.get_unverified_header(token).get("kid")
        except jwt.InvalidTokenError as error:
            raise Refused("sign_in_failed", f"not a token: {error}") from None
        if not isinstance(name, str) or not name:
            raise _UnknownKey("the token names no key")
        uri = self.discovery()["jwks_uri"]
        with self._keys_lock:
            now = self._clock()
            current = self._keys_read_at is not None and now - self._keys_read_at < DISCOVERY_SECONDS
            if current and name in self._keys:
                return self._keys[name]
            if now - self._keys_tried_at < KEY_RELOAD_SECONDS:
                if current:
                    raise _UnknownKey(f"the key list, read a moment ago, does not show {name!r}")
                raise SsoError(self._keys_trouble or "the identity service's key list could not be read a moment ago")
            self._keys_tried_at = now
            try:
                keys = self._read_keys(uri)
            except SsoError as error:
                self._keys_trouble = str(error)
                raise
            self._keys, self._keys_read_at, self._keys_trouble = keys, self._clock(), None
            if name not in keys:
                raise _UnknownKey(f"the key list does not show {name!r}")
            return keys[name]

    def _verified(self, token: str, required: tuple[str, ...], *, from_service: bool) -> dict:
        """Check a token's signature, issuer, audience and times.

        `from_service`: the token came straight from the identity service's token address, over
        our own connection. If its key cannot be found, the service's key list is out of step
        (keys were just changed), which is the service's trouble, not the person's: SsoError.
        The same holds for a token that is fresh from the service and yet expired or not valid
        yet: the two clocks disagree. Neither may sign anybody out.
        A token that anyone could have posted (a logout token) is refused in both cases.
        """
        try:
            key = self._signing_key(token)
        except _UnknownKey as error:
            if from_service:
                raise SsoError(f"the identity service signed with a key it does not list: {error}") from None
            raise Refused("sign_in_failed", f"no key for this token: {error}") from None
        try:
            return jwt.decode(
                token,
                key,
                algorithms=["RS256"],
                audience=self.settings.client_id,
                issuer=self.settings.issuer,
                leeway=LEEWAY_SECONDS,
                options={"require": list(required)},
            )
        except jwt.InvalidAudienceError as error:
            raise Refused("wrong_product", str(error)) from None
        except (jwt.ExpiredSignatureError, jwt.ImmatureSignatureError, jwt.InvalidIssuedAtError) as error:
            if from_service:
                # Fresh from the service, yet expired or not valid yet: its clock and ours disagree.
                raise SsoError(f"the identity service's clock and this product's disagree: {type(error).__name__}: {error}") from None
            raise Refused("sign_in_failed", f"{type(error).__name__}: {error}") from None
        except jwt.InvalidTokenError as error:
            raise Refused("sign_in_failed", f"{type(error).__name__}: {error}") from None

    def _identity(self, claims: dict) -> Identity:
        """The checks of docs/sign-in.md section 4, after signature, issuer, audience and expiry."""
        me = self.settings.client_id
        if claims.get("azp") not in (None, me):
            raise Refused("wrong_product", "azp names another client")
        products = claims.get("products") or []
        if isinstance(products, str):
            products = [products]
        if me not in products:
            raise Refused("no_access")
        if claims.get("tenant") != self.settings.tenant:
            raise Refused("wrong_tenant")
        roles = claims.get("roles") or []
        if isinstance(roles, str):
            roles = [roles]
        roles = tuple(role for role in roles if role in ROLES)
        if not roles:
            raise Refused("no_role")
        dealer = claims.get("dealer") or None
        if isinstance(dealer, list):
            dealer = dealer[0] if dealer else None
        if "dealer" in roles and not dealer:
            raise Refused("dealer_code_missing")
        email = claims.get("email")
        if not isinstance(email, str) or not email or claims.get("email_verified") is not True:
            raise Refused("email_not_verified")
        if not isinstance(claims.get("sid"), str) or not claims["sid"]:
            raise Refused("sign_in_failed", "the token names no session")
        amr = claims.get("amr") or []
        return Identity(
            sub=claims["sub"],
            sid=claims["sid"],
            email=email.strip().lower(),
            name=str(claims.get("name") or email),
            tenant=claims["tenant"],
            roles=roles,
            products=tuple(str(p) for p in products),
            dealer=str(dealer) if dealer else None,
            amr=tuple(str(a) for a in amr) if isinstance(amr, list) else (),
        )

    def _accept(self, body: dict, *, nonce: str | None = None, expected_sub: str | None = None) -> Tokens:
        id_token, refresh_token = body.get("id_token"), body.get("refresh_token")
        if not isinstance(id_token, str) or not isinstance(refresh_token, str):
            raise SsoError("the identity service sent no id token or no refresh token")
        claims = self._verified(id_token, ("exp", "iat", "iss", "aud", "sub"), from_service=True)
        if nonce is not None and not _same(str(claims.get("nonce") or ""), nonce):
            raise Refused("sign_in_failed", "the nonce does not match")
        identity = self._identity(claims)
        if expected_sub is not None and identity.sub != expected_sub:
            raise Refused("session_ended", "the refreshed token is for another person")
        now = self._clock()
        try:
            expires_in = int(body.get("expires_in") or 300)
            refresh_in = int(body.get("refresh_expires_in") or 0)
        except (TypeError, ValueError):
            raise SsoError("the identity service sent lifetimes that are not numbers") from None
        return Tokens(
            identity=identity,
            id_token=id_token,
            refresh_token=refresh_token,
            check_again_at=now + max(30, min(expires_in, 300)),
            refresh_until=now + refresh_in if refresh_in > 0 else None,
        )

    @staticmethod
    def _expect_answer(status: int, body: dict) -> None:
        """The token address says yes (200) or a clear no (400 invalid_grant). Anything else,
        such as a rate limit, a gateway's refusal or a wrong secret, is trouble with the
        service or the settings, and must not sign anybody out."""
        if status == 200 or (status == 400 and body.get("error") == "invalid_grant"):
            return
        if status == 401 or body.get("error") in ("invalid_client", "unauthorized_client"):
            raise SsoError("the identity service refused this product's secret (HD_SSO_CLIENT_SECRET)")
        raise SsoError(f"the identity service answered {status} {body.get('error') or ''}".rstrip())

    # --- sign-in ---

    def begin(self, return_to: str | None = "/") -> LoginStart:
        """Start a sign-in. Redirect the browser to `.url` and set `.state_cookie` (see LoginStart)."""
        state, nonce, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(24), secrets.token_urlsafe(48)
        query = {
            "client_id": self.settings.client_id,
            "redirect_uri": self.settings.redirect_uri,
            "response_type": "code",
            "scope": "openid",
            "state": state,
            "nonce": nonce,
            "code_challenge": _b64url(hashlib.sha256(verifier.encode()).digest()),
            "code_challenge_method": "S256",
        }
        packed = json.dumps({"s": state, "n": nonce, "v": verifier, "r": safe_return_to(return_to)}).encode()
        url = self.discovery()["authorization_endpoint"] + "?" + urllib.parse.urlencode(query)
        return LoginStart(url=url, state_cookie=self._state_box.encrypt(packed).decode())

    def finish(self, query: Mapping[str, str], state_cookie: str | None) -> LoginResult:
        """Finish a sign-in from the callback's query string and the state cookie.

        Raises Refused (show `.message` on a plain page) or SsoError. Always delete the state
        cookie afterwards, whatever happened.
        """
        if not state_cookie:
            raise Refused("sign_in_failed", "no state cookie: the sign-in took too long or started in another browser")
        try:
            packed = json.loads(self._state_box.decrypt(state_cookie.encode(), ttl=STATE_SECONDS))
        except (InvalidToken, ValueError):
            raise Refused("sign_in_failed", "the state cookie is not ours or is too old") from None
        if not _same(str(query.get("state") or ""), packed["s"]):
            raise Refused("sign_in_failed", "the state does not match")
        if query.get("error"):
            raise Refused("sign_in_failed", f"the identity service said: {str(query['error'])[:80]}")
        if not query.get("code"):
            raise Refused("sign_in_failed", "no code came back")
        status, body = self._request(
            self.discovery()["token_endpoint"],
            {"grant_type": "authorization_code", "code": query["code"], "redirect_uri": self.settings.redirect_uri, "code_verifier": packed["v"]},
        )
        self._expect_answer(status, body)
        if status != 200:
            raise Refused("sign_in_failed", f"the code was refused: {body.get('error')}")
        return LoginResult(tokens=self._accept(body, nonce=packed["n"]), return_to=safe_return_to(packed.get("r")))

    # --- later checks ---

    def refresh(self, refresh_token: str, expected_sub: str) -> Tokens:
        """Ask again who the person is. Call when Tokens.check_again_at has passed.

        Refused means the session is over (signed out, disabled, access removed): end the
        product session. SsoError means the service could not be asked: see the README for
        how long a product may carry on.
        """
        status, body = self._request(self.discovery()["token_endpoint"], {"grant_type": "refresh_token", "refresh_token": refresh_token})
        self._expect_answer(status, body)
        if status != 200:
            raise Refused("session_ended", f"the refresh was refused: {body.get('error')}")
        return self._accept(body, expected_sub=expected_sub)

    # --- sign-out ---

    def logout_url(self, id_token: str | None, return_to: str | None = "/") -> str:
        """Where to send the browser to end the session for every product."""
        query = {"post_logout_redirect_uri": self.settings.public_url + safe_return_to(return_to)}
        if id_token:
            query["id_token_hint"] = id_token
        else:
            query["client_id"] = self.settings.client_id
        return self.discovery()["end_session_endpoint"] + "?" + urllib.parse.urlencode(query)

    def verify_logout_token(self, logout_token: str) -> LogoutNotice:
        """Check the token posted to BACKCHANNEL_LOGOUT_PATH. Then end every product session
        with that `sid` (or, when there is no sid, every session of that `sub`)."""
        claims = self._verified(logout_token, ("iat", "exp", "iss", "aud"), from_service=False)
        now = self._clock()
        try:
            too_old = now - float(claims["iat"]) > LOGOUT_TOKEN_SECONDS + LEEWAY_SECONDS
            too_long = float(claims["exp"]) - now > LOGOUT_TOKEN_SECONDS + LEEWAY_SECONDS
        except (TypeError, ValueError):
            raise Refused("sign_in_failed", "the logout token's times are not numbers") from None
        if too_old or too_long:
            raise Refused("sign_in_failed", "the logout token is not fresh")
        events = claims.get("events")
        if not isinstance(events, dict) or LOGOUT_EVENT not in events:
            raise Refused("sign_in_failed", "not a logout token")
        if "nonce" in claims:
            raise Refused("sign_in_failed", "a logout token carries no nonce")
        sub, sid = claims.get("sub"), claims.get("sid")
        if not sub and not sid:
            raise Refused("sign_in_failed", "the logout token names nobody")
        return LogoutNotice(sub=str(sub) if sub else None, sid=str(sid) if sid else None)

    # --- keeping tokens in the product's session table ---

    def seal(self, text: str) -> str:
        """Encrypt a refresh token or id token before storing it."""
        return self._seal_box.encrypt(text.encode()).decode()

    def unseal(self, sealed: str) -> str | None:
        """None when it was sealed with another secret (the secret was rotated): end the session."""
        try:
            return self._seal_box.decrypt(sealed.encode()).decode()
        except (InvalidToken, ValueError):
            return None
