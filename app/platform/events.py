"""Transactional outbox events (API-81 envelope) with dedupe and retrying dispatch."""
from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Callable
from datetime import timedelta
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.logging import current_trace_id
from app.core.timeutil import now
from app.models.platform import Event
from app.platform.ids import next_id

log = logging.getLogger(__name__)

Subscriber = Callable[[Session, Event], None]
_SUBSCRIBERS: dict[str, list[Subscriber]] = defaultdict(list)
RETRY_SCHEDULE = [timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=15), timedelta(hours=1), timedelta(hours=4)]


def subscribe(event_type: str):
    def deco(fn: Subscriber) -> Subscriber:
        if fn not in _SUBSCRIBERS[event_type]:
            _SUBSCRIBERS[event_type].append(fn)
        return fn

    return deco


def publish(
    db: Session,
    event_type: str,
    producer: str,
    *,
    dedupe_key: str,
    entity: tuple[str, str, int | None] | None = None,
    data: dict[str, Any] | None = None,
    workflow_id: str | None = None,
    severity: str = "info",
    data_mode: str = "live",
) -> Event | None:
    """Insert into the outbox in the caller's transaction. Returns None if the dedupe_key already exists."""
    full_key = f"{event_type}|{dedupe_key}"
    if db.execute(select(Event.id).where(Event.dedupe_key == full_key)).first():
        log.info("duplicate event suppressed: %s", full_key)
        return None
    sp = db.begin_nested()
    try:
        ev = Event(
            id=next_id(db, "EVT"), event_type=event_type, producer=producer, workflow_id=workflow_id,
            trace_id=current_trace_id(), severity=severity, dedupe_key=full_key,
            entity_type=entity[0] if entity else None, entity_id=entity[1] if entity else None,
            entity_version=entity[2] if entity else None, data_mode=data_mode, data=data or {},
        )
        db.add(ev)
        db.flush()
        sp.commit()
        return ev
    except IntegrityError:
        sp.rollback()
        log.info("duplicate event suppressed (race): %s", full_key)
        return None


def envelope(ev: Event) -> dict[str, Any]:
    return {
        "event_id": ev.id, "event_type": ev.event_type, "occurred_at": ev.occurred_at.isoformat(),
        "producer": ev.producer, "workflow_id": ev.workflow_id, "trace_id": ev.trace_id, "severity": ev.severity,
        "dedupe_key": ev.dedupe_key,
        "entity": {"type": ev.entity_type, "id": ev.entity_id, "version": ev.entity_version},
        "as_of": ev.occurred_at.isoformat(), "data_mode": ev.data_mode, "data": ev.data,
    }


def dispatch_pending(db_factory: Callable[[], Session], limit: int = 50) -> int:
    """Deliver undispatched events to subscribers; each event in its own transaction."""
    from app.core.logging import trace_id_var

    with db_factory() as db:
        ids = [
            r[0]
            for r in db.execute(
                select(Event.id)
                .where(Event.dispatched.is_(False), Event.dead_letter.is_(False),
                       or_(Event.next_attempt_at.is_(None), Event.next_attempt_at <= now()))
                .order_by(Event.occurred_at)
                .limit(limit)
            )
        ]
    done = 0
    for eid in ids:
        db = db_factory()
        try:
            # Row lock: on PostgreSQL a second worker skips an event that is being dispatched right now.
            q = select(Event).where(Event.id == eid).with_for_update(skip_locked=True)
            ev = db.execute(q.execution_options(populate_existing=True)).scalar_one_or_none()
            if ev is None or ev.dispatched:
                db.close()
                continue
            trace_id_var.set(ev.trace_id)
            for fn in _SUBSCRIBERS.get(ev.event_type, []):
                fn(db, ev)
            ev.dispatched = True
            db.commit()
            done += 1
        except Exception as exc:  # noqa: BLE001 - outbox must survive subscriber failures
            db.rollback()
            log.exception("event dispatch failed %s", eid)
            ev = db.get(Event, eid)
            if ev is not None:
                ev.dispatch_attempts += 1
                ev.last_error = str(exc)[:2000]
                if ev.dispatch_attempts > len(RETRY_SCHEDULE):
                    ev.dead_letter = True
                else:
                    ev.next_attempt_at = now() + RETRY_SCHEDULE[ev.dispatch_attempts - 1]
                db.commit()
        finally:
            db.close()
    return done
