"""API-01 login, API-02 me, logout; demo sign-in for non-live profiles (DEMO_LOGIN_EMAIL)."""
from __future__ import annotations

import logging
import secrets
from datetime import timedelta

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.core.config import get_settings
from app.core.errors import AppError, Unauthorized
from app.core.security import (PERMISSIONS, burn_password_check, hash_password, limiter, new_token, password_problems, token_id,
                               verify_password)
from app.core.timeutil import aware, now
from app.db import get_db
from app.models.platform import User, UserSession
from app.platform import audit

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


class LoginIn(BaseModel):
    email: str
    password: str


class DemoLoginIn(BaseModel):
    email: str  # must be the configured demo account's e-mail (the one GET /auth/demo returned)


def _me(u: User) -> dict:
    return {"id": u.id, "email": u.email, "name": u.name, "roles": u.roles,
            "permissions": sorted(p for p, roles in PERMISSIONS.items() if set(u.roles) & roles),
            "delegate_to": u.delegate_to, "delegate_until": u.delegate_until.isoformat() if u.delegate_until else None}


@router.post("/login")
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    s = get_settings()
    ip = request.client.host if request.client else "?"
    if not limiter.allow(f"login|{ip}", s.login_rate_per_min):
        raise AppError("too many login attempts", code="RATE_LIMITED", status=429)
    u = db.execute(select(User).where(User.email == body.email.lower().strip())).scalar_one_or_none()
    if u and u.locked_until and aware(u.locked_until) > now():
        raise AppError("account locked; try later", code="ACCOUNT_LOCKED", status=423)
    if u is None:
        burn_password_check(body.password)  # same time as a wrong password: no account enumeration by timing
        raise Unauthorized("invalid credentials")
    if not u.active or not verify_password(u.password_hash, body.password):
        u.failed_logins += 1
        locked = u.failed_logins >= s.lockout_failures
        if locked:
            u.locked_until = now() + timedelta(minutes=15)
            u.failed_logins = 0
        audit.record(db, u.id, "auth.login_failed", "user", u.id, {"inactive": not u.active}, ip=ip)
        if locked:
            audit.record(db, "system", "auth.account_locked", "user", u.id, {"minutes": 15, "after_failures": s.lockout_failures}, ip=ip)
        db.commit()
        raise Unauthorized("invalid credentials")
    u.failed_logins = 0
    return _open_session(db, u, ip, response, {})


def _open_session(db: Session, u: User, ip: str, response: Response, audit_details: dict) -> dict:
    """Start a server-side session for an authenticated user: the single path every sign-in method uses (session row
    keyed by the SHA-256 of the token, HttpOnly session cookie, CSRF double-submit cookie, TTL, audit)."""
    s = get_settings()
    raw, tid = new_token()
    csrf = secrets.token_urlsafe(24)
    db.add(UserSession(id=tid, user_id=u.id, csrf_token=csrf, expires_at=now() + timedelta(hours=s.session_ttl_hours), ip=ip))
    audit.record(db, u.id, "auth.login", "user", u.id, audit_details, ip=ip)
    db.commit()
    response.set_cookie("sid", raw, httponly=True, samesite="lax", secure=s.cookie_secure, max_age=s.session_ttl_hours * 3600)
    response.set_cookie("csrf", csrf, httponly=False, samesite="lax", secure=s.cookie_secure, max_age=s.session_ttl_hours * 3600)
    return {"user": _me(u), "csrf_token": csrf}


# ------------------------------------------------------------------ demo sign-in (development/test/demo only)
def _demo_account(db: Session) -> User | None:
    """The account DEMO_LOGIN_EMAIL names, if demo sign-in is allowed in this profile and that account can sign in now
    (exists in the database, active, not locked). Never in pilot/production: validate_profile refuses the setting
    there, and this check refuses it again per request. Reads no password."""
    s = get_settings()
    email = s.demo_login_email.strip().lower()
    if not email or s.is_live:
        return None
    u = db.execute(select(User).where(User.email == email)).scalar_one_or_none()
    if u is None or not u.active:
        log.warning("DEMO_LOGIN_EMAIL names %s, which is %s: demo sign-in is off", email, "not an account" if u is None else "inactive")
        return None
    if u.locked_until and aware(u.locked_until) > now():
        return None  # locked after failed password attempts: the lock applies to every sign-in method
    return u


