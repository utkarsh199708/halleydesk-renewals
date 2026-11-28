"""RR-22 (T-44): console sign-in, roles, sessions, CSRF, lockout, audit and tenant settings.

Sign-in is off unless RENEWALS_AUTH is on, so the demo and the access code behave exactly as before.
Every password here is a throwaway test value; no real account exists anywhere.
Named test_rr44_* so it never collides with the RR-22 structured-claims tests (test_rr22_*).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections import deque
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import audit, db, security
from app.auth import ROLES, roles, service
from app.config import ConfigError

ROOT = Path(__file__).resolve().parent.parent
PASSWORD = "test-only-pass-0000"
SAME_ORIGIN = "http://testserver"
OTHER_ORIGIN = "http://other.invalid"


@pytest.fixture(autouse=True)
def _fresh_login_limiter(monkeypatch: pytest.MonkeyPatch) -> None:
    """The process-wide wrong-code counter starts empty for each test."""
    monkeypatch.setattr(security, "_failed_logins", deque(maxlen=64))


@pytest.fixture
def auth_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RENEWALS_AUTH", "on")


@pytest.fixture
def people(conn, auth_on) -> dict[str, str]:
    """One test user per role: test-viewer, test-operator, test-reviewer, test-admin."""
    for role in ROLES:
        service.create_user(conn, f"test-{role}", PASSWORD, role)
    return {role: f"test-{role}" for role in ROLES}


@pytest.fixture
def web(app, auth_on) -> TestClient:
    with TestClient(app, follow_redirects=False) as test_client:
        yield test_client


def sign_in(client: TestClient, username: str, password: str = PASSWORD) -> str:
    """Sign in through the API and return the CSRF token."""
    response = client.post("/api/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    return response.json()["csrf_token"]


def rows(conn, action: str) -> list[dict]:
    return audit.list(conn, action=action)


# ----------------------------------------------------------------------------------------- off by default


def test_sign_in_is_off_by_default_and_the_console_is_open_as_before(client) -> None:
    assert client.get("/api/auth/me").json() == {"enabled": False, "signed_in": False}
    assert client.post("/api/auth/login", json={"username": "x", "password": PASSWORD}).status_code == 404
    assert client.get("/api/auth/users").status_code == 404
    assert client.get("/api/auth/tenant-settings").status_code == 404
    assert client.get("/api/console/summary").status_code == 200
    assert client.get("/").status_code == 200
    assert client.get("/login").status_code == 303  # nothing to log in to on this machine


def test_with_sign_in_off_the_access_code_gate_is_unchanged(monkeypatch, app) -> None:
    monkeypatch.setenv("RENEWALS_BIND_HOST", "0.0.0.0")
    monkeypatch.setenv("RENEWALS_ACCESS_CODE", "test-access-code")
    with TestClient(app, follow_redirects=False) as gated:
        assert gated.get("/api/console/summary").status_code == 401
        page = gated.get("/login")
        assert page.status_code == 200 and 'name="code"' in page.text and 'name="username"' not in page.text
        assert "/js/login.js" not in page.text
        assert gated.post("/login", data={"code": "test-access-code"}).status_code == 303
        assert gated.get("/api/console/summary").status_code == 200


@pytest.mark.parametrize("value", ["maybe", "2"])
def test_a_bad_auth_flag_is_an_error_not_a_silent_off(monkeypatch, value) -> None:
    from app import auth

    monkeypatch.setenv("RENEWALS_AUTH", value)
    with pytest.raises(ConfigError):
        auth.enabled()


# ----------------------------------------------------------------------------------------- the gate when on


def test_with_sign_in_on_nothing_is_served_without_a_session(web, people) -> None:
    response = web.get("/api/console/summary")
    assert response.status_code == 401 and "sign in" in response.json()["detail"].lower()
    assert web.post("/api/demo/reset", json={}).status_code == 401
    page = web.get("/console")
    assert page.status_code == 303 and page.headers["location"] == "/login"
    assert web.get("/healthz").status_code == 200
    assert web.get("/js/login.js").status_code == 200
    assert web.get("/css/login.css").status_code == 200
    assert web.get("/api/auth/me").json() == {"enabled": True, "signed_in": False}


def test_the_sign_in_page_asks_for_a_username_and_password(web, people) -> None:
    page = web.get("/login")
    assert page.status_code == 200
    assert 'name="username"' in page.text and 'name="password"' in page.text
    assert 'name="code"' not in page.text and "<!--" not in page.text
    assert 'src="/js/login.js"' in page.text


def test_the_access_cookie_alone_opens_nothing_while_sign_in_is_on(monkeypatch, web, people) -> None:
    monkeypatch.setenv("RENEWALS_ACCESS_CODE", "test-access-code")
    web.cookies.set(security.ACCESS_COOKIE, security.make_access_cookie())
    assert web.get("/api/console/summary").status_code == 401


def test_a_right_sign_in_sets_a_strict_httponly_session(web, people, conn) -> None:
    response = web.post("/api/auth/login", json={"username": "test-operator", "password": PASSWORD})
    assert response.status_code == 200
    body = response.json()
    assert body["user"] == {"username": "test-operator", "role": "operator", "tenant_id": "default"}
    cookies = response.headers.get_list("set-cookie")
    session = next(c for c in cookies if c.startswith("renewals_session="))
    assert "httponly" in session.lower() and "samesite=strict" in session.lower() and "path=/" in session.lower()
    csrf_cookie = next(c for c in cookies if c.startswith("renewals_csrf="))
    assert "httponly" not in csrf_cookie.lower()
    assert PASSWORD not in response.text and PASSWORD not in " ".join(cookies)
    assert web.get("/api/console/summary").status_code == 200
    me = web.get("/api/auth/me").json()
    assert me["signed_in"] is True and me["user"]["role"] == "operator" and me["csrf_token"] == body["csrf_token"]
    signed = rows(conn, "auth_signed_in")
    assert [r["detail"]["username"] for r in signed] == ["test-operator"]
    assert signed[0]["actor"] == "operator"


def test_the_database_keeps_no_session_id_and_no_password(web, people, conn) -> None:
    sign_in(web, "test-viewer")
    sid = web.cookies.get("renewals_session").split(".")[0]
    dump = json.dumps([dict(r) for r in conn.execute("SELECT * FROM auth_sessions")])
    dump += json.dumps([dict(r) for r in conn.execute("SELECT * FROM auth_users")])
    dump += json.dumps([dict(r) for r in conn.execute("SELECT * FROM audit_log")])
    assert sid not in dump and PASSWORD not in dump


def test_a_wrong_password_and_an_unknown_name_get_the_same_answer(web, people, conn) -> None:
    wrong = web.post("/api/auth/login", json={"username": "test-viewer", "password": "not-the-password"})
    unknown = web.post("/api/auth/login", json={"username": "no-such-person", "password": PASSWORD})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()
    assert "set-cookie" not in wrong.headers
    failed = rows(conn, "auth_sign_in_failed")
    assert [(r["detail"]["known"], r["detail"]["username"]) for r in failed] == [(True, "test-viewer"), (False, None)]
    assert all(r["actor"] == "system" for r in failed)
    assert "not-the-password" not in json.dumps(failed) and "no-such-person" not in json.dumps(failed)


@pytest.mark.parametrize("body", [{}, {"username": "test-viewer"}, {"username": 5, "password": PASSWORD}, []])
def test_a_malformed_sign_in_is_refused(web, people, body) -> None:
    assert web.post("/api/auth/login", json=body).status_code in (400, 401, 422)
    assert "renewals_session" not in web.cookies


def test_a_cross_site_sign_in_is_refused(web, people) -> None:
    response = web.post(
        "/api/auth/login", json={"username": "test-viewer", "password": PASSWORD}, headers={"Origin": OTHER_ORIGIN}
    )
    assert response.status_code == 403 and "renewals_session" not in web.cookies


# ----------------------------------------------------------------------------------------- lockout


def test_five_wrong_passwords_lock_the_name_for_fifteen_minutes(web, people, conn) -> None:
    from app import clock

    for _ in range(service.LOCKOUT_THRESHOLD):
        assert web.post("/api/auth/login", json={"username": "test-admin", "password": "wrong-one"}).status_code == 401
    locked = web.post("/api/auth/login", json={"username": "test-admin", "password": PASSWORD})
    assert locked.status_code == 429 and "renewals_session" not in web.cookies
    assert [r["detail"]["username"] for r in rows(conn, "auth_locked_out")] == ["test-admin"]
    # Another name is not locked.
    sign_in(web, "test-viewer")
    clock.advance(seconds=service.LOCKOUT_DURATION.total_seconds() - 1)
    assert web.post("/api/auth/login", json={"username": "test-admin", "password": PASSWORD}).status_code == 429
    clock.advance(seconds=2)
    sign_in(web, "test-admin")


def test_an_unknown_name_locks_the_same_way(web, people) -> None:
    for _ in range(service.LOCKOUT_THRESHOLD):
        web.post("/api/auth/login", json={"username": "no-such-person", "password": "wrong-one"})
    assert web.post("/api/auth/login", json={"username": "no-such-person", "password": "x"}).status_code == 429


def test_failures_spread_out_over_time_do_not_lock(web, people) -> None:
    from app import clock

    for _ in range(service.LOCKOUT_THRESHOLD + 3):
        assert web.post("/api/auth/login", json={"username": "test-admin", "password": "wrong-one"}).status_code == 401
        clock.advance(seconds=service.LOCKOUT_WINDOW.total_seconds() / (service.LOCKOUT_THRESHOLD - 1) + 1)
    sign_in(web, "test-admin")


def test_the_lockout_clock_is_injectable(conn, auth_on) -> None:
    from datetime import timedelta

    from app import clock

    service.create_user(conn, "test-clock", PASSWORD, "viewer")
    start = clock.now() + timedelta(days=3)
    for _ in range(service.LOCKOUT_THRESHOLD):
        with pytest.raises(service.SignInRefused):
            service.sign_in(conn, "test-clock", "wrong-one", now=start)
    with pytest.raises(service.SignInRefused) as refused:
        service.sign_in(conn, "test-clock", PASSWORD, now=start + timedelta(minutes=1))
    assert refused.value.reason == "locked"
    assert service.sign_in(conn, "test-clock", PASSWORD, now=start + service.LOCKOUT_DURATION).user.username == "test-clock"


# ----------------------------------------------------------------------------------------- sessions


def test_a_session_ends_after_thirty_idle_minutes(web, people) -> None:
    from app import clock

    sign_in(web, "test-viewer")
    clock.advance(seconds=service.SESSION_IDLE.total_seconds() - 60)
    assert web.get("/api/console/summary").status_code == 200  # activity keeps it alive
    clock.advance(seconds=service.SESSION_IDLE.total_seconds() - 60)
    assert web.get("/api/console/summary").status_code == 200
    clock.advance(seconds=service.SESSION_IDLE.total_seconds() + 1)
    assert web.get("/api/console/summary").status_code == 401


def test_a_session_ends_after_twelve_hours_even_when_busy(web, people) -> None:
    from app import clock

    sign_in(web, "test-viewer")
    step = service.SESSION_IDLE.total_seconds() - 60
    elapsed = 0.0
    while elapsed + step < service.SESSION_MAX.total_seconds():
        clock.advance(seconds=step)
        elapsed += step
        assert web.get("/api/console/summary").status_code == 200
    clock.advance(seconds=service.SESSION_MAX.total_seconds() - elapsed + 1)
    assert web.get("/api/console/summary").status_code == 401


def test_sign_out_ends_the_session_for_good(web, people, conn) -> None:
    token = sign_in(web, "test-operator")
    stolen = web.cookies.get("renewals_session")
    response = web.post("/api/auth/logout", headers={"X-CSRF-Token": token})
    assert response.status_code == 200
    assert web.get("/api/console/summary").status_code == 401
    web.cookies.set("renewals_session", stolen)  # replaying the old cookie does not work
    assert web.get("/api/console/summary").status_code == 401
    assert [r["detail"]["username"] for r in rows(conn, "auth_signed_out")] == ["test-operator"]


@pytest.mark.parametrize("forged", ["", "abc", "abc.def", "a" * 43 + "." + "b" * 43])
def test_a_forged_session_cookie_opens_nothing(web, people, forged) -> None:
    web.cookies.set("renewals_session", forged)
    assert web.get("/api/console/summary").status_code == 401


def test_a_well_signed_cookie_for_an_unknown_session_opens_nothing(web, people) -> None:
    web.cookies.set("renewals_session", service.cookie_for("an-unknown-session-id"))
    assert web.get("/api/console/summary").status_code == 401


# ----------------------------------------------------------------------------------------- CSRF


def test_a_state_change_needs_the_csrf_token_or_a_same_origin_request(web, people) -> None:
    token = sign_in(web, "test-operator")
    body = {"text": "Two days by phone"}
    bare = web.post("/api/console/baseline", json=body)
    assert bare.status_code == 403 and "csrf" in bare.json()["detail"].lower()
    assert web.post("/api/console/baseline", json=body, headers={"X-CSRF-Token": "wrong"}).status_code == 403
    assert web.post("/api/console/baseline", json=body, headers={"Origin": OTHER_ORIGIN}).status_code == 403
    cross = {"Origin": SAME_ORIGIN, "Sec-Fetch-Site": "cross-site"}
    assert web.post("/api/console/baseline", json=body, headers=cross).status_code == 403
    assert web.post("/api/console/baseline", json=body, headers={"X-CSRF-Token": token}).status_code == 200
    # The console's own pages (which send no token yet) pass on a same-origin Origin header.
    assert web.post("/api/console/baseline", json=body, headers={"Origin": SAME_ORIGIN}).status_code == 200
    assert web.post("/api/console/baseline", json=body, headers={"Referer": SAME_ORIGIN + "/console"}).status_code == 200
    # A wrong token is refused even from the same origin.
    wrong = {"Origin": SAME_ORIGIN, "X-CSRF-Token": "wrong"}
    assert web.post("/api/console/baseline", json=body, headers=wrong).status_code == 403


def test_the_sign_in_routes_take_only_the_token(web, people) -> None:
    sign_in(web, "test-admin")
    same = {"Origin": SAME_ORIGIN}
    assert web.put("/api/auth/tenant-settings", json={"display_name": "X"}, headers=same).status_code == 403
    assert web.post("/api/auth/logout", headers=same).status_code == 403


def test_a_read_needs_no_csrf_token(web, people) -> None:
    sign_in(web, "test-viewer")
    assert web.get("/api/console/renewals").status_code == 200


# ----------------------------------------------------------------------------------------- roles on every route


def _concrete(template: str) -> str:
    for name, value in (("{renewal_id}", "1"), ("{message_id}", "1"), ("{token}", "t"), ("{policy_id}", "1"),
                        ("{username}", "test-viewer")):
        template = template.replace(name, value)
    return template


@pytest.mark.parametrize(
    ("method", "template", "minimum"), [row for row in roles.ROUTE_ROLES if row[2] not in ("open", "viewer")]
)
def test_every_role_below_the_minimum_is_refused(web, people, method, template, minimum) -> None:
    for role in ROLES:
        if roles.at_least(role, minimum):
            continue
        web.cookies.clear()
        token = sign_in(web, f"test-{role}")
        response = web.request(method, _concrete(template), json={}, headers={"X-CSRF-Token": token})
        assert response.status_code == 403, (role, method, template, response.text)
        assert f"needs the {minimum} role" in response.json()["detail"], response.text


@pytest.mark.parametrize("role", ROLES)
def test_every_role_can_read_the_console(web, people, role) -> None:
    sign_in(web, f"test-{role}")
    for path in ("/api/console/summary", "/api/console/renewals", "/api/console/pause", "/api/auth/tenant-settings"):
        assert web.get(path).status_code == 200, (role, path)
    assert web.get("/console").status_code == 200


def test_a_reviewer_may_export_and_an_operator_may_not(web, people) -> None:
    sign_in(web, "test-reviewer")
    assert web.get("/api/console/audit.csv").status_code == 200
    web.cookies.clear()
    sign_in(web, "test-operator")
    assert web.get("/api/console/audit.csv").status_code == 403


def test_a_route_with_no_role_is_closed_while_sign_in_is_on(web, people) -> None:
    sign_in(web, "test-admin")
    response = web.get("/api/no/such/route")
    assert response.status_code == 403 and "no role" in response.json()["detail"].lower()


# ----------------------------------------------------------------------------------------- users and roles


def test_an_admin_lists_users_without_their_hashes(web, people) -> None:
    sign_in(web, "test-admin")
    response = web.get("/api/auth/users")
    assert response.status_code == 200
    listed = {u["username"]: u["role"] for u in response.json()["users"]}
    assert listed == {f"test-{r}": r for r in ROLES}
    assert "scrypt" not in response.text and "password" not in response.text


def test_an_admin_changes_a_role_and_it_counts_at_once(web, people, conn, app) -> None:
    with TestClient(app, follow_redirects=False) as viewer:
        sign_in(viewer, "test-viewer")
        assert viewer.post("/api/console/baseline", json={"text": "x"}, headers={"Origin": SAME_ORIGIN}).status_code == 403
        token = sign_in(web, "test-admin")
        response = web.post("/api/auth/users/test-viewer/role", json={"role": "operator"}, headers={"X-CSRF-Token": token})
        assert response.status_code == 200 and response.json()["user"]["role"] == "operator"
        assert viewer.post("/api/console/baseline", json={"text": "x"}, headers={"Origin": SAME_ORIGIN}).status_code == 200
    changed = rows(conn, "auth_role_changed")
    assert [r["detail"] for r in changed] == [
        {"username": "test-viewer", "from": "viewer", "to": "operator", "by": "test-admin", "tenant_id": "default"}
    ]


def test_bad_role_changes_are_refused(web, people) -> None:
    token = sign_in(web, "test-admin")
    headers = {"X-CSRF-Token": token}
    assert web.post("/api/auth/users/test-viewer/role", json={"role": "owner"}, headers=headers).status_code == 422
    assert web.post("/api/auth/users/no-such-person/role", json={"role": "viewer"}, headers=headers).status_code == 404
    last = web.post("/api/auth/users/test-admin/role", json={"role": "viewer"}, headers=headers)
    assert last.status_code == 409 and "last admin" in last.json()["detail"].lower()


# ----------------------------------------------------------------------------------------- tenant settings


def test_the_tenant_settings_start_from_the_running_settings(web, people) -> None:
    sign_in(web, "test-viewer")
    body = web.get("/api/auth/tenant-settings").json()
    assert body["tenant_id"] == "default"
    assert body["display_name"] == "Demo Motors Insurance Broking"
    assert body["assistant_mode_default"] == "auto" and body["quiet_hours"] == "off"
    assert body["editable"] is False
    assert body["choices"]["assistant_mode_default"] == ["auto", "claude", "simulated"]


def test_an_admin_edits_the_tenant_settings(web, people, conn) -> None:
    token = sign_in(web, "test-admin")
    change = {"display_name": "Demo Motors (pilot)", "assistant_mode_default": "simulated", "quiet_hours": "21:00-09:00"}
    response = web.put("/api/auth/tenant-settings", json=change, headers={"X-CSRF-Token": token})
    assert response.status_code == 200, response.text
    body = web.get("/api/auth/tenant-settings").json()
    assert {k: body[k] for k in change} == change and body["updated_by"] == "test-admin" and body["editable"] is True
    logged = rows(conn, "tenant_settings_changed")
    assert logged[0]["detail"]["changes"] == {
        "display_name": {"from": "Demo Motors Insurance Broking", "to": "Demo Motors (pilot)"},
        "assistant_mode_default": {"from": "auto", "to": "simulated"},
        "quiet_hours": {"from": "off", "to": "21:00-09:00"},
    }
    assert logged[0]["detail"]["tenant_id"] == "default" and logged[0]["detail"]["by"] == "test-admin"


@pytest.mark.parametrize(
    "change",
    [
        {"quiet_hours": "25:00-09:00"},
        {"quiet_hours": "evening"},
        {"assistant_mode_default": "always"},
        {"display_name": ""},
        {"display_name": "x" * 81},
        {"display_name": "line\nbreak"},
        {"price": 1},
        {},
    ],
)
def test_bad_tenant_settings_are_refused(web, people, change) -> None:
    token = sign_in(web, "test-admin")
    assert web.put("/api/auth/tenant-settings", json=change, headers={"X-CSRF-Token": token}).status_code == 422


# ----------------------------------------------------------------------------------------- demo users


def test_demo_users_do_not_exist_or_sign_in_without_the_demo_flag(web, conn) -> None:
    from app.auth import demo

    name, role, password = demo.DEMO_USERS[-1]
    assert role == "admin"
    assert web.post("/api/auth/login", json={"username": name, "password": password}).status_code == 401
    assert conn.execute("SELECT COUNT(*) FROM auth_users WHERE is_demo = 1").fetchone()[0] == 0


def test_demo_users_sign_in_only_while_the_demo_flag_is_on(monkeypatch, web) -> None:
    from app.auth import demo

    assert {role for _, role, _ in demo.DEMO_USERS} == set(ROLES)
    assert all("fake" in password and "demo" in password for _, _, password in demo.DEMO_USERS)
    monkeypatch.setenv("RENEWALS_AUTH_DEMO_USERS", "on")
    name, _, password = demo.DEMO_USERS[0]
    sign_in(web, name, password)
    assert web.get("/api/console/summary").status_code == 200
    monkeypatch.setenv("RENEWALS_AUTH_DEMO_USERS", "off")
    assert web.get("/api/console/summary").status_code == 401  # the live session stops too
    assert web.post("/api/auth/login", json={"username": name, "password": password}).status_code == 401


# ----------------------------------------------------------------------------------------- the no-script form


def test_the_sign_in_form_works_without_script(web, people) -> None:
    wrong = web.post("/login", data={"username": "test-viewer", "password": "wrong-one"})
    assert wrong.status_code == 401 and "do not match" in wrong.text and "renewals_session" not in web.cookies
    right = web.post("/login", data={"username": "test-viewer", "password": PASSWORD})
    assert right.status_code == 303 and right.headers["location"] == "/console"
    assert web.get("/api/console/summary").status_code == 200


# ----------------------------------------------------------------------------------------- first-admin bootstrap


def _bootstrap(db_path: Path, *args: str, stdin: str) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if not k.startswith("RENEWALS_") and k != "ANTHROPIC_API_KEY"}
    env["RENEWALS_DB_PATH"] = str(db_path)
    return subprocess.run(
        [sys.executable, "-m", "app.auth.bootstrap", *args], cwd=ROOT, env=env, input=stdin,
        capture_output=True, text=True, timeout=60,
    )


def test_the_first_admin_is_made_by_a_script_that_prints_nothing_secret(tmp_path) -> None:
    target = tmp_path / "boot" / "renewals.db"
    secret = "first-admin-test-pass-1111"
    made = _bootstrap(target, "--username", "first-admin", "--password-stdin", stdin=secret + "\n")
    assert made.returncode == 0, made.stderr
    assert secret not in made.stdout + made.stderr and "first-admin" in made.stdout
    check = db.connect(target)
    try:
        row = check.execute("SELECT role, tenant_id, password_hash FROM auth_users WHERE username = 'first-admin'").fetchone()
        assert (row["role"], row["tenant_id"]) == ("admin", "default") and secret not in row["password_hash"]
        assert [r["detail"]["username"] for r in audit.list(check, action="auth_user_created")] == ["first-admin"]
    finally:
        check.close()
    again = _bootstrap(target, "--username", "second-admin", "--password-stdin", stdin=secret + "\n")
    assert again.returncode == 1 and "already" in again.stderr and secret not in again.stdout + again.stderr


def test_the_bootstrap_refuses_a_weak_password(tmp_path) -> None:
    result = _bootstrap(tmp_path / "renewals.db", "--username", "first-admin", "--password-stdin", stdin="tiny-pw\n")
    assert result.returncode == 2 and "tiny-pw" not in result.stdout + result.stderr


# ----------------------------------------------------------------------------------------- review follow-ups


def test_ten_wrong_tries_across_names_slow_every_sign_in_for_a_minute(web, people) -> None:
    for number in range(10):
        web.post("/api/auth/login", json={"username": f"guess-{number}", "password": "wrong-one"})
    slowed = web.post("/api/auth/login", json={"username": "test-viewer", "password": PASSWORD})
    assert slowed.status_code == 429 and "wait a minute" in slowed.json()["detail"].lower()


def test_the_lockout_table_keeps_no_typed_name(web, people, conn) -> None:
    web.post("/api/auth/login", json={"username": "typed-by-mistake", "password": "wrong-one"})
    web.post("/api/auth/login", json={"username": "test-viewer", "password": "wrong-one"})
    dump = json.dumps([dict(r) for r in conn.execute("SELECT * FROM auth_lockouts")])
    assert conn.execute("SELECT COUNT(*) FROM auth_lockouts").fetchone()[0] == 2
    assert "typed-by-mistake" not in dump and "test-viewer" not in dump


def test_old_sessions_are_pruned_at_the_next_sign_in(web, people, conn) -> None:
    from app import clock

    sign_in(web, "test-viewer")
    clock.advance(days=8)
    web.cookies.clear()
    sign_in(web, "test-operator")
    assert [r["username"] for r in conn.execute("SELECT username FROM auth_sessions")] == ["test-operator"]


def test_no_session_object_shows_its_token(conn, auth_on) -> None:
    service.create_user(conn, "test-repr", PASSWORD, "viewer")
    signed = service.sign_in(conn, "test-repr", PASSWORD)
    session = service.session_from_cookie(conn, signed.cookie)
    assert signed.csrf_token not in repr(session) and signed.cookie not in repr(signed)


def test_the_transcript_review_is_for_reviewers_and_its_counts_for_everyone(web, people) -> None:
    """RR-78's review routes (merged from main): the masked sample and transcripts need a reviewer."""
    sign_in(web, "test-reviewer")
    assert web.get("/api/review/counts").status_code == 200
    assert web.get("/api/review/sample", params={"seed": "test-seed"}).status_code == 200
    assert web.get("/api/review/transcripts/1").status_code in (200, 404)
    web.cookies.clear()
    sign_in(web, "test-operator")
    assert web.get("/api/review/counts").status_code == 200
    refused = web.get("/api/review/sample", params={"seed": "test-seed"})
    assert refused.status_code == 403 and "needs the reviewer role" in refused.json()["detail"]


