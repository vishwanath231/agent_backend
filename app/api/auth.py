"""API-01 login, API-02 me, logout."""
from __future__ import annotations

import secrets
from datetime import timedelta

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.core.config import get_settings
from app.core.errors import AppError, Unauthorized
from app.core.security import PERMISSIONS, limiter, new_token, token_id, verify_password
from app.core.timeutil import aware, now
from app.db import get_db
from app.models.platform import User, UserSession
from app.platform import audit

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


class LoginIn(BaseModel):
    email: str
    password: str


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
    if u is None or not u.active or not verify_password(u.password_hash, body.password):
        if u:
            u.failed_logins += 1
            if u.failed_logins >= s.lockout_failures:
                u.locked_until = now() + timedelta(minutes=15)
                u.failed_logins = 0
            audit.record(db, u.id, "auth.login_failed", "user", u.id, {}, ip=ip)
            db.commit()
        raise Unauthorized("invalid credentials")
    u.failed_logins = 0
    raw, tid = new_token()
    csrf = secrets.token_urlsafe(24)
    db.add(UserSession(id=tid, user_id=u.id, csrf_token=csrf, expires_at=now() + timedelta(hours=s.session_ttl_hours), ip=ip))
    audit.record(db, u.id, "auth.login", "user", u.id, {}, ip=ip)
    db.commit()
    response.set_cookie("sid", raw, httponly=True, samesite="lax", secure=s.cookie_secure, max_age=s.session_ttl_hours * 3600)
    response.set_cookie("csrf", csrf, httponly=False, samesite="lax", secure=s.cookie_secure, max_age=s.session_ttl_hours * 3600)
    return {"user": _me(u), "csrf_token": csrf}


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


@router.get("/me")
def me(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    sess = db.get(UserSession, token_id(request.cookies.get("sid", "")))
    return {"user": _me(user), "csrf_token": sess.csrf_token if sess else None}
