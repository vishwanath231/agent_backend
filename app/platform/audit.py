"""Tamper-evident audit log (SVC-09): each row hashes its content plus the previous row's hash."""
from __future__ import annotations

import hashlib
import json
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.logging import trace_id_var
from app.core.timeutil import now
from app.models.platform import AuditLog

from datetime import timezone as _tz  # noqa: E402

GENESIS = "0" * 64


def _digest(prev: str, ts: str, actor: str, action: str, etype: str | None, eid: str | None, details: dict) -> str:
    payload = json.dumps([prev, ts, actor, action, etype, eid, details], sort_keys=True, default=str)
    return hashlib.sha256(payload.encode()).hexdigest()


def record(
    db: Session,
    actor: str,
    action: str,
    entity_type: str | None = None,
    entity_id: str | None = None,
    details: dict[str, Any] | None = None,
    *,
    actor_type: str | None = None,
    ip: str | None = None,
) -> AuditLog:
    details = json.loads(json.dumps(details or {}, default=str))
    db.execute(text("SELECT pg_advisory_xact_lock(7340001)"))  # serialise the hash chain across workers/replicas
    last = db.execute(select(AuditLog).order_by(AuditLog.id.desc()).limit(1)).scalar_one_or_none()
    prev = last.hash if last else GENESIS
    ts = now()
    if actor_type is None:
        actor_type = "agent" if actor.startswith("AG-") else ("system" if actor == "system" else "user")
    row = AuditLog(
        ts=ts, actor=actor, actor_type=actor_type, action=action, entity_type=entity_type, entity_id=entity_id,
        details=details, trace_id=trace_id_var.get(), ip=ip, prev_hash=prev,
        hash=_digest(prev, ts.isoformat(), actor, action, entity_type, entity_id, details),
    )
    db.add(row)
    db.flush()
    return row


def verify_chain(db: Session) -> tuple[bool, int | None]:
    """Returns (ok, first_bad_id)."""
    prev = GENESIS
    for row in db.execute(select(AuditLog).order_by(AuditLog.id)).scalars():
        # hash input is the UTC ISO string written by record(); normalise whatever zone the session returns
        ts = (row.ts if row.ts.tzinfo else row.ts.replace(tzinfo=_tz.utc)).astimezone(_tz.utc)
        expect = _digest(prev, ts.isoformat(), row.actor, row.action, row.entity_type, row.entity_id, row.details)
        if row.prev_hash != prev or row.hash != expect:
            return False, row.id
        prev = row.hash
    return True, None
