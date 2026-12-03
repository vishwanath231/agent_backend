"""Emergency stop and pause/resume per agent or capability (API-70, API-71)."""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.models.platform import AgentControl
from app.platform import audit

EMERGENCY = "*"


def is_paused(db: Session, agent_id: str | None = None, capability: str | None = None) -> str | None:
    """Returns the reason if blocked, else None."""
    scopes = [EMERGENCY]
    if agent_id:
        scopes.append(agent_id)
        if capability:
            scopes.append(f"{agent_id}:{capability}")
    for sc in scopes:
        row = db.get(AgentControl, sc)
        if row and row.paused:
            return "emergency_stop" if sc == EMERGENCY else f"paused:{sc}"
    return None


def set_pause(db: Session, scope: str, paused: bool, actor: str, reason: str | None = None) -> AgentControl:
    row = db.get(AgentControl, scope)
    if row is None:
        row = AgentControl(scope=scope, paused=paused, reason=reason, created_by=actor)
        db.add(row)
    else:
        row.paused = paused
        row.reason = reason
        row.updated_by = actor
        row.row_version += 1
    audit.record(db, actor, "emergency_stop" if scope == EMERGENCY and paused else
                 ("emergency_release" if scope == EMERGENCY else ("pause" if paused else "resume")),
                 "agent_control", scope, {"reason": reason})
    db.flush()
    return row
