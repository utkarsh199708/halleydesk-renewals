"""RR-22 (T-44) gate finding 1: an admin adds users, switches them off and on, and resets passwords.

Without this the only account that could exist with sign-in on (and no demo flag) was the first admin.
Every password here is a throwaway test value.
"""

from __future__ import annotations

import json
from collections import deque
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import audit, security
from app.auth import bootstrap, service

PASSWORD = "test-only-pass-0000"
NEW_PASSWORD = "test-only-pass-2222"


@pytest.fixture(autouse=True)
def _fresh_login_limiter(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(security, "_failed_logins", deque(maxlen=64))


@pytest.fixture
def admin_web(app, conn, monkeypatch) -> TestClient:
    """Sign-in on, one admin (made the way a real deployment makes it) signed in."""
    monkeypatch.setenv("RENEWALS_AUTH", "on")
    service.create_user(conn, "gate-admin", PASSWORD, "admin", by="bootstrap")
    with TestClient(app, follow_redirects=False) as client:
        token = _sign_in(client, "gate-admin")
        client.headers["X-CSRF-Token"] = token
        yield client


def _sign_in(client: TestClient, username: str, password: str = PASSWORD) -> str:
    response = client.post("/api/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    return response.json()["csrf_token"]


def _can_sign_in(app, username: str, password: str) -> bool:
    with TestClient(app, follow_redirects=False) as other:
        return other.post("/api/auth/login", json={"username": username, "password": password}).status_code == 200


def _add(client: TestClient, username: str, role: str, password: str = PASSWORD):
    return client.post("/api/auth/users", json={"username": username, "role": role, "password": password})


# ----------------------------------------------------------------------------------------- adding users


def test_an_admin_adds_a_user_of_every_role_and_each_can_sign_in(admin_web, app, conn) -> None:
    for role in ("viewer", "operator", "reviewer", "admin"):
        response = _add(admin_web, f"new-{role}", role)
        assert response.status_code == 201, response.text
        assert response.json()["user"] == {"username": f"new-{role}", "role": role, "tenant_id": "default"}
        assert PASSWORD not in response.text
        assert _can_sign_in(app, f"new-{role}", PASSWORD)
    listed = {u["username"]: u["role"] for u in admin_web.get("/api/auth/users").json()["users"]}
    assert listed == {"gate-admin": "admin", "new-viewer": "viewer", "new-operator": "operator",
                      "new-reviewer": "reviewer", "new-admin": "admin"}
    made = [r["detail"] for r in audit.list(conn, action="auth_user_created") if r["detail"]["by"] == "gate-admin"]
    assert [(d["username"], d["role"], d["tenant_id"]) for d in made] == [
        ("new-viewer", "viewer", "default"), ("new-operator", "operator", "default"),
        ("new-reviewer", "reviewer", "default"), ("new-admin", "admin", "default"),
    ]
    assert all(r["actor"] == "operator" for r in audit.list(conn, action="auth_user_created")[1:])
    assert PASSWORD not in json.dumps(audit.list(conn))


def test_the_roles_are_reachable_without_the_demo_flag(admin_web, app) -> None:
    assert _add(admin_web, "new-viewer", "viewer").status_code == 201
    with TestClient(app, follow_redirects=False) as viewer:
        _sign_in(viewer, "new-viewer")
        assert viewer.get("/api/console/summary").status_code == 200
        refused = viewer.post("/api/console/baseline", json={"text": "x"}, headers={"Origin": "http://testserver"})
        assert refused.status_code == 403
    changed = admin_web.post("/api/auth/users/new-viewer/role", json={"role": "operator"})
    assert changed.status_code == 200


@pytest.mark.parametrize(
    ("body", "status"),
    [
        ({"username": "gate-admin", "role": "viewer", "password": PASSWORD}, 409),
        ({"username": "x", "role": "viewer", "password": PASSWORD}, 422),
        ({"username": "fine-name", "role": "owner", "password": PASSWORD}, 422),
        ({"username": "fine-name", "role": "viewer", "password": "tiny-pw"}, 422),
        ({"username": "fine-name", "role": "viewer"}, 422),
        ({"username": "fine-name", "password": PASSWORD}, 422),
        ([], 422),
    ],
)
def test_a_bad_new_user_is_refused(admin_web, body, status) -> None:
    response = admin_web.post("/api/auth/users", json=body)
    assert response.status_code == status, response.text
    assert "tiny-pw" not in response.text
    assert [u["username"] for u in admin_web.get("/api/auth/users").json()["users"]] == ["gate-admin"]


def test_adding_a_user_needs_the_csrf_token(admin_web) -> None:
    del admin_web.headers["X-CSRF-Token"]
    response = admin_web.post("/api/auth/users", json={"username": "new-viewer", "role": "viewer",
                                                       "password": PASSWORD}, headers={"Origin": "http://testserver"})
    assert response.status_code == 403


# ----------------------------------------------------------------------------------------- switching off and on


def test_a_switched_off_user_cannot_sign_in_and_loses_the_open_session(admin_web, app, conn) -> None:
    _add(admin_web, "new-operator", "operator")
    with TestClient(app, follow_redirects=False) as operator:
        _sign_in(operator, "new-operator")
        assert operator.get("/api/console/summary").status_code == 200
        off = admin_web.post("/api/auth/users/new-operator/active", json={"active": False})
        assert off.status_code == 200 and off.json()["user"]["active"] is False
        assert operator.get("/api/console/summary").status_code == 401
        assert not _can_sign_in(app, "new-operator", PASSWORD)
        on = admin_web.post("/api/auth/users/new-operator/active", json={"active": True})
        assert on.status_code == 200 and on.json()["user"]["active"] is True
        assert operator.get("/api/console/summary").status_code == 401  # the old session stays ended
        assert _can_sign_in(app, "new-operator", PASSWORD)
    listed = {u["username"]: u["disabled"] for u in admin_web.get("/api/auth/users").json()["users"]}
    assert listed["new-operator"] is False
    assert [r["detail"] for r in audit.list(conn, action="auth_user_switched_off")] == [
        {"username": "new-operator", "by": "gate-admin", "tenant_id": "default"}
    ]
    assert [r["detail"] for r in audit.list(conn, action="auth_user_switched_on")] == [
        {"username": "new-operator", "by": "gate-admin", "tenant_id": "default"}
    ]


def test_an_admin_cannot_switch_off_themselves_or_the_last_admin(admin_web, app) -> None:
    mine = admin_web.post("/api/auth/users/gate-admin/active", json={"active": False})
    assert mine.status_code == 409 and "yourself" in mine.json()["detail"].lower()
    _add(admin_web, "new-admin", "admin")
    with TestClient(app, follow_redirects=False) as second:
        second.headers["X-CSRF-Token"] = _sign_in(second, "new-admin")
        assert second.post("/api/auth/users/gate-admin/active", json={"active": False}).status_code == 200
        # new-admin is now the last active admin, and cannot be switched off by anyone.
        assert second.post("/api/auth/users/new-admin/active", json={"active": False}).status_code == 409
    demote = admin_web.post("/api/auth/users/new-admin/role", json={"role": "viewer"})
    assert demote.status_code in (401, 409)  # gate-admin is switched off, so its session has ended


@pytest.mark.parametrize("body", [{}, {"active": "no"}, {"active": 0}, []])
def test_a_bad_switch_is_refused(admin_web, body) -> None:
    _add(admin_web, "new-viewer", "viewer")
    assert admin_web.post("/api/auth/users/new-viewer/active", json=body).status_code == 422


def test_switching_an_unknown_user_is_a_404(admin_web) -> None:
    assert admin_web.post("/api/auth/users/no-such-person/active", json={"active": False}).status_code == 404


# ----------------------------------------------------------------------------------------- password reset


def test_an_admin_resets_a_password_and_the_old_one_and_old_sessions_stop(admin_web, app, conn) -> None:
    _add(admin_web, "new-reviewer", "reviewer")
    with TestClient(app, follow_redirects=False) as reviewer:
        _sign_in(reviewer, "new-reviewer")
        reset = admin_web.post("/api/auth/users/new-reviewer/password", json={"password": NEW_PASSWORD})
        assert reset.status_code == 200 and NEW_PASSWORD not in reset.text
        assert reviewer.get("/api/console/summary").status_code == 401
    assert not _can_sign_in(app, "new-reviewer", PASSWORD)
    assert _can_sign_in(app, "new-reviewer", NEW_PASSWORD)
    assert [r["detail"] for r in audit.list(conn, action="auth_password_reset")] == [
        {"username": "new-reviewer", "by": "gate-admin", "tenant_id": "default"}
    ]
    assert NEW_PASSWORD not in json.dumps(audit.list(conn))


def test_a_weak_or_missing_reset_password_is_refused(admin_web) -> None:
    _add(admin_web, "new-viewer", "viewer")
    for body in ({"password": "tiny-pw"}, {}, {"password": 5}):
        response = admin_web.post("/api/auth/users/new-viewer/password", json=body)
        assert response.status_code == 422 and "tiny-pw" not in response.text
    assert admin_web.post("/api/auth/users/no-such-person/password", json={"password": NEW_PASSWORD}).status_code == 404


# ----------------------------------------------------------------------------------------- the page and the messages


def test_the_signed_in_page_has_the_user_controls(admin_web) -> None:
    page = admin_web.get("/login").text
    for marker in ('id="add-user-form"', 'name="new_username"', 'name="new_role"', 'name="new_password"'):
        assert marker in page, marker


def test_the_messages_point_at_controls_that_exist() -> None:
    text = Path(bootstrap.__file__).read_text(encoding="utf-8")
    assert "Users and roles" in text and "/login" in text
    page = (Path(__file__).resolve().parent.parent / "web" / "login.html").read_text(encoding="utf-8")
    assert "Users and roles" in page and "Add a user" in page
