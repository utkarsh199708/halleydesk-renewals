"""A stand-in for the Halley Desk identity service, for a product's own tests.

It runs in the test process on a free local port and answers the same addresses the real
service does (discovery, keys, sign-in, token, sign-out), with tokens signed by a key made
at start. No Docker, no network, sample people only.

    fake = FakeIdentityService("reconmate-payouts", secret, "http://localhost:4350")
    fake.start()
    person = fake.add_person("finance@demo-motors.example", roles=["finance"], products=["reconmate-payouts"])
    fake.sign_in_as(person)          # what the person's browser would do on the sign-in pages
    ... point the product at fake.issuer, follow the redirects with the test client ...
    fake.stop()

It is for tests only: it has no passwords and no pages. It must never be used to run a product.
The real service's behaviour is checked by the tests in identity/ and sdk/python/tests.
"""

from __future__ import annotations

import base64
import hashlib
import http.server
import json
import secrets
import threading
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

LOGOUT_EVENT = "http://schemas.openid.net/event/backchannel-logout"


@dataclass
class Person:
    sub: str
    email: str
    name: str
    tenant: str
    roles: list[str]
    products: list[str]
    dealer: str | None = None
    enabled: bool = True
    email_verified: bool = True


@dataclass
class _Session:
    sid: str
    sub: str
    alive: bool = True
    refresh_tokens: set = field(default_factory=set)