# ----------------------------------------------------------------------------------------- reachable deployments


@pytest.fixture
def open_web(monkeypatch, app, tmp_path) -> TestClient:
    """Sign-in on in a deployment other machines can reach: a public bind, so an access code is set too."""
    monkeypatch.setenv("RENEWALS_AUTH", "on")
    monkeypatch.setenv("RENEWALS_BIND_HOST", "0.0.0.0")
    monkeypatch.setenv("RENEWALS_ACCESS_CODE", "test-access-code")
    monkeypatch.setenv("RENEWALS_REVIEW_DIR", str(tmp_path / "review"))
    with TestClient(app, follow_redirects=False) as test_client:
        yield test_client


def test_with_an_access_code_set_a_reviewer_still_reaches_the_transcript_review(open_web, people) -> None:
    """Gate finding (round 4): RR-78's own access-code check must not shut out a signed-in reviewer."""
    token = sign_in(open_web, "test-reviewer")
    assert open_web.get("/api/console/summary").status_code == 200
    assert open_web.get("/api/review/counts").status_code == 200
    assert open_web.get("/api/review/sample", params={"seed": "s"}).status_code == 200
    assert open_web.get("/api/review/transcripts/1").status_code in (200, 404)
    ranged = open_web.get("/api/review/transcripts", params={"from": "2026-11-01", "to": "2026-11-25"})
    assert ranged.status_code == 200, ranged.text
    made = open_web.post("/api/review/worksheets", json={"seed": "s"}, headers={"X-CSRF-Token": token})
    assert made.status_code == 201, made.text
    open_web.cookies.clear()
    sign_in(open_web, "test-operator")
    assert open_web.get("/api/review/counts").status_code == 200
    assert open_web.get("/api/review/sample", params={"seed": "s"}).status_code == 403


