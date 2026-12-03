"""Mailbox connection API (PROPOSED, B-04): Outlook status, connect (OAuth), sync now, disconnect; and the OAuth callback.

The callback lives at OUTLOOK_REDIRECT_URI (default /auth/outlook/callback, outside /api) because Microsoft redirects the
browser there. It trusts nothing but the single-use state created by an administrator's connect call, then sends the
browser back to the console with a short result code (never provider text).
"""
from __future__ import annotations

import logging
from urllib.parse import urlencode

from fastapi import APIRouter, Depends
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.api.deps import require
from app.core.config import get_settings
from app.core.errors import AppError
from app.db import get_db
from app.models.platform import User
from app.platform import audit, outlook

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/mail/connections", tags=["mail"])
callback_router = APIRouter(tags=["mail"])


@router.get("/outlook")
def outlook_status(user: User = Depends(require("policies.read")), db: Session = Depends(get_db)):
    return outlook.status(db)


@router.post("/outlook/connect")
def outlook_connect(user: User = Depends(require("policies.write")), db: Session = Depends(get_db)):
    url = outlook.start_connect(db, user)
    db.commit()
    return {"authorize_url": url}


@router.post("/outlook/sync")
def outlook_sync(user: User = Depends(require("policies.write")), db: Session = Depends(get_db)):
    try:
        detail = outlook.poll(db)
    except AppError:
        db.commit()  # keep last_error on the connection
        raise
    audit.record(db, user.id, "mail.connection.synced", "mail_connection", outlook.PROVIDER, {"detail": detail})
    db.commit()
    return {"detail": detail, **outlook.status(db)}


@router.post("/outlook/disconnect")
def outlook_disconnect(user: User = Depends(require("policies.write")), db: Session = Depends(get_db)):
    outlook.disconnect(db, user)
    db.commit()
    return outlook.status(db)


def _back(result: str) -> RedirectResponse:
    q = urlencode({"tab": "mail", "outlook": result})
    return RedirectResponse(f"{get_settings().frontend_url.rstrip('/')}/platform/admin?{q}", status_code=303)


@callback_router.get("/auth/outlook/callback", include_in_schema=False)
def outlook_callback(code: str = "", state: str = "", error: str = "", db: Session = Depends(get_db)):
    if error or not code or not state:
        # The user cancelled or Microsoft refused: the pending state simply expires (10 minutes).
        return _back("cancelled" if error == "access_denied" else "error")
    try:
        outlook.complete_connect(db, state=state, code=code)
    except AppError as exc:
        db.commit()  # state is single use even when the exchange fails
        log.warning("outlook connect failed: %s", exc.code)
        return _back({"OAUTH_ACCOUNT_MISMATCH": "wrong_account", "OAUTH_STATE_INVALID": "expired"}.get(exc.code, "error"))
    db.commit()
    return _back("connected")
