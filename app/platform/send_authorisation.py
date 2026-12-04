"""Shared pieces of approval-gated outbound messages (S-2 customer follow-ups, S-3 supplier reminders and delay
follow-ups). The approval engine (approvals.py) and the execution service (execution.py) do the enforcing; this
module only supersedes stale requests and assembles the read-only authorisation record (P-04 §8)."""
from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.timeutil import now
from app.models.platform import Approval, ArtifactSnapshot, AuditLog, Execution
from app.platform import audit


def supersede_pending(db: Session, approval_id: str | None, actor: str, reason: str, artifact_id: str) -> None:
    """The message changed or is no longer needed: a pending request for the old text is cancelled."""
    if not approval_id:
        return
    apr = db.get(Approval, approval_id)
    if apr is not None and apr.status == "pending":
        apr.status = "cancelled"
        apr.decisions = [*apr.decisions, {"decision": "cancelled", "by": actor, "reason": reason, "at": now().isoformat()}]
        apr.row_version += 1
        audit.record(db, actor, "approval.superseded", "approval", apr.id, {"reason": reason, "artifact_id": artifact_id})


def last_approval(apr: Approval | None) -> dict[str, Any]:
    return next((d for d in reversed(apr.decisions) if d.get("decision") == "approve"), {}) if apr else {}


def sent_details(db: Session, apr: Approval | None, payload: dict[str, Any], version: int, exe: Execution,
                 trace_id: str | None) -> dict[str, Any]:
    """The audit detail written when an approved message is sent: who authorised it, under which role, what exactly
    went to whom, which approval and snapshot, and the send result."""
    d = last_approval(apr)
    return {
        "approval_id": apr.id if apr else None, "approved_by": d.get("by"), "approver_roles": d.get("roles"),
        "approval_basis": d.get("basis"), "approved_at": d.get("at"), "on_behalf_of": d.get("on_behalf_of"),
        "to": payload.get("to"), "cc": payload.get("cc", []), "subject": payload.get("subject"),
        "attachments": payload.get("attachments", []), "content_version": version,
        "content_hash": apr.artifact_hash if apr else None, "snapshot_id": apr.snapshot_id if apr else None,
        "execution_id": exe.id, "result": exe.status, "mode": exe.target_mode,
        "provider_message_id": exe.provider_message_id, "trace_id": trace_id,
    }


def record(db: Session, artifact_type: str, artifact_id: str, action_type: str) -> dict[str, Any]:
    """Approvals (with the exact approved message from the immutable snapshot), executions and audit history."""
    aprs = db.execute(select(Approval).where(Approval.artifact_type == artifact_type, Approval.artifact_id == artifact_id)
                      .order_by(Approval.created_at)).scalars().all()
    out_aprs = []
    for a in aprs:
        snap = db.get(ArtifactSnapshot, a.snapshot_id) if a.snapshot_id else None
        out_aprs.append({"approval_id": a.id, "action": a.action, "status": a.status, "content_version": a.artifact_version,
                         "content_hash": a.artifact_hash, "requested_by": a.requested_by, "created_at": a.created_at,
                         "expires_at": a.expires_at, "decisions": a.decisions, "execution_status": a.execution_status,
                         "message": snap.payload if snap else None, "snapshot_id": snap.id if snap else None})
    exes = db.execute(select(Execution).where(Execution.artifact_id == artifact_id, Execution.action_type == action_type)
                      .order_by(Execution.created_at)).scalars().all()
    ids = [artifact_id, *[a.id for a in aprs], *[e.id for e in exes]]
    trail = db.execute(select(AuditLog).where(AuditLog.entity_id.in_(ids)).order_by(AuditLog.id)).scalars().all()
    return {
        "approvals": out_aprs,
        "executions": [{"execution_id": e.id, "status": e.status, "attempts": e.attempts, "approval_id": e.approval_id,
                        "artifact_version": e.artifact_version, "recipient": e.recipient, "mode": e.target_mode,
                        "provider_message_id": e.provider_message_id, "error": e.error, "trace_id": e.trace_id,
                        "created_at": e.created_at} for e in exes],
        "history": [{"at": r.ts, "actor": r.actor, "action": r.action, "entity": f"{r.entity_type}:{r.entity_id}",
                     "details": r.details, "trace_id": r.trace_id} for r in trail],
    }