class FakeIdentityService:
    def __init__(self, client_id: str, client_secret: str, product_url: str, *, tenant: str = "demo-motors", access_seconds: int = 300):
        self.client_id, self.client_secret = client_id, client_secret
        self.product_url = product_url.rstrip("/")
        self.redirect_uri = self.product_url + "/auth/hd/callback"
        self.tenant = tenant
        self.access_seconds = access_seconds
        self.backchannel_url: str | None = None  # set it to have sign-out posted to the product
        self.down = False  # True: every request answers 503, as if the service were broken
        self.token_answer: tuple[int, dict] | None = None  # set to (429, {...}) and the like: the token address answers that
        self.token_redirect: str | None = None  # set to an address: the token address redirects there (302)
        self.token_cut_short = False  # True: the token address promises a longer answer than it sends
        self.clock_ahead = 0  # seconds the service's clock runs ahead of ours (negative: behind)
        self.keys_body: bytes | None = None  # set to raw bytes: the key list answers exactly that (b"<html>...", b'{"keys": []}')
        self.discovery_extra: dict = {}  # overrides for the discovery document
        self.people: dict[str, Person] = {}
        self.sessions: dict[str, _Session] = {}
        self._codes: dict[str, dict] = {}
        self._current: str | None = None  # who the "browser" is signed in as
        self._browser_sid: str | None = None
        self._key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self._kid = "fake-" + secrets.token_hex(4)
        self._listed = {self._kid: self._key.public_key()}  # the keys the service publishes
        self._server: http.server.ThreadingHTTPServer | None = None
        self.issuer = ""
        self.requests: list[str] = []  # paths asked for, so a test can prove nothing was contacted

    # --- set-up by the test ---

    def start(self) -> "FakeIdentityService":
        service = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                service._handle(self, "GET")

            def do_POST(self):  # noqa: N802
                service._handle(self, "POST")

            def log_message(self, *args):
                pass

        self._server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.issuer = f"http://127.0.0.1:{self._server.server_address[1]}/realms/halleydesk"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return self

    def stop(self) -> None:
        if self._server:
            self._server.shutdown()
            self._server.server_close()
            self._server = None

    def add_person(self, email: str, roles: list[str], products: list[str], *, dealer: str | None = None, tenant: str | None = None, name: str = "Sample Person") -> Person:
        person = Person(sub=str(secrets.token_hex(16)), email=email, name=name, tenant=tenant or self.tenant, roles=list(roles), products=list(products), dealer=dealer)
        self.people[person.sub] = person
        return person

    def sign_in_as(self, person: Person | None) -> None:
        """Who the browser signs in as at the next visit to the sign-in address. None: nobody,
        the sign-in is cancelled. A new identity session starts unless one is already open
        for this person (as with the real service: one sign-in opens every product)."""
        self._current = person.sub if person else None
        if person is None:
            self._browser_sid = None
        elif not self._browser_sid or self.sessions[self._browser_sid].sub != person.sub or not self.sessions[self._browser_sid].alive:
            self._browser_sid = None

    def rotate_key(self, *, listed: bool = True) -> None:
        """Start signing with a new key. listed=False: the key list still shows only the old
        ones, as it can for a moment after the real service changes keys; list_key() fixes it."""
        self._key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self._kid = "fake-" + secrets.token_hex(4)
        if listed:
            self.list_key()

    def list_key(self) -> None:
        self._listed[self._kid] = self._key.public_key()

    def end_session(self, sid: str, *, notify: bool = True) -> None:
        """The person signed out somewhere else, or an administrator ended the session."""
        session = self.sessions.get(sid)
        if not session:
            return
        session.alive = False
        if self._browser_sid == sid:
            self._browser_sid = None
        if notify and self.backchannel_url:
            body = urllib.parse.urlencode({"logout_token": self.logout_token(session.sub, sid)}).encode()
            request = urllib.request.Request(self.backchannel_url, data=body, method="POST")
            request.add_header("Content-Type", "application/x-www-form-urlencoded")
            try:
                urllib.request.urlopen(request, timeout=10).read()
            except OSError:
                pass  # the real service also carries on when a product does not answer

    def logout_token(self, sub: str | None, sid: str | None, **overrides) -> str:
        now = int(time.time()) + self.clock_ahead
        claims = {"iss": self.issuer, "aud": self.client_id, "iat": now, "exp": now + 120, "jti": secrets.token_hex(8), "typ": "Logout", "events": {LOGOUT_EVENT: {}}}
        if sub:
            claims["sub"] = sub
        if sid:
            claims["sid"] = sid
        claims.update(overrides)
        return self._sign({k: v for k, v in claims.items() if v is not None}, typ="logout+jwt")

    def id_token(self, person: Person, sid: str, **overrides) -> str:
        """A signed id token, for tests that need a wrong one (pass overrides)."""
        return self._sign(self._claims(person, sid, overrides))

    # --- the service ---

    def _sign(self, claims: dict, typ: str = "JWT", key=None) -> str:
        return jwt.encode(claims, key or self._key, algorithm="RS256", headers={"kid": self._kid, "typ": typ})

    def _claims(self, person: Person, sid: str, overrides: dict | None = None, nonce: str | None = None) -> dict:
        now = int(time.time()) + self.clock_ahead
        claims = {
            "iss": self.issuer,
            "aud": self.client_id,
            "azp": self.client_id,
            "sub": person.sub,
            "sid": sid,
            "iat": now,
            "exp": now + self.access_seconds,
            "email": person.email,
            "email_verified": person.email_verified,
            "name": person.name,
            "tenant": person.tenant,
            "roles": list(person.roles),
            "products": list(person.products),
            "amr": ["pwd", "otp"],
        }
        if person.dealer:
            claims["dealer"] = person.dealer
        if nonce:
            claims["nonce"] = nonce
        claims.update(overrides or {})
        return {k: v for k, v in claims.items() if v is not None}

    def _token_answer(self, person: Person, session: _Session, nonce: str | None = None) -> dict:
        refresh = secrets.token_urlsafe(32)
        session.refresh_tokens.add(refresh)
        return {
            "access_token": self._sign({**self._claims(person, session.sid), "typ": "Bearer"}),
            "id_token": self._sign(self._claims(person, session.sid, nonce=nonce)),
            "refresh_token": refresh,
            "token_type": "Bearer",
            "expires_in": self.access_seconds,
            "refresh_expires_in": 4 * 3600,
        }

    def _send(self, handler, status: int, body: dict | None = None, location: str | None = None) -> None:
        raw = json.dumps(body).encode() if body is not None else b""
        handler.send_response(status)
        if location:
            handler.send_header("Location", location)
        if body is not None:
            handler.send_header("Content-Type", "application/json")
        handler.send_header("Content-Length", str(len(raw)))
        handler.end_headers()
        handler.wfile.write(raw)

    def _client_ok(self, handler) -> bool:
        header = handler.headers.get("Authorization") or ""
        if not header.startswith("Basic "):
            return False
        try:
            name, _, secret = base64.b64decode(header[6:]).decode().partition(":")
        except ValueError:
            return False
        return urllib.parse.unquote(name) == self.client_id and secrets.compare_digest(urllib.parse.unquote(secret), self.client_secret)

    def _handle(self, handler, method: str) -> None:
        parts = urllib.parse.urlsplit(handler.path)
        query = {k: v[0] for k, v in urllib.parse.parse_qs(parts.query).items()}
        form = {}
        if method == "POST":
            length = int(handler.headers.get("Content-Length") or 0)
            form = {k: v[0] for k, v in urllib.parse.parse_qs(handler.rfile.read(length).decode()).items()}
        base = "/realms/halleydesk"
        path = parts.path[len(base):] if parts.path.startswith(base) else None
        self.requests.append(parts.path)
        if self.down:
            return self._send(handler, 503, {"error": "unavailable"})
        if path == "/.well-known/openid-configuration":
            oidc = self.issuer + "/protocol/openid-connect"
            document = {
                "issuer": self.issuer,
                "authorization_endpoint": oidc + "/auth",
                "token_endpoint": oidc + "/token",
                "jwks_uri": oidc + "/certs",
                "end_session_endpoint": oidc + "/logout",
                "code_challenge_methods_supported": ["S256"],
                "backchannel_logout_supported": True,
            }
            return self._send(handler, 200, {**document, **self.discovery_extra})
        if path == "/protocol/openid-connect/certs":
            if self.keys_body is not None:
                handler.send_response(200)
                handler.send_header("Content-Length", str(len(self.keys_body)))
                handler.end_headers()
                handler.wfile.write(self.keys_body)
                return None
            keys = [{**json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(public)), "kid": kid, "use": "sig", "alg": "RS256"} for kid, public in self._listed.items()]
            return self._send(handler, 200, {"keys": keys})
        if path == "/protocol/openid-connect/auth" and method == "GET":
            return self._authorize(handler, query)
        if path == "/protocol/openid-connect/token" and method == "POST" and self.token_redirect:
            return self._send(handler, 302, None, location=self.token_redirect)
        if path == "/protocol/openid-connect/token" and method == "POST" and self.token_cut_short:
            handler.send_response(200)
            handler.send_header("Content-Type", "application/json")
            handler.send_header("Content-Length", "500")
            handler.end_headers()
            handler.wfile.write(b'{"id_token"')
            handler.close_connection = True
            return None
        if path == "/protocol/openid-connect/token" and method == "POST":
            return self._token(handler, form)
        if path == "/protocol/openid-connect/logout":
            return self._logout(handler, {**query, **form})
        return self._send(handler, 404, {"error": "not_found"})

    def _authorize(self, handler, query: dict) -> None:
        # Like the real service: a wrong client or return address is an error page, never a redirect.
        if query.get("client_id") != self.client_id or query.get("redirect_uri") != self.redirect_uri:
            return self._send(handler, 400, {"error": "invalid_request", "error_description": "unknown client or return address"})
        back = lambda extra: self.redirect_uri + "?" + urllib.parse.urlencode({**extra, "state": query.get("state", "")})  # noqa: E731
        if query.get("response_type") != "code" or query.get("code_challenge_method") != "S256" or not query.get("code_challenge"):
            return self._send(handler, 302, location=back({"error": "invalid_request"}))
        person = self.people.get(self._current or "")
        if person is None or not person.enabled:
            return self._send(handler, 302, location=back({"error": "access_denied"}))
        if not self._browser_sid:
            self._browser_sid = secrets.token_urlsafe(18)
            self.sessions[self._browser_sid] = _Session(sid=self._browser_sid, sub=person.sub)
        code = secrets.token_urlsafe(24)
        self._codes[code] = {"sub": person.sub, "sid": self._browser_sid, "challenge": query["code_challenge"], "nonce": query.get("nonce")}
        return self._send(handler, 302, location=back({"code": code}))

    def _token(self, handler, form: dict) -> None:
        if not self._client_ok(handler):
            return self._send(handler, 401, {"error": "unauthorized_client"})
        if self.token_answer is not None:
            return self._send(handler, *self.token_answer)
        if form.get("grant_type") == "authorization_code":
            grant = self._codes.pop(form.get("code", ""), None)  # a code works once
            verifier = form.get("code_verifier", "")
            challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
            if not grant or form.get("redirect_uri") != self.redirect_uri or challenge != grant["challenge"]:
                return self._send(handler, 400, {"error": "invalid_grant"})
            session, person = self.sessions[grant["sid"]], self.people[grant["sub"]]
            if not session.alive or not person.enabled:
                return self._send(handler, 400, {"error": "invalid_grant"})
            return self._send(handler, 200, self._token_answer(person, session, nonce=grant["nonce"]))
        if form.get("grant_type") == "refresh_token":
            token = form.get("refresh_token", "")
            session = next((s for s in self.sessions.values() if token in s.refresh_tokens), None)
            person = self.people.get(session.sub) if session else None
            if not session or not session.alive or not person or not person.enabled:
                return self._send(handler, 400, {"error": "invalid_grant"})
            return self._send(handler, 200, self._token_answer(person, session))
        return self._send(handler, 400, {"error": "unsupported_grant_type"})

    def _logout(self, handler, params: dict) -> None:
        hint = params.get("id_token_hint")
        if hint:
            try:
                claims = jwt.decode(hint, self._key.public_key(), algorithms=["RS256"], audience=self.client_id, options={"verify_exp": False})
            except jwt.InvalidTokenError:
                return self._send(handler, 400, {"error": "invalid_request"})
            self.end_session(claims.get("sid", ""))
        elif self._browser_sid:
            self.end_session(self._browser_sid)
        target = params.get("post_logout_redirect_uri")
        if target and target.startswith(self.product_url + "/"):
            return self._send(handler, 302, location=target)
        return self._send(handler, 200, {"signed_out": True})