def test_with_an_access_code_set_the_review_still_needs_a_session(open_web, people) -> None:
    refused = open_web.get("/api/review/counts")
    assert refused.status_code == 401 and refused.json()["detail"] == "Please sign in first."
    open_web.cookies.set(security.ACCESS_COOKIE, security.make_access_cookie())  # the code's cookie is not enough
    assert open_web.get("/api/review/sample", params={"seed": "s"}).status_code == 401


def test_with_sign_in_off_the_review_keeps_its_own_access_code_check(monkeypatch, app) -> None:
    monkeypatch.setenv("RENEWALS_BIND_HOST", "0.0.0.0")
    monkeypatch.setenv("RENEWALS_ACCESS_CODE", "test-access-code")
    from app.api import review

    request = type("R", (), {"cookies": {}})()
    with pytest.raises(review.HTTPException) as refused:
        review.require_console_access(request)
    assert refused.value.status_code == 401 and "access code" in refused.value.detail.lower()
    request.cookies = {security.ACCESS_COOKIE: security.make_access_cookie()}
    review.require_console_access(request)  # the right cookie passes
    with TestClient(app, follow_redirects=False) as gated:
        assert gated.get("/api/review/counts").status_code == 401
        assert gated.post("/login", data={"code": "test-access-code"}).status_code == 303
        assert gated.get("/api/review/counts").status_code == 200
