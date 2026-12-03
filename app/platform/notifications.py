"""In-app notifications (TL-PL-12 notify.send). External notification channels are out of scope."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.platform import Notification


def notify(db: Session, *, kind: str, title: str, body: str | None = None, link: str | None = None,
           user_id: str | None = None, role: str | None = None, dedupe_key: str | None = None) -> Notification | None:
    if dedupe_key and db.execute(select(Notification.id).where(Notification.dedupe_key == dedupe_key)).first():
        return None
    n = Notification(kind=kind, title=title[:300], body=body, link=link, user_id=user_id, role=role, dedupe_key=dedupe_key)
    db.add(n)
    db.flush()
    return n
