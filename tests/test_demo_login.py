"""Demo sign-in (DEMO_LOGIN_EMAIL): passwordless sign-in to ONE configured, existing account, development/test/demo only,
through the same server-side session flow as /auth/login. The live-profile refusal of the setting itself is in
test_production_hardening.py (test_live_profile_refuses_unsafe_settings)."""
from __future__ import annotations

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.timeutil import now

DEMO = "admin@company.example"  # a seeded demo account (app/seed.py)


@pytest.fixture()
def demo_enabled(monkeypatch):
    monkeypatch.setattr(get_settings(), "demo_login_email", DEMO)


def _sessions(user_id: str) -> int:
    from app.db import SessionLocal
    from app.models.platform import UserSession

    with SessionLocal() as db:
        return db.execute(select(func.count()).select_from(UserSession).where(UserSession.user_id == user_id)).scalar_one()


def _set_user(user_id: str, **values) -> None:
    from app.db import SessionLocal
    from app.models.platform import User

    with SessionLocal() as db:
        u = db.get(User, user_id)
        for k, v in values.items():
            setattr(u, k, v)
        db.commit()


def test_off_by_default(client):
    assert client.get("/api/v1/auth/demo").json() == {"enabled": False}
    r = client.post("/api/v1/auth/demo-login", json={"email": DEMO})
    assert r.status_code == 404 and r.json()["code"] == "DEMO_LOGIN_UNAVAILABLE"
    assert "sid" not in r.cookies and _sessions("USR-AD-01") == 0


def test_reports_the_configured_account_without_any_secret(client, demo_enabled):
    r = client.get("/api/v1/auth/demo")
    assert r.status_code == 200
    assert r.json() == {"enabled": True, "email": DEMO, "name": "Platform Admin (demo)"}  # values from the database


def test_demo_sign_in_uses_the_normal_session_flow(client, demo_enabled):
    from app.db import SessionLocal
    from app.models.platform import AuditLog, User

    tc = TestClient(client.app)
    r = tc.post("/api/v1/auth/demo-login", json={"email": DEMO})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["user"]["id"] == "USR-AD-01" and "platform_admin" in body["user"]["roles"]
    assert "password" not in r.text and "hash" not in r.text
    assert r.cookies.get("sid") and r.cookies.get("csrf") == body["csrf_token"]
    # The session is an ordinary one: /me, CSRF on mutations, logout revokes it.
    assert tc.get("/api/v1/auth/me").json()["user"]["email"] == DEMO
    assert tc.post("/api/v1/auth/logout").status_code == 403  # no X-CSRF-Token
    assert tc.post("/api/v1/auth/logout", headers={"X-CSRF-Token": body["csrf_token"]}).status_code == 200
    assert tc.get("/api/v1/auth/me").status_code == 401
    with SessionLocal() as db:
        logins = [a.details for a in db.execute(select(AuditLog).where(AuditLog.entity_id == "USR-AD-01", AuditLog.action == "auth.login")).scalars()]
        assert logins == [{"method": "demo"}]
        assert db.get(User, "USR-AD-01").failed_logins == 0


def test_only_the_configured_account(client, demo_enabled):
    r = client.post("/api/v1/auth/demo-login", json={"email": "finance@company.example"})  # exists, but is not the demo account
    assert r.status_code == 404 and r.json()["code"] == "DEMO_LOGIN_UNAVAILABLE"
    assert _sessions("USR-FN-01") == 0
    assert client.post("/api/v1/auth/demo-login", json={"email": " Admin@Company.Example "}).status_code == 200  # same address


def test_configured_email_is_matched_case_insensitively(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "demo_login_email", "  ADMIN@company.example ")
    assert client.get("/api/v1/auth/demo").json()["email"] == DEMO
    assert client.post("/api/v1/auth/demo-login", json={"email": DEMO}).status_code == 200


@pytest.mark.parametrize("state", ["missing", "inactive", "locked"])
def test_account_must_be_valid_in_the_database_at_sign_in(client, monkeypatch, state):
    if state == "missing":
        monkeypatch.setattr(get_settings(), "demo_login_email", "nobody@company.example")
        email = "nobody@company.example"
    else:
        monkeypatch.setattr(get_settings(), "demo_login_email", DEMO)
        email = DEMO
        _set_user("USR-AD-01", **({"active": False} if state == "inactive" else {"locked_until": now() + timedelta(minutes=15)}))
    assert client.get("/api/v1/auth/demo").json() == {"enabled": False}
    r = client.post("/api/v1/auth/demo-login", json={"email": email})
    assert r.status_code == 404 and "sid" not in r.cookies


def test_expired_lock_no_longer_blocks(client, demo_enabled):
    _set_user("USR-AD-01", locked_until=now() - timedelta(minutes=1))
    assert client.post("/api/v1/auth/demo-login", json={"email": DEMO}).status_code == 200


@pytest.mark.parametrize("env", ["pilot", "production"])
def test_refused_per_request_in_live_profiles(client, demo_enabled, monkeypatch, env):
    """Defence in depth: start-up already refuses DEMO_LOGIN_EMAIL in a live profile (validate_profile)."""
    monkeypatch.setattr(get_settings(), "app_env", env)
    assert client.get("/api/v1/auth/demo").json() == {"enabled": False}
    r = client.post("/api/v1/auth/demo-login", json={"email": DEMO})
    assert r.status_code == 404 and _sessions("USR-AD-01") == 0


@pytest.mark.parametrize("headers", [{}, {"Content-Type": "text/plain"}, {"Content-Type": "application/x-www-form-urlencoded"}])
def test_cross_site_requests_without_json_content_type_are_refused(client, demo_enabled, headers):
    """Login CSRF: a cross-site form or no-cors fetch cannot send application/json without a CORS preflight."""
    r = client.post("/api/v1/auth/demo-login", content=f'{{"email": "{DEMO}"}}'.encode(), headers=headers)
    assert r.status_code in (415, 422), r.text
    assert "sid" not in r.cookies and _sessions("USR-AD-01") == 0


def test_rate_limited(client, demo_enabled, monkeypatch):
    monkeypatch.setattr(get_settings(), "login_rate_per_min", 2)
    for _ in range(2):
        assert client.post("/api/v1/auth/demo-login", json={"email": DEMO}).status_code == 200
    r = client.post("/api/v1/auth/demo-login", json={"email": DEMO})
    assert r.status_code == 429 and r.json()["code"] == "RATE_LIMITED"


def test_password_login_is_unchanged_while_demo_sign_in_is_on(client, demo_enabled, login):
    s = login("sales.head@company.example")  # tests.conftest.Session: password login
    assert s.user["email"] == "sales.head@company.example"
    assert client.post("/api/v1/auth/login", json={"email": DEMO, "password": "wrong-password"}).status_code == 401
