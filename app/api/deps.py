"""Request dependencies: session auth, CSRF, RBAC, Idempotency-Key, If-Match, serialisation."""
from __future__ import annotations

import enum
import hashlib
import hmac
import json
from collections.abc import Callable
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from fastapi import Depends, Request
from sqlalchemy import inspect
from sqlalchemy.orm import Session

from app.core.errors import Conflict, Forbidden, PreconditionFailed, Unauthorized
from app.core.security import has_perm, token_id
from app.core.timeutil import aware, now
from app.db import get_db
from app.models.platform import IdempotencyRecord, User, UserSession

SAFE = {"GET", "HEAD", "OPTIONS"}


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    raw = request.cookies.get("sid")
    if not raw:
        raise Unauthorized("login required")
    sess = db.get(UserSession, token_id(raw))
    if sess is None or sess.revoked or aware(sess.expires_at) < now():
        raise Unauthorized("session expired")
    if request.method not in SAFE:
        hdr = request.headers.get("X-CSRF-Token")
        if not hdr or not hmac.compare_digest(hdr.encode(), sess.csrf_token.encode()):
            raise Forbidden("CSRF token missing or invalid", code="CSRF_FAILED")
    user = db.get(User, sess.user_id)
    if user is None or not user.active:
        raise Unauthorized("user inactive")
    request.state.user_id = user.id
    return user


def require(perm: str) -> Callable[..., User]:
    def dep(user: User = Depends(current_user)) -> User:
        if not has_perm(user.roles, perm):
            raise Forbidden(f"permission {perm} required", code="FORBIDDEN")
        return user

    return dep


def can(user: User, perm: str) -> bool:
    return has_perm(user.roles, perm)


def check_if_match(request: Request, row_version: int) -> None:
    v = request.headers.get("If-Match")
    if v is None:
        raise PreconditionFailed("If-Match header with row_version is required", code="PRECONDITION_REQUIRED", status=428)
    if v.strip('"W/ ') != str(row_version):
        raise PreconditionFailed(f"row_version is {row_version}", code="VERSION_CONFLICT")


async def idempotent(request: Request, db: Session, user: User, fn: Callable[[], tuple[int, Any]]) -> tuple[int, Any]:
    """Replays the stored response for a repeated Idempotency-Key (24h); a different body with the same key -> 409."""
    key = request.headers.get("Idempotency-Key")
    if not key:
        return fn()
    body = await request.body()
    rh = hashlib.sha256(body).hexdigest()
    k = f"{user.id}|{request.url.path}|{key}"[:200]
    rec = db.get(IdempotencyRecord, k)
    if rec:
        if rec.request_hash != rh:
            raise Conflict("Idempotency-Key reused with a different request", code="IDEMPOTENCY_MISMATCH")
        return rec.status_code, rec.response
    status, payload = fn()
    db.add(IdempotencyRecord(key=k, request_hash=rh, status_code=status, response=json.loads(json.dumps(payload, default=jsonable))))
    db.commit()
    return status, payload


def jsonable(v: Any) -> Any:
    if isinstance(v, Decimal):
        return format(v, "f")
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    if isinstance(v, enum.Enum):
        return v.value
    raise TypeError(f"not serialisable: {type(v)}")


def row(obj: Any, exclude: set[str] | None = None) -> dict[str, Any]:
    if obj is None:
        return None  # type: ignore[return-value]
    out = {}
    for c in inspect(obj).mapper.column_attrs:
        if exclude and c.key in exclude:
            continue
        v = getattr(obj, c.key)
        if isinstance(v, Decimal):
            v = format(v, "f")
        elif isinstance(v, (datetime, date)):
            v = v.isoformat()
        out[c.key] = v
    return out


def rows(objs, exclude: set[str] | None = None) -> list[dict[str, Any]]:
    return [row(o, exclude) for o in objs]


def page(items: list, page_no: int = 1, size: int = 50) -> dict[str, Any]:
    size = max(1, min(100, size))
    start = (max(1, page_no) - 1) * size
    return {"items": items[start:start + size], "total": len(items), "page": page_no, "page_size": size}