@router.get("/demo")
def demo_account(db: Session = Depends(get_db)):
    """Whether this environment offers demo sign-in, and for which account (e-mail and display name only)."""
    u = _demo_account(db)
    return {"enabled": True, "email": u.email, "name": u.name} if u else {"enabled": False}


@router.post("/demo-login")
def demo_login(body: DemoLoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    """Sign in to the configured demo account without a password, through the same session flow as /login.

    Only the one account DEMO_LOGIN_EMAIL names, re-checked against the database on every call, and never in a live
    profile. The JSON content type is required: a cross-site form (urlencoded, multipart, text/plain) cannot send it,
    so another site cannot sign a visitor's browser in to the demo account (login CSRF)."""
    s = get_settings()
    ip = request.client.host if request.client else "?"
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
        raise AppError("demo sign-in needs a JSON request", code="UNSUPPORTED_MEDIA_TYPE", status=415)
    if not limiter.allow(f"demo-login|{ip}", s.login_rate_per_min):
        raise AppError("too many login attempts", code="RATE_LIMITED", status=429)
    u = _demo_account(db)
    if u is None or u.email.lower() != body.email.lower().strip():
        raise AppError("demo sign-in is not available", code="DEMO_LOGIN_UNAVAILABLE", status=404)
    return _open_session(db, u, ip, response, {"method": "demo"})


@router.post("/logout")
def logout(request: Request, response: Response, user: User = Depends(current_user), db: Session = Depends(get_db)):
    sess = db.get(UserSession, token_id(request.cookies.get("sid", "")))
    if sess:
        sess.revoked = True
    audit.record(db, user.id, "auth.logout", "user", user.id, {})
    db.commit()
    response.delete_cookie("sid")
    response.delete_cookie("csrf")
    return {"ok": True}


class PasswordIn(BaseModel):
    current_password: str
    new_password: str


@router.post("/password")
def change_password(body: PasswordIn, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Self-service password change (replaces an administrator-issued password). Needs the current password; the new
    one must meet the password rules. Every other session of the user is revoked; this one stays signed in."""
    s = get_settings()
    ip = request.client.host if request.client else "?"
    if not limiter.allow(f"pwchange|{user.id}", s.login_rate_per_min):
        raise AppError("too many attempts", code="RATE_LIMITED", status=429)
    if not verify_password(user.password_hash, body.current_password):
        audit.record(db, user.id, "auth.password_change_failed", "user", user.id, {}, ip=ip)
        db.commit()
        raise AppError("current password is wrong", code="INVALID_CURRENT_PASSWORD", status=400)
    problems = password_problems(body.new_password, user.email)
    if body.new_password == body.current_password:
        problems.append("must differ from the current password")
    if problems:
        raise AppError("new password rejected: " + "; ".join(problems), code="PASSWORD_POLICY", status=422, extra={"problems": problems})
    user.password_hash = hash_password(body.new_password)
    current = token_id(request.cookies.get("sid", ""))
    revoked = 0
    for sess in db.execute(select(UserSession).where(UserSession.user_id == user.id, UserSession.revoked.is_(False))).scalars():
        if sess.id != current:
            sess.revoked = True
            revoked += 1
    audit.record(db, user.id, "auth.password_changed", "user", user.id, {"other_sessions_revoked": revoked}, ip=ip)
    db.commit()
    return {"ok": True, "other_sessions_revoked": revoked}


@router.get("/me")
def me(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    sess = db.get(UserSession, token_id(request.cookies.get("sid", "")))
    return {"user": _me(user), "csrf_token": sess.csrf_token if sess else None}
